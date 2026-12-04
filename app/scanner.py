"""Multi-library incremental directory-tree & media scanner for Folio."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import threading
import time
from typing import Any

from . import config as app_config
from .config import (
    IGNORE_NAMES,
    IMAGE_EXTS,
    VIDEO_EXTS,
    format_day_key,
    is_within,
    like_prefix_bounds,
    match_ignore_pattern,
    natural_sort_key,
    norm_abs_path,
    now_iso,
    parent_of,
    parse_ignore_patterns,
    volume_root_for,
)
from .db import FolioDB
from .geo import extract_media_gps
from .livephoto import LIVE_IMAGE_EXTS, LIVE_VIDEO_EXTS, detect_embedded_motion_photo, is_apple_live_mov
from .thumbs import ffprobe_video

UPSERT_MEDIA_SQL = """
INSERT INTO media (
    library_id, rel_path, dir_path, name, name_sort, ext, kind, size, mtime, day_key, scan_gen,
    live_type, live_video_path, live_video_offset, live_video_size, live_checked,
    gps_lat, gps_lon, location_name, gps_checked
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(rel_path) DO UPDATE SET
    library_id = excluded.library_id,
    dir_path = excluded.dir_path,
    name = excluded.name,
    name_sort = excluded.name_sort,
    ext = excluded.ext,
    kind = excluded.kind,
    size = excluded.size,
    mtime = excluded.mtime,
    day_key = excluded.day_key,
    scan_gen = excluded.scan_gen,
    live_type = excluded.live_type,
    live_video_path = excluded.live_video_path,
    live_video_offset = excluded.live_video_offset,
    live_video_size = excluded.live_video_size,
    live_checked = excluded.live_checked,
    gps_lat = excluded.gps_lat,
    gps_lon = excluded.gps_lon,
    location_name = excluded.location_name,
    gps_checked = excluded.gps_checked,
    width = CASE WHEN media.mtime = excluded.mtime AND media.size = excluded.size THEN media.width ELSE NULL END,
    height = CASE WHEN media.mtime = excluded.mtime AND media.size = excluded.size THEN media.height ELSE NULL END,
    duration = CASE WHEN media.mtime = excluded.mtime AND media.size = excluded.size THEN media.duration ELSE NULL END,
    codec = CASE WHEN media.mtime = excluded.mtime AND media.size = excluded.size THEN media.codec ELSE NULL END
"""

UPSERT_DIR_SQL = """
INSERT INTO directories (
    path, library_id, parent_path, name, name_sort, depth, mtime, mtime_ns,
    direct_images, direct_videos, total_images, total_videos, total_bytes,
    latest_mtime, direct_subdirs, cover_media_ids, scan_gen
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(path) DO UPDATE SET
    library_id = excluded.library_id,
    parent_path = excluded.parent_path,
    name = excluded.name,
    name_sort = excluded.name_sort,
    depth = excluded.depth,
    mtime = excluded.mtime,
    mtime_ns = excluded.mtime_ns,
    direct_images = excluded.direct_images,
    direct_videos = excluded.direct_videos,
    total_images = excluded.total_images,
    total_videos = excluded.total_videos,
    total_bytes = excluded.total_bytes,
    latest_mtime = excluded.latest_mtime,
    direct_subdirs = excluded.direct_subdirs,
    cover_media_ids = excluded.cover_media_ids,
    scan_gen = excluded.scan_gen
"""

_DEFAULT_INLINE_PROBE_BUDGET = 64
_RECENT_MTIME_WINDOW_SEC = 2.5


def _pick_even_ids(ids: list[int], limit: int = 4) -> list[int]:
    if len(ids) <= limit:
        return list(ids)
    step = len(ids) / limit
    picked: list[int] = []
    for idx in range(limit):
        cand = ids[min(len(ids) - 1, int(idx * step))]
        if cand not in picked:
            picked.append(cand)
    for mid in ids:
        if len(picked) >= limit:
            break
        if mid not in picked:
            picked.append(mid)
    return picked


def _volume_key(path: str) -> str:
    try:
        return volume_root_for(path, allowed_roots=app_config.ALLOWED_ROOTS)
    except ValueError:
        try:
            return f"dev:{os.stat(path).st_dev}"
        except OSError:
            return path


def _read_folioignore(fpath: str) -> list[str]:
    try:
        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            return parse_ignore_patterns(f.read())
    except OSError:
        return []


def _rel_from_base(path: str, base: str) -> str:
    if path == base:
        return ""
    if base == "/":
        return path.lstrip("/")
    prefix = base + "/"
    if path.startswith(prefix):
        return path[len(prefix):]
    return os.path.basename(path)


class Scanner:
    """Fast os.scandir incremental scanner with mtime_ns dir pruning, zero write amplification & multi-volume parallelism."""

    def __init__(self, db: FolioDB) -> None:
        self.db = db
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self.last_changed_ids: list[int] = []
        self.last_deferred_probe_ids: list[int] = []
        self._status: dict[str, Any] = {
            "running": False,
            "scope_path": "",
            "mode": "fast",
            "phase": "idle",
            "dirs_scanned": 0,
            "dirs_skipped": 0,
            "files_scanned": 0,
            "files_unchanged": 0,
            "files_written": 0,
            "files_deleted": 0,
            "new_files": 0,
            "elapsed_sec": 0.0,
            "last_error": None,
            "last_completed_at": db.get_kv("last_scan_at"),
            "last_elapsed_sec": float(db.get_kv("last_scan_sec", "0") or 0),
        }

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            snap = dict(self._status)
            if snap["running"] and snap.get("_started_at"):
                snap["elapsed_sec"] = round(time.time() - snap["_started_at"], 2)
            snap.pop("_started_at", None)
            return snap

    def _update_status(self, **kwargs: Any) -> None:
        with self._state_lock:
            self._status.update(kwargs)

    def _inc_status(
        self,
        *,
        dirs_scanned: int = 0,
        dirs_skipped: int = 0,
        files_scanned: int = 0,
        files_unchanged: int = 0,
        files_written: int = 0,
        files_deleted: int = 0,
    ) -> None:
        with self._state_lock:
            self._status["dirs_scanned"] = int(self._status.get("dirs_scanned", 0)) + dirs_scanned
            self._status["dirs_skipped"] = int(self._status.get("dirs_skipped", 0)) + dirs_skipped
            self._status["files_scanned"] = int(self._status.get("files_scanned", 0)) + files_scanned
            self._status["files_unchanged"] = int(self._status.get("files_unchanged", 0)) + files_unchanged
            self._status["files_written"] = int(self._status.get("files_written", 0)) + files_written
            self._status["files_deleted"] = int(self._status.get("files_deleted", 0)) + files_deleted

    def start_async(self, scope_path: str = "", on_complete: Any = None, mode: str = "fast") -> bool:
        if self._run_lock.locked():
            return False

        def _worker() -> None:
            try:
                self.scan(scope_path=scope_path, mode=mode)
            finally:
                if on_complete:
                    try:
                        on_complete()
                    except Exception:
                        pass

        t = threading.Thread(target=_worker, name="folio-scanner", daemon=True)
        t.start()
        return True

    def scan(
        self,
        scope_path: str = "",
        *,
        mode: str = "fast",
        defer_heavy_probes: bool | None = None,
    ) -> dict[str, Any]:
        norm_scope = norm_abs_path(scope_path)
        eff_mode = "deep" if str(mode or "fast").strip().lower() == "deep" else "fast"
        with self._run_lock:
            t0 = time.time()
            self.last_changed_ids = []
            self.last_deferred_probe_ids = []
            self._update_status(
                running=True,
                scope_path=norm_scope,
                mode=eff_mode,
                phase="walking",
                dirs_scanned=0,
                dirs_skipped=0,
                files_scanned=0,
                files_unchanged=0,
                files_written=0,
                files_deleted=0,
                new_files=0,
                elapsed_sec=0.0,
                last_error=None,
                _started_at=t0,
            )
            try:
                gen = self.db.next_scan_gen()
                dirs_cnt = 0
                dirs_skipped = 0
                files_cnt = 0
                files_unchanged = 0
                files_written = 0
                files_deleted = 0
                all_changed_ids: list[int] = []
                all_deferred_ids: list[int] = []

                if not norm_scope:
                    libs = self.db.list_libraries(only_enabled=True)
                    active_libs = [lib for lib in libs if os.path.isdir(lib["root_path"])]
                    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
                    for lib in active_libs:
                        buckets[_volume_key(lib["root_path"])].append(lib)

                    def _scan_bucket(bucket_libs: list[dict[str, Any]]) -> list[dict[str, Any]]:
                        results: list[dict[str, Any]] = []
                        for lb in bucket_libs:
                            results.append(
                                self._scan_subtree(
                                    lib=lb,
                                    root_scope=lb["root_path"],
                                    is_lib_root=True,
                                    gen=gen,
                                    mode=eff_mode,
                                    defer_heavy_probes=defer_heavy_probes,
                                )
                            )
                        return results

                    bucket_outputs: list[dict[str, Any]] = []
                    if len(buckets) <= 1:
                        for bl in buckets.values():
                            bucket_outputs.extend(_scan_bucket(bl))
                    else:
                        max_vol_workers = min(4, len(buckets))
                        with ThreadPoolExecutor(max_workers=max_vol_workers, thread_name_prefix="folio-scan-vol") as pool:
                            futs = [pool.submit(_scan_bucket, bl) for bl in buckets.values()]
                            for fut in as_completed(futs):
                                bucket_outputs.extend(fut.result())

                    for out in bucket_outputs:
                        dirs_cnt += out["dirs_scanned"]
                        dirs_skipped += out["dirs_skipped"]
                        files_cnt += out["files_scanned"]
                        files_unchanged += out["files_unchanged"]
                        files_written += out["files_written"]
                        files_deleted += out["files_deleted"]
                        all_changed_ids.extend(out["changed_ids"])
                        all_deferred_ids.extend(out["deferred_ids"])

                    # Clean orphaned records belonging to disabled/removed libraries
                    enabled_ids = [int(l["id"]) for l in libs]
                    with self.db._write_lock:
                        c = self.db.conn()
                        c.execute("BEGIN")
                        if enabled_ids:
                            ph = ",".join("?" for _ in enabled_ids)
                            c.execute(f"DELETE FROM media WHERE library_id NOT IN ({ph})", enabled_ids)
                            c.execute(f"DELETE FROM directories WHERE library_id NOT IN ({ph})", enabled_ids)
                        else:
                            c.execute("DELETE FROM media")
                            c.execute("DELETE FROM directories")
                        c.commit()
                else:
                    lib = self.db.find_library_for_path(norm_scope, only_enabled=True)
                    if not lib:
                        raise FileNotFoundError(f"路径不属于任何已启用的图库：{norm_scope}")
                    if not os.path.isdir(norm_scope):
                        raise FileNotFoundError(f"目录不存在：{norm_scope}")
                    out = self._scan_subtree(
                        lib=lib,
                        root_scope=norm_scope,
                        is_lib_root=(norm_scope == lib["root_path"]),
                        gen=gen,
                        mode=eff_mode,
                        defer_heavy_probes=defer_heavy_probes,
                    )
                    dirs_cnt = out["dirs_scanned"]
                    dirs_skipped = out["dirs_skipped"]
                    files_cnt = out["files_scanned"]
                    files_unchanged = out["files_unchanged"]
                    files_written = out["files_written"]
                    files_deleted = out["files_deleted"]
                    all_changed_ids.extend(out["changed_ids"])
                    all_deferred_ids.extend(out["deferred_ids"])

                elapsed = round(time.time() - t0, 2)
                done_iso = now_iso()
                self.last_changed_ids = all_changed_ids
                self.last_deferred_probe_ids = all_deferred_ids
                if not norm_scope:
                    self.db.set_kv("last_scan_at", done_iso)
                    self.db.set_kv("last_scan_sec", str(elapsed))
                self._update_status(
                    running=False,
                    phase="idle",
                    mode=eff_mode,
                    dirs_scanned=dirs_cnt,
                    dirs_skipped=dirs_skipped,
                    files_scanned=files_cnt,
                    files_unchanged=files_unchanged,
                    files_written=files_written,
                    files_deleted=files_deleted,
                    new_files=len(all_changed_ids),
                    elapsed_sec=elapsed,
                    last_completed_at=done_iso,
                    last_elapsed_sec=elapsed,
                )
                return {
                    **self.status(),
                    "new_media_ids": all_changed_ids,
                    "deferred_probe_ids": all_deferred_ids,
                }
            except Exception as exc:
                self._update_status(running=False, phase="error", last_error=str(exc))
                raise

    def _scan_subtree(
        self,
        lib: dict[str, Any],
        root_scope: str,
        is_lib_root: bool,
        gen: int,
        mode: str = "fast",
        defer_heavy_probes: bool | None = None,
    ) -> dict[str, Any]:
        lib_id = int(lib["id"])
        lib_root = lib["root_path"]
        lib_depth_base = lib_root.count("/")

        lib_patterns = parse_ignore_patterns(lib.get("ignore_patterns", ""))
        ignore_sig = hashlib.sha1(
            json.dumps(sorted(lib_patterns), ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        sig_kv_key = f"lib_ignore_sig_{lib_id}"
        effective_mode = mode
        if self.db.get_kv(sig_kv_key, "") != ignore_sig:
            effective_mode = "deep"

        db_dirs = self.db.list_dir_states_in_scope(lib_id, root_scope, is_lib_root)
        db_children: dict[str, list[str]] = defaultdict(list)
        for dp, drow in db_dirs.items():
            par = str(drow.get("parent_path") or "")
            if par and par in db_dirs:
                db_children[par].append(dp)
        for par in db_children:
            db_children[par].sort(key=lambda x: str(db_dirs[x].get("name_sort") or ""))

        if defer_heavy_probes is True:
            inline_budget = 0
        elif defer_heavy_probes is False:
            inline_budget = 10**9
        else:
            inline_budget = _DEFAULT_INLINE_PROBE_BUDGET
        inline_probes_used = 0

        upsert_batch: list[tuple[Any, ...]] = []
        changed_paths: list[str] = []
        deferred_probe_paths: list[str] = []
        deleted_media_paths: list[str] = []
        deleted_dir_roots: list[str] = []
        new_dir_rows: dict[str, dict[str, Any]] = {}
        dir_meta_updates: list[tuple[float, int, str, str, int, int, str]] = []
        dir_mtime_only_updates: list[tuple[float, int, int, str]] = []
        dirty_dirs: set[str] = set()

        dirs_cnt = 0
        dirs_skipped = 0
        files_cnt = 0
        files_unchanged = 0
        files_written = 0
        files_deleted = 0

        pending_dirs_inc = 0
        pending_skip_inc = 0
        pending_files_inc = 0
        pending_unchanged_inc = 0
        pending_written_inc = 0
        pending_deleted_inc = 0

        def _flush_progress(force: bool = False) -> None:
            nonlocal pending_dirs_inc, pending_skip_inc, pending_files_inc
            nonlocal pending_unchanged_inc, pending_written_inc, pending_deleted_inc
            if not force and pending_dirs_inc < 50 and pending_files_inc < 1000:
                return
            if any((pending_dirs_inc, pending_skip_inc, pending_files_inc, pending_unchanged_inc, pending_written_inc, pending_deleted_inc)):
                self._inc_status(
                    dirs_scanned=pending_dirs_inc,
                    dirs_skipped=pending_skip_inc,
                    files_scanned=pending_files_inc,
                    files_unchanged=pending_unchanged_inc,
                    files_written=pending_written_inc,
                    files_deleted=pending_deleted_inc,
                )
                pending_dirs_inc = 0
                pending_skip_inc = 0
                pending_files_inc = 0
                pending_unchanged_inc = 0
                pending_written_inc = 0
                pending_deleted_inc = 0

        def _probe_dur(vp: str) -> float | None:
            _, _, dur, _ = ffprobe_video(vp, timeout=4.0)
            return dur

        c_read = self.db.conn()
        scan_start_ts = time.time()
        visited_inodes: set[tuple[int, int]] = set()
        # Stack item: (abs_path, inherited_folioignore_patterns)
        stack: list[tuple[str, list[str]]] = [(root_scope, [])]

        while stack:
            cur_abs, inherited_local_pats = stack.pop()
            try:
                cur_stat = os.stat(cur_abs)
            except OSError:
                if cur_abs == root_scope:
                    raise FileNotFoundError(f"目录不存在：{cur_abs}")
                if cur_abs in db_dirs:
                    deleted_dir_roots.append(cur_abs)
                par_miss = parent_of(cur_abs)
                if par_miss and is_within(par_miss, lib_root):
                    dirty_dirs.add(par_miss)
                continue

            ino_key = (int(cur_stat.st_dev), int(cur_stat.st_ino))
            if cur_stat.st_ino != 0:
                if ino_key in visited_inodes:
                    continue
                visited_inodes.add(ino_key)

            is_this_lib_root = cur_abs == lib_root
            depth = 1 if is_this_lib_root else (cur_abs.count("/") - lib_depth_base + 1)
            parent_path = "" if is_this_lib_root else parent_of(cur_abs)
            name = lib["name"] if is_this_lib_root else cur_abs.rsplit("/", 1)[-1]

            if not is_this_lib_root and cur_abs != root_scope:
                rel_lib = _rel_from_base(cur_abs, lib_root)
                if match_ignore_pattern(name, rel_lib, lib_patterns) or (
                    inherited_local_pats and match_ignore_pattern(name, rel_lib, inherited_local_pats)
                ):
                    if cur_abs in db_dirs:
                        deleted_dir_roots.append(cur_abs)
                    if parent_path and is_within(parent_path, lib_root):
                        dirty_dirs.add(parent_path)
                    continue

            dir_mtime = float(cur_stat.st_mtime)
            dir_mtime_ns = int(getattr(cur_stat, "st_mtime_ns", int(dir_mtime * 1_000_000_000)))
            is_recent = abs(scan_start_ts - dir_mtime) < _RECENT_MTIME_WINDOW_SEC
            stored_mtime_ns = 0 if is_recent else dir_mtime_ns

            db_row = db_dirs.get(cur_abs)
            can_skip = (
                effective_mode == "fast"
                and db_row is not None
                and int(db_row.get("mtime_ns") or 0) > 0
                and int(db_row["mtime_ns"]) == dir_mtime_ns
                and not is_recent
                and not os.path.islink(cur_abs)
                and str(db_row.get("name") or "") == name
            )
            if can_skip:
                cached_direct = int(db_row.get("direct_images") or 0) + int(db_row.get("direct_videos") or 0)
                dirs_cnt += 1
                dirs_skipped += 1
                files_cnt += cached_direct
                files_unchanged += cached_direct
                pending_dirs_inc += 1
                pending_skip_inc += 1
                pending_files_inc += cached_direct
                pending_unchanged_inc += cached_direct
                for child_p in reversed(db_children.get(cur_abs, [])):
                    stack.append((child_p, inherited_local_pats))
                _flush_progress()
                continue

            # Directory changed, new, recent, or deep mode: scan entries + compare against DB rows for this dir
            dirs_cnt += 1
            pending_dirs_inc += 1

            dir_existing: dict[str, tuple[float, int, str, str, int, int, int, Any, Any, str, int]] = {}
            if db_row is not None or not is_lib_root:
                ex_rows = c_read.execute(
                    "SELECT rel_path, mtime, size, live_type, live_video_path, live_video_offset, "
                    "live_video_size, live_checked, gps_lat, gps_lon, location_name, gps_checked "
                    "FROM media WHERE library_id = ? AND dir_path = ?",
                    (lib_id, cur_abs),
                ).fetchall()
                for r in ex_rows:
                    dir_existing[str(r["rel_path"])] = (
                        float(r["mtime"]),
                        int(r["size"]),
                        str(r["live_type"] or ""),
                        str(r["live_video_path"] or ""),
                        int(r["live_video_offset"] or 0),
                        int(r["live_video_size"] or 0),
                        int(r["live_checked"] or 0),
                        r["gps_lat"],
                        r["gps_lon"],
                        str(r["location_name"] or ""),
                        int(r["gps_checked"] or 0),
                    )

            sub_list: list[str] = []
            dir_media: list[tuple[str, str, str, str, int, float]] = []
            folioignore_path = ""
            try:
                with os.scandir(cur_abs) as it:
                    for entry in it:
                        ename = entry.name
                        if ename == ".folioignore":
                            folioignore_path = f"{cur_abs}/{ename}" if cur_abs != "/" else f"/{ename}"
                            continue
                        if ename.startswith(".") or ename in IGNORE_NAMES:
                            continue
                        try:
                            is_lnk = entry.is_symlink()
                            if entry.is_dir(follow_symlinks=is_lnk):
                                child_abs = f"{cur_abs}/{ename}" if cur_abs != "/" else f"/{ename}"
                                rel_c = _rel_from_base(child_abs, lib_root)
                                if match_ignore_pattern(ename, rel_c, lib_patterns) or (
                                    inherited_local_pats and match_ignore_pattern(ename, rel_c, inherited_local_pats)
                                ):
                                    if child_abs in db_dirs:
                                        deleted_dir_roots.append(child_abs)
                                    continue
                                sub_list.append(child_abs)
                            elif entry.is_file(follow_symlinks=is_lnk):
                                ext = os.path.splitext(ename)[1].lower()
                                if ext in IMAGE_EXTS:
                                    kind = "image"
                                elif ext in VIDEO_EXTS:
                                    kind = "video"
                                else:
                                    continue
                                file_abs = f"{cur_abs}/{ename}" if cur_abs != "/" else f"/{ename}"
                                rel_f = _rel_from_base(file_abs, lib_root)
                                if match_ignore_pattern(ename, rel_f, lib_patterns) or (
                                    inherited_local_pats and match_ignore_pattern(ename, rel_f, inherited_local_pats)
                                ):
                                    continue
                                st = entry.stat(follow_symlinks=True)
                                if st.st_size <= 0:
                                    continue
                                dir_media.append((ename, ext, kind, file_abs, int(st.st_size), float(st.st_mtime)))
                        except OSError:
                            continue
            except OSError:
                pass

            active_local_pats = inherited_local_pats
            if folioignore_path:
                local_pats = _read_folioignore(folioignore_path)
                if local_pats:
                    # Scope local patterns to relative paths inside cur_abs as well as lib_root
                    active_local_pats = list(inherited_local_pats) + local_pats
                    filtered_subs: list[str] = []
                    for sp in sub_list:
                        sn = sp.rsplit("/", 1)[-1]
                        rel_local = _rel_from_base(sp, cur_abs)
                        if match_ignore_pattern(sn, rel_local, local_pats):
                            if sp in db_dirs:
                                deleted_dir_roots.append(sp)
                            continue
                        filtered_subs.append(sp)
                    sub_list = filtered_subs

                    filtered_media: list[tuple[str, str, str, str, int, float]] = []
                    for mitem in dir_media:
                        mn, _, _, mp, _, _ = mitem
                        rel_local = _rel_from_base(mp, cur_abs)
                        if match_ignore_pattern(mn, rel_local, local_pats):
                            continue
                        filtered_media.append(mitem)
                    dir_media = filtered_media

            # Identify same-stem Apple Live Photo pairs in this directory
            img_by_stem: dict[str, list[int]] = defaultdict(list)
            vid_by_stem: dict[str, list[int]] = defaultdict(list)
            for idx_m, (ename, ext, kind, _file_abs, _fsize, _fmtime) in enumerate(dir_media):
                stem = os.path.splitext(ename)[0].casefold()
                if kind == "image" and ext in LIVE_IMAGE_EXTS:
                    img_by_stem[stem].append(idx_m)
                elif kind == "video" and ext in LIVE_VIDEO_EXTS:
                    vid_by_stem[stem].append(idx_m)

            paired_vid_indices: set[int] = set()
            img_to_live_pair: dict[int, tuple[str, int, float]] = {}
            for stem, v_idxs in vid_by_stem.items():
                i_idxs = img_by_stem.get(stem)
                if not i_idxs:
                    continue
                i_best = min(
                    i_idxs,
                    key=lambda idx_i: (0 if dir_media[idx_i][1] in (".heic", ".heif") else 1, idx_i),
                )
                v_best = min(
                    v_idxs,
                    key=lambda idx_v: (0 if dir_media[idx_v][1] == ".mov" else 1, idx_v),
                )
                _, img_ext, _, img_abs, img_size, img_mtime = dir_media[i_best]
                _, _vext, _, vid_abs, vid_size, vid_mtime = dir_media[v_best]

                prev_img = dir_existing.get(img_abs)
                prev_vid = dir_existing.get(vid_abs)
                if (
                    prev_img is not None
                    and prev_img[0] == img_mtime
                    and prev_img[1] == img_size
                    and prev_img[2] == "apple"
                    and prev_img[3] == vid_abs
                    and prev_img[5] == vid_size
                ):
                    img_to_live_pair[i_best] = (vid_abs, vid_size, vid_mtime)
                    paired_vid_indices.add(v_best)
                elif (
                    prev_img is not None
                    and prev_img[0] == img_mtime
                    and prev_img[1] == img_size
                    and prev_img[2] != "apple"
                    and prev_img[6] == 1
                    and prev_vid is not None
                    and prev_vid[0] == vid_mtime
                    and prev_vid[1] == vid_size
                ):
                    # Negative cache: both files unchanged and previously checked -> skip disk I/O & ffprobe
                    continue
                elif is_apple_live_mov(
                    vid_abs,
                    img_ext,
                    img_mtime,
                    vid_mtime,
                    vid_size,
                    probe_duration_fn=_probe_dur,
                ):
                    img_to_live_pair[i_best] = (vid_abs, vid_size, vid_mtime)
                    paired_vid_indices.add(v_best)

            d_imgs = 0
            d_vids = 0
            d_bytes = 0
            d_latest_mtime = 0.0
            seen_in_dir: set[str] = set()
            dir_media_changed = False

            for idx_m, (ename, ext, kind, file_abs, fsize, fmtime) in enumerate(dir_media):
                if idx_m in paired_vid_indices:
                    d_bytes += fsize
                    if fmtime > 86400 and fmtime > d_latest_mtime:
                        d_latest_mtime = fmtime
                    continue

                seen_in_dir.add(file_abs)
                if kind == "image":
                    d_imgs += 1
                else:
                    d_vids += 1
                d_bytes += fsize
                if fmtime > 86400 and fmtime > d_latest_mtime:
                    d_latest_mtime = fmtime

                prev = dir_existing.get(file_abs)
                unchanged = prev is not None and prev[0] == fmtime and prev[1] == fsize

                live_type = ""
                live_video_path = ""
                live_video_offset = 0
                live_video_size = 0
                live_checked = 1

                gps_lat: float | None = None
                gps_lon: float | None = None
                location_name = ""
                gps_checked = 0

                need_defer_probe = False

                if idx_m in img_to_live_pair:
                    vid_abs, vid_size, _ = img_to_live_pair[idx_m]
                    live_type = "apple"
                    live_video_path = vid_abs
                    live_video_offset = 0
                    live_video_size = vid_size
                    live_checked = 1
                elif kind == "image":
                    if unchanged:
                        if prev[2] == "apple":
                            # Companion video disappeared or stopped matching; check embedded Motion Photo
                            if ext in LIVE_IMAGE_EXTS:
                                if inline_probes_used < inline_budget:
                                    inline_probes_used += 1
                                    off, vsz = detect_embedded_motion_photo(file_abs, fsize)
                                    if off > 0 and vsz > 0:
                                        live_type = "motion"
                                        live_video_offset = off
                                        live_video_size = vsz
                                    live_checked = 1
                                else:
                                    live_checked = 0
                                    need_defer_probe = True
                        else:
                            live_type, live_video_path, live_video_offset, live_video_size, live_checked = (
                                prev[2],
                                prev[3],
                                prev[4],
                                prev[5],
                                prev[6],
                            )
                    else:
                        if ext in LIVE_IMAGE_EXTS:
                            if inline_probes_used < inline_budget:
                                off, vsz = detect_embedded_motion_photo(file_abs, fsize)
                                if off > 0 and vsz > 0:
                                    live_type = "motion"
                                    live_video_offset = off
                                    live_video_size = vsz
                                live_checked = 1
                            else:
                                live_checked = 0
                                need_defer_probe = True
                        else:
                            live_checked = 1
                else:
                    live_checked = 1

                if unchanged:
                    gps_lat, gps_lon, location_name, gps_checked = prev[7], prev[8], prev[9], prev[10]
                else:
                    if inline_probes_used < inline_budget:
                        inline_probes_used += 1
                        gps_lat, gps_lon, location_name = extract_media_gps(file_abs, kind)
                        gps_checked = 1
                    else:
                        gps_checked = 0
                        need_defer_probe = True

                pair_changed = (
                    unchanged
                    and prev is not None
                    and (
                        (prev[2] != live_type)
                        or (prev[3] != live_video_path)
                        or (prev[5] != live_video_size)
                    )
                )
                if not unchanged or pair_changed:
                    changed_paths.append(file_abs)
                if need_defer_probe:
                    deferred_probe_paths.append(file_abs)

                meta_changed = (
                    prev is not None
                    and unchanged
                    and (
                        prev[2] != live_type
                        or prev[3] != live_video_path
                        or prev[4] != live_video_offset
                        or prev[5] != live_video_size
                        or prev[6] != live_checked
                        or prev[7] != gps_lat
                        or prev[8] != gps_lon
                        or prev[9] != location_name
                        or prev[10] != gps_checked
                    )
                )

                files_cnt += 1
                pending_files_inc += 1

                if not unchanged or pair_changed or meta_changed:
                    dir_media_changed = True
                    files_written += 1
                    pending_written_inc += 1
                    upsert_batch.append((
                        lib_id,
                        file_abs,
                        cur_abs,
                        ename,
                        natural_sort_key(ename),
                        ext,
                        kind,
                        fsize,
                        fmtime,
                        format_day_key(fmtime),
                        gen,
                        live_type,
                        live_video_path,
                        live_video_offset,
                        live_video_size,
                        live_checked,
                        gps_lat,
                        gps_lon,
                        location_name,
                        gps_checked,
                    ))
                    if len(upsert_batch) >= 2000:
                        self._flush_media(upsert_batch)
                        upsert_batch.clear()
                else:
                    files_unchanged += 1
                    pending_unchanged_inc += 1

            removed_files = [p for p in dir_existing.keys() if p not in seen_in_dir]
            if removed_files:
                dir_media_changed = True
                deleted_media_paths.extend(removed_files)
                files_deleted += len(removed_files)
                pending_deleted_inc += len(removed_files)

            old_children = set(db_children.get(cur_abs, []))
            new_children = set(sub_list)
            for gone_child in (old_children - new_children):
                deleted_dir_roots.append(gone_child)

            name_sort_val = natural_sort_key(name)
            if db_row is None:
                new_dir_rows[cur_abs] = {
                    "path": cur_abs,
                    "library_id": lib_id,
                    "parent_path": parent_path,
                    "name": name,
                    "name_sort": name_sort_val,
                    "depth": depth,
                    "mtime": dir_mtime,
                    "mtime_ns": stored_mtime_ns,
                    "direct_subdirs": len(sub_list),
                    "direct_images": d_imgs,
                    "direct_videos": d_vids,
                    "direct_bytes": d_bytes,
                    "direct_latest_mtime": d_latest_mtime,
                }
                dirty_dirs.add(cur_abs)
            elif (
                dir_media_changed
                or old_children != new_children
                or str(db_row.get("name") or "") != name
                or int(db_row.get("direct_subdirs") or 0) != len(sub_list)
            ):
                dir_meta_updates.append((
                    dir_mtime,
                    stored_mtime_ns,
                    name,
                    name_sort_val,
                    len(sub_list),
                    gen,
                    cur_abs,
                ))
                dirty_dirs.add(cur_abs)
            elif (
                int(db_row.get("mtime_ns") or 0) != stored_mtime_ns
                or float(db_row.get("mtime") or 0.0) != dir_mtime
            ):
                dir_mtime_only_updates.append((dir_mtime, stored_mtime_ns, gen, cur_abs))

            for sub_p in reversed(sub_list):
                stack.append((sub_p, active_local_pats))
            _flush_progress()

        _flush_progress(force=True)
        if upsert_batch:
            self._flush_media(upsert_batch)
            upsert_batch.clear()

        self._update_status(phase="aggregating")
        self._commit_scan_changes(
            lib=lib,
            is_lib_root=is_lib_root,
            gen=gen,
            sig_kv_key=sig_kv_key,
            ignore_sig=ignore_sig,
            deleted_media_paths=deleted_media_paths,
            deleted_dir_roots=deleted_dir_roots,
            new_dir_rows=new_dir_rows,
            dir_meta_updates=dir_meta_updates,
            dir_mtime_only_updates=dir_mtime_only_updates,
            dirty_dirs=dirty_dirs,
            db_dirs=db_dirs,
        )

        changed_ids = self._resolve_media_ids(changed_paths)
        deferred_ids = self._resolve_media_ids(deferred_probe_paths)
        return {
            "dirs_scanned": dirs_cnt,
            "dirs_skipped": dirs_skipped,
            "files_scanned": files_cnt,
            "files_unchanged": files_unchanged,
            "files_written": files_written,
            "files_deleted": files_deleted,
            "changed_ids": changed_ids,
            "deferred_ids": deferred_ids,
        }

    def _resolve_media_ids(self, paths: list[str]) -> list[int]:
        if not paths:
            return []
        c_id = self.db.conn()
        ids: list[int] = []
        for start in range(0, len(paths), 500):
            chunk = paths[start:start + 500]
            ph = ",".join("?" for _ in chunk)
            for r in c_id.execute(
                f"SELECT id FROM media WHERE rel_path IN ({ph})",
                chunk,
            ).fetchall():
                ids.append(int(r["id"]))
        return ids

    def _flush_media(self, batch: list[tuple[Any, ...]]) -> None:
        with self.db._write_lock:
            c = self.db.conn()
            c.execute("BEGIN")
            c.executemany(UPSERT_MEDIA_SQL, batch)
            c.commit()

    def _commit_scan_changes(
        self,
        *,
        lib: dict[str, Any],
        is_lib_root: bool,
        gen: int,
        sig_kv_key: str,
        ignore_sig: str,
        deleted_media_paths: list[str],
        deleted_dir_roots: list[str],
        new_dir_rows: dict[str, dict[str, Any]],
        dir_meta_updates: list[tuple[float, int, str, str, int, int, str]],
        dir_mtime_only_updates: list[tuple[float, int, int, str]],
        dirty_dirs: set[str],
        db_dirs: dict[str, dict[str, Any]],
    ) -> None:
        lib_id = int(lib["id"])
        lib_root = lib["root_path"]
        lib_depth_base = lib_root.count("/")

        with self.db._write_lock:
            c = self.db.conn()
            c.execute("BEGIN")

            # 1. Delete vanished media files
            for start in range(0, len(deleted_media_paths), 500):
                chunk = deleted_media_paths[start:start + 500]
                ph = ",".join("?" for _ in chunk)
                c.execute(f"DELETE FROM media WHERE rel_path IN ({ph})", chunk)

            # 2. Delete vanished / ignored subdirectories recursively
            seen_del: set[str] = set()
            for del_root in deleted_dir_roots:
                if del_root in seen_del:
                    continue
                seen_del.add(del_root)
                pat, esc = like_prefix_bounds(del_root)
                c.execute(
                    f"DELETE FROM media WHERE library_id = ? AND (dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}')",
                    (lib_id, del_root, pat),
                )
                c.execute(
                    f"DELETE FROM directories WHERE library_id = ? AND (path = ? OR path LIKE ? ESCAPE '{esc}')",
                    (lib_id, del_root, pat),
                )
                par = parent_of(del_root)
                if par and is_within(par, lib_root):
                    dirty_dirs.add(par)

            # 3. Insert newly discovered directories (and ensure ancestors exist for scoped scans)
            if new_dir_rows:
                ancestor_rows: list[tuple[Any, ...]] = []
                if not is_lib_root:
                    for dp in list(new_dir_rows.keys()):
                        cur = parent_of(dp)
                        while cur and is_within(cur, lib_root):
                            if cur not in new_dir_rows and cur not in db_dirs:
                                exists_row = c.execute(
                                    "SELECT 1 FROM directories WHERE path = ?",
                                    (cur,),
                                ).fetchone()
                                if exists_row is None:
                                    try:
                                        ast = os.stat(cur)
                                        am = float(ast.st_mtime)
                                        am_ns = int(getattr(ast, "st_mtime_ns", int(am * 1_000_000_000)))
                                    except OSError:
                                        am, am_ns = 0.0, 0
                                    aname = lib["name"] if cur == lib_root else cur.rsplit("/", 1)[-1]
                                    adepth = 1 if cur == lib_root else (cur.count("/") - lib_depth_base + 1)
                                    apar = "" if cur == lib_root else parent_of(cur)
                                    ancestor_rows.append((
                                        cur,
                                        lib_id,
                                        apar,
                                        aname,
                                        natural_sort_key(aname),
                                        adepth,
                                        am,
                                        am_ns,
                                        0,
                                        0,
                                        0,
                                        0,
                                        0,
                                        am if am > 86400 else 0.0,
                                        0,
                                        "[]",
                                        gen,
                                    ))
                                    dirty_dirs.add(cur)
                            if cur == lib_root:
                                break
                            cur = parent_of(cur)

                insert_rows = [
                    (
                        d["path"],
                        d["library_id"],
                        d["parent_path"],
                        d["name"],
                        d["name_sort"],
                        d["depth"],
                        d["mtime"],
                        d["mtime_ns"],
                        d["direct_images"],
                        d["direct_videos"],
                        d["direct_images"],
                        d["direct_videos"],
                        d["direct_bytes"],
                        d["direct_latest_mtime"],
                        d["direct_subdirs"],
                        "[]",
                        gen,
                    )
                    for d in new_dir_rows.values()
                ]
                if ancestor_rows:
                    c.executemany(UPSERT_DIR_SQL, ancestor_rows)
                c.executemany(UPSERT_DIR_SQL, insert_rows)

            if dir_meta_updates:
                c.executemany(
                    "UPDATE directories SET mtime=?, mtime_ns=?, name=?, name_sort=?, direct_subdirs=?, scan_gen=? WHERE path=?",
                    dir_meta_updates,
                )
            if dir_mtime_only_updates:
                c.executemany(
                    "UPDATE directories SET mtime=?, mtime_ns=?, scan_gen=? WHERE path=?",
                    dir_mtime_only_updates,
                )

            # 4. Aggregate only dirty directories + their ancestor chains
            if dirty_dirs:
                recompute_set: set[str] = set()
                for dp in dirty_dirs:
                    cur = norm_abs_path(dp)
                    while cur and is_within(cur, lib_root) and cur not in recompute_set:
                        recompute_set.add(cur)
                        if cur == lib_root:
                            break
                        cur = parent_of(cur)

                if len(recompute_set) <= 500:
                    ordered = sorted(recompute_set, key=lambda p: (-p.count("/"), p))
                    for dp in ordered:
                        self._recompute_single_dir(c, dp, gen)
                else:
                    self._bulk_aggregate_library(c, lib_id, gen)

            c.execute(
                "INSERT INTO kv_state(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (sig_kv_key, ignore_sig),
            )
            c.commit()

    def _bulk_aggregate_library(self, c: Any, lib_id: int, gen: int) -> None:
        """Bottom-up aggregation across an entire library when >500 directories are dirty."""
        dir_rows = c.execute(
            "SELECT path, parent_path, depth, mtime, mtime_ns, name, name_sort, direct_subdirs "
            "FROM directories WHERE library_id = ?",
            (int(lib_id),),
        ).fetchall()
        if not dir_rows:
            return

        dir_info: dict[str, dict[str, Any]] = {}
        children_map: dict[str, list[str]] = defaultdict(list)
        for r in dir_rows:
            p = str(r["path"])
            dir_info[p] = dict(r)
        for p, info in dir_info.items():
            pp = str(info["parent_path"] or "")
            if pp in dir_info:
                children_map[pp].append(p)
        for pp in children_map:
            children_map[pp].sort(key=lambda x: str(dir_info[x]["name_sort"] or ""))

        dir_ids_img: dict[str, list[int]] = defaultdict(list)
        dir_ids_vid: dict[str, list[int]] = defaultdict(list)
        direct_stats: dict[str, list[Any]] = {}
        for mrow in c.execute(
            "SELECT id, dir_path, kind, size, mtime, live_type, live_video_size "
            "FROM media WHERE library_id = ? ORDER BY dir_path, name_sort ASC",
            (int(lib_id),),
        ):
            dp = str(mrow["dir_path"])
            st_acc = direct_stats.get(dp)
            if st_acc is None:
                st_acc = [0, 0, 0, 0.0]
                direct_stats[dp] = st_acc
            if mrow["kind"] == "image":
                dir_ids_img[dp].append(int(mrow["id"]))
                st_acc[0] += 1
            else:
                dir_ids_vid[dp].append(int(mrow["id"]))
                st_acc[1] += 1
            extra_sz = int(mrow["live_video_size"] or 0) if str(mrow["live_type"] or "") == "apple" else 0
            st_acc[2] += int(mrow["size"] or 0) + extra_sz
            mt = float(mrow["mtime"] or 0.0)
            if mt > 86400 and mt > st_acc[3]:
                st_acc[3] = mt

        ordered_paths = sorted(dir_info.keys(), key=lambda p: (-int(dir_info[p]["depth"]), p))
        dir_covers: dict[str, list[int]] = {}
        dir_totals: dict[str, tuple[int, int, int, float]] = {}
        updates: list[tuple[Any, ...]] = []

        for p in ordered_paths:
            info = dir_info[p]
            d_imgs, d_vids, d_bytes, d_lm = direct_stats.get(p, (0, 0, 0, 0.0))
            t_imgs, t_vids, t_bytes, l_mtime = d_imgs, d_vids, d_bytes, d_lm

            covers = list(_pick_even_ids(dir_ids_img.get(p, []), 4))
            vid_candidates = _pick_even_ids(dir_ids_vid.get(p, []), 4)

            child_covers_pool: list[int] = []
            ch_list = children_map.get(p, [])
            for ch in ch_list:
                ci, cv, cb, cm = dir_totals[ch]
                t_imgs += ci
                t_vids += cv
                t_bytes += cb
                if cm > l_mtime:
                    l_mtime = cm
                for cid in dir_covers.get(ch, []):
                    if cid not in child_covers_pool:
                        child_covers_pool.append(cid)

            if l_mtime <= 0.0 and float(info["mtime"] or 0.0) > 86400:
                l_mtime = float(info["mtime"])

            for cid in child_covers_pool:
                if len(covers) >= 4:
                    break
                if cid not in covers:
                    covers.append(cid)
            for vid in vid_candidates:
                if len(covers) >= 4:
                    break
                if vid not in covers:
                    covers.append(vid)

            covers = covers[:4]
            dir_covers[p] = covers
            dir_totals[p] = (t_imgs, t_vids, t_bytes, l_mtime)
            updates.append((
                d_imgs,
                d_vids,
                t_imgs,
                t_vids,
                t_bytes,
                l_mtime,
                len(ch_list),
                json.dumps(covers),
                gen,
                p,
            ))

        c.executemany(
            """
            UPDATE directories SET
                direct_images = ?, direct_videos = ?,
                total_images = ?, total_videos = ?, total_bytes = ?,
                latest_mtime = ?, direct_subdirs = ?,
                cover_media_ids = ?, scan_gen = ?
            WHERE path = ?
            """,
            updates,
        )

    def recompute_ancestors(self, start_dir: str, lib_root: str) -> None:
        """Public helper used after file/folder rename, move, or trash."""
        with self.db._write_lock:
            c = self.db.conn()
            c.execute("BEGIN")
            self.recompute_ancestors_in_tx(c, start_dir, lib_root, scan_gen=None)
            c.commit()

    def recompute_ancestors_in_tx(
        self,
        c: Any,
        start_dir: str,
        lib_root: str,
        scan_gen: int | None,
    ) -> None:
        cur = norm_abs_path(start_dir)
        visited: set[str] = set()
        while cur and is_within(cur, lib_root) and cur not in visited:
            visited.add(cur)
            self._recompute_single_dir(c, cur, scan_gen)
            if cur == lib_root:
                break
            cur = parent_of(cur)

    def _recompute_single_dir(self, c: Any, dir_path: str, scan_gen: int | None) -> None:
        dir_row = c.execute(
            "SELECT mtime FROM directories WHERE path = ?",
            (dir_path,),
        ).fetchone()
        if dir_row is None:
            return
        dir_mtime = float(dir_row["mtime"] or 0.0)

        direct_row = c.execute(
            """
            SELECT
                SUM(CASE WHEN kind='image' THEN 1 ELSE 0 END) AS di,
                SUM(CASE WHEN kind='video' THEN 1 ELSE 0 END) AS dv,
                COALESCE(SUM(size + CASE WHEN live_type='apple' THEN COALESCE(live_video_size, 0) ELSE 0 END), 0) AS db,
                COALESCE(MAX(CASE WHEN mtime > 86400 THEN mtime ELSE 0 END), 0) AS dm
            FROM media WHERE dir_path = ?
            """,
            (dir_path,),
        ).fetchone()
        di = int(direct_row["di"] or 0)
        dv = int(direct_row["dv"] or 0)
        db = int(direct_row["db"] or 0)
        dm = float(direct_row["dm"] or 0.0)

        sub_rows = c.execute(
            """
            SELECT total_images, total_videos, total_bytes, latest_mtime, cover_media_ids
            FROM directories WHERE parent_path = ?
            ORDER BY name_sort ASC
            """,
            (dir_path,),
        ).fetchall()

        ti, tv, tb, lm = di, dv, db, dm
        direct_img_ids = [
            int(r["id"]) for r in c.execute(
                "SELECT id FROM media WHERE dir_path = ? AND kind = 'image' ORDER BY name_sort ASC",
                (dir_path,),
            ).fetchall()
        ]
        covers: list[int] = list(_pick_even_ids(direct_img_ids, 4))

        for sr in sub_rows:
            ti += int(sr["total_images"])
            tv += int(sr["total_videos"])
            tb += int(sr["total_bytes"])
            if float(sr["latest_mtime"] or 0.0) > lm:
                lm = float(sr["latest_mtime"])
            if len(covers) < 4:
                try:
                    for cid in json.loads(sr["cover_media_ids"] or "[]"):
                        if int(cid) not in covers:
                            covers.append(int(cid))
                        if len(covers) >= 4:
                            break
                except Exception:
                    pass
        if len(covers) < 4:
            direct_vid_ids = [
                int(r["id"]) for r in c.execute(
                    "SELECT id FROM media WHERE dir_path = ? AND kind = 'video' ORDER BY name_sort ASC",
                    (dir_path,),
                ).fetchall()
            ]
            for vid in _pick_even_ids(direct_vid_ids, 4):
                if vid not in covers:
                    covers.append(vid)
                if len(covers) >= 4:
                    break

        if lm <= 0.0 and dir_mtime > 86400:
            lm = dir_mtime

        if scan_gen is not None:
            c.execute(
                """
                UPDATE directories SET
                    direct_images = ?, direct_videos = ?,
                    total_images = ?, total_videos = ?, total_bytes = ?,
                    latest_mtime = ?, direct_subdirs = ?,
                    cover_media_ids = ?, scan_gen = ?
                WHERE path = ?
                """,
                (di, dv, ti, tv, tb, lm, len(sub_rows), json.dumps(covers[:4]), scan_gen, dir_path),
            )
        else:
            c.execute(
                """
                UPDATE directories SET
                    direct_images = ?, direct_videos = ?,
                    total_images = ?, total_videos = ?, total_bytes = ?,
                    latest_mtime = ?, direct_subdirs = ?,
                    cover_media_ids = ?
                WHERE path = ?
                """,
                (di, dv, ti, tv, tb, lm, len(sub_rows), json.dumps(covers[:4]), dir_path),
            )
