"""Live Photo (Apple paired MOV + Android embedded Motion Photo) & HEIC registration helpers."""

import os
import re
from typing import Callable

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_ENABLED = True
except Exception:
    HEIF_ENABLED = False


def register_heif() -> bool:
    """Ensure pillow-heif opener is registered with Pillow when installed."""
    return HEIF_ENABLED


LIVE_IMAGE_EXTS = {".jpg", ".jpeg", ".heic", ".heif"}
LIVE_VIDEO_EXTS = {".mov", ".mp4"}

_IMAGE_FTYP_BRANDS = {
    b"heic",
    b"heix",
    b"heim",
    b"heis",
    b"hevc",
    b"hevx",
    b"mif1",
    b"msf1",
    b"avif",
    b"avis",
}

_MICRO_VIDEO_RE = re.compile(rb'GCamera:MicroVideoOffset=["\'](\d+)["\']')
_MICRO_FLAG_RE = re.compile(rb'GCamera:MicroVideo=["\']1["\']')
_MOTION_FLAG_RE = re.compile(rb'(?:GCamera|Camera):MotionPhoto=["\']1["\']')
_CONTAINER_ITEM_RE = re.compile(rb'<[^>]*Container:Item\b[^>]*>', re.DOTALL)
_ATTR_LENGTH_RE = re.compile(rb'Item:Length=["\'](\d+)["\']')
_ATTR_SEMANTIC_RE = re.compile(rb'Item:Semantic=["\']([^"\']+)["\']')
_ATTR_MIME_RE = re.compile(rb'Item:Mime=["\']([^"\']+)["\']')


def _is_valid_mp4_ftyp(buf: bytes, idx: int) -> bool:
    if idx < 0 or idx + 12 > len(buf):
        return False
    box_size = int.from_bytes(buf[idx : idx + 4], "big")
    if box_size < 16 or box_size > 128:
        return False
    if buf[idx + 4 : idx + 8] != b"ftyp":
        return False
    brand = buf[idx + 8 : idx + 12]
    if brand in _IMAGE_FTYP_BRANDS:
        return False
    if not all((48 <= b <= 57) or (65 <= b <= 90) or (97 <= b <= 122) or b == 32 for b in brand):
        return False
    return True


def _validate_mp4_at_approx(f: object, file_size: int, approx_offset: int) -> tuple[int, int]:
    if approx_offset <= 64 or approx_offset >= file_size - 512:
        return 0, 0
    win_start = max(0, approx_offset - 16)
    win_end = min(file_size, approx_offset + 80)
    f.seek(win_start)  # type: ignore[attr-defined]
    buf = f.read(win_end - win_start)  # type: ignore[attr-defined]
    if len(buf) < 16:
        return 0, 0

    # Check exact offset first before scanning tolerance window
    exact_rel = approx_offset - win_start
    if _is_valid_mp4_ftyp(buf, exact_rel):
        vsize = file_size - approx_offset
        if vsize >= 512:
            return approx_offset, vsize

    pos = 0
    while True:
        ftyp_pos = buf.find(b"ftyp", pos)
        if ftyp_pos < 0:
            break
        box_start = ftyp_pos - 4
        if _is_valid_mp4_ftyp(buf, box_start):
            actual_off = win_start + box_start
            vsize = file_size - actual_off
            if actual_off > 64 and vsize >= 512:
                return actual_off, vsize
        pos = ftyp_pos + 4
    return 0, 0


def _extract_xmp_video_lengths(head: bytes) -> list[int]:
    lengths: list[int] = []

    if _MICRO_FLAG_RE.search(head) or b"MicroVideoOffset" in head:
        for m in _MICRO_VIDEO_RE.finditer(head):
            val = int(m.group(1))
            if val > 512 and val not in lengths:
                lengths.append(val)

    if _MOTION_FLAG_RE.search(head) or b"Container:Item" in head:
        # Match Container:Item tags regardless of attribute order
        for item_m in _CONTAINER_ITEM_RE.finditer(head):
            tag = item_m.group(0)
            len_m = _ATTR_LENGTH_RE.search(tag)
            if not len_m:
                continue
            val = int(len_m.group(1))
            if val <= 512:
                continue
            sem_m = _ATTR_SEMANTIC_RE.search(tag)
            mime_m = _ATTR_MIME_RE.search(tag)
            sem = (sem_m.group(1).lower() if sem_m else b"")
            mime = (mime_m.group(1).lower() if mime_m else b"")
            if sem == b"motionphoto" or mime.startswith(b"video/"):
                if val not in lengths:
                    lengths.append(val)

    return lengths


def detect_embedded_motion_photo(abs_path: str, file_size: int | None = None) -> tuple[int, int]:
    """Detect Android/Samsung/Xiaomi/OPPO/vivo/Pixel embedded Motion Photo MP4 payload.

    Returns `(offset, length)` if an embedded MP4 stream is verified, or `(0, 0)`.
    """
    ext = os.path.splitext(abs_path)[1].lower()
    if ext not in LIVE_IMAGE_EXTS:
        return 0, 0
    try:
        sz = int(file_size) if file_size is not None else os.path.getsize(abs_path)
    except OSError:
        return 0, 0
    if sz < 2048:
        return 0, 0

    try:
        with open(abs_path, "rb") as f:
            head = f.read(min(sz, 65536))
            for cand_len in _extract_xmp_video_lengths(head):
                approx_off = sz - cand_len
                off, vsize = _validate_mp4_at_approx(f, sz, approx_off)
                if off > 0 and vsize > 0:
                    return off, vsize

            # Direct MotionPhoto_Data marker check if inside head
            marker_pos = head.find(b"MotionPhoto_Data")
            if marker_pos >= 0:
                off, vsize = _validate_mp4_at_approx(f, sz, marker_pos + len(b"MotionPhoto_Data"))
                if off > 0 and vsize > 0:
                    return off, vsize

            # Samsung SEFT tail fallback (zero cost for non-SEFT files: single 4-byte EOF check)
            if sz <= 30 * 1024 * 1024 and sz > 65536:
                f.seek(sz - 4)
                if f.read(4) == b"SEFT":
                    scan_start = max(65536, sz - 15 * 1024 * 1024)
                    f.seek(scan_start)
                    tail_buf = f.read(sz - scan_start)
                    m_idx = tail_buf.find(b"MotionPhoto_Data")
                    if m_idx >= 0:
                        approx_off = scan_start + m_idx + len(b"MotionPhoto_Data")
                        off, vsize = _validate_mp4_at_approx(f, sz, approx_off)
                        if off > 0 and vsize > 0:
                            return off, vsize
    except OSError:
        return 0, 0

    return 0, 0


def is_apple_live_mov(
    mov_path: str,
    img_ext: str,
    img_mtime: float,
    vid_mtime: float,
    vid_size: int,
    probe_duration_fn: Callable[[str], float | None] | None = None,
) -> bool:
    """Identify whether a companion MOV/MP4 shares Live Photo identity with an image."""
    if vid_size <= 0 or vid_size > 35 * 1024 * 1024:
        return False
    vid_ext = os.path.splitext(mov_path)[1].lower()
    if vid_ext not in LIVE_VIDEO_EXTS:
        return False

    try:
        with open(mov_path, "rb") as f:
            head = f.read(min(vid_size, 65536))
            tail = b""
            if vid_size > 65536:
                tail_off = max(65536, vid_size - 131072)
                f.seek(tail_off)
                tail = f.read(vid_size - tail_off)
    except OSError:
        return False

    if (
        b"com.apple.quicktime.content.identifier" in head
        or b"com.apple.quicktime.content.identifier" in tail
        or b"com.apple.quicktime.still-image-time" in head
        or b"com.apple.quicktime.still-image-time" in tail
    ):
        return True

    # Validate QuickTime / MP4 structure before fallback heuristics
    has_ftyp = b"ftyp" in head[:64]
    has_moov = (b"moov" in head) or (b"moov" in tail)
    has_mdat = (b"mdat" in head) or (b"mdat" in tail)
    if not (has_ftyp and (has_moov or has_mdat)):
        return False

    img_ext_l = img_ext.lower()
    if img_ext_l in (".heic", ".heif") and vid_ext == ".mov" and vid_size <= 25 * 1024 * 1024:
        return True

    if img_ext_l in (".jpg", ".jpeg", ".heic", ".heif") and vid_size <= 15 * 1024 * 1024:
        if abs(float(img_mtime) - float(vid_mtime)) <= 120.0:
            if probe_duration_fn is not None:
                dur = probe_duration_fn(mov_path)
                if dur is None or not (0.2 <= float(dur) <= 6.5):
                    return False
                return True
            if vid_ext == ".mov":
                return True

    return False
