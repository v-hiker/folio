"""Real-time Linux inotify directory watcher with debouncing and burst collapse."""

import ctypes
import errno
import json
import os
import select
import struct
import sys
import threading
import time
from typing import Any

from .config import IGNORE_NAMES, MEDIA_EXTS, is_within, match_ignore_pattern, norm_abs_path, parent_of, parse_ignore_patterns
from .db import FolioDB
from .tasks import TaskManager

# Linux inotify constants (sys/inotify.h)
IN_MODIFY = 0x00000002
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_UNMOUNT = 0x00002000
IN_Q_OVERFLOW = 0x00004000
IN_IGNORED = 0x00008000
IN_ONLYDIR = 0x01000000
IN_EXCL_UNLINK = 0x04000000
IN_ISDIR = 0x40000000
IN_NONBLOCK = 0x00000800
IN_CLOEXEC = 0x00080000

WATCH_MASK = (
    IN_CREATE
    | IN_DELETE
    | IN_MOVED_FROM
    | IN_MOVED_TO
    | IN_CLOSE_WRITE
    | IN_DELETE_SELF
    | IN_MOVE_SELF
    | IN_ONLYDIR
    | IN_EXCL_UNLINK
)

_EVENT_HDR = struct.Struct("<iIII")
_DEFAULT_WATCHER_CONFIG: dict[str, Any] = {
    "enabled": True,
    "debounce_sec": 3.0,
    "max_watches": 65536,
}


def _read_host_max_user_watches() -> int | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        with open("/proc/sys/fs/inotify/max_user_watches", "r", encoding="ascii") as f:
            return int(f.read().strip())
    except Exception:
        return None


class _LinuxInotify:
    """Thin ctypes wrapper around libc inotify syscalls (64-bit safe argtypes/restype)."""

    def __init__(self) -> None:
        self._libc = ctypes.CDLL("libc.so.6", use_errno=True)
        self._libc.inotify_init1.argtypes = [ctypes.c_int]
        self._libc.inotify_init1.restype = ctypes.c_int
        self._libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self._libc.inotify_add_watch.restype = ctypes.c_int
        self._libc.inotify_rm_watch.argtypes = [ctypes.c_int, ctypes.c_int]
        self._libc.inotify_rm_watch.restype = ctypes.c_int

        fd = self._libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        self.fd: int = int(fd)

    def add_watch(self, path: str, mask: int = WATCH_MASK) -> int:
        enc = os.fsencode(path)
        wd = self._libc.inotify_add_watch(self.fd, enc, ctypes.c_uint32(mask))
        if wd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        return int(wd)

    def rm_watch(self, wd: int) -> None:
        if self.fd >= 0 and wd >= 0:
            self._libc.inotify_rm_watch(self.fd, int(wd))

    def read_events(self) -> list[tuple[int, int, int, str]]:
        events: list[tuple[int, int, int, str]] = []
        while True:
            try:
                buf = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                raise
            if not buf:
                break
            off = 0
            blen = len(buf)
            while off + _EVENT_HDR.size <= blen:
                wd, mask, cookie, name_len = _EVENT_HDR.unpack_from(buf, off)
                off += _EVENT_HDR.size
                raw_name = buf[off : off + name_len]
                off += name_len
                name = os.fsdecode(raw_name.rstrip(b"\x00")) if name_len else ""
                events.append((int(wd), int(mask), int(cookie), name))
        return events

    def close(self) -> None:
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1


class DirWatcher:
    """Debounced real-time directory watcher over Linux inotify with cross-platform event queue."""

    def __init__(self, db: FolioDB, tasks: TaskManager) -> None:
        self.db = db
        self.tasks = tasks
        self.supported: bool = sys.platform.startswith("linux")
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._reload_requested = threading.Event()
        self._started = False
        self._running = False
        self._thread: threading.Thread | None = None
        self._inotify: _LinuxInotify | None = None
        self._wake_r: int = -1
        self._wake_w: int = -1

        self._wd_to_path: dict[int, str] = {}
        self._path_to_wd: dict[str, int] = {}
        self._pending: dict[str, tuple[float, float]] = {}  # dir_path -> (first_ts, last_ts)
        self._subtree_dirty: set[str] = set()
        self._events_total: int = 0
        self._scans_triggered: int = 0
        self._last_event_at: float = 0.0
        self._limit_reached: bool = False
        self._last_error: str | None = None
        self._max_wait_sec: float = 15.0

    # --- Configuration ---
    def get_config(self) -> dict[str, Any]:
        cfg = dict(_DEFAULT_WATCHER_CONFIG)
        raw = self.db.get_kv("watcher_config")
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    cfg.update(parsed)
            except Exception:
                pass
        cfg["enabled"] = bool(cfg.get("enabled", True))
        cfg["debounce_sec"] = max(1.0, min(60.0, float(cfg.get("debounce_sec", 3.0))))
        cfg["max_watches"] = max(256, min(2_000_000, int(cfg.get("max_watches", 65536))))
        return cfg

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_config()
        if "enabled" in patch:
            cur["enabled"] = bool(patch["enabled"])
        if "debounce_sec" in patch:
            try:
                val = float(patch["debounce_sec"])
            except (TypeError, ValueError) as exc:
                raise ValueError("防抖时间须为 1~60 之间的数字") from exc
            cur["debounce_sec"] = max(1.0, min(60.0, val))
        if "max_watches" in patch:
            try:
                mw = int(patch["max_watches"])
            except (TypeError, ValueError) as exc:
                raise ValueError("最大监听数须为整数") from exc
            cur["max_watches"] = max(256, min(2_000_000, mw))
        self.db.set_kv("watcher_config", json.dumps(cur, ensure_ascii=False))
        if self._started:
            if cur["enabled"] and self.supported and not self._running:
                self._start_loop_unlocked()
            elif not cur["enabled"] and self._running:
                self.stop()
            elif cur["enabled"] and self._running:
                self.reload_libraries()
        return self.status()

    def status(self) -> dict[str, Any]:
        cfg = self.get_config()
        host_max = _read_host_max_user_watches()
        with self._lock:
            return {
                "supported": self.supported,
                "platform": sys.platform,
                "enabled": cfg["enabled"],
                "running": self._running,
                "debounce_sec": cfg["debounce_sec"],
                "max_watches": cfg["max_watches"],
                "host_max_user_watches": host_max,
                "watches_count": len(self._path_to_wd),
                "pending_dirs": len(self._pending),
                "events_total": self._events_total,
                "scans_triggered": self._scans_triggered,
                "last_event_at": self._last_event_at,
                "limit_reached": self._limit_reached,
                "last_error": self._last_error,
            }

    # --- Lifecycle ---
    def start(self) -> None:
        with self._lock:
            self._started = True
            if not self.supported:
                return
            cfg = self.get_config()
            if not cfg["enabled"]:
                return
            self._start_loop_unlocked()

    def _start_loop_unlocked(self) -> None:
        if self._running or not self.supported:
            return
        try:
            self._stop_event.clear()
            self._inotify = _LinuxInotify()
            self._wake_r, self._wake_w = os.pipe()
            os.set_blocking(self._wake_r, False)
            os.set_blocking(self._wake_w, False)
            self._running = True
            self._last_error = None
            self._reload_requested.set()
            self._thread = threading.Thread(target=self._watch_loop, name="folio-dir-watcher", daemon=True)
            self._thread.start()
        except Exception as exc:
            self._running = False
            self._last_error = f"inotify 初始化失败：{exc}"
            self._cleanup_fds_unlocked()

    def stop(self) -> None:
        self._stop_event.set()
        self._signal_wake()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=2.0)
        with self._lock:
            self._running = False
            self._thread = None
            self._wd_to_path.clear()
            self._path_to_wd.clear()
            self._cleanup_fds_unlocked()

    def _cleanup_fds_unlocked(self) -> None:
        if self._inotify is not None:
            self._inotify.close()
            self._inotify = None
        for fd_attr in ("_wake_r", "_wake_w"):
            fd = getattr(self, fd_attr, -1)
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, fd_attr, -1)

    def _signal_wake(self) -> None:
        fd = self._wake_w
        if fd >= 0:
            try:
                os.write(fd, b"w")
            except OSError:
                pass

    def reload_libraries(self) -> dict[str, Any]:
        self._reload_requested.set()
        self._signal_wake()
        return self.status()

    # --- Watch Registration ---
    def _effective_watch_cap(self) -> int:
        cfg_cap = int(self.get_config().get("max_watches", 65536))
        host_max = _read_host_max_user_watches()
        if host_max is not None and host_max > 0:
            return max(64, min(cfg_cap, max(64, host_max - 256)))
        return cfg_cap

    def _register_watch(self, dir_path: str) -> bool:
        ino = self._inotify
        if ino is None:
            return False
        if dir_path in self._path_to_wd:
            return True
        cap = self._effective_watch_cap()
        if len(self._path_to_wd) >= cap:
            self._limit_reached = True
            self._last_error = (
                f"监听目录数已达上限 ({cap})，可在宿主机执行 "
                "sysctl -w fs.inotify.max_user_watches=524288 调大内核配额"
            )
            return False
        try:
            wd = ino.add_watch(dir_path, WATCH_MASK)
        except OSError as exc:
            if exc.errno in (errno.ENOSPC, errno.EMFILE):
                self._limit_reached = True
                self._last_error = (
                    "inotify watch 配额不足 (ENOSPC)，请在宿主机调大 "
                    "fs.inotify.max_user_watches=524288"
                )
            return False
        old_p = self._wd_to_path.get(wd)
        if old_p and old_p != dir_path:
            self._path_to_wd.pop(old_p, None)
        self._wd_to_path[wd] = dir_path
        self._path_to_wd[dir_path] = wd
        return True

    def _unregister_watch(self, dir_path: str) -> None:
        wd = self._path_to_wd.pop(dir_path, None)
        if wd is not None:
            self._wd_to_path.pop(wd, None)
            if self._inotify is not None:
                self._inotify.rm_watch(wd)

    def _sync_all_watches(self) -> None:
        if self._inotify is None:
            return
        target_dirs: dict[str, tuple[str, list[str]]] = {}
        libs = self.db.list_libraries(only_enabled=True)
        lib_meta = {
            int(l["id"]): (str(l["root_path"]), parse_ignore_patterns(l.get("ignore_patterns", "")))
            for l in libs
        }
        for lib in libs:
            rp = str(lib["root_path"])
            if os.path.isdir(rp):
                target_dirs[rp] = (rp, lib_meta[int(lib["id"])][1])

        for drow in self.db.list_indexed_dirs_for_enabled_libraries():
            dp = str(drow["path"])
            lid = int(drow["library_id"])
            if lid not in lib_meta:
                continue
            lroot, lpats = lib_meta[lid]
            if dp != lroot:
                rel = dp[len(lroot):].strip("/") if dp.startswith(lroot + "/") else os.path.basename(dp)
                if match_ignore_pattern(os.path.basename(dp), rel, lpats):
                    continue
            if os.path.isdir(dp):
                target_dirs[dp] = (lroot, lpats)

        with self._lock:
            self._limit_reached = False
            if self._last_error and "inotify" in self._last_error:
                self._last_error = None
            existing = set(self._path_to_wd.keys())
            wanted = set(target_dirs.keys())
            for stale in existing - wanted:
                self._unregister_watch(stale)
            for dp in sorted(wanted, key=lambda p: (p.count("/"), p)):
                if not self._register_watch(dp):
                    break

    def _watch_new_subtree(self, dir_path: str, lib: dict[str, Any]) -> None:
        if not self._running or self._inotify is None or not os.path.isdir(dir_path):
            return
        lroot = str(lib["root_path"])
        lpats = parse_ignore_patterns(lib.get("ignore_patterns", ""))
        stack = [dir_path]
        while stack:
            cur = stack.pop()
            if cur != lroot:
                rel = cur[len(lroot):].strip("/") if cur.startswith(lroot + "/") else os.path.basename(cur)
                if match_ignore_pattern(os.path.basename(cur), rel, lpats):
                    continue
            with self._lock:
                if not self._register_watch(cur):
                    return
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        en = entry.name
                        if en.startswith(".") or en in IGNORE_NAMES:
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(f"{cur}/{en}" if cur != "/" else f"/{en}")
            except OSError:
                pass

    # --- Event Ingestion & Debounce Flush ---
    def notify_event(
        self,
        dir_path: str,
        name: str = "",
        is_dir: bool = False,
        *,
        is_create: bool = False,
        now_ts: float | None = None,
    ) -> bool:
        """Filter and record a filesystem event into the debounced pending queue."""
        norm_dir = norm_abs_path(dir_path)
        if not norm_dir:
            return False
        lib = self.db.find_library_for_path(norm_dir, only_enabled=True)
        if not lib:
            return False

        if name:
            if name.startswith(".") or name in IGNORE_NAMES:
                return False
            lroot = str(lib["root_path"])
            lpats = parse_ignore_patterns(lib.get("ignore_patterns", ""))
            cand_abs = f"{norm_dir}/{name}" if norm_dir != "/" else f"/{name}"
            rel_lib = cand_abs[len(lroot):].strip("/") if cand_abs.startswith(lroot + "/") else name
            if match_ignore_pattern(name, rel_lib, lpats):
                return False
            if not is_dir:
                ext = os.path.splitext(name)[1].lower()
                if ext not in MEDIA_EXTS:
                    return False

        if is_dir and is_create and name:
            child_abs = f"{norm_dir}/{name}" if norm_dir != "/" else f"/{name}"
            self._watch_new_subtree(child_abs, lib)

        ts = time.monotonic() if now_ts is None else float(now_ts)
        with self._lock:
            prev = self._pending.get(norm_dir)
            first_ts = prev[0] if prev else ts
            self._pending[norm_dir] = (first_ts, ts)
            if is_dir:
                self._subtree_dirty.add(norm_dir)
            self._events_total += 1
            self._last_event_at = time.time()
        self._signal_wake()
        return True

    def flush_ready(self, *, now_ts: float | None = None, force_all: bool = False) -> int:
        """Flush debounced dirty directories to TaskManager.run_watcher_scan; returns triggered scan count."""
        cfg = self.get_config()
        debounce = float(cfg.get("debounce_sec", 3.0))
        ts = time.monotonic() if now_ts is None else float(now_ts)

        ready_dirs: list[str] = []
        ready_subtrees: set[str] = set()
        with self._lock:
            for dp, (first_t, last_t) in list(self._pending.items()):
                if force_all or (ts - last_t >= debounce) or (ts - first_t >= self._max_wait_sec):
                    ready_dirs.append(dp)
                    self._pending.pop(dp, None)
                    if dp in self._subtree_dirty:
                        ready_subtrees.add(dp)
                        self._subtree_dirty.discard(dp)

        if not ready_dirs:
            return 0

        # Group by owning library so large bursts collapse into a single library fast scan
        by_lib: dict[int, tuple[dict[str, Any], list[str]]] = {}
        for dp in ready_dirs:
            lib = self.db.find_library_for_path(dp, only_enabled=True)
            if not lib:
                continue
            lid = int(lib["id"])
            if lid not in by_lib:
                by_lib[lid] = (lib, [])
            by_lib[lid][1].append(dp)

        triggered = 0
        for _lid, (lib, paths) in by_lib.items():
            if len(paths) > 50:
                res = self.tasks.run_watcher_scan(lib["root_path"], mode="fast")
                if res.get("busy"):
                    self._requeue_busy([lib["root_path"]], ts)
                elif res.get("started"):
                    triggered += 1
                    with self._lock:
                        self._scans_triggered += 1
                continue

            unique_paths = sorted(set(paths), key=lambda p: (p.count("/"), p))
            covered_subtrees: list[str] = []
            for dp in unique_paths:
                if any(is_within(dp, anc) for anc in covered_subtrees):
                    continue
                target = dp
                if not os.path.isdir(target):
                    par = parent_of(target)
                    while par and is_within(par, lib["root_path"]) and not os.path.isdir(par):
                        par = parent_of(par)
                    target = par if (par and is_within(par, lib["root_path"])) else lib["root_path"]
                    ready_subtrees.add(target)
                res = self.tasks.run_watcher_scan(target, mode="fast")
                if res.get("busy"):
                    self._requeue_busy([target], ts)
                elif res.get("started"):
                    triggered += 1
                    with self._lock:
                        self._scans_triggered += 1
                if dp in ready_subtrees:
                    covered_subtrees.append(target)

        return triggered

    def _requeue_busy(self, dirs: list[str], ts: float) -> None:
        with self._lock:
            for d in dirs:
                # Re-insert with recent timestamp so it retries cleanly after debounce
                self._pending[d] = (ts, ts)

    # --- Background Loop ---
    def _watch_loop(self) -> None:
        last_sync = 0.0
        while not self._stop_event.is_set():
            try:
                if self._reload_requested.is_set() or (time.monotonic() - last_sync > 300.0):
                    self._reload_requested.clear()
                    self._sync_all_watches()
                    last_sync = time.monotonic()

                ino = self._inotify
                if ino is None:
                    break
                rlist = [ino.fd]
                if self._wake_r >= 0:
                    rlist.append(self._wake_r)

                has_pending = bool(self._pending)
                timeout = 0.5 if has_pending else 2.0
                readable, _, _ = select.select(rlist, [], [], timeout)
                if self._stop_event.is_set():
                    break

                if self._wake_r in readable:
                    try:
                        os.read(self._wake_r, 4096)
                    except OSError:
                        pass

                if ino.fd in readable:
                    now_m = time.monotonic()
                    for wd, mask, _cookie, name in ino.read_events():
                        if mask & IN_Q_OVERFLOW:
                            for lib in self.db.list_libraries(only_enabled=True):
                                self.notify_event(lib["root_path"], is_dir=True, now_ts=now_m)
                            continue
                        with self._lock:
                            dpath = self._wd_to_path.get(wd)
                        if not dpath:
                            continue
                        if mask & IN_IGNORED:
                            with self._lock:
                                self._wd_to_path.pop(wd, None)
                                if self._path_to_wd.get(dpath) == wd:
                                    self._path_to_wd.pop(dpath, None)
                            continue
                        if mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_UNMOUNT):
                            self._unregister_watch(dpath)
                            par = parent_of(dpath)
                            if par:
                                self.notify_event(par, os.path.basename(dpath), is_dir=True, now_ts=now_m)
                            continue
                        is_dir_evt = bool(mask & IN_ISDIR)
                        is_create_evt = bool(mask & (IN_CREATE | IN_MOVED_TO))
                        self.notify_event(
                            dpath,
                            name,
                            is_dir=is_dir_evt,
                            is_create=is_create_evt,
                            now_ts=now_m,
                        )

                self.flush_ready()
            except Exception as exc:
                self._last_error = str(exc)
                time.sleep(0.5)
