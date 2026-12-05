"""Thumbnail, video poster, animated hover preview, EXIF/HDR probe, and warmup engine."""

from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import hashlib
import io
import json
import mimetypes
import os
import struct
import subprocess
import threading
import time
from typing import Any

from PIL import ExifTags, Image, ImageFile, ImageOps

from . import config as app_config
from .config import BROWSER_INCOMPATIBLE_IMAGE_EXTS, PREVIEWS_DIR, THUMBS_DIR, assert_within_allowed_roots
from .db import FolioDB
from .geo import extract_media_gps, reverse_geocode_offline
from .livephoto import LIVE_IMAGE_EXTS, detect_embedded_motion_photo, register_heif

Image.MAX_IMAGE_PIXELS = None
ImageFile.LOAD_TRUNCATED_IMAGES = True
register_heif()

SIZE_TIERS = {
    "sm": (480, 78),
    "md": (900, 82),
    "lg": (2048, 82),
}

VIDEO_HEAD_CACHE_BYTES = 1 * 1024 * 1024
VIDEO_TAIL_FALLBACK_BYTES = 2 * 1024 * 1024
VIDEO_MOOV_MAX_CACHE_BYTES = 6 * 1024 * 1024
VIDEO_FULL_CACHE_MAX_BYTES = 4 * 1024 * 1024
MP4_BOX_EXTS = {".mp4", ".mov", ".m4v"}


def locate_mp4_moov_box(abs_path: str) -> tuple[int, int] | None:
    """Locate the top-level ISO BMFF 'moov' atom (offset, size) for instant MP4/MOV seek."""
    try:
        file_size = os.path.getsize(abs_path)
        if file_size < 16:
            return None
        pos = 0
        with open(abs_path, "rb") as f:
            for _ in range(64):
                if pos + 8 > file_size:
                    break
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                box_sz, box_type = struct.unpack(">I4s", hdr)
                if box_sz == 1:
                    ext_hdr = f.read(8)
                    if len(ext_hdr) < 8:
                        break
                    box_sz = struct.unpack(">Q", ext_hdr)[0]
                elif box_sz == 0:
                    box_sz = file_size - pos
                if box_sz < 8 or pos + box_sz > file_size:
                    break
                if box_type == b"moov":
                    return int(pos), int(min(box_sz, file_size - pos))
                pos += box_sz
    except OSError:
        return None
    return None


def make_cache_key(rel_path: str, mtime: float, size: int) -> str:
    raw = f"{rel_path}|{mtime:.3f}|{size}".encode("utf-8", errors="replace")
    return hashlib.sha1(raw).hexdigest()[:16]


class RamLruCache:
    """Thread-safe in-memory byte-budgeted LRU cache for hot raw images & 2K previews."""

    def __init__(self, limit_bytes: int = 512 * 1024 * 1024) -> None:
        self._lock = threading.Lock()
        self._limit_bytes = max(0, int(limit_bytes))
        self._entries: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._total_bytes = 0

    def set_limit_bytes(self, limit_bytes: int) -> None:
        with self._lock:
            self._limit_bytes = max(0, int(limit_bytes))
            self._evict_unlocked()

    def _evict_unlocked(self) -> None:
        while self._entries and self._total_bytes > self._limit_bytes:
            _, (old_data, _) = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - len(old_data))

    def get(self, key: str) -> tuple[bytes, str] | None:
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            self._entries.move_to_end(key, last=True)
            return item

    def put(self, key: str, data: bytes, mime: str) -> bool:
        sz = len(data)
        with self._lock:
            if self._limit_bytes <= 0 or sz <= 0 or sz > 24 * 1024 * 1024 or sz > max(1, self._limit_bytes // 2):
                return False
            prev = self._entries.pop(key, None)
            if prev is not None:
                self._total_bytes = max(0, self._total_bytes - len(prev[0]))
            self._entries[key] = (data, mime)
            self._total_bytes += sz
            self._evict_unlocked()
            return True

    def delete(self, key: str) -> bool:
        with self._lock:
            prev = self._entries.pop(key, None)
            if prev is None:
                return False
            self._total_bytes = max(0, self._total_bytes - len(prev[0]))
            return True

    def clear(self) -> dict[str, int]:
        with self._lock:
            cnt = len(self._entries)
            freed = self._total_bytes
            self._entries.clear()
            self._total_bytes = 0
            return {"removed": cnt, "freed_bytes": freed}

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "ram_count": len(self._entries),
                "ram_bytes": self._total_bytes,
                "ram_limit_bytes": self._limit_bytes,
            }


def ffprobe_full(abs_path: str, timeout: float = 8.0) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_format",
                "-show_streams",
                "-of", "json",
                abs_path,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        return json.loads(proc.stdout)
    except Exception:
        return {}


def ffprobe_video(abs_path: str, timeout: float = 8.0) -> tuple[int | None, int | None, float | None, str | None]:
    data = ffprobe_full(abs_path, timeout=timeout)
    if not data:
        return None, None, None, None
    streams = data.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    fmt = data.get("format") or {}
    w = int(vstream["width"]) if vstream and vstream.get("width") else None
    h = int(vstream["height"]) if vstream and vstream.get("height") else None
    codec = str(vstream["codec_name"]) if vstream and vstream.get("codec_name") else None
    dur_raw = fmt.get("duration")
    dur = round(float(dur_raw), 2) if dur_raw is not None else None
    return w, h, dur, codec


def extract_exif_and_media_info(
    abs_path: str,
    kind: str,
    media_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return structured technical & EXIF/HDR metadata for the right-side Info Drawer."""
    info: dict[str, Any] = {"kind": kind, "hdr": False, "fields": []}
    fields = info["fields"]

    if media_row and media_row.get("live_type"):
        lt = str(media_row.get("live_type") or "")
        vsz = int(media_row.get("live_video_size") or 0)
        size_txt = f" · {vsz / 1024:.0f} KB 视频流" if vsz > 0 else ""
        desc = "Apple 实况照片 (配对 MOV)" if lt == "apple" else "动态照片 (内嵌 MP4)"
        fields.append({"label": "动态照片", "value": f"{desc}{size_txt}"})

    gps_lat = media_row.get("gps_lat") if media_row else None
    gps_lon = media_row.get("gps_lon") if media_row else None
    gps_loc = str(media_row.get("location_name") or "") if media_row else ""
    if (gps_lat is None or gps_lon is None) and (not media_row or int(media_row.get("gps_checked") or 0) == 0):
        g_lat, g_lon, g_loc = extract_media_gps(abs_path, kind)
        if g_lat is not None and g_lon is not None:
            gps_lat, gps_lon, gps_loc = g_lat, g_lon, g_loc
    if gps_lat is not None and gps_lon is not None:
        if not gps_loc:
            gps_loc = reverse_geocode_offline(float(gps_lat), float(gps_lon))
        info["gps"] = {"lat": float(gps_lat), "lon": float(gps_lon), "location": gps_loc}
        fields.append({"label": "拍摄地点", "value": f"{gps_loc} ({float(gps_lat):.4f}, {float(gps_lon):.4f})"})

    if kind == "image":
        try:
            with Image.open(abs_path) as im:
                orig_w, orig_h = im.size
                exif_raw = im.getexif()
                orientation = exif_raw.get(274, 1) if exif_raw else 1
                if orientation in (5, 6, 7, 8):
                    orig_w, orig_h = orig_h, orig_w

                fields.append({"label": "格式", "value": f"{im.format or 'IMAGE'} ({im.mode})"})
                fields.append({"label": "像素尺寸", "value": f"{orig_w} × {orig_h} ({(orig_w * orig_h) / 1_000_000:.1f} MP)"})
                if "icc_profile" in im.info:
                    fields.append({"label": "色彩配置", "value": f"内嵌 ICC ({len(im.info['icc_profile'])} B)"})

                xmp_blob = im.info.get("xmp") or b""
                if isinstance(xmp_blob, str):
                    xmp_blob = xmp_blob.encode("utf-8", errors="ignore")
                has_gainmap = b"hdrgm:" in xmp_blob or b"GContainer" in xmp_blob or b"GainMap" in xmp_blob
                if not has_gainmap:
                    try:
                        with open(abs_path, "rb") as f:
                            head = f.read(65536)
                        if b"hdrgm:" in head or b"GContainer" in head or b"GainMap" in head:
                            has_gainmap = True
                    except OSError:
                        pass
                if has_gainmap:
                    info["hdr"] = True
                    fields.append({"label": "HDR Gain Map", "value": "Ultra HDR / Gain Map (Chrome HDR 支持)"})

                if exif_raw:
                    tag_map = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif_raw.items()}
                    ifd = {}
                    try:
                        ifd_raw = exif_raw.get_ifd(0x8769)
                        if ifd_raw:
                            ifd = {ExifTags.TAGS.get(k, str(k)): v for k, v in ifd_raw.items()}
                    except Exception:
                        pass
                    merged = {**tag_map, **ifd}
                    make_model = " ".join(
                        str(x).strip() for x in (merged.get("Make"), merged.get("Model")) if x
                    )
                    if make_model:
                        fields.append({"label": "拍摄设备", "value": make_model})
                    if merged.get("LensModel"):
                        fields.append({"label": "镜头", "value": str(merged["LensModel"])})
                    if merged.get("DateTimeOriginal"):
                        fields.append({"label": "拍摄时间", "value": str(merged["DateTimeOriginal"])})
                    params = []
                    if merged.get("FocalLength"):
                        params.append(f"{float(merged['FocalLength']):.0f}mm")
                    if merged.get("FNumber"):
                        params.append(f"f/{float(merged['FNumber']):.1f}")
                    if merged.get("ExposureTime"):
                        et = float(merged["ExposureTime"])
                        params.append(f"1/{round(1/et)}s" if 0 < et < 1 else f"{et:.1f}s")
                    if merged.get("ISOSpeedRatings"):
                        params.append(f"ISO {merged['ISOSpeedRatings']}")
                    if params:
                        fields.append({"label": "曝光参数", "value": " · ".join(params)})
        except Exception as exc:
            fields.append({"label": "解析状态", "value": f"无法完整读取 EXIF ({exc})"})
    else:
        data = ffprobe_full(abs_path)
        streams = data.get("streams") or []
        fmt = data.get("format") or {}
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if v:
            fields.append({"label": "视频编码", "value": f"{str(v.get('codec_name', '')).upper()} ({v.get('profile', '-')})"})
            fields.append({"label": "分辨率", "value": f"{v.get('width', '?')} × {v.get('height', '?')}"})
            if v.get("pix_fmt"):
                fields.append({"label": "像素格式", "value": str(v["pix_fmt"])})
            ct = str(v.get("color_transfer") or "").lower()
            cp = str(v.get("color_primaries") or "").lower()
            if ct in ("smpte2084", "arib-std-b67") or "2020" in cp:
                info["hdr"] = True
                fields.append({"label": "HDR 元数据", "value": f"{ct or 'HDR'} / {cp or 'BT.2020'}"})
            else:
                fields.append({"label": "HDR 兼容", "value": "原生播放支持 Chrome HDR / RTX Video HDR"})
            r_fps = v.get("avg_frame_rate") or v.get("r_frame_rate")
            if r_fps and "/" in str(r_fps):
                try:
                    num, den = str(r_fps).split("/", 1)
                    fps = float(num) / float(den)
                    if fps > 0:
                        fields.append({"label": "帧率", "value": f"{fps:.2f} fps"})
                except Exception:
                    pass
        if a:
            fields.append({"label": "音频编码", "value": f"{str(a.get('codec_name', '')).upper()} · {a.get('channels', '?')} ch"})
        if fmt.get("bit_rate"):
            fields.append({"label": "总码率", "value": f"{int(fmt['bit_rate']) / 1_000_000:.2f} Mbps"})
        if fmt.get("format_long_name"):
            fields.append({"label": "封装容器", "value": str(fmt["format_long_name"])})
    return info


class ThumbEngine:
    """Thread-pooled WebP thumbnail and video preview generator cached on SSD."""

    def __init__(
        self,
        db: FolioDB,
        thumbs_dir: str = THUMBS_DIR,
        previews_dir: str = PREVIEWS_DIR,
        allowed_roots: list[str] | None = None,
    ) -> None:
        self.db = db
        self.thumbs_dir = thumbs_dir
        self.previews_dir = previews_dir
        self.allowed_roots = allowed_roots
        os.makedirs(self.thumbs_dir, exist_ok=True)
        os.makedirs(self.previews_dir, exist_ok=True)

        self.fg_pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix="folio-fg")
        self.bg_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="folio-bg")
        self.prefetch_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="folio-prefetch")
        self._fg_lock = threading.Lock()
        self._fg_active = 0
        self._last_fg_ts = 0.0
        self._cache_stats_lock = threading.Lock()
        self._cache_stats_ts = 0.0
        self._cache_stats_val: dict[str, Any] = {
            "thumbs_count": 0,
            "thumbs_bytes": 0,
            "sm_count": 0,
            "sm_bytes": 0,
            "lg_disk_count": 0,
            "lg_disk_bytes": 0,
            "ram_count": 0,
            "ram_bytes": 0,
            "ram_cache_mb": 512,
            "raw_direct_mb": 8,
            "thumb_workers": 4,
        }
        self._locks_guard = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}
        self._warmup_lock = threading.Lock()
        self._warmup_paused = False
        self._warmup_yield_refs = 0
        self._cleanup_lock = threading.Lock()
        self._cfg_lock = threading.Lock()
        self._ram_cache_mb = self._load_ram_cache_mb()
        self._raw_direct_mb = self._load_raw_direct_mb()
        self._thumb_workers = self._load_thumb_workers()
        self.ram_cache = RamLruCache(self._ram_cache_mb * 1024 * 1024)
        self._prefetch_lock = threading.Lock()
        self._prefetch_seen: deque[str] = deque(maxlen=256)
        self._video_slice_lock = threading.Lock()
        self._video_hot_index: OrderedDict[str, list[tuple[int, int, str]]] = OrderedDict()
        self._vprobe_lock = threading.Lock()
        self._vprobe_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._prio_lock = threading.Lock()
        self._priority_ids: deque[int] = deque(maxlen=2000)
        self._stop_event = threading.Event()
        self._warmup_state: dict[str, Any] = {
            "active": False,
            "paused": False,
            "phase": "idle",
            "done": 0,
            "total": 0,
            "cached": 0,
        }

    def _load_ram_cache_mb(self) -> int:
        try:
            v = int(self.db.get_kv("ram_cache_mb", "512") or 512)
            return max(0, min(8192, v))
        except Exception:
            return 512

    def _load_raw_direct_mb(self) -> int:
        try:
            v = int(self.db.get_kv("raw_direct_mb", "8") or 8)
            if v >= 9999:
                return 9999
            return max(0, min(200, v))
        except Exception:
            return 8

    def _load_thumb_workers(self) -> int:
        try:
            v = int(self.db.get_kv("thumb_workers", "4") or 4)
            return max(1, min(8, v))
        except Exception:
            return 4

    def get_ram_cache_mb(self) -> int:
        with self._cfg_lock:
            return self._ram_cache_mb

    def get_raw_direct_mb(self) -> int:
        with self._cfg_lock:
            return self._raw_direct_mb

    def get_raw_direct_bytes(self) -> int:
        mb = self.get_raw_direct_mb()
        if mb >= 9999:
            return 10 ** 12
        if mb <= 0:
            return 2 * 1024 * 1024
        return mb * 1024 * 1024

    def get_thumb_workers(self) -> int:
        with self._cfg_lock:
            return self._thumb_workers

    def get_cache_config(self) -> dict[str, Any]:
        with self._cfg_lock:
            return {
                "ram_cache_mb": self._ram_cache_mb,
                "raw_direct_mb": self._raw_direct_mb,
                "thumb_workers": self._thumb_workers,
            }

    def update_cache_config(
        self,
        ram_cache_mb: int | None = None,
        raw_direct_mb: int | None = None,
        thumb_workers: int | None = None,
    ) -> dict[str, Any]:
        new_limit: int | None = None
        with self._cfg_lock:
            if ram_cache_mb is not None:
                v = max(0, min(8192, int(ram_cache_mb)))
                self._ram_cache_mb = v
                self.db.set_kv("ram_cache_mb", str(v))
                new_limit = v * 1024 * 1024
            if raw_direct_mb is not None:
                rm = int(raw_direct_mb)
                rm = 9999 if rm >= 9999 else max(0, min(200, rm))
                self._raw_direct_mb = rm
                self.db.set_kv("raw_direct_mb", str(rm))
            if thumb_workers is not None:
                w = max(1, min(8, int(thumb_workers)))
                self._thumb_workers = w
                self.db.set_kv("thumb_workers", str(w))
        if new_limit is not None:
            self.ram_cache.set_limit_bytes(new_limit)
        with self._cache_stats_lock:
            self._cache_stats_ts = 0.0
        return self.get_cache_config()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.fg_pool.shutdown(wait=False, cancel_futures=True)
        self.bg_pool.shutdown(wait=False, cancel_futures=True)
        self.prefetch_pool.shutdown(wait=False, cancel_futures=True)

    def warmup_status(self) -> dict[str, Any]:
        snap = dict(self._warmup_state)
        snap["paused"] = self._warmup_paused
        snap["yielding"] = self._warmup_yield_refs > 0
        return snap

    def set_warmup_paused(self, paused: bool | None = None) -> dict[str, Any]:
        if paused is None:
            self._warmup_paused = not self._warmup_paused
        else:
            self._warmup_paused = bool(paused)
        self._warmup_state["paused"] = self._warmup_paused
        return self.warmup_status()

    def prioritize_media_ids(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._prio_lock:
            existing = set(self._priority_ids)
            for mid in reversed(ids):
                imid = int(mid)
                if imid not in existing:
                    self._priority_ids.appendleft(imid)
                    existing.add(imid)

    def _get_lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            lk = self._key_locks.get(key)
            if lk is None:
                if len(self._key_locks) > 8192:
                    self._key_locks = {k: v for k, v in self._key_locks.items() if v.locked()}
                lk = threading.Lock()
                self._key_locks[key] = lk
            return lk

    def thumb_path(self, key: str, tier: str) -> str:
        return os.path.join(self.thumbs_dir, key[:2], f"{key}_{tier}.webp")

    def preview_path(self, key: str) -> str:
        return os.path.join(self.previews_dir, key[:2], f"{key}_preview.webp")

    def invalidate_media_cache(self, media_row: dict[str, Any]) -> None:
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        self.ram_cache.delete(f"lg:{key}")
        self.ram_cache.delete(f"raw:{key}")
        for p in (
            self.thumb_path(key, "sm"),
            self.thumb_path(key, "md"),
            self.thumb_path(key, "lg"),
            os.path.join(self.thumbs_dir, key[:2], f"{key}_lg.jpg"),
            self.preview_path(key),
        ):
            try:
                if os.path.isfile(p):
                    os.unlink(p)
            except OSError:
                pass

    def note_foreground_activity(self) -> None:
        with self._fg_lock:
            self._last_fg_ts = time.monotonic()

    def _enter_fg(self) -> None:
        with self._fg_lock:
            self._fg_active += 1
            self._last_fg_ts = time.monotonic()

    def _exit_fg(self) -> None:
        with self._fg_lock:
            self._fg_active = max(0, self._fg_active - 1)
            self._last_fg_ts = time.monotonic()

    def cache_stats(self, ttl: float = 10.0) -> dict[str, Any]:
        now = time.monotonic()
        with self._cache_stats_lock:
            if (now - self._cache_stats_ts) < ttl and self._cache_stats_ts > 0:
                res = dict(self._cache_stats_val)
                res.update(self.ram_cache.stats())
                res.update(self.get_cache_config())
                return res
        count = 0
        total_bytes = 0
        sm_count = 0
        sm_bytes = 0
        lg_disk_count = 0
        lg_disk_bytes = 0

        def _scan(root: str, is_thumbs: bool) -> None:
            nonlocal count, total_bytes, sm_count, sm_bytes, lg_disk_count, lg_disk_bytes
            try:
                with os.scandir(root) as it:
                    for entry in it:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                _scan(entry.path, is_thumbs)
                            elif entry.is_file(follow_symlinks=False):
                                sz = entry.stat(follow_symlinks=False).st_size
                                count += 1
                                total_bytes += sz
                                if is_thumbs:
                                    fn = entry.name
                                    if "_sm." in fn:
                                        sm_count += 1
                                        sm_bytes += sz
                                    elif "_lg." in fn or "_md." in fn:
                                        lg_disk_count += 1
                                        lg_disk_bytes += sz
                        except OSError:
                            pass
            except OSError:
                pass

        _scan(self.thumbs_dir, True)
        _scan(self.previews_dir, False)
        cfg = self.get_cache_config()
        rstats = self.ram_cache.stats()
        res: dict[str, Any] = {
            "thumbs_count": count,
            "thumbs_bytes": total_bytes,
            "sm_count": sm_count,
            "sm_bytes": sm_bytes,
            "lg_disk_count": lg_disk_count,
            "lg_disk_bytes": lg_disk_bytes,
            **rstats,
            **cfg,
        }
        with self._cache_stats_lock:
            self._cache_stats_ts = time.monotonic()
            self._cache_stats_val = dict(res)
        return res

    def cleanup_legacy_disk_lg(self) -> dict[str, int]:
        with self._cleanup_lock:
            removed = 0
            freed = 0

            def _walk(root: str) -> None:
                nonlocal removed, freed
                try:
                    with os.scandir(root) as it:
                        for entry in it:
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    _walk(entry.path)
                                elif entry.is_file(follow_symlinks=False):
                                    fn = entry.name
                                    if "_lg." in fn or "_md." in fn:
                                        sz = entry.stat(follow_symlinks=False).st_size
                                        os.unlink(entry.path)
                                        removed += 1
                                        freed += sz
                            except OSError:
                                pass
                except OSError:
                    pass

            _walk(self.thumbs_dir)
            with self._cache_stats_lock:
                self._cache_stats_ts = 0.0
            return {"removed": removed, "freed_bytes": freed}

    def clear_ram_cache(self) -> dict[str, int]:
        ram_res = self.ram_cache.clear()
        disk_res = self.cleanup_legacy_disk_lg()
        return {
            "ram_removed": ram_res["removed"],
            "ram_freed_bytes": ram_res["freed_bytes"],
            "disk_removed": disk_res["removed"],
            "disk_freed_bytes": disk_res["freed_bytes"],
        }

    def _lazy_check_motion(self, media_row: dict[str, Any], abs_path: str) -> None:
        ext = (media_row.get("ext") or "").lower()
        if int(media_row.get("live_checked") or 0) == 0 and ext in LIVE_IMAGE_EXTS:
            try:
                off, vsz = detect_embedded_motion_photo(abs_path, int(media_row.get("size") or 0))
                lt = "motion" if (off > 0 and vsz > 0) else ""
                self.db.update_media_live(
                    int(media_row["id"]),
                    live_type=lt,
                    live_video_path="",
                    live_video_offset=off,
                    live_video_size=vsz,
                    live_checked=1,
                )
                media_row["live_checked"] = 1
                if lt:
                    media_row["live_type"] = lt
                    media_row["live_video_offset"] = off
                    media_row["live_video_size"] = vsz
            except Exception:
                pass

        if int(media_row.get("gps_checked") or 0) == 0:
            try:
                lat, lon, loc = extract_media_gps(abs_path, str(media_row.get("kind") or "image"))
                self.db.update_media_gps(int(media_row["id"]), lat, lon, loc, gps_checked=1)
                media_row["gps_checked"] = 1
                media_row["gps_lat"] = lat
                media_row["gps_lon"] = lon
                media_row["location_name"] = loc
            except Exception:
                pass

    def get_ram_raw(self, media_row: dict[str, Any]) -> tuple[bytes, str] | None:
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        return self.ram_cache.get(f"raw:{key}")

    def prefetch_raw_to_ram(self, media_row: dict[str, Any]) -> bool:
        if media_row.get("kind") != "image":
            return False
        ext = (media_row.get("ext") or "").lower()
        if ext in BROWSER_INCOMPATIBLE_IMAGE_EXTS:
            return bool(self.get_or_create_lg_bytes(media_row, foreground=False)[0])
        size = int(media_row.get("size") or 0)
        cap = min(20 * 1024 * 1024, max(self.get_raw_direct_bytes(), 8 * 1024 * 1024))
        if size <= 0 or size > cap:
            return False
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), size)
        rkey = f"raw:{key}"
        if self.ram_cache.get(rkey) is not None:
            return True
        try:
            abs_path = assert_within_allowed_roots(
                media_row["rel_path"],
                allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
            )
        except ValueError:
            return False
        if not os.path.isfile(abs_path):
            return False
        try:
            with open(abs_path, "rb") as f:
                raw_bytes = f.read()
        except OSError:
            return False
        mime = mimetypes.guess_type(abs_path)[0] or "application/octet-stream"
        return self.ram_cache.put(rkey, raw_bytes, mime)

    def get_or_create_browser_image_bytes(
        self,
        media_row: dict[str, Any],
        foreground: bool = True,
    ) -> tuple[bytes | None, str, str]:
        if media_row.get("kind") != "image":
            return None, "broken", "broken"
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        rkey = f"browser:{key}"
        hit = self.ram_cache.get(rkey)
        if hit is not None:
            return hit[0], hit[1], "ram"

        if foreground:
            self._enter_fg()
        lock = self._get_lock(f"thumb:{key}:browser")
        try:
            with lock:
                hit2 = self.ram_cache.get(rkey)
                if hit2 is not None:
                    return hit2[0], hit2[1], "ram"
                try:
                    abs_path = assert_within_allowed_roots(
                        media_row["rel_path"],
                        allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
                    )
                except ValueError:
                    return None, "broken", "broken"
                if not os.path.isfile(abs_path):
                    return None, "broken", "broken"

                try:
                    with Image.open(abs_path) as im:
                        orig_w, orig_h = im.size
                        try:
                            exif = im.getexif()
                            orientation = exif.get(274, 1) if exif else 1
                        except Exception:
                            orientation = 1
                        if orientation in (5, 6, 7, 8):
                            orig_w, orig_h = orig_h, orig_w
                        if orientation != 1:
                            im = ImageOps.exif_transpose(im)
                        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                            rgba = im.convert("RGBA")
                            bg = Image.new("RGB", rgba.size, (255, 255, 255))
                            bg.paste(rgba, mask=rgba.split()[3])
                            rgb = bg
                        elif im.mode != "RGB":
                            rgb = im.convert("RGB")
                        else:
                            rgb = im

                        buf = io.BytesIO()
                        rgb.save(buf, format="JPEG", quality=92, optimize=False, subsampling=1)
                        data = buf.getvalue()
                        self.ram_cache.put(rkey, data, "image/jpeg")

                    if media_row.get("width") is None or media_row.get("height") is None:
                        self.db.update_media_probe(int(media_row["id"]), int(orig_w), int(orig_h))
                    return data, "image/jpeg", "converted"
                except Exception:
                    return None, "broken", "broken"
        finally:
            if foreground:
                self._exit_fg()

    def get_or_create_lg_bytes(
        self,
        media_row: dict[str, Any],
        foreground: bool = True,
    ) -> tuple[bytes | None, str, str]:
        if media_row.get("kind") != "image":
            return None, "broken", "broken"
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        rkey = f"lg:{key}"
        hit = self.ram_cache.get(rkey)
        if hit is not None:
            return hit[0], hit[1], "ram"

        if foreground:
            self._enter_fg()
        lock = self._get_lock(f"thumb:{key}:lg")
        try:
            with lock:
                hit2 = self.ram_cache.get(rkey)
                if hit2 is not None:
                    return hit2[0], hit2[1], "ram"
                try:
                    abs_path = assert_within_allowed_roots(
                        media_row["rel_path"],
                        allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
                    )
                except ValueError:
                    return None, "broken", "broken"
                if not os.path.isfile(abs_path):
                    return None, "broken", "broken"

                target_w, quality = SIZE_TIERS["lg"]
                try:
                    with Image.open(abs_path) as im:
                        orig_w, orig_h = im.size
                        try:
                            exif = im.getexif()
                            orientation = exif.get(274, 1) if exif else 1
                        except Exception:
                            orientation = 1
                        if orientation in (5, 6, 7, 8):
                            orig_w, orig_h = orig_h, orig_w
                        if im.format == "JPEG":
                            im.draft("RGB", (target_w, target_w))
                            im.load()
                        if orientation != 1:
                            im = ImageOps.exif_transpose(im)
                        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                            rgba = im.convert("RGBA")
                            bg = Image.new("RGB", rgba.size, (255, 255, 255))
                            bg.paste(rgba, mask=rgba.split()[3])
                            rgb = bg
                        elif im.mode != "RGB":
                            rgb = im.convert("RGB")
                        else:
                            rgb = im

                        rgb.thumbnail((target_w, target_w * 3), Image.Resampling.BILINEAR)
                        buf = io.BytesIO()
                        rgb.save(buf, format="JPEG", quality=quality, optimize=False, subsampling=1)
                        data = buf.getvalue()
                        self.ram_cache.put(rkey, data, "image/jpeg")

                        # Also backfill missing disk sm WebP from same decoded image at ~0ms
                        sm_path = self.thumb_path(key, "sm")
                        if not (os.path.isfile(sm_path) and os.path.getsize(sm_path) > 0):
                            try:
                                sm_w, sm_q = SIZE_TIERS["sm"]
                                sm_img = rgb.copy()
                                sm_img.thumbnail((sm_w, sm_w * 3), Image.Resampling.BILINEAR)
                                os.makedirs(os.path.dirname(sm_path), exist_ok=True)
                                sm_tmp = f"{sm_path}.{threading.get_ident()}.tmp"
                                sm_img.save(sm_tmp, format="WEBP", quality=sm_q, method=0)
                                os.replace(sm_tmp, sm_path)
                            except Exception:
                                pass

                    if media_row.get("width") is None or media_row.get("height") is None:
                        self.db.update_media_probe(int(media_row["id"]), int(orig_w), int(orig_h))
                    self._lazy_check_motion(media_row, abs_path)
                    return data, "image/jpeg", "generated"
                except Exception:
                    return None, "broken", "broken"
        finally:
            if foreground:
                self._exit_fg()

    def probe_video_streams(self, media_row: dict[str, Any], abs_path: str) -> dict[str, Any]:
        """Cached ffprobe summary for video/audio codecs & pixel format to drive remux-first playback."""
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        with self._vprobe_lock:
            cached = self._vprobe_cache.get(key)
            if cached is not None:
                self._vprobe_cache.move_to_end(key, last=True)
                return dict(cached)

        data = ffprobe_full(abs_path, timeout=6.0)
        streams = data.get("streams") or []
        vstream = next((s for s in streams if s.get("codec_type") == "video"), None) or {}
        astream = next((s for s in streams if s.get("codec_type") == "audio"), None) or {}
        fmt = data.get("format") or {}

        v_codec = str(vstream.get("codec_name") or "").lower()
        v_pix_fmt = str(vstream.get("pix_fmt") or "").lower()
        a_codec = str(astream.get("codec_name") or "").lower()
        w = int(vstream["width"]) if vstream.get("width") else None
        h = int(vstream["height"]) if vstream.get("height") else None
        dur_raw = fmt.get("duration")
        dur = round(float(dur_raw), 2) if dur_raw is not None else None

        res = {
            "v_codec": v_codec,
            "v_pix_fmt": v_pix_fmt,
            "a_codec": a_codec,
            "width": w,
            "height": h,
            "duration": dur,
        }
        if (
            (media_row.get("width") is None or media_row.get("height") is None or media_row.get("duration") is None or not media_row.get("codec"))
            and any(v is not None for v in (w, h, dur, v_codec or None))
        ):
            try:
                self.db.update_media_probe(int(media_row["id"]), w, h, dur, v_codec or None)
            except Exception:
                pass

        with self._vprobe_lock:
            self._vprobe_cache[key] = dict(res)
            self._vprobe_cache.move_to_end(key, last=True)
            while len(self._vprobe_cache) > 512:
                self._vprobe_cache.popitem(last=False)
        return res

    def prefetch_video_hot_slices(self, media_row: dict[str, Any]) -> bool:
        """Warm video head + MP4/MOV moov atom (or tail fallback) into RAM LRU for instant startup."""
        if media_row.get("kind") != "video":
            return False
        ram_limit = int(self.ram_cache.stats().get("ram_limit_bytes") or 0)
        if ram_limit <= 0:
            return False
        try:
            abs_path = assert_within_allowed_roots(
                media_row["rel_path"],
                allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
            )
        except ValueError:
            return False
        if not os.path.isfile(abs_path):
            return False
        try:
            file_size = os.path.getsize(abs_path)
        except OSError:
            return False
        if file_size <= 0:
            return False

        slice_cap = min(VIDEO_MOOV_MAX_CACHE_BYTES, max(1, ram_limit // 8))
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        ext = (media_row.get("ext") or "").lower()

        wanted: list[tuple[int, int]] = []
        if file_size <= min(VIDEO_FULL_CACHE_MAX_BYTES, slice_cap):
            wanted.append((0, file_size - 1))
        else:
            head_end = min(file_size, VIDEO_HEAD_CACHE_BYTES) - 1
            wanted.append((0, head_end))
            moov_loc = locate_mp4_moov_box(abs_path) if ext in MP4_BOX_EXTS else None
            if moov_loc is not None:
                moov_off, moov_sz = moov_loc
                if moov_off + moov_sz > VIDEO_HEAD_CACHE_BYTES:
                    if moov_sz <= slice_cap:
                        wanted.append((moov_off, min(file_size - 1, moov_off + moov_sz - 1)))
                    else:
                        tail_sz = min(VIDEO_TAIL_FALLBACK_BYTES, slice_cap)
                        tail_start = max(head_end + 1, file_size - tail_sz)
                        if tail_start < file_size:
                            wanted.append((tail_start, file_size - 1))
            else:
                tail_sz = min(VIDEO_TAIL_FALLBACK_BYTES, slice_cap)
                tail_start = max(head_end + 1, file_size - tail_sz)
                if tail_start < file_size:
                    wanted.append((tail_start, file_size - 1))

        recorded: list[tuple[int, int, str]] = []
        try:
            with open(abs_path, "rb") as f:
                for s, e in wanted:
                    rkey = f"vslice:{key}:{s}:{e}"
                    if self.ram_cache.get(rkey) is not None:
                        recorded.append((s, e, rkey))
                        continue
                    need = e - s + 1
                    f.seek(s)
                    chunk = f.read(need)
                    if chunk and self.ram_cache.put(rkey, chunk, "application/octet-stream"):
                        recorded.append((s, s + len(chunk) - 1, rkey))
        except OSError:
            pass

        if not recorded:
            return False

        with self._video_slice_lock:
            self._video_hot_index[key] = recorded
            self._video_hot_index.move_to_end(key, last=True)
            while len(self._video_hot_index) > 96:
                self._video_hot_index.popitem(last=False)
        return True

    def get_video_hot_range(self, media_row: dict[str, Any], start: int, end: int) -> tuple[bytes | None, bool]:
        """Return (bytes, is_full_match) if Range [start, end] is fully or prefix-covered in RAM."""
        if media_row.get("kind") != "video" or start > end or start < 0:
            return None, False
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        with self._video_slice_lock:
            slices = list(self._video_hot_index.get(key) or ())
            if slices:
                self._video_hot_index.move_to_end(key, last=True)
        if not slices:
            return None, False

        for s, e, rkey in slices:
            if s <= start and end <= e:
                hit = self.ram_cache.get(rkey)
                if hit is not None:
                    return hit[0][start - s : end - s + 1], True

        for s, e, rkey in slices:
            if s <= start <= e and end > e:
                hit = self.ram_cache.get(rkey)
                if hit is not None:
                    return hit[0][start - s :], False

        return None, False

    def prefetch_media_ids(self, media_ids: list[int], mode: str = "auto") -> int:
        if not media_ids:
            return 0
        uniq_ids: list[int] = []
        for raw_id in media_ids:
            try:
                mid = int(raw_id)
            except (TypeError, ValueError):
                continue
            if mid not in uniq_ids:
                uniq_ids.append(mid)
            if len(uniq_ids) >= 8:
                break
        if not uniq_ids:
            return 0

        scheduled = 0
        video_scheduled = 0
        raw_lim = self.get_raw_direct_bytes()
        rows = self.db.get_media_by_ids(uniq_ids)
        for mid in uniq_ids:
            row = rows.get(mid)
            if not row:
                continue
            kind = row.get("kind")
            size = int(row.get("size") or 0)
            key = make_cache_key(row["rel_path"], float(row["mtime"]), size)

            if kind == "video":
                if video_scheduled >= 2:
                    continue
                vkey = f"vhot:{key}"
                with self._video_slice_lock:
                    has_slices = key in self._video_hot_index
                if has_slices:
                    continue
                with self._prefetch_lock:
                    if vkey in self._prefetch_seen:
                        continue
                    self._prefetch_seen.append(vkey)
                scheduled += 1
                video_scheduled += 1

                def _vjob(r: dict[str, Any] = row) -> None:
                    for _ in range(10):
                        if self._stop_event.is_set():
                            return
                        with self._fg_lock:
                            busy = self._fg_active > 0
                        if not busy:
                            break
                        time.sleep(0.10)
                    if self._stop_event.is_set():
                        return
                    self.prefetch_video_hot_slices(r)

                self.prefetch_pool.submit(_vjob)
                continue

            if kind != "image":
                continue
            ext = (row.get("ext") or "").lower()
            use_raw = (mode == "raw" or (mode == "auto" and size <= raw_lim)) and (ext not in BROWSER_INCOMPATIBLE_IMAGE_EXTS)
            if use_raw and size > min(20 * 1024 * 1024, max(raw_lim, 8 * 1024 * 1024)):
                continue
            rkey = f"{'raw' if use_raw else 'lg'}:{key}"
            if self.ram_cache.get(rkey) is not None:
                continue
            with self._prefetch_lock:
                if rkey in self._prefetch_seen:
                    continue
                self._prefetch_seen.append(rkey)
            scheduled += 1

            def _job(r: dict[str, Any] = row, raw_flag: bool = use_raw) -> None:
                for _ in range(10):
                    if self._stop_event.is_set():
                        return
                    with self._fg_lock:
                        busy = self._fg_active > 0
                    if not busy:
                        break
                    time.sleep(0.10)
                if self._stop_event.is_set():
                    return
                if raw_flag:
                    self.prefetch_raw_to_ram(r)
                else:
                    self.get_or_create_lg_bytes(r, foreground=False)

            self.prefetch_pool.submit(_job)
        return scheduled

    def get_cached_thumb_path(self, media_row: dict[str, Any], size_tier: str = "sm") -> str | None:
        tier = size_tier if size_tier in ("sm", "md") else "sm"
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        out_path = self.thumb_path(key, tier)
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return out_path
        return None

    def get_or_create_thumb_bytes(
        self,
        media_row: dict[str, Any],
        size_tier: str = "sm",
        foreground: bool = True,
    ) -> tuple[bytes | None, str, bool]:
        """Return (bytes, mime_or_broken, is_cache_hit) for streaming batch thumbnails."""
        tier = size_tier if size_tier in ("sm", "md") else "sm"
        cached_path = self.get_cached_thumb_path(media_row, tier)
        if cached_path:
            try:
                with open(cached_path, "rb") as f:
                    data = f.read()
                if data:
                    return data, "image/webp", True
            except OSError:
                pass
        out_path, status, mem_data = self._get_or_create_thumb_core(media_row, size_tier=tier, foreground=foreground)
        if status == "broken" or not out_path:
            return None, "broken", False
        if mem_data:
            return mem_data, "image/webp", False
        try:
            with open(out_path, "rb") as f:
                data = f.read()
            if not data:
                return None, "broken", False
            mime = status if status in ("image/webp", "image/jpeg") else "image/webp"
            return data, mime, False
        except OSError:
            return None, "broken", False

    def get_or_create_thumb(
        self,
        media_row: dict[str, Any],
        size_tier: str = "sm",
        foreground: bool = True,
    ) -> tuple[str | None, str]:
        out_path, status, _ = self._get_or_create_thumb_core(media_row, size_tier=size_tier, foreground=foreground)
        return out_path, status

    def _get_or_create_thumb_core(
        self,
        media_row: dict[str, Any],
        size_tier: str = "sm",
        foreground: bool = True,
    ) -> tuple[str | None, str, bytes | None]:
        tier = size_tier if size_tier in SIZE_TIERS else "sm"
        target_w, quality = SIZE_TIERS[tier]
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        out_path = self.thumb_path(key, tier)

        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return out_path, "image/webp", None

        if foreground:
            self._enter_fg()
        lock = self._get_lock(f"thumb:{key}:{tier}")
        try:
            with lock:
                if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                    return out_path, "image/webp", None

                try:
                    abs_path = assert_within_allowed_roots(
                        media_row["rel_path"],
                        allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
                    )
                except ValueError:
                    return None, "broken", None
                if not os.path.isfile(abs_path):
                    return None, "broken", None

                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                if media_row["kind"] == "image":
                    webp_bytes = self._build_image_thumb(
                        media_row, abs_path, key, tier, out_path, target_w, quality, foreground=foreground
                    )
                    return (out_path, "image/webp", webp_bytes) if webp_bytes else (None, "broken", None)
                ok = self._build_video_thumb(media_row, abs_path, out_path, target_w, quality)
                return (out_path, "image/webp", None) if ok else (None, "broken", None)
        finally:
            if foreground:
                self._exit_fg()

    def _build_image_thumb(
        self,
        media_row: dict[str, Any],
        abs_path: str,
        key: str,
        tier: str,
        out_path: str,
        target_w: int,
        quality: int,
        foreground: bool = True,
    ) -> bytes | None:
        tmp_path = f"{out_path}.{threading.get_ident()}.tmp"
        sm_tmp: str | None = None
        try:
            with Image.open(abs_path) as im:
                orig_w, orig_h = im.size
                try:
                    exif = im.getexif()
                    orientation = exif.get(274, 1) if exif else 1
                except Exception:
                    orientation = 1
                if orientation in (5, 6, 7, 8):
                    orig_w, orig_h = orig_h, orig_w

                if im.format == "JPEG":
                    draft_scale = target_w if target_w >= 1000 else target_w
                    im.draft("RGB", (draft_scale, draft_scale))
                    im.load()

                if orientation != 1:
                    im = ImageOps.exif_transpose(im)

                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb = bg
                elif im.mode != "RGB":
                    rgb = im.convert("RGB")
                else:
                    rgb = im

                rgb.thumbnail((target_w, target_w * 3), Image.Resampling.BILINEAR)
                buf = io.BytesIO()
                rgb.save(buf, format="WEBP", quality=quality, method=0)
                webp_bytes = buf.getvalue()
                with open(tmp_path, "wb") as tf:
                    tf.write(webp_bytes)
                os.replace(tmp_path, out_path)

                # Single-read dual-tier write: emit missing 'sm' from same decoded image at near-zero cost
                if tier != "sm":
                    sm_path = self.thumb_path(key, "sm")
                    if not (os.path.isfile(sm_path) and os.path.getsize(sm_path) > 0):
                        sm_w, sm_q = SIZE_TIERS["sm"]
                        sm_img = rgb.copy()
                        sm_img.thumbnail((sm_w, sm_w * 3), Image.Resampling.BILINEAR)
                        os.makedirs(os.path.dirname(sm_path), exist_ok=True)
                        sm_tmp = f"{sm_path}.{threading.get_ident()}.tmp"
                        sm_img.save(sm_tmp, format="WEBP", quality=sm_q, method=0)
                        os.replace(sm_tmp, sm_path)

            if media_row.get("width") is None or media_row.get("height") is None:
                if foreground:
                    try:
                        self.prefetch_pool.submit(
                            self.db.update_media_probe, int(media_row["id"]), int(orig_w), int(orig_h)
                        )
                    except Exception:
                        pass
                else:
                    self.db.update_media_probe(int(media_row["id"]), int(orig_w), int(orig_h))
            # Never stall cold foreground thumb requests with extra 15-30MB motion/GPS scans + SQLite writes
            if not foreground:
                self._lazy_check_motion(media_row, abs_path)
            return webp_bytes
        except Exception:
            for tp in (tmp_path, sm_tmp):
                if tp:
                    try:
                        if os.path.exists(tp):
                            os.unlink(tp)
                    except OSError:
                        pass
            return None

    def _build_video_thumb(
        self,
        media_row: dict[str, Any],
        abs_path: str,
        out_path: str,
        target_w: int,
        quality: int,
    ) -> bool:
        dur = media_row.get("duration")
        # Skip slow ffprobe HDD seek on thumbnail creation; jump straight to fast single-pass keyframe seek
        seek = min(3.0, max(0.0, float(dur) * 0.15)) if dur and dur > 0.4 else 1.0
        tmp_path = f"{out_path}.{threading.get_ident()}.tmp"
        for try_seek in (seek, 0.0):
            try:
                cmd = [
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-noaccurate_seek",
                    "-ss", f"{try_seek:.2f}",
                    "-i", abs_path,
                    "-an", "-sn", "-dn",
                    "-frames:v", "1",
                    "-vf", f"scale='min(iw,{target_w})':-2",
                    "-f", "webp",
                    "-c:v", "libwebp",
                    "-quality", str(quality),
                    "-compression_level", "0",
                    "-y", tmp_path,
                ]
                proc = subprocess.run(cmd, capture_output=True, timeout=12)
                if proc.returncode == 0 and os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0:
                    os.replace(tmp_path, out_path)
                    return True
            except Exception:
                pass
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        return False

    def get_or_create_video_preview(self, media_row: dict[str, Any]) -> str | None:
        if media_row["kind"] != "video":
            return None
        key = make_cache_key(media_row["rel_path"], float(media_row["mtime"]), int(media_row["size"]))
        out_path = self.preview_path(key)
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return out_path

        self._enter_fg()
        lock = self._get_lock(f"preview:{key}")
        try:
            with lock:
                if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                    return out_path
                try:
                    abs_path = assert_within_allowed_roots(
                        media_row["rel_path"],
                        allowed_roots=self.allowed_roots or app_config.ALLOWED_ROOTS,
                    )
                except ValueError:
                    return None
                if not os.path.isfile(abs_path):
                    return None

                dur = media_row.get("duration")
                w = media_row.get("width")
                h = media_row.get("height")
                codec = media_row.get("codec")
                if dur is None or codec is None:
                    pw, ph, pdur, pcodec = ffprobe_video(abs_path)
                    dur = dur if dur is not None else pdur
                    w = w or pw
                    h = h or ph
                    codec = codec or pcodec
                    if any(v is not None for v in (pw, ph, pdur, pcodec)):
                        self.db.update_media_probe(int(media_row["id"]), pw, ph, pdur, pcodec)

                if dur and dur > 1.5:
                    timestamps = [max(0.1, dur * r) for r in (0.10, 0.30, 0.50, 0.70, 0.88)]
                elif dur and dur > 0.3:
                    timestamps = [max(0.0, dur * r) for r in (0.15, 0.50, 0.80)]
                else:
                    timestamps = [0.0]

                frames: list[Image.Image] = []
                for ts in timestamps:
                    try:
                        proc = subprocess.run(
                            [
                                "ffmpeg",
                                "-nostdin",
                                "-hide_banner",
                                "-loglevel", "error",
                                "-ss", f"{ts:.2f}",
                                "-i", abs_path,
                                "-frames:v", "1",
                                "-vf", "scale='min(iw,420)':-2",
                                "-f", "image2pipe",
                                "-vcodec", "png",
                                "-",
                            ],
                            capture_output=True,
                            timeout=12,
                        )
                        if proc.returncode == 0 and proc.stdout:
                            with Image.open(io.BytesIO(proc.stdout)) as fr:
                                frames.append(fr.convert("RGB"))
                    except Exception:
                        continue

                if not frames:
                    return None

                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                tmp_path = f"{out_path}.{threading.get_ident()}.tmp"
                try:
                    if len(frames) == 1:
                        frames[0].save(tmp_path, format="WEBP", quality=75, method=4)
                    else:
                        frames[0].save(
                            tmp_path,
                            format="WEBP",
                            save_all=True,
                            append_images=frames[1:],
                            duration=650,
                            loop=0,
                            quality=72,
                            method=4,
                        )
                    os.replace(tmp_path, out_path)
                    return out_path
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                    return None
        finally:
            self._exit_fg()

    def is_fg_busy(self) -> bool:
        return self._fg_active > 0 or (time.monotonic() - self._last_fg_ts) < 2.5

    @contextmanager
    def yield_warmup(self):
        with self._fg_lock:
            self._warmup_yield_refs += 1
        try:
            yield
        finally:
            with self._fg_lock:
                self._warmup_yield_refs = max(0, self._warmup_yield_refs - 1)

    def _should_yield(self) -> bool:
        return (
            self._warmup_paused
            or self._warmup_yield_refs > 0
            or self.is_fg_busy()
        )

    def _warm_one_media_id(self, mid: int) -> bool:
        row = self.db.get_media_by_id(mid)
        if not row:
            return False
        key = make_cache_key(row["rel_path"], float(row["mtime"]), int(row["size"]))
        out_path = self.thumb_path(key, "sm")
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return False
        while not self._stop_event.is_set() and self._should_yield():
            time.sleep(0.25)
        if self._stop_event.is_set():
            return False
        self.get_or_create_thumb(row, size_tier="sm", foreground=False)
        return True

    def _warm_media_batch(self, ids: list[int], phase: str) -> None:
        if not ids:
            return
        workers = self.get_thumb_workers()
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="folio-warm") as pool:
            for start in range(0, len(ids), 16):
                if self._stop_event.is_set():
                    break
                self._warmup_state["phase"] = (
                    "paused"
                    if self._warmup_paused
                    else ("yielding" if self._warmup_yield_refs > 0 else phase)
                )
                chunk = ids[start:start + 16]
                futs = [pool.submit(self._warm_one_media_id, mid) for mid in chunk]
                for fut in as_completed(futs):
                    try:
                        if fut.result():
                            self._warmup_state["cached"] = self._warmup_state.get("cached", 0) + 1
                    except Exception:
                        pass
                    self._warmup_state["done"] = self._warmup_state.get("done", 0) + 1

    def start_background_cover_warmup(self) -> None:
        if self._warmup_lock.locked():
            return

        def _worker() -> None:
            with self._warmup_lock:
                # Phase 1: Directory cover posters first
                cover_ids = self.db.get_all_cover_ids()
                stats = self.db.get_stats()
                total_media = int(stats["total_images"] + stats["total_videos"])
                self._warmup_state = {
                    "active": True,
                    "paused": self._warmup_paused,
                    "phase": "covers",
                    "done": 0,
                    "total": max(total_media, len(cover_ids)),
                    "cached": self.cache_stats(ttl=2.0).get("thumbs_count", 0),
                }
                self._warm_media_batch(cover_ids, "covers")

                # Phase 2 & 3: Priority active-folder items first, then full-library newest-first multi-threaded silent sweep
                offset = 0
                batch_sz = 500
                seen_ids: set[int] = set()
                while not self._stop_event.is_set():
                    # Drain any folder-priority IDs before stepping library sweep
                    prio_list: list[int] = []
                    with self._prio_lock:
                        while self._priority_ids and len(prio_list) < 32:
                            pm = self._priority_ids.popleft()
                            if pm not in seen_ids:
                                seen_ids.add(pm)
                                prio_list.append(pm)
                    if prio_list:
                        self._warm_media_batch(prio_list, "folder")
                        continue

                    batch = self.db.get_media_ids_for_warmup(limit=batch_sz, offset=offset)
                    if not batch:
                        break
                    offset += len(batch)
                    todo = [mid for mid in batch if mid not in seen_ids]
                    for mid in todo:
                        seen_ids.add(mid)
                    self._warm_media_batch(todo, "library")
                    if len(seen_ids) > 150000:
                        seen_ids.clear()

                self._warmup_state["active"] = False
                self._warmup_state["phase"] = "idle"

        t = threading.Thread(target=_worker, name="folio-cover-warmer", daemon=True)
        t.start()
