"""Runtime configuration, volume boundaries, and path safety helpers for Folio."""

import datetime
import fnmatch
import os
import posixpath
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

VERSION = "0.0.1"

HOST = os.environ.get("FOLIO_HOST", "0.0.0.0")
PORT = int(os.environ.get("FOLIO_PORT", "9096"))
DATA_DIR = os.environ.get("FOLIO_DATA_DIR", "/data")
THUMBS_DIR = os.path.join(DATA_DIR, "thumbs")
PREVIEWS_DIR = os.path.join(DATA_DIR, "previews")
MODELS_DIR = os.path.join(DATA_DIR, "models")
DB_PATH = os.path.join(DATA_DIR, "folio.db")
TZ_NAME = os.environ.get("FOLIO_TZ", "Asia/Shanghai")

AI_MODEL_ID = "siglip2-base-patch16-256"
AI_MODEL_REPO = "onnx-community/siglip2-base-patch16-256-ONNX"
AI_MODEL_FILES = {
    "tokenizer": ("tokenizer.model", "tokenizer.model"),
    "vision": ("onnx/vision_model_int8.onnx", "vision_model_int8.onnx"),
    "text": ("onnx/text_model_int8.onnx", "text_model_int8.onnx"),
}

FACE_MODEL_ID = "buffalo_sc"
FACE_MODEL_REPO = "deepghs/insightface"
FACE_MODEL_FILES = {
    "det": ("buffalo_s/det_500m.onnx", "det_500m.onnx"),
    "rec": ("buffalo_s/w600k_mbf.onnx", "w600k_mbf.onnx"),
}

AUTH_ENABLED_ENV = os.environ.get("FOLIO_AUTH_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
SESSION_COOKIE_NAME = "folio_session"
SESSION_TTL_SECONDS = 30 * 86400

DEFAULT_ALLOWED_ROOTS = ["/media"]


def get_volume_labels() -> dict[str, str]:
    raw = os.environ.get("FOLIO_VOLUME_LABELS", "").strip()
    out: dict[str, str] = {}
    if not raw:
        return out
    for part in raw.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        kn = norm_abs_path(k)
        if kn and v.strip():
            out[kn] = v.strip()
    return out


DEFAULT_LIBRARY = os.environ.get("FOLIO_DEFAULT_LIBRARY", "").rstrip("/")

TRASH_DIR_NAME = ".folio_trash"
TRASH_RETENTION_DAYS = 30

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".heic", ".heif"}
BROWSER_INCOMPATIBLE_IMAGE_EXTS = {".heic", ".heif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v", ".mts", ".avi", ".mkv"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS
BROWSER_NATIVE_VIDEO_EXTS = {".mp4", ".webm", ".m4v", ".mov"}
IGNORE_NAMES = {"@eaDir", "#recycle", ".DS_Store", "Thumbs.db", ".cache", ".trash", TRASH_DIR_NAME}

_DIGIT_RE = re.compile(r"\d+")


def get_tz() -> datetime.tzinfo:
    try:
        return ZoneInfo(TZ_NAME)
    except (ZoneInfoNotFoundError, KeyError, Exception):
        return datetime.timezone(datetime.timedelta(hours=8))


def now_iso() -> str:
    return datetime.datetime.now(tz=get_tz()).strftime("%Y-%m-%d %H:%M:%S")


def format_day_key(ts: float) -> str:
    try:
        dt = datetime.datetime.fromtimestamp(float(ts), tz=get_tz())
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return "1970-01-01"


def natural_sort_key(name: str) -> str:
    """True natural sort key for SQLite TEXT columns:
    - NFKC + casefold normalization (handles full-width digits).
    - Separates media file stem from extension with NUL so '10.jpg' < '10.1.jpg' and '1.jpg' < '1 (1).jpg'.
    - Length-prefixes every digit run after stripping leading zeros so numbers of ANY length
      (including >12-digit timestamps + suffix 1, 2, ..., 10, 12, 13) always sort numerically.
    """
    raw = unicodedata.normalize("NFKC", name or "").casefold()
    stem, ext = posixpath.splitext(raw)
    if ext not in MEDIA_EXTS:
        stem, ext = raw, ""

    def _enc_num(m: re.Match[str]) -> str:
        stripped = m.group(0).lstrip("0") or "0"
        return f"\x01{len(stripped):04d}{stripped}"

    encoded_stem = _DIGIT_RE.sub(_enc_num, stem)
    return f"{encoded_stem}\x00{ext}\x00{raw}"


def norm_abs_path(path: str | None) -> str:
    """Normalize a POSIX-style path, collapsing slashes and rejecting traversal/NUL."""
    if not path:
        return ""
    cleaned = str(path).replace("\\", "/").strip()
    if not cleaned:
        return ""
    if "\x00" in cleaned:
        raise ValueError("Invalid NUL byte in path")
    parts = [p for p in cleaned.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError("Path traversal is not allowed")
    norm = posixpath.normpath(cleaned)
    if norm == ".":
        return ""
    return norm if norm == "/" else norm.rstrip("/")


def get_allowed_roots() -> list[str]:
    raw = os.environ.get("FOLIO_ALLOWED_ROOTS", "").strip()
    items = [x.strip() for x in raw.split(",") if x.strip()] if raw else list(DEFAULT_ALLOWED_ROOTS)
    cleaned: list[str] = []
    for item in items:
        norm = norm_abs_path(item)
        if norm and norm not in cleaned:
            cleaned.append(norm)
    return cleaned


ALLOWED_ROOTS = get_allowed_roots()
VOLUME_LABELS = get_volume_labels()


def is_within(path: str, root: str) -> bool:
    """Return True if path equals root or sits strictly inside root."""
    if not path or not root:
        return False
    p = norm_abs_path(path)
    r = norm_abs_path(root)
    if not p or not r:
        return False
    if r == "/":
        return p.startswith("/")
    return p == r or p.startswith(r + "/")


def assert_within_allowed_roots(path: str, allowed_roots: list[str] | None = None) -> str:
    """Resolve symlinks and verify path stays within configured media roots."""
    roots = allowed_roots if allowed_roots is not None else ALLOWED_ROOTS
    norm = norm_abs_path(path)
    if not norm or not norm.startswith("/"):
        raise ValueError("Path must be absolute")
    resolved = os.path.realpath(norm).replace("\\", "/")
    resolved = resolved if resolved == "/" else resolved.rstrip("/")
    real_roots = [os.path.realpath(r).replace("\\", "/").rstrip("/") for r in roots]
    for r in real_roots:
        if is_within(resolved, r):
            return resolved
    raise ValueError(f"Path outside allowed NAS roots: {path}")


def safe_media_path(path: str, allowed_roots: list[str] | None = None) -> str:
    """Alias for verifying canonical media paths within configured NAS roots."""
    return assert_within_allowed_roots(path, allowed_roots=allowed_roots)


def volume_root_for(path: str, allowed_roots: list[str] | None = None) -> str:
    """Return the owning allowed volume root for a path (longest match wins)."""
    roots = allowed_roots if allowed_roots is not None else ALLOWED_ROOTS
    norm = norm_abs_path(path)
    best = ""
    for r in roots:
        rn = norm_abs_path(r)
        if is_within(norm, rn) and len(rn) > len(best):
            best = rn
    if not best:
        raise ValueError(f"No owning NAS volume for path: {path}")
    return best


def validate_single_name(name: str | None) -> str:
    """Validate a file or folder single-segment basename (no slashes or control chars)."""
    s = (name or "").strip()
    if not s or s in (".", ".."):
        raise ValueError("名称不能为空或为 '.' / '..'")
    if "/" in s or "\\" in s or "\x00" in s:
        raise ValueError("名称不能包含斜杠或非法字符")
    if any(ord(ch) < 32 for ch in s):
        raise ValueError("名称包含控制字符")
    if s in IGNORE_NAMES:
        raise ValueError("该名称为系统保留名称")
    return s


def parent_of(path: str) -> str:
    norm = norm_abs_path(path)
    if not norm or "/" not in norm:
        return ""
    p = norm.rsplit("/", 1)[0]
    return p if p else "/"


def like_prefix_bounds(scope_path: str) -> tuple[str, str]:
    """Return escaped LIKE pattern and ESCAPE char for 'scope_path/%'."""
    escaped = scope_path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}/%", "\\"


def parse_ignore_patterns(raw: str | None) -> list[str]:
    """Parse comma/newline-separated ignore patterns, dropping blanks and # comments."""
    if not raw:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in str(raw).replace("\r\n", "\n").split("\n"):
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith("#"):
            continue
        for token in stripped_line.split(","):
            pat = token.strip().replace("\\", "/").strip("/")
            if not pat or pat.startswith("#"):
                continue
            if pat not in seen:
                seen.add(pat)
                out.append(pat)
    return out


def match_ignore_pattern(name: str, rel_from_lib: str, patterns: list[str]) -> bool:
    """Return True if basename or relative path matches any ignore pattern (case-insensitive)."""
    if not patterns:
        return False
    name_cf = (name or "").casefold()
    rel_norm = (rel_from_lib or "").replace("\\", "/").strip("/")
    rel_cf = rel_norm.casefold()
    for pat in patterns:
        pat_cf = pat.casefold()
        if "/" in pat_cf:
            if rel_cf and (
                fnmatch.fnmatch(rel_cf, pat_cf)
                or rel_cf == pat_cf
                or rel_cf.startswith(pat_cf + "/")
            ):
                return True
        else:
            if name_cf and fnmatch.fnmatch(name_cf, pat_cf):
                return True
    return False
