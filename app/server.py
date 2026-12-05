"""Starlette ASGI HTTP server & v2.0 API + streaming endpoints for Folio."""

import asyncio
from contextlib import asynccontextmanager
import json
import mimetypes
import os
import re
import struct
import tempfile
import threading
import time
from typing import Any
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
import uvicorn

from . import config as app_config
from . import fileops
from .ai import AIEngine
from .auth import AuthManager
from .config import (
    BROWSER_INCOMPATIBLE_IMAGE_EXTS,
    BROWSER_NATIVE_VIDEO_EXTS,
    HOST,
    PORT,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    TRASH_RETENTION_DAYS,
    VERSION,
    assert_within_allowed_roots,
    is_within,
    norm_abs_path,
    parse_ignore_patterns,
    volume_root_for,
)
from .db import FolioDB
from .faces import FaceEngine
from .geo import extract_media_gps, reverse_geocode_offline
from .scanner import Scanner
from .tasks import TaskManager
from .thumbs import ThumbEngine, extract_exif_and_media_info, make_cache_key
from .watcher import DirWatcher

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
INDEX_HTML = os.path.join(STATIC_DIR, "index.html")
FAVICON_SVG = os.path.join(STATIC_DIR, "favicon.svg")

BROKEN_PLACEHOLDER_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 400">'
    b'<rect width="320" height="400" fill="#F1F3F5"/>'
    b'<rect x="24" y="24" width="272" height="352" rx="6" fill="none" stroke="#D5DAE1" stroke-width="2"/>'
    b'<path d="M120 175h80v55h-80z" fill="none" stroke="#9AA3AF" stroke-width="3"/>'
    b'<circle cx="144" cy="194" r="7" fill="#9AA3AF"/>'
    b'<path d="M126 224l24-22 18 15 12-10 14 17" fill="none" stroke="#9AA3AF" stroke-width="3" stroke-linecap="round"/>'
    b'</svg>'
)

THUMB_BATCH_MAGIC = b"FTHB\x01\x00\x00\x00"
THUMB_BATCH_FRAME_STRUCT = struct.Struct(">IBBHI")


def _pack_thumb_frame(media_id: int, data: bytes | None, mime: str, cache_hit: bool) -> bytes:
    if not data:
        return THUMB_BATCH_FRAME_STRUCT.pack(media_id, 2, 0, 0, 0)
    status = 1 if mime == "image/jpeg" else 0
    return THUMB_BATCH_FRAME_STRUCT.pack(media_id, status, 1 if cache_hit else 0, 0, len(data)) + data

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
_VIDEO_MIMES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mts": "video/mp2t",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
}


def _err_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, PermissionError):
        return JSONResponse({"error": str(exc)}, status_code=403)
    if isinstance(exc, FileNotFoundError):
        return JSONResponse({"error": str(exc)}, status_code=404)
    if isinstance(exc, FileExistsError):
        return JSONResponse({"error": str(exc)}, status_code=409)
    if isinstance(exc, ValueError):
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"error": str(exc)}, status_code=500)


def _build_breadcrumbs(db: FolioDB, norm_path: str) -> list[dict[str, str]]:
    crumbs = [{"name": "全部图库", "path": ""}]
    if not norm_path:
        return crumbs
    lib = db.find_library_for_path(norm_path, only_enabled=False)
    if not lib:
        return crumbs
    lib_root = lib["root_path"]
    crumbs.append({"name": lib["name"], "path": lib_root})
    if norm_path == lib_root:
        return crumbs
    rel_tail = norm_path[len(lib_root):].strip("/")
    acc = lib_root
    for part in rel_tail.split("/"):
        if not part:
            continue
        acc = f"{acc}/{part}"
        crumbs.append({"name": part, "path": acc})
    return crumbs


def _path_segments_for_media(row: dict[str, Any]) -> list[dict[str, str]]:
    lib_root = row.get("lib_root") or ""
    lib_name = row.get("lib_name") or (os.path.basename(lib_root) if lib_root else "图库")
    dir_path = row.get("dir_path") or ""
    if not lib_root or not is_within(dir_path, lib_root):
        return [{"name": dir_path or "/", "path": dir_path}]
    segs = [{"name": lib_name, "path": lib_root}]
    tail = dir_path[len(lib_root):].strip("/")
    acc = lib_root
    for part in tail.split("/"):
        if not part:
            continue
        acc = f"{acc}/{part}"
        segs.append({"name": part, "path": acc})
    return segs


def _needs_transcode(media_row: dict[str, Any]) -> bool:
    # Keep .mp4 / .mov / .m4v / .webm native first so Chrome HDR / RTX Video HDR triggers natively!
    if media_row["kind"] != "video":
        return False
    ext = (media_row.get("ext") or "").lower()
    return ext not in BROWSER_NATIVE_VIDEO_EXTS


def _serialize_media(row: dict[str, Any]) -> dict[str, Any]:
    mid = int(row["id"])
    ext = (row["ext"] or "").lower()
    live_type = str(row.get("live_type") or "")
    is_live = bool(live_type)
    needs_browser_convert = row["kind"] == "image" and ext in BROWSER_INCOMPATIBLE_IMAGE_EXTS
    item = {
        "id": mid,
        "library_id": int(row["library_id"]),
        "rel_path": row["rel_path"],
        "dir_path": row["dir_path"],
        "name": row["name"],
        "ext": row["ext"],
        "kind": row["kind"],
        "size": int(row["size"]),
        "mtime": float(row["mtime"]),
        "day_key": row.get("day_key") or "",
        "width": row.get("width"),
        "height": row.get("height"),
        "duration": row.get("duration"),
        "codec": row.get("codec"),
        "is_favorite": bool(row.get("is_favorite")),
        "writable": bool(row.get("lib_writable")),
        "is_live": is_live,
        "live_type": live_type,
        "needs_browser_convert": needs_browser_convert,
        "gps_lat": row.get("gps_lat"),
        "gps_lon": row.get("gps_lon"),
        "location_name": str(row.get("location_name") or ""),
        "path_segments": _path_segments_for_media(row),
        "thumb_sm": f"/api/thumb/{mid}?size=sm",
        "thumb_md": f"/api/thumb/{mid}?size=md",
        "thumb_lg": f"/api/thumb/{mid}?size=lg",
        "raw_url": f"/api/raw/{mid}",
        "prefer_transcode": _needs_transcode(row),
    }
    if is_live:
        item["live_video_url"] = f"/api/live/{mid}"
        item["live_transcode_url"] = f"/api/live/{mid}?transcode=1"
    if row["kind"] == "video":
        item["preview_url"] = f"/api/preview/{mid}.webp"
        item["transcode_url"] = f"/api/transcode/{mid}"
    if row.get("ai_score") is not None:
        item["ai_score"] = round(float(row["ai_score"]), 4)
    return item


def _serialize_dir(row: dict[str, Any]) -> dict[str, Any]:
    covers = []
    for c in row.get("covers") or []:
        cid = int(c["id"])
        covers.append({
            "id": cid,
            "kind": c["kind"],
            "name": c["name"],
            "width": c.get("width"),
            "height": c.get("height"),
            "duration": c.get("duration"),
            "thumb_sm": f"/api/thumb/{cid}?size=sm",
            "thumb_md": f"/api/thumb/{cid}?size=md",
        })
    return {
        "path": row["path"],
        "library_id": int(row.get("library_id") or 0),
        "lib_name": row.get("lib_name") or "",
        "lib_root": row.get("lib_root") or "",
        "writable": bool(row.get("writable")),
        "parent_path": row["parent_path"],
        "name": row["name"],
        "depth": int(row["depth"]),
        "mtime": float(row["mtime"]),
        "latest_mtime": float(row["latest_mtime"]),
        "direct_images": int(row["direct_images"]),
        "direct_videos": int(row["direct_videos"]),
        "total_images": int(row["total_images"]),
        "total_videos": int(row["total_videos"]),
        "total_bytes": int(row["total_bytes"]),
        "direct_subdirs": int(row["direct_subdirs"]),
        "custom_cover_id": row.get("custom_cover_id"),
        "is_favorite": bool(row.get("is_favorite")),
        "covers": covers,
    }


def _serialize_album(row: dict[str, Any]) -> dict[str, Any]:
    cov = row.get("cover")
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "description": row.get("description") or "",
        "cover_media_id": row.get("cover_media_id"),
        "item_count": int(row.get("item_count") or 0),
        "source_count": int(row.get("source_count") or 0),
        "created_at": float(row.get("created_at") or 0),
        "updated_at": float(row.get("updated_at") or 0),
        "cover": (
            {
                "id": int(cov["id"]),
                "kind": cov["kind"],
                "name": cov["name"],
                "thumb_sm": f"/api/thumb/{cov['id']}?size=sm",
            }
            if cov
            else None
        ),
    }


def _serialize_album_source(src: dict[str, Any]) -> dict[str, Any]:
    cid = src.get("cover_media_id")
    return {
        "source_id": int(src["source_id"]) if src.get("source_id") is not None else None,
        "kind": src.get("kind") or "derived",
        "dir_path": src.get("dir_path") or "",
        "name": src.get("name") or "",
        "recursive": bool(src.get("recursive")),
        "album_count": int(src.get("album_count") or 0),
        "dir_total": int(src.get("dir_total") or 0),
        "new_available": int(src.get("new_available") or 0),
        "subdir_count": int(src.get("subdir_count") or 0),
        "exists": bool(src.get("exists")),
        "added_at": float(src.get("added_at") or 0.0),
        "cover_thumb": f"/api/thumb/{int(cid)}?size=sm" if cid else None,
    }


def create_app(
    db: FolioDB | None = None,
    scanner: Scanner | None = None,
    thumbs: ThumbEngine | None = None,
    tasks: TaskManager | None = None,
    ai: AIEngine | None = None,
    faces: FaceEngine | None = None,
    auth: AuthManager | None = None,
    watcher: DirWatcher | None = None,
    auto_scan: bool = True,
) -> Starlette:
    db_inst = db or FolioDB()
    scanner_inst = scanner or Scanner(db_inst)
    thumbs_inst = thumbs or ThumbEngine(db_inst)
    ai_inst = ai or AIEngine(db_inst, thumbs_inst)
    faces_inst = faces or FaceEngine(db_inst, thumbs_inst)
    auth_inst = auth or AuthManager(db_inst)
    tasks_inst = tasks or TaskManager(db_inst, scanner_inst, thumbs_inst, ai=ai_inst, faces=faces_inst)
    if getattr(tasks_inst, "faces", None) is None:
        tasks_inst.faces = faces_inst
    watcher_inst = watcher or DirWatcher(db_inst, tasks_inst)

    def _req_user(request: Request) -> dict[str, Any] | None:
        return getattr(request.state, "user", None)

    def _allowed_lib_ids(request: Request) -> set[int] | None:
        if not auth_inst.is_auth_enabled():
            return None
        return auth_inst.allowed_library_ids(_req_user(request))

    def _lib_by_id(lib_id: int) -> dict[str, Any] | None:
        for lb in db_inst.list_libraries(only_enabled=False):
            if int(lb["id"]) == int(lib_id):
                return lb
        return None

    def _can_read_media(request: Request, row: dict[str, Any] | None) -> bool:
        if not row:
            return False
        allowed = _allowed_lib_ids(request)
        if allowed is None:
            return True
        return int(row.get("library_id") or 0) in allowed

    def _can_write_lib_id(request: Request, lib_id: int) -> bool:
        lib = _lib_by_id(lib_id)
        if not auth_inst.is_auth_enabled():
            return bool(lib and lib.get("writable"))
        return auth_inst.can_write_library(_req_user(request), lib)

    def _require_admin(request: Request) -> JSONResponse | None:
        if not auth_inst.is_auth_enabled():
            return None
        u = _req_user(request)
        if not u or u.get("role") != "admin":
            return JSONResponse({"error": "需要管理员权限"}, status_code=403)
        return None

    def _fav_sets(request: Request) -> tuple[set[str], set[int]] | tuple[None, None]:
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u:
            return db_inst.get_user_fav_sets(int(u["id"]))
        return None, None

    def _s_media(request: Request, row: dict[str, Any], fav_media: set[int] | None = None) -> dict[str, Any]:
        item = _serialize_media(row)
        if auth_inst.is_auth_enabled():
            u = _req_user(request)
            if fav_media is not None:
                item["is_favorite"] = int(row["id"]) in fav_media
            elif u:
                _, fm = db_inst.get_user_fav_sets(int(u["id"]))
                item["is_favorite"] = int(row["id"]) in fm
            item["writable"] = _can_write_lib_id(request, int(row["library_id"]))
        return item

    def _s_dir(request: Request, row: dict[str, Any], fav_dirs: set[str] | None = None) -> dict[str, Any]:
        item = _serialize_dir(row)
        if auth_inst.is_auth_enabled():
            u = _req_user(request)
            if fav_dirs is not None:
                item["is_favorite"] = row["path"] in fav_dirs
            elif u:
                fd, _ = db_inst.get_user_fav_sets(int(u["id"]))
                item["is_favorite"] = row["path"] in fd
            lid = int(row.get("library_id") or 0)
            if lid > 0:
                item["writable"] = _can_write_lib_id(request, lid)
        return item

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        try:
            fileops.purge_expired_trash(db_inst)
        except Exception:
            pass
        if auto_scan:
            threading.Thread(target=thumbs_inst.cleanup_legacy_disk_lg, name="folio-lg-clean", daemon=True).start()
        tasks_inst.start()
        if auto_scan:
            watcher_inst.start()
            st = db_inst.get_stats()
            if (st["total_images"] + st["total_videos"]) == 0:
                tasks_inst.enqueue("scan", scope_path="", title="首次全库初始化扫描", trigger_pipeline=True)
            else:
                thumbs_inst.start_background_cover_warmup()
        try:
            yield
        finally:
            if watcher is None:
                watcher_inst.stop()
            if tasks is None:
                tasks_inst.shutdown()
            if thumbs is None:
                thumbs_inst.shutdown()
            if db is None:
                db_inst.close_all()

    async def api_health(request: Request) -> JSONResponse:
        user = _req_user(request)
        auth_payload = auth_inst.status_payload(user)
        if auth_inst.is_auth_enabled() and user is None:
            return JSONResponse({
                "status": "ok",
                "version": VERSION,
                "auth": auth_payload,
            })
        allowed = _allowed_lib_ids(request)
        ui_enabled = db_inst.get_ui_state_enabled()
        ui_data: dict[str, Any] = {}
        if ui_enabled:
            if auth_inst.is_auth_enabled() and user:
                raw_u = db_inst.get_kv(f"ui_state_u{int(user['id'])}")
                try:
                    ui_data = json.loads(raw_u) if raw_u else {}
                except Exception:
                    ui_data = {}
            else:
                ui_data = db_inst.get_ui_state()
        return JSONResponse({
            "status": "ok",
            "version": VERSION,
            "auth": auth_payload,
            "allowed_roots": app_config.ALLOWED_ROOTS,
            "stats": db_inst.get_stats(allowed_lib_ids=allowed),
            "scan": scanner_inst.status(),
            "warmup": thumbs_inst.warmup_status(),
            "tasks": tasks_inst.summary(),
            "watcher": watcher_inst.status(),
            "ai": ai_inst.summary(),
            "faces": faces_inst.summary(),
            "ui_state_enabled": ui_enabled,
            "ui_state": ui_data,
            "cache": {
                "db_bytes": db_inst.get_db_bytes(),
                "fts_enabled": db_inst.fts_enabled,
                **thumbs_inst.cache_stats(),
            },
        })

    async def api_ui_state_get(request: Request) -> JSONResponse:
        enabled = db_inst.get_ui_state_enabled()
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u:
            raw_u = db_inst.get_kv(f"ui_state_u{int(u['id'])}")
            try:
                data = json.loads(raw_u) if raw_u else {}
            except Exception:
                data = {}
            return JSONResponse({"enabled": enabled, "ui_state": data if isinstance(data, dict) else {}})
        return JSONResponse({"enabled": enabled, "ui_state": db_inst.get_ui_state()})

    async def api_ui_state_save(request: Request) -> JSONResponse:
        raw = await request.body()
        if not raw or not raw.strip():
            body: Any = {}
        else:
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                return JSONResponse({"error": "无效的 JSON 请求体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "ui_state 必须是 JSON 对象"}, status_code=400)
        enabled = db_inst.get_ui_state_enabled()
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u:
            if not enabled and body:
                return JSONResponse({"enabled": False, "saved": False, "ui_state": {}})
            db_inst.set_kv(f"ui_state_u{int(u['id'])}", json.dumps(body, ensure_ascii=False, separators=(",", ":")))
            return JSONResponse({"enabled": enabled, "saved": True, "ui_state": body})
        if not enabled and body:
            return JSONResponse({"enabled": False, "saved": False, "ui_state": db_inst.get_ui_state()})
        try:
            saved = db_inst.save_ui_state(body)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse({"enabled": enabled, "saved": True, "ui_state": saved})

    async def api_ui_state_settings_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        enabled = db_inst.set_ui_state_enabled(bool(body.get("enabled", True)))
        return JSONResponse({"enabled": enabled, "ui_state": db_inst.get_ui_state() if enabled else {}})

    async def api_ui_state_delete(request: Request) -> JSONResponse:
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u:
            db_inst.set_kv(f"ui_state_u{int(u['id'])}", "{}")
            return JSONResponse({"enabled": db_inst.get_ui_state_enabled(), "ui_state": {}})
        db_inst.reset_ui_state()
        return JSONResponse({"enabled": db_inst.get_ui_state_enabled(), "ui_state": {}})

    # --- Timeline (图库) ---
    async def api_timeline(request: Request) -> JSONResponse:
        thumbs_inst.note_foreground_activity()
        kind = request.query_params.get("media_kind", "all")
        day = request.query_params.get("day") or None
        month = request.query_params.get("month") or None
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "120"))
        except ValueError:
            page, page_size = 1, 120
        allowed = _allowed_lib_ids(request)
        items, total = db_inst.list_timeline(kind=kind, day=day, month=month, page=page, page_size=page_size, allowed_lib_ids=allowed)
        _, fav_m = _fav_sets(request)
        return JSONResponse({
            "media": [_s_media(request, m, fav_m) for m in items],
            "day": day,
            "month": month,
            "pagination": {
                "page": max(1, page),
                "page_size": max(1, min(500, page_size)),
                "total": total,
                "has_more": max(1, page) * max(1, min(500, page_size)) < total,
            },
        })

    async def api_timeline_months(request: Request) -> JSONResponse:
        kind = request.query_params.get("media_kind", "all")
        allowed = _allowed_lib_ids(request)
        return JSONResponse({"months": db_inst.list_timeline_months(kind=kind, allowed_lib_ids=allowed)})

    # --- Tree & Browse (文件夹) ---
    async def api_tree(request: Request) -> JSONResponse:
        try:
            parent = norm_abs_path(request.query_params.get("parent", ""))
        except ValueError as exc:
            return _err_response(exc)
        sort = request.query_params.get("sort", "name")
        order = request.query_params.get("order", "asc")
        allowed = _allowed_lib_ids(request)
        children = db_inst.get_tree_children(parent, sort=sort, order=order, allowed_lib_ids=allowed)
        fav_d, _ = _fav_sets(request)
        return JSONResponse({
            "parent": parent,
            "sort": sort,
            "order": order,
            "children": [
                {
                    "path": ch["path"],
                    "library_id": int(ch["library_id"]),
                    "parent_path": ch["parent_path"],
                    "name": ch["name"],
                    "depth": int(ch["depth"]),
                    "total_images": int(ch["total_images"]),
                    "total_videos": int(ch["total_videos"]),
                    "total_bytes": int(ch["total_bytes"] or 0),
                    "latest_mtime": float(ch["latest_mtime"] or 0.0),
                    "direct_subdirs": int(ch["direct_subdirs"]),
                    "is_favorite": (ch["path"] in fav_d) if fav_d is not None else bool(ch["is_favorite"]),
                }
                for ch in children
            ],
        })

    async def api_browse(request: Request) -> JSONResponse:
        thumbs_inst.note_foreground_activity()
        try:
            rel_path = norm_abs_path(request.query_params.get("path", ""))
        except ValueError as exc:
            return _err_response(exc)

        sort = request.query_params.get("sort", "name")
        order = request.query_params.get("order", "asc")
        media_kind = request.query_params.get("media_kind", "all")
        try:
            page = max(1, int(request.query_params.get("page", "1")))
            page_size = max(1, min(500, int(request.query_params.get("page_size", "120"))))
        except ValueError:
            page, page_size = 1, 120

        locate_raw = request.query_params.get("locate_id", "").strip()
        try:
            locate_id = int(locate_raw) if locate_raw else None
        except ValueError:
            locate_id = None

        allowed = _allowed_lib_ids(request)
        fav_d, fav_m = _fav_sets(request)
        cur_dir = db_inst.get_directory(rel_path) if rel_path else None
        if cur_dir is None and rel_path != "":
            return JSONResponse({"error": "目录不存在或尚未索引"}, status_code=404)
        if cur_dir is not None and allowed is not None and int(cur_dir["library_id"]) not in allowed:
            return JSONResponse({"error": "无权访问该图库目录"}, status_code=403)

        subdirs = db_inst.list_subdirs(rel_path, sort=sort, order=order, allowed_lib_ids=allowed)
        located_idx: int | None = None
        eff_page = page
        if rel_path == "":
            media_items, total_media = [], 0
            siblings_payload: dict[str, Any] = {
                "prev": None,
                "next": None,
                "prev_cross_level": False,
                "next_cross_level": False,
                "index": 0,
                "total": 0,
            }
            stats = db_inst.get_stats(allowed_lib_ids=allowed)
            root_payload = {
                "path": "",
                "library_id": 0,
                "lib_name": "全部图库",
                "lib_root": "",
                "writable": False,
                "parent_path": "",
                "name": "全部图库",
                "depth": 0,
                "mtime": 0.0,
                "latest_mtime": max((d["latest_mtime"] for d in subdirs), default=0.0),
                "direct_images": 0,
                "direct_videos": 0,
                "total_images": stats["total_images"],
                "total_videos": stats["total_videos"],
                "total_bytes": stats["total_bytes"],
                "direct_subdirs": len(subdirs),
                "custom_cover_id": None,
                "is_favorite": False,
                "covers": [],
            }
            has_more = False
        else:
            if locate_id is not None:
                located_idx = db_inst.locate_media_index(rel_path, locate_id, kind=media_kind, sort=sort, order=order)
            if located_idx is not None:
                eff_page = (located_idx // page_size) + 1
                need_limit = min(3600, eff_page * page_size)
                media_items, total_media = db_inst.list_media(
                    rel_path,
                    kind=media_kind,
                    sort=sort,
                    order=order,
                    page=1,
                    page_size=page_size,
                    limit_override=need_limit,
                )
                eff_page = max(1, (len(media_items) + page_size - 1) // page_size)
                has_more = len(media_items) < total_media
                if media_items:
                    radial_ids: list[int] = []
                    if 0 <= located_idx < len(media_items):
                        radial_ids.append(int(media_items[located_idx]["id"]))
                        for d_step in range(1, 17):
                            if located_idx - d_step >= 0:
                                radial_ids.append(int(media_items[located_idx - d_step]["id"]))
                            if located_idx + d_step < len(media_items):
                                radial_ids.append(int(media_items[located_idx + d_step]["id"]))
                    else:
                        radial_ids = [int(m["id"]) for m in media_items[:120]]
                    thumbs_inst.prioritize_media_ids(radial_ids)
            else:
                media_items, total_media = db_inst.list_media(
                    rel_path, kind=media_kind, sort=sort, order=order, page=page, page_size=page_size
                )
                has_more = eff_page * page_size < total_media
                if media_items:
                    thumbs_inst.prioritize_media_ids([int(m["id"]) for m in media_items[:120]])
            root_payload = _s_dir(request, cur_dir, fav_d)  # type: ignore[arg-type]
            sib = db_inst.get_sibling_neighbors(cur_dir, sort=sort, order=order, allowed_lib_ids=allowed)  # type: ignore[arg-type]
            siblings_payload = {
                "prev": _s_dir(request, sib["prev"], fav_d) if sib["prev"] else None,
                "next": _s_dir(request, sib["next"], fav_d) if sib["next"] else None,
                "prev_cross_level": bool(sib.get("prev_cross_level")),
                "next_cross_level": bool(sib.get("next_cross_level")),
                "index": sib["index"],
                "total": sib["total"],
            }

        return JSONResponse({
            "directory": root_payload,
            "breadcrumbs": _build_breadcrumbs(db_inst, rel_path),
            "siblings": siblings_payload,
            "subdirs": [_s_dir(request, d, fav_d) for d in subdirs],
            "media": [_s_media(request, m, fav_m) for m in media_items],
            "located_index": located_idx,
            "pagination": {
                "page": eff_page,
                "page_size": page_size,
                "total": total_media,
                "has_more": has_more,
            },
        })

    async def api_discover(request: Request) -> JSONResponse:
        mode = request.query_params.get("mode", "recent")
        try:
            limit = int(request.query_params.get("limit", "24"))
            offset = int(request.query_params.get("offset", "0"))
        except ValueError:
            limit, offset = 24, 0
        try:
            scope = norm_abs_path(request.query_params.get("scope", ""))
        except ValueError:
            scope = ""

        allowed = _allowed_lib_ids(request)
        fav_d, fav_m = _fav_sets(request)
        u = _req_user(request)
        uid = int(u["id"]) if (auth_inst.is_auth_enabled() and u) else None

        if mode == "random":
            dirs = db_inst.discover_random(limit=limit, scope=scope, allowed_lib_ids=allowed)
            return JSONResponse({"mode": "random", "dirs": [_s_dir(request, d, fav_d) for d in dirs], "total": len(dirs)})
        if mode == "favorites":
            favs = db_inst.discover_favorites(allowed_lib_ids=allowed, user_id=uid)
            return JSONResponse({
                "mode": "favorites",
                "dirs": [_s_dir(request, d, fav_d) for d in favs["dirs"]],
                "media": [_s_media(request, m, fav_m) for m in favs["media"]],
            })
        dirs, total = db_inst.discover_recent(limit=limit, offset=offset, allowed_lib_ids=allowed)
        return JSONResponse({
            "mode": "recent",
            "dirs": [_s_dir(request, d, fav_d) for d in dirs],
            "total": total,
            "has_more": offset + len(dirs) < total,
        })

    async def api_random_album(request: Request) -> JSONResponse:
        try:
            scope = norm_abs_path(request.query_params.get("scope", ""))
        except ValueError:
            scope = ""
        try:
            exclude = norm_abs_path(request.query_params.get("exclude", ""))
        except ValueError:
            exclude = ""
        picks = db_inst.discover_random(limit=1, scope=scope, exclude=exclude, allowed_lib_ids=_allowed_lib_ids(request))
        if not picks:
            return JSONResponse({"error": "暂无可用图集"}, status_code=404)
        return JSONResponse({"directory": _s_dir(request, picks[0])})

    async def api_search(request: Request) -> JSONResponse:
        q = request.query_params.get("q", "").strip()
        try:
            limit = int(request.query_params.get("limit", "30"))
        except ValueError:
            limit = 30
        allowed = _allowed_lib_ids(request)
        fav_d, fav_m = _fav_sets(request)
        res = db_inst.search(q, limit=limit, allowed_lib_ids=allowed)
        return JSONResponse({
            "query": q,
            "dirs": [_s_dir(request, d, fav_d) for d in res["dirs"]],
            "media": [_s_media(request, m, fav_m) for m in res["media"]],
        })

    # --- Host Directory Picker & Library Settings ---
    async def api_fs_dirs(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            p = request.query_params.get("path", "")
            return JSONResponse(fileops.list_host_dirs(db_inst, p))
        except Exception as exc:
            return _err_response(exc)

    def _enrich_library(lib: dict[str, Any]) -> dict[str, Any]:
        lib["writable"] = bool(lib["writable"])
        lib["enabled"] = bool(lib["enabled"])
        raw_ign = str(lib.get("ignore_patterns") or "")
        lib["ignore_patterns"] = raw_ign
        lib["ignore_count"] = len(parse_ignore_patterns(raw_ign))
        try:
            vr = volume_root_for(lib["root_path"], allowed_roots=app_config.ALLOWED_ROOTS)
            lib["volume_label"] = app_config.VOLUME_LABELS.get(vr) or os.path.basename(vr) or vr
        except ValueError:
            lib["volume_label"] = ""
        def_lib = norm_abs_path(app_config.DEFAULT_LIBRARY) if app_config.DEFAULT_LIBRARY else ""
        lib["is_default"] = bool(def_lib and lib["root_path"] == def_lib)
        return lib

    async def api_libraries_list(request: Request) -> JSONResponse:
        u = _req_user(request)
        allowed = None
        if auth_inst.is_auth_enabled() and u and u.get("role") != "admin":
            allowed = auth_inst.allowed_library_ids(u)
        libs = [_enrich_library(l) for l in db_inst.list_libraries(only_enabled=False, allowed_lib_ids=allowed)]
        return JSONResponse({"libraries": libs})

    async def api_libraries_add(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            raw_path = body.get("path", "")
            resolved = assert_within_allowed_roots(raw_path, allowed_roots=app_config.ALLOWED_ROOTS)
            if not os.path.isdir(resolved):
                raise FileNotFoundError(f"目录不存在：{resolved}")
            writable = bool(body.get("writable", True))
            ignore_patterns = str(body.get("ignore_patterns") or "")
            lib = db_inst.add_library(resolved, name=body.get("name"), writable=writable, ignore_patterns=ignore_patterns)
            lib = _enrich_library(lib)
            watcher_inst.reload_libraries()
            tasks_inst.enqueue(
                "scan",
                scope_path=lib["root_path"],
                title=f"新图库首次扫描 ({lib['name']})",
                trigger_pipeline=True,
                priority=400,
                preempt=True,
            )
            return JSONResponse({"library": lib})
        except Exception as exc:
            return _err_response(exc)

    async def api_libraries_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            lib_id = int(request.path_params["lib_id"])
            body = await request.json()
            updated = db_inst.update_library(
                lib_id,
                name=body.get("name"),
                writable=body.get("writable"),
                enabled=body.get("enabled"),
                ignore_patterns=body.get("ignore_patterns") if "ignore_patterns" in body else None,
            )
            if not updated:
                return JSONResponse({"error": "图库不存在"}, status_code=404)
            updated = _enrich_library(updated)
            watcher_inst.reload_libraries()
            if body.get("enabled") is True:
                scanner_inst.start_async(scope_path=updated["root_path"])
            return JSONResponse({"library": updated})
        except Exception as exc:
            return _err_response(exc)

    async def api_libraries_delete(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        lib_id = int(request.path_params["lib_id"])
        ok = db_inst.delete_library(lib_id)
        if ok:
            watcher_inst.reload_libraries()
        return JSONResponse({"deleted": ok})

    # --- Custom Albums (相册) ---
    async def api_albums_list(request: Request) -> JSONResponse:
        u = _req_user(request)
        owner_uid = int(u["id"]) if (auth_inst.is_auth_enabled() and u) else None
        allowed = _allowed_lib_ids(request)
        return JSONResponse({
            "albums": [
                _serialize_album(a)
                for a in db_inst.list_albums(owner_user_id=owner_uid, include_shared=True, allowed_lib_ids=allowed)
            ]
        })

    def _add_album_items_from_body(album_id: int, body: dict[str, Any], allowed: set[int] | None) -> int:
        added = 0
        if body.get("media_ids"):
            mids = body.get("media_ids") or []
            if allowed is not None:
                mmap = db_inst.get_media_by_ids(mids)
                mids = [mid for mid in mids if int(mid) in mmap and int(mmap[int(mid)]["library_id"]) in allowed]
            added += db_inst.add_media_to_album(album_id, mids)
        raw_dirs: list[str] = []
        if body.get("dir_path"):
            raw_dirs.append(str(body["dir_path"]))
        if isinstance(body.get("dir_paths"), list):
            for dp in body["dir_paths"]:
                if dp:
                    raw_dirs.append(str(dp))
        seen_dirs: set[str] = set()
        recursive = bool(body.get("recursive", True))
        for raw_dp in raw_dirs:
            norm_dp = norm_abs_path(raw_dp)
            if not norm_dp or norm_dp in seen_dirs:
                continue
            seen_dirs.add(norm_dp)
            d_row = db_inst.get_directory(norm_dp)
            if allowed is None or (d_row and int(d_row["library_id"]) in allowed):
                added += db_inst.add_dir_to_album(
                    album_id,
                    norm_dp,
                    recursive=recursive,
                    allowed_lib_ids=allowed,
                )
        return added

    async def api_albums_create(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            u = _req_user(request)
            owner_uid = int(u["id"]) if (auth_inst.is_auth_enabled() and u) else 0
            alb = db_inst.create_album(body.get("name", ""), body.get("description", ""), owner_user_id=owner_uid)
            allowed = _allowed_lib_ids(request)
            aid = int(alb["id"])
            added = _add_album_items_from_body(aid, body, allowed)
            alb = db_inst.get_album(aid, allowed_lib_ids=allowed) or alb
            sources = db_inst.list_album_sources(aid, allowed_lib_ids=allowed)
            return JSONResponse({
                "album": _serialize_album(alb),
                "added": added,
                "sources": [_serialize_album_source(s) for s in sources],
            })
        except Exception as exc:
            return _err_response(exc)

    def _can_edit_album(request: Request, alb: dict[str, Any]) -> bool:
        if not auth_inst.is_auth_enabled():
            return True
        u = _req_user(request)
        if not u:
            return False
        if u.get("role") == "admin":
            return True
        return int(alb.get("owner_user_id") or 0) == int(u["id"])

    async def api_albums_detail(request: Request) -> JSONResponse:
        album_id = int(request.path_params["album_id"])
        allowed = _allowed_lib_ids(request)
        include_sources = request.query_params.get("include_sources", "1") not in ("0", "false", "no")
        include_media = request.query_params.get("include_media", "1") not in ("0", "false", "no")
        alb = db_inst.get_album(album_id, allowed_lib_ids=allowed, compute_source_count=not include_sources)
        if not alb:
            return JSONResponse({"error": "相册不存在"}, status_code=404)
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u and u.get("role") != "admin":
            if int(alb.get("owner_user_id") or 0) not in (0, int(u["id"])):
                return JSONResponse({"error": "无权访问该相册"}, status_code=403)
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "120"))
        except ValueError:
            page, page_size = 1, 120
        source_dir = request.query_params.get("source_dir", "")
        source_recursive = request.query_params.get("source_recursive", "0") in ("1", "true", "yes")
        _, fav_m = _fav_sets(request)
        sources = db_inst.list_album_sources(album_id, allowed_lib_ids=allowed) if include_sources else None
        if sources is not None:
            alb["source_count"] = len(sources)
        if include_media:
            items, total = db_inst.list_album_media(
                album_id,
                page=page,
                page_size=page_size,
                allowed_lib_ids=allowed,
                source_dir=source_dir,
                source_recursive=source_recursive,
            )
        else:
            items, total = [], int(alb.get("item_count") or 0)
        eff_page = max(1, page)
        eff_ps = max(1, min(500, page_size))
        payload: dict[str, Any] = {
            "album": _serialize_album(alb),
            "media": [_s_media(request, m, fav_m) for m in items],
            "pagination": {
                "page": eff_page,
                "page_size": eff_ps,
                "total": total,
                "has_more": (eff_page * eff_ps < total) if include_media else False,
            },
        }
        if sources is not None:
            payload["sources"] = [_serialize_album_source(s) for s in sources]
        return JSONResponse(payload)

    async def api_albums_patch(request: Request) -> JSONResponse:
        try:
            album_id = int(request.path_params["album_id"])
            cur = db_inst.get_album(album_id)
            if not cur:
                return JSONResponse({"error": "相册不存在"}, status_code=404)
            if not _can_edit_album(request, cur):
                return JSONResponse({"error": "无权修改该相册"}, status_code=403)
            body = await request.json()
            alb = db_inst.update_album(
                album_id,
                name=body.get("name"),
                description=body.get("description"),
                cover_media_id=body.get("cover_media_id"),
            )
            if not alb:
                return JSONResponse({"error": "相册不存在"}, status_code=404)
            return JSONResponse({"album": _serialize_album(alb)})
        except Exception as exc:
            return _err_response(exc)

    async def api_albums_delete(request: Request) -> JSONResponse:
        album_id = int(request.path_params["album_id"])
        cur = db_inst.get_album(album_id)
        if cur and not _can_edit_album(request, cur):
            return JSONResponse({"error": "无权删除该相册"}, status_code=403)
        return JSONResponse({"deleted": db_inst.delete_album(album_id)})

    async def api_albums_add_media(request: Request) -> JSONResponse:
        try:
            album_id = int(request.path_params["album_id"])
            cur = db_inst.get_album(album_id)
            if not cur:
                return JSONResponse({"error": "相册不存在"}, status_code=404)
            if not _can_edit_album(request, cur):
                return JSONResponse({"error": "无权修改该相册"}, status_code=403)
            body = await request.json()
            allowed = _allowed_lib_ids(request)
            added = _add_album_items_from_body(album_id, body, allowed)
            alb = db_inst.get_album(album_id, allowed_lib_ids=allowed)
            sources = db_inst.list_album_sources(album_id, allowed_lib_ids=allowed)
            return JSONResponse({
                "added": added,
                "album": _serialize_album(alb) if alb else None,
                "sources": [_serialize_album_source(s) for s in sources],
            })
        except Exception as exc:
            return _err_response(exc)

    async def api_albums_remove_media(request: Request) -> JSONResponse:
        try:
            album_id = int(request.path_params["album_id"])
            cur = db_inst.get_album(album_id)
            if cur and not _can_edit_album(request, cur):
                return JSONResponse({"error": "无权修改该相册"}, status_code=403)
            body = await request.json()
            removed = db_inst.remove_media_from_album(album_id, body.get("media_ids") or [])
            return JSONResponse({"removed": removed})
        except Exception as exc:
            return _err_response(exc)

    async def api_albums_sources_list(request: Request) -> JSONResponse:
        album_id = int(request.path_params["album_id"])
        allowed = _allowed_lib_ids(request)
        alb = db_inst.get_album(album_id, allowed_lib_ids=allowed)
        if not alb:
            return JSONResponse({"error": "相册不存在"}, status_code=404)
        u = _req_user(request)
        if auth_inst.is_auth_enabled() and u and u.get("role") != "admin":
            if int(alb.get("owner_user_id") or 0) not in (0, int(u["id"])):
                return JSONResponse({"error": "无权访问该相册"}, status_code=403)
        sources = db_inst.list_album_sources(album_id, allowed_lib_ids=allowed)
        return JSONResponse({
            "album": _serialize_album(alb),
            "sources": [_serialize_album_source(s) for s in sources],
        })

    async def api_albums_sources_remove(request: Request) -> JSONResponse:
        try:
            album_id = int(request.path_params["album_id"])
            cur = db_inst.get_album(album_id)
            if not cur:
                return JSONResponse({"error": "相册不存在"}, status_code=404)
            if not _can_edit_album(request, cur):
                return JSONResponse({"error": "无权修改该相册"}, status_code=403)
            body = await request.json()
            remove_media = bool(body.get("remove_media", True))
            items = body.get("items")
            if isinstance(items, list) and items:
                total_removed_media = 0
                removed_sources = 0
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    r = db_inst.remove_album_source(
                        album_id,
                        source_id=it.get("source_id"),
                        dir_path=str(it.get("dir_path", "")),
                        recursive=it.get("recursive"),
                        remove_media=remove_media,
                    )
                    total_removed_media += int(r.get("removed_media") or 0)
                    if r.get("removed_source") or int(r.get("removed_media") or 0) > 0:
                        removed_sources += 1
                res: dict[str, Any] = {
                    "removed_source": removed_sources > 0,
                    "removed_sources": removed_sources,
                    "removed_media": total_removed_media,
                }
            else:
                res = db_inst.remove_album_source(
                    album_id,
                    source_id=body.get("source_id"),
                    dir_path=body.get("dir_path", ""),
                    recursive=body.get("recursive"),
                    remove_media=remove_media,
                )
            allowed = _allowed_lib_ids(request)
            alb = db_inst.get_album(album_id, allowed_lib_ids=allowed)
            sources = db_inst.list_album_sources(album_id, allowed_lib_ids=allowed)
            return JSONResponse({
                **res,
                "album": _serialize_album(alb) if alb else None,
                "sources": [_serialize_album_source(s) for s in sources],
            })
        except Exception as exc:
            return _err_response(exc)

    async def api_albums_sources_sync(request: Request) -> JSONResponse:
        try:
            album_id = int(request.path_params["album_id"])
            cur = db_inst.get_album(album_id)
            if not cur:
                return JSONResponse({"error": "相册不存在"}, status_code=404)
            if not _can_edit_album(request, cur):
                return JSONResponse({"error": "无权修改该相册"}, status_code=403)
            body = await request.json() if (await request.body()) else {}
            allowed = _allowed_lib_ids(request)
            dp = body.get("dir_path", "")
            if dp:
                d_row = db_inst.get_directory(norm_abs_path(dp))
                if allowed is not None and (not d_row or int(d_row["library_id"]) not in allowed):
                    return JSONResponse({"error": "无权访问该目录"}, status_code=403)
            res = db_inst.sync_album_sources(
                album_id,
                source_id=body.get("source_id"),
                dir_path=dp,
                recursive=bool(body.get("recursive", True)),
                allowed_lib_ids=allowed,
            )
            alb = db_inst.get_album(album_id, allowed_lib_ids=allowed)
            sources = db_inst.list_album_sources(album_id, allowed_lib_ids=allowed)
            return JSONResponse({
                **res,
                "album": _serialize_album(alb) if alb else None,
                "sources": [_serialize_album_source(s) for s in sources],
            })
        except Exception as exc:
            return _err_response(exc)

    # --- Favorites & Covers ---
    async def api_favorite_dir(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            path = norm_abs_path(body.get("path", ""))
            fav = bool(body.get("favorite", True))
            d = db_inst.get_directory(path)
            if not d:
                return JSONResponse({"error": "目录不存在"}, status_code=404)
            allowed = _allowed_lib_ids(request)
            if allowed is not None and int(d["library_id"]) not in allowed:
                return JSONResponse({"error": "无权操作该目录"}, status_code=403)
            u = _req_user(request)
            if auth_inst.is_auth_enabled() and u:
                db_inst.set_user_favorite(int(u["id"]), "dir", path, fav)
                return JSONResponse({"ok": True, "path": path, "is_favorite": fav})
            updated = db_inst.set_dir_favorite(path, fav)
            if not updated:
                return JSONResponse({"error": "目录不存在"}, status_code=404)
            return JSONResponse({"ok": True, "path": path, "is_favorite": bool(updated["is_favorite"])})
        except Exception as exc:
            return _err_response(exc)

    async def api_favorite_media(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            media_id = body.get("id")
            if media_id is None:
                return JSONResponse({"error": "缺少 id"}, status_code=400)
            fav = bool(body.get("favorite", True))
            row = db_inst.get_media_by_id(int(media_id))
            if not row:
                return JSONResponse({"error": "媒体不存在"}, status_code=404)
            if not _can_read_media(request, row):
                return JSONResponse({"error": "无权访问该媒体"}, status_code=403)
            u = _req_user(request)
            if auth_inst.is_auth_enabled() and u:
                db_inst.set_user_favorite(int(u["id"]), "media", str(int(media_id)), fav)
                return JSONResponse({"ok": True, "id": int(media_id), "is_favorite": fav})
            updated = db_inst.set_media_favorite(int(media_id), fav)
            if not updated:
                return JSONResponse({"error": "媒体不存在"}, status_code=404)
            return JSONResponse({"ok": True, "id": int(media_id), "is_favorite": bool(updated["is_favorite"])})
        except Exception as exc:
            return _err_response(exc)

    async def api_dir_cover(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            path = norm_abs_path(body.get("path", ""))
            d = db_inst.get_directory(path)
            if not d:
                return JSONResponse({"error": "目录不存在"}, status_code=404)
            if auth_inst.is_auth_enabled() and not _can_write_lib_id(request, int(d["library_id"])):
                return JSONResponse({"error": "当前账号无权修改该图库封面"}, status_code=403)
            media_id = body.get("media_id")
            updated = db_inst.set_dir_custom_cover(path, int(media_id) if media_id is not None else None)
            if not updated:
                return JSONResponse({"error": "目录或媒体不存在"}, status_code=404)
            return JSONResponse({"ok": True, "directory": _s_dir(request, updated)})
        except Exception as exc:
            return _err_response(exc)

    # --- File Management (Rename / Move / Copy / Trash / EXIF / Tags) ---
    async def api_media_rename(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            mid = int(body["id"])
            row = db_inst.get_media_by_id(mid)
            if not row:
                return JSONResponse({"error": "媒体不存在"}, status_code=404)
            if auth_inst.is_auth_enabled() and not _can_write_lib_id(request, int(row["library_id"])):
                return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
            updated = fileops.rename_media(db_inst, thumbs_inst, mid, body.get("new_name", ""))
            return JSONResponse({"ok": True, "media": _s_media(request, updated)})
        except Exception as exc:
            return _err_response(exc)

    async def api_dir_rename(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            d = db_inst.get_directory(norm_abs_path(body.get("path", "")))
            if not d:
                return JSONResponse({"error": "目录不存在"}, status_code=404)
            if auth_inst.is_auth_enabled() and not _can_write_lib_id(request, int(d["library_id"])):
                return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
            updated = fileops.rename_directory(db_inst, scanner_inst, body.get("path", ""), body.get("new_name", ""))
            return JSONResponse({"ok": True, "directory": _s_dir(request, updated) if updated else None})
        except Exception as exc:
            return _err_response(exc)

    async def api_media_move(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            mids = body.get("media_ids") or []
            if auth_inst.is_auth_enabled():
                mmap = db_inst.get_media_by_ids(mids)
                for m in mmap.values():
                    if not _can_write_lib_id(request, int(m["library_id"])):
                        return JSONResponse({"error": "当前账号对源图库无写入权限"}, status_code=403)
                tgt = db_inst.find_library_for_path(norm_abs_path(body.get("target_dir", "")))
                if not tgt or not _can_write_lib_id(request, int(tgt["id"])):
                    return JSONResponse({"error": "当前账号对目标图库无写入权限"}, status_code=403)
            res = fileops.move_media_items(db_inst, scanner_inst, mids, body.get("target_dir", ""))
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    async def api_media_copy(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            mids = body.get("media_ids") or []
            if auth_inst.is_auth_enabled():
                mmap = db_inst.get_media_by_ids(mids)
                allowed = _allowed_lib_ids(request)
                for m in mmap.values():
                    if allowed is not None and int(m["library_id"]) not in allowed:
                        return JSONResponse({"error": "无权读取源媒体"}, status_code=403)
                tgt = db_inst.find_library_for_path(norm_abs_path(body.get("target_dir", "")))
                if not tgt or not _can_write_lib_id(request, int(tgt["id"])):
                    return JSONResponse({"error": "当前账号对目标图库无写入权限"}, status_code=403)
            res = fileops.copy_media_items(db_inst, scanner_inst, mids, body.get("target_dir", ""))
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    async def api_media_exif(request: Request) -> JSONResponse:
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row:
            return JSONResponse({"error": "媒体不存在"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        try:
            abs_path = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
        except ValueError as exc:
            return _err_response(exc)
        if not os.path.isfile(abs_path):
            return JSONResponse({"error": "文件不存在"}, status_code=404)
        loop = asyncio.get_running_loop()
        info = await loop.run_in_executor(
            thumbs_inst.fg_pool, extract_exif_and_media_info, abs_path, row["kind"], row
        )
        if int(row.get("gps_checked") or 0) == 0:
            gps = info.get("gps")
            db_inst.update_media_gps(
                media_id,
                gps["lat"] if gps else None,
                gps["lon"] if gps else None,
                gps["location"] if gps else "",
                gps_checked=1,
            )
        return JSONResponse(info)

    async def api_media_tags_get(request: Request) -> JSONResponse:
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if row and not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        return JSONResponse({"tags": db_inst.get_media_tags(media_id)})

    async def api_media_tags_add(request: Request) -> JSONResponse:
        try:
            media_id = int(request.path_params["media_id"])
            row = db_inst.get_media_by_id(media_id)
            if not row:
                return JSONResponse({"error": "媒体不存在"}, status_code=404)
            if auth_inst.is_auth_enabled() and not _can_write_lib_id(request, int(row["library_id"])):
                return JSONResponse({"error": "当前账号为只读权限"}, status_code=403)
            body = await request.json()
            tags = db_inst.add_media_tag(media_id, body.get("tag", ""))
            return JSONResponse({"tags": tags})
        except Exception as exc:
            return _err_response(exc)

    async def api_media_tags_del(request: Request) -> JSONResponse:
        try:
            media_id = int(request.path_params["media_id"])
            row = db_inst.get_media_by_id(media_id)
            if row and auth_inst.is_auth_enabled() and not _can_write_lib_id(request, int(row["library_id"])):
                return JSONResponse({"error": "当前账号为只读权限"}, status_code=403)
            body = await request.json()
            tags = db_inst.remove_media_tag(media_id, body.get("tag", ""))
            return JSONResponse({"tags": tags})
        except Exception as exc:
            return _err_response(exc)

    async def api_thumb_refresh(request: Request) -> JSONResponse:
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row:
            return JSONResponse({"error": "媒体不存在"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        thumbs_inst.invalidate_media_cache(row)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(thumbs_inst.fg_pool, thumbs_inst.get_or_create_thumb, row, "sm", True)
        await loop.run_in_executor(thumbs_inst.fg_pool, thumbs_inst.get_or_create_thumb, row, "md", True)
        return JSONResponse({"ok": True, "v": int(time.time() * 1000)})

    # --- Trash (回收站) ---
    async def api_trash_list(request: Request) -> JSONResponse:
        now = time.time()
        allowed = _allowed_lib_ids(request)
        items = []
        for it in db_inst.list_trash():
            if allowed is not None and int(it["library_id"]) not in allowed:
                continue
            rem_days = max(0, int((float(it["expires_at"]) - now + 86399) // 86400))
            items.append({
                "id": int(it["id"]),
                "library_id": int(it["library_id"]),
                "orig_path": it["orig_path"],
                "orig_dir": it["orig_dir"],
                "name": it["name"],
                "kind": it["kind"],
                "is_dir": bool(it["is_dir"]),
                "size": int(it["size"]),
                "item_count": int(it["item_count"]),
                "deleted_at": float(it["deleted_at"]),
                "expires_at": float(it["expires_at"]),
                "days_left": min(TRASH_RETENTION_DAYS, rem_days),
            })
        return JSONResponse({"items": items})

    async def api_trash_move(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            if body.get("dir_path"):
                if auth_inst.is_auth_enabled():
                    d = db_inst.get_directory(norm_abs_path(body["dir_path"]))
                    if d and not _can_write_lib_id(request, int(d["library_id"])):
                        return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
                res = fileops.trash_directory(db_inst, scanner_inst, body["dir_path"])
            else:
                mids = body.get("media_ids") or []
                if auth_inst.is_auth_enabled():
                    mmap = db_inst.get_media_by_ids(mids)
                    for m in mmap.values():
                        if not _can_write_lib_id(request, int(m["library_id"])):
                            return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
                res = fileops.trash_media_items(db_inst, scanner_inst, mids)
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    async def api_trash_restore(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            tids = [int(x) for x in (body.get("trash_ids") or [])]
            if auth_inst.is_auth_enabled() and tids:
                tmap = {int(t["id"]): t for t in db_inst.list_trash()}
                for tid in tids:
                    tr = tmap.get(tid)
                    if tr and not _can_write_lib_id(request, int(tr["library_id"])):
                        return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
            res = fileops.restore_trash_items(db_inst, scanner_inst, tids)
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    async def api_trash_delete(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            tids = [int(x) for x in (body.get("trash_ids") or [])]
            if auth_inst.is_auth_enabled() and tids:
                tmap = {int(t["id"]): t for t in db_inst.list_trash()}
                for tid in tids:
                    tr = tmap.get(tid)
                    if tr and not _can_write_lib_id(request, int(tr["library_id"])):
                        return JSONResponse({"error": "当前账号无写入权限"}, status_code=403)
            res = fileops.delete_trash_permanently(db_inst, tids)
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    async def api_trash_empty(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            res = fileops.empty_trash(db_inst)
            return JSONResponse({"ok": True, **res})
        except Exception as exc:
            return _err_response(exc)

    # --- Scan & Streaming ---
    async def api_scan(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            scope = norm_abs_path(body.get("path", "")) if isinstance(body, dict) else ""
            mode = str(body.get("mode", "fast")) if isinstance(body, dict) else "fast"
            res = await asyncio.to_thread(tasks_inst.run_scan_fast, scope, True, 0.65, mode)
            return JSONResponse(res)
        except Exception as exc:
            return _err_response(exc)

    async def api_scan_status(_request: Request) -> JSONResponse:
        return JSONResponse({
            "scan": scanner_inst.status(),
            "warmup": thumbs_inst.warmup_status(),
            "tasks": tasks_inst.summary(),
            "watcher": watcher_inst.status(),
        })

    async def api_tasks_list(_request: Request) -> JSONResponse:
        return JSONResponse({**tasks_inst.status(), "watcher": watcher_inst.status()})

    async def api_tasks_enqueue(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            jtype = body.get("job_type", "scan")
            scope = norm_abs_path(body.get("scope_path", ""))
            if str(jtype or "").strip() == "scan":
                mode = str(body.get("mode", "fast"))
                res = await asyncio.to_thread(
                    tasks_inst.run_scan_fast, scope, bool(body.get("trigger_pipeline", True)), 0.35, mode
                )
                return JSONResponse(
                    {
                        "job": res.get("job"),
                        "scan": res.get("scan"),
                        "completed": res.get("completed", False),
                        "started": res.get("started", False),
                    }
                )
            prio_raw = body.get("priority")
            prio = int(prio_raw) if prio_raw is not None else None
            job = tasks_inst.enqueue(
                jtype,
                scope_path=scope,
                trigger_pipeline=bool(body.get("trigger_pipeline", True)),
                priority=prio,
                preempt=bool(body.get("preempt", False)),
            )
            return JSONResponse({"job": job})
        except Exception as exc:
            return _err_response(exc)

    async def api_watcher_status(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        return JSONResponse(watcher_inst.status())

    async def api_watcher_config_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("请求体必须是 JSON 对象")
            return JSONResponse(watcher_inst.update_config(body))
        except Exception as exc:
            return _err_response(exc)

    async def api_watcher_reload(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        return JSONResponse(watcher_inst.reload_libraries())

    async def api_tasks_promote(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        job_id = int(request.path_params["job_id"])
        try:
            body = await request.json()
        except Exception:
            body = {}
        preempt = bool(body.get("preempt", True)) if isinstance(body, dict) else True
        job = tasks_inst.promote_job(job_id, preempt=preempt)
        if not job:
            return JSONResponse({"error": "任务不存在"}, status_code=404)
        return JSONResponse({"job": job, **tasks_inst.status()})

    async def api_tasks_reorder(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            ids = body.get("job_ids") or []
            if not isinstance(ids, list):
                raise ValueError("job_ids 须为数组")
            return JSONResponse(tasks_inst.reorder_queued([int(x) for x in ids]))
        except Exception as exc:
            return _err_response(exc)

    async def api_tasks_cancel(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        job_id = int(request.path_params["job_id"])
        job = tasks_inst.cancel_job(job_id)
        if not job:
            return JSONResponse({"error": "任务不存在"}, status_code=404)
        return JSONResponse({"job": job})

    async def api_tasks_pause(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        paused = body.get("paused") if isinstance(body, dict) else None
        return JSONResponse(tasks_inst.set_paused(paused))

    async def api_tasks_clear(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        cleared = tasks_inst.clear_history()
        return JSONResponse({"cleared": cleared})

    async def api_tasks_schedule_get(_request: Request) -> JSONResponse:
        return JSONResponse({"schedule": tasks_inst.get_schedule()})

    async def api_cache_config_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("请求体必须是 JSON 对象")
            ram_mb = int(body["ram_cache_mb"]) if "ram_cache_mb" in body and body["ram_cache_mb"] is not None else None
            raw_mb = int(body["raw_direct_mb"]) if "raw_direct_mb" in body and body["raw_direct_mb"] is not None else None
            workers = int(body["thumb_workers"]) if "thumb_workers" in body and body["thumb_workers"] is not None else None
            cfg = thumbs_inst.update_cache_config(
                ram_cache_mb=ram_mb,
                raw_direct_mb=raw_mb,
                thumb_workers=workers,
            )
            return JSONResponse({"config": cfg, "cache": thumbs_inst.cache_stats(ttl=0)})
        except Exception as exc:
            return _err_response(exc)

    async def api_cache_clear_ram(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(thumbs_inst.fg_pool, thumbs_inst.clear_ram_cache)
        return JSONResponse({**res, "cache": thumbs_inst.cache_stats(ttl=0)})

    async def api_thumb_prefetch(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        ids = body.get("media_ids") if isinstance(body, dict) else []
        mode = str(body.get("mode", "auto")) if isinstance(body, dict) else "auto"
        allowed = _allowed_lib_ids(request)
        if allowed is not None and isinstance(ids, list):
            mmap = db_inst.get_media_by_ids(ids[:40])
            ids = [mid for mid in ids if int(mid) in mmap and int(mmap[int(mid)]["library_id"]) in allowed]
        if mode == "sm" and isinstance(ids, list):
            valid_ids: list[int] = []
            for raw_id in ids[:40]:
                try:
                    mid = int(raw_id)
                except (TypeError, ValueError):
                    continue
                if mid not in valid_ids:
                    valid_ids.append(mid)
            thumbs_inst.prioritize_media_ids(valid_ids)
            return JSONResponse({"scheduled": len(valid_ids)})
        scheduled = thumbs_inst.prefetch_media_ids(ids if isinstance(ids, list) else [], mode=mode)
        return JSONResponse({"scheduled": scheduled})

    async def api_tasks_schedule_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            sched = tasks_inst.update_schedule(body if isinstance(body, dict) else {})
            return JSONResponse({"schedule": sched})
        except Exception as exc:
            return _err_response(exc)

    async def api_warmup_toggle(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        paused = body.get("paused") if isinstance(body, dict) else None
        return JSONResponse({"warmup": thumbs_inst.set_warmup_paused(paused)})

    # --- AI Multimodal Recognition Endpoints ---
    async def api_ai_status(_request: Request) -> JSONResponse:
        return JSONResponse(ai_inst.status())

    async def api_ai_config_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            cfg = ai_inst.update_config(body if isinstance(body, dict) else {})
            return JSONResponse({"config": cfg, "status": ai_inst.status()})
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_model_download(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            try:
                body = await request.json()
            except Exception:
                body = {}
            mirror = body.get("mirror") if isinstance(body, dict) else None
            res = ai_inst.start_download(mirror=mirror)
            return JSONResponse(res)
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_model_probe(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(thumbs_inst.fg_pool, ai_inst.probe_sources)
        return JSONResponse(res)

    async def api_ai_model_recheck(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        return JSONResponse(ai_inst.recheck_local())

    async def api_ai_index(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            try:
                body = await request.json()
            except Exception:
                body = {}
            if not ai_inst.is_model_ready():
                return JSONResponse({"error": "智能识别模型尚未下载，请先一键下载模型"}, status_code=400)
            scope = norm_abs_path(body.get("scope_path", "")) if isinstance(body, dict) else ""
            only_vid = bool(body.get("only_videos_unenhanced", False)) if isinstance(body, dict) else False
            prio_raw = body.get("priority") if isinstance(body, dict) else None
            prio = int(prio_raw) if prio_raw is not None else None
            preempt = bool(body.get("preempt", bool(scope))) if isinstance(body, dict) else bool(scope)
            title = (
                "视频增强关键帧识别"
                if only_vid
                else f"智能识别特征提取{f' ({os.path.basename(scope)})' if scope else ' (全库未识别)'}"
            )
            job = tasks_inst.enqueue(
                "ai_index",
                scope_path=scope,
                title=title,
                trigger_pipeline=False,
                extra_payload={"only_videos_unenhanced": only_vid},
                priority=prio,
                preempt=preempt,
            )
            return JSONResponse({"job": job})
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_classify(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            loop = asyncio.get_running_loop()
            cats = await loop.run_in_executor(thumbs_inst.fg_pool, ai_inst.recompute_smart_categories, None)
            return JSONResponse({"categories": cats})
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_reset(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        ai_inst.reset_index()
        return JSONResponse({"ok": True, "status": ai_inst.status()})

    async def api_ai_search(request: Request) -> JSONResponse:
        thumbs_inst.note_foreground_activity()
        q = request.query_params.get("q", "").strip()
        kind = request.query_params.get("media_kind", "all")
        try:
            limit = int(request.query_params.get("limit", "80"))
        except ValueError:
            limit = 80
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        try:
            loop = asyncio.get_running_loop()
            rows = await loop.run_in_executor(thumbs_inst.fg_pool, ai_inst.search_text, q, kind, limit)
            if allowed is not None:
                rows = [r for r in rows if int(r["library_id"]) in allowed]
            return JSONResponse({"query": q, "media": [_s_media(request, m, fav_m) for m in rows]})
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_similar(request: Request) -> JSONResponse:
        thumbs_inst.note_foreground_activity()
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if row and not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        try:
            limit = int(request.query_params.get("limit", "60"))
        except ValueError:
            limit = 60
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        try:
            loop = asyncio.get_running_loop()
            rows = await loop.run_in_executor(thumbs_inst.fg_pool, ai_inst.search_similar, media_id, limit)
            if allowed is not None:
                rows = [r for r in rows if int(r["library_id"]) in allowed]
            return JSONResponse({"media_id": media_id, "media": [_s_media(request, m, fav_m) for m in rows]})
        except Exception as exc:
            return _err_response(exc)

    async def api_ai_categories(_request: Request) -> JSONResponse:
        cats = db_inst.list_ai_categories()
        out = []
        for c_item in cats:
            cov = c_item.get("cover")
            out.append({
                "category": c_item["category"],
                "count": c_item["count"],
                "top_score": c_item["top_score"],
                "cover": {
                    "id": cov["id"],
                    "kind": cov["kind"],
                    "name": cov["name"],
                    "thumb_sm": f"/api/thumb/{cov['id']}?size=sm",
                } if cov else None,
            })
        return JSONResponse({"categories": out})

    async def api_ai_category_media(request: Request) -> JSONResponse:
        category = request.path_params["category"]
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "120"))
        except ValueError:
            page, page_size = 1, 120
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        items, total = db_inst.list_ai_category_media(category, page=page, page_size=page_size)
        if allowed is not None:
            items = [m for m in items if int(m["library_id"]) in allowed]
            total = len(items)
        return JSONResponse({
            "category": category,
            "media": [_s_media(request, m, fav_m) for m in items],
            "pagination": {
                "page": max(1, page),
                "page_size": max(1, min(500, page_size)),
                "total": total,
                "has_more": max(1, page) * max(1, min(500, page_size)) < total,
            },
        })

    async def api_ai_duplicates(request: Request) -> JSONResponse:
        thumbs_inst.note_foreground_activity()
        try:
            th_raw = request.query_params.get("threshold")
            thresh = float(th_raw) if th_raw else None
        except ValueError:
            thresh = None
        try:
            scope = norm_abs_path(request.query_params.get("scope", ""))
        except ValueError:
            scope = ""
        try:
            limit = int(request.query_params.get("limit", "60"))
        except ValueError:
            limit = 60
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        try:
            loop = asyncio.get_running_loop()
            res = await loop.run_in_executor(thumbs_inst.fg_pool, ai_inst.find_duplicates, thresh, scope, limit)
            groups = []
            for g in res.get("groups") or []:
                g_media = g["media"]
                if allowed is not None:
                    g_media = [m for m in g_media if int(m["library_id"]) in allowed]
                if len(g_media) < 2:
                    continue
                groups.append({
                    "score": g["score"],
                    "count": len(g_media),
                    "media": [_s_media(request, m, fav_m) for m in g_media],
                })
            return JSONResponse({
                "threshold": res.get("threshold"),
                "scanned": res.get("scanned", 0),
                "groups": groups,
            })
        except Exception as exc:
            return _err_response(exc)

    # --- Phase 3: Map / GPS Footprints Endpoints ---
    async def api_map_summary(request: Request) -> JSONResponse:
        allowed = _allowed_lib_ids(request)
        summary = db_inst.get_map_summary(allowed_lib_ids=allowed)
        for loc in summary.get("locations") or []:
            cid = loc.get("cover_id")
            loc["cover_thumb"] = f"/api/thumb/{cid}?size=sm" if cid else None
        for pt in summary.get("points") or []:
            cid = pt.get("cover_id")
            pt["cover_thumb"] = f"/api/thumb/{cid}?size=sm" if cid else None
        return JSONResponse(summary)

    async def api_map_media(request: Request) -> JSONResponse:
        location = request.query_params.get("location") or None
        bbox: tuple[float, float, float, float] | None = None
        try:
            if all(k in request.query_params for k in ("min_lat", "max_lat", "min_lon", "max_lon")):
                bbox = (
                    float(request.query_params["min_lat"]),
                    float(request.query_params["max_lat"]),
                    float(request.query_params["min_lon"]),
                    float(request.query_params["max_lon"]),
                )
        except ValueError:
            bbox = None
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "120"))
        except ValueError:
            page, page_size = 1, 120
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        items, total = db_inst.list_map_media(location=location, bbox=bbox, page=page, page_size=page_size, allowed_lib_ids=allowed)
        return JSONResponse({
            "location": location,
            "media": [_s_media(request, m, fav_m) for m in items],
            "pagination": {
                "page": max(1, page),
                "page_size": max(1, min(500, page_size)),
                "total": total,
                "has_more": max(1, page) * max(1, min(500, page_size)) < total,
            },
        })

    async def api_map_index(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            scope = norm_abs_path(body.get("path", "")) if isinstance(body, dict) else ""
            title = f"GPS 地理位置解析{f' ({os.path.basename(scope)})' if scope else ' (全库存量)'}"
            job = tasks_inst.enqueue(
                "gps_index",
                scope_path=scope,
                title=title,
                trigger_pipeline=False,
                priority=260,
                preempt=bool(scope),
            )
            return JSONResponse({"job": job})
        except Exception as exc:
            return _err_response(exc)

    # --- Phase 4: Local Face Recognition & People Endpoints ---
    async def api_faces_status(_request: Request) -> JSONResponse:
        return JSONResponse(faces_inst.status())

    async def api_faces_config_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            cfg = faces_inst.update_config(body if isinstance(body, dict) else {})
            return JSONResponse({"config": cfg, "status": faces_inst.status()})
        except Exception as exc:
            return _err_response(exc)

    async def api_faces_download(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            try:
                body = await request.json()
            except Exception:
                body = {}
            mirror = body.get("mirror") if isinstance(body, dict) else None
            return JSONResponse(faces_inst.start_download(mirror=mirror))
        except Exception as exc:
            return _err_response(exc)

    async def api_faces_probe(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(thumbs_inst.fg_pool, faces_inst.probe_sources)
        return JSONResponse(res)

    async def api_faces_recheck(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        return JSONResponse(faces_inst.recheck_local())

    async def api_faces_index(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            try:
                body = await request.json()
            except Exception:
                body = {}
            if not faces_inst.is_model_ready():
                return JSONResponse({"error": "人脸识别模型尚未下载，请先下载人脸模型"}, status_code=400)
            scope = norm_abs_path(body.get("scope_path", "")) if isinstance(body, dict) else ""
            title = f"人脸检测与人物聚类{f' ({os.path.basename(scope)})' if scope else ' (全库照片)'}"
            job = tasks_inst.enqueue(
                "face_index",
                scope_path=scope,
                title=title,
                trigger_pipeline=False,
                priority=240,
                preempt=bool(scope),
            )
            return JSONResponse({"job": job})
        except Exception as exc:
            return _err_response(exc)

    async def api_faces_cluster(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
        except Exception:
            body = {}
        reset_all = bool(body.get("reset", False)) if isinstance(body, dict) else False
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(thumbs_inst.fg_pool, faces_inst.cluster_unassigned_faces, reset_all)
        return JSONResponse({"ok": True, **res, "status": faces_inst.status()})

    async def api_faces_reset(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        db_inst.reset_all_faces()
        return JSONResponse({"ok": True, "status": faces_inst.status()})

    def _serialize_person(p: dict[str, Any]) -> dict[str, Any]:
        cid = p.get("cover_face_id")
        return {
            "id": int(p["id"]),
            "name": p["name"],
            "cover_face_id": int(cid) if cid else None,
            "cover_thumb": f"/api/faces/thumb/{int(cid)}" if cid else None,
            "hidden": bool(p.get("hidden")),
            "media_count": int(p.get("media_count") or 0),
            "face_count": int(p.get("face_count") or 0),
            "updated_at": float(p.get("updated_at") or 0),
        }

    async def api_people_list(request: Request) -> JSONResponse:
        include_hidden = request.query_params.get("include_hidden") == "1"
        allowed = _allowed_lib_ids(request)
        people = db_inst.list_people(include_hidden=include_hidden, allowed_lib_ids=allowed)
        return JSONResponse({"people": [_serialize_person(p) for p in people]})

    async def api_person_detail(request: Request) -> JSONResponse:
        person_id = int(request.path_params["person_id"])
        p = db_inst.get_person(person_id)
        if not p:
            return JSONResponse({"error": "人物不存在"}, status_code=404)
        try:
            page = int(request.query_params.get("page", "1"))
            page_size = int(request.query_params.get("page_size", "120"))
        except ValueError:
            page, page_size = 1, 120
        allowed = _allowed_lib_ids(request)
        _, fav_m = _fav_sets(request)
        items, total = db_inst.list_person_media(person_id, page=page, page_size=page_size, allowed_lib_ids=allowed)
        return JSONResponse({
            "person": _serialize_person(p),
            "media": [_s_media(request, m, fav_m) for m in items],
            "pagination": {
                "page": max(1, page),
                "page_size": max(1, min(500, page_size)),
                "total": total,
                "has_more": max(1, page) * max(1, min(500, page_size)) < total,
            },
        })

    async def api_person_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            person_id = int(request.path_params["person_id"])
            body = await request.json()
            updated = db_inst.update_person(
                person_id,
                name=body.get("name"),
                hidden=body.get("hidden"),
                cover_face_id=body.get("cover_face_id"),
            )
            if not updated:
                return JSONResponse({"error": "人物不存在"}, status_code=404)
            return JSONResponse({"person": _serialize_person(updated)})
        except Exception as exc:
            return _err_response(exc)

    async def api_people_merge(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            src_ids = [int(x) for x in (body.get("source_ids") or [])]
            tgt_id = int(body.get("target_id"))
            merged = db_inst.merge_people(src_ids, tgt_id)
            return JSONResponse({"ok": True, "person": _serialize_person(merged) if merged else None})
        except Exception as exc:
            return _err_response(exc)

    async def api_media_faces(request: Request) -> JSONResponse:
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row:
            return JSONResponse({"error": "媒体不存在"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        faces_list = db_inst.list_media_faces(media_id)
        return JSONResponse({
            "faces": [
                {
                    "id": int(f["id"]),
                    "person_id": int(f["person_id"]) if f.get("person_id") else None,
                    "person_name": f.get("person_name") or "未聚类",
                    "score": round(float(f.get("score") or 0), 3),
                    "bbox": f.get("bbox"),
                    "thumb_url": f"/api/faces/thumb/{int(f['id'])}",
                }
                for f in faces_list
            ]
        })

    async def api_face_thumb(request: Request) -> Response:
        face_id = int(request.path_params["face_id"])
        f_row = db_inst.get_face_with_media(face_id)
        if not f_row:
            return Response(BROKEN_PLACEHOLDER_SVG, media_type="image/svg+xml", headers={"X-Folio-Broken": "1"})
        m_row = db_inst.get_media_by_id(int(f_row["media_id"]))
        if m_row and not _can_read_media(request, m_row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        loop = asyncio.get_running_loop()
        p = await loop.run_in_executor(thumbs_inst.fg_pool, faces_inst.get_or_create_face_thumb, face_id)
        if not p or not os.path.isfile(p):
            return Response(BROKEN_PLACEHOLDER_SVG, media_type="image/svg+xml", headers={"X-Folio-Broken": "1"})
        return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})

    # --- Phase 5: Auth & Multi-User Endpoints ---
    def _attach_session_cookie(resp: JSONResponse, token: str) -> JSONResponse:
        resp.set_cookie(
            SESSION_COOKIE_NAME,
            token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return resp

    async def api_auth_status(request: Request) -> JSONResponse:
        return JSONResponse(auth_inst.status_payload(_req_user(request)))

    async def api_auth_setup(request: Request) -> JSONResponse:
        if db_inst.count_users() > 0:
            return JSONResponse({"error": "管理员账号已初始化，请直接登录或使用管理员创建用户"}, status_code=409)
        try:
            body = await request.json()
            user, token = auth_inst.setup_admin(
                body.get("username", ""),
                body.get("display_name", ""),
                body.get("password", ""),
                enable_auth=bool(body.get("enable_auth", True)),
            )
            resp = JSONResponse({"ok": True, **auth_inst.status_payload(user)})
            return _attach_session_cookie(resp, token)
        except Exception as exc:
            return _err_response(exc)

    async def api_auth_login(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            ua = request.headers.get("user-agent", "")
            res = auth_inst.login(body.get("username", ""), body.get("password", ""), user_agent=ua)
            if not res:
                return JSONResponse({"error": "用户名或密码不正确，或账号已停用"}, status_code=401)
            user, token = res
            resp = JSONResponse({"ok": True, **auth_inst.status_payload(user)})
            return _attach_session_cookie(resp, token)
        except Exception as exc:
            return _err_response(exc)

    async def api_auth_logout(request: Request) -> JSONResponse:
        tok = request.cookies.get(SESSION_COOKIE_NAME)
        if not tok:
            hdr = request.headers.get("authorization", "")
            if hdr.lower().startswith("bearer "):
                tok = hdr[7:].strip()
        auth_inst.logout(tok)
        resp = JSONResponse({"ok": True, **auth_inst.status_payload(None)})
        resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return resp

    async def api_auth_password(request: Request) -> JSONResponse:
        u = _req_user(request)
        if not u:
            return JSONResponse({"error": "请先登录"}, status_code=401)
        try:
            body = await request.json()
            auth_inst.change_password(int(u["id"]), body.get("old_password", ""), body.get("new_password", ""))
            return JSONResponse({"ok": True})
        except Exception as exc:
            return _err_response(exc)

    async def api_auth_settings_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            enabled = bool(body.get("enabled", False))
            if enabled and db_inst.count_active_admins() <= 0:
                return JSONResponse({"error": "请先创建至少 1 个管理员账号再开启登录验证"}, status_code=400)
            cur = auth_inst.set_auth_enabled(enabled)
            return JSONResponse({"ok": True, "enabled": cur, **auth_inst.status_payload(_req_user(request))})
        except Exception as exc:
            return _err_response(exc)

    async def api_users_list(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        users = [auth_inst.sanitize_user(u) for u in db_inst.list_users()]
        return JSONResponse({"users": [u for u in users if u is not None]})

    async def api_users_create(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            body = await request.json()
            u = auth_inst.admin_create_user(
                username=body.get("username", ""),
                display_name=body.get("display_name", ""),
                password=body.get("password", ""),
                role=body.get("role", "user"),
                enabled=bool(body.get("enabled", True)),
                library_permissions=body.get("library_permissions"),
            )
            return JSONResponse({"user": auth_inst.sanitize_user(u)})
        except Exception as exc:
            return _err_response(exc)

    async def api_users_patch(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            target_id = int(request.path_params["user_id"])
            body = await request.json()
            actor = _req_user(request)
            actor_id = int(actor["id"]) if actor else 0
            u = auth_inst.admin_update_user(actor_id, target_id, body if isinstance(body, dict) else {})
            return JSONResponse({"user": auth_inst.sanitize_user(u)})
        except Exception as exc:
            return _err_response(exc)

    async def api_users_delete(request: Request) -> JSONResponse:
        deny = _require_admin(request)
        if deny:
            return deny
        try:
            target_id = int(request.path_params["user_id"])
            actor = _req_user(request)
            actor_id = int(actor["id"]) if actor else 0
            ok = auth_inst.admin_delete_user(actor_id, target_id)
            return JSONResponse({"deleted": ok})
        except Exception as exc:
            return _err_response(exc)

    async def api_thumb(request: Request) -> Response:
        media_id = int(request.path_params["media_id"])
        tier = request.query_params.get("size", "sm")
        row = db_inst.get_media_by_id(media_id)
        if not row or not _can_read_media(request, row):
            return Response(BROKEN_PLACEHOLDER_SVG, media_type="image/svg+xml", headers={"X-Folio-Broken": "1"})

        cc = "no-cache" if request.query_params.get("v") else "public, max-age=31536000, immutable"
        loop = asyncio.get_running_loop()
        if tier == "lg" and row["kind"] == "image":
            data, mime, src = await loop.run_in_executor(
                thumbs_inst.fg_pool, thumbs_inst.get_or_create_lg_bytes, row, True
            )
            if not data:
                return Response(
                    BROKEN_PLACEHOLDER_SVG,
                    media_type="image/svg+xml",
                    headers={"X-Folio-Broken": "1", "Cache-Control": "no-cache"},
                )
            return Response(content=data, media_type=mime, headers={"Cache-Control": cc, "X-Folio-Cache": src})

        thumb_file, status = await loop.run_in_executor(
            thumbs_inst.fg_pool, thumbs_inst.get_or_create_thumb, row, tier, True
        )
        if not thumb_file or status == "broken":
            return Response(
                BROKEN_PLACEHOLDER_SVG,
                media_type="image/svg+xml",
                headers={"X-Folio-Broken": "1", "Cache-Control": "no-cache"},
            )
        mime = status if status in ("image/jpeg", "image/webp") else "image/webp"
        return FileResponse(thumb_file, media_type=mime, headers={"Cache-Control": cc})

    async def api_thumbs_batch(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        raw_ids = body.get("ids") if isinstance(body, dict) else []
        tier_raw = str(body.get("size", "sm")) if isinstance(body, dict) else "sm"
        tier = tier_raw if tier_raw in ("sm", "md") else "sm"

        clean_ids: list[int] = []
        seen_ids: set[int] = set()
        if isinstance(raw_ids, list):
            for raw_id in raw_ids:
                try:
                    mid = int(raw_id)
                except (TypeError, ValueError):
                    continue
                if mid <= 0 or mid > 0xFFFFFFFF or mid in seen_ids:
                    continue
                seen_ids.add(mid)
                clean_ids.append(mid)
                if len(clean_ids) >= 64:
                    break

        batch_headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        if not clean_ids:
            return Response(THUMB_BATCH_MAGIC, media_type="application/x-folio-thumbs-v1", headers=batch_headers)

        rows_map = db_inst.get_media_by_ids(clean_ids)
        broken_ids: list[int] = []
        readable_rows: list[tuple[int, dict[str, Any]]] = []
        for mid in clean_ids:
            row = rows_map.get(mid)
            if not row or not _can_read_media(request, row):
                broken_ids.append(mid)
            else:
                readable_rows.append((mid, row))

        def _classify() -> tuple[list[tuple[int, dict[str, Any], str]], list[tuple[int, dict[str, Any]]]]:
            hot: list[tuple[int, dict[str, Any], str]] = []
            cold: list[tuple[int, dict[str, Any]]] = []
            for mid, row in readable_rows:
                cpath = thumbs_inst.get_cached_thumb_path(row, tier)
                if cpath:
                    hot.append((mid, row, cpath))
                else:
                    cold.append((mid, row))
            return hot, cold

        hot_items, cold_items = await asyncio.to_thread(_classify)
        loop = asyncio.get_running_loop()

        def _read_hot_chunk(chunk: list[tuple[int, dict[str, Any], str]]) -> tuple[bytes, list[tuple[int, dict[str, Any]]]]:
            out = bytearray()
            missed: list[tuple[int, dict[str, Any]]] = []
            for mid, row, cpath in chunk:
                try:
                    with open(cpath, "rb") as f:
                        data = f.read()
                    if data:
                        out.extend(_pack_thumb_frame(mid, data, "image/webp", True))
                        continue
                except OSError:
                    pass
                missed.append((mid, row))
            return bytes(out), missed

        async def _stream():
            yield THUMB_BATCH_MAGIC
            if broken_ids:
                yield b"".join(_pack_thumb_frame(mid, None, "broken", False) for mid in broken_ids)

            for idx in range(0, len(hot_items), 6):
                if await request.is_disconnected():
                    return
                chunk_bytes, missed = await asyncio.to_thread(_read_hot_chunk, hot_items[idx:idx + 6])
                if missed:
                    cold_items.extend(missed)
                if chunk_bytes:
                    yield chunk_bytes

            if not cold_items:
                return

            thumbs_inst.note_foreground_activity()
            cold_conc = min(8, max(2, thumbs_inst.get_thumb_workers()))
            cold_images = sorted(
                [(mid, row) for mid, row in cold_items if row.get("kind") != "video"],
                key=lambda x: (str(x[1].get("dir_path") or ""), str(x[1].get("rel_path") or "")),
            )
            cold_videos = sorted(
                [(mid, row) for mid, row in cold_items if row.get("kind") == "video"],
                key=lambda x: (str(x[1].get("dir_path") or ""), str(x[1].get("rel_path") or "")),
            )
            img_iter = iter(cold_images)
            vid_iter = iter(cold_videos)
            img_done = False
            vid_done = False
            pending: dict[asyncio.Task[tuple[bytes | None, str, bool]], tuple[int, bool]] = {}
            video_conc_cap = 2
            active_videos = 0

            def _fill() -> None:
                nonlocal img_done, vid_done, active_videos
                while len(pending) < cold_conc:
                    picked: tuple[int, dict[str, Any], bool] | None = None
                    if not img_done:
                        try:
                            mid, row = next(img_iter)
                            picked = (mid, row, False)
                        except StopIteration:
                            img_done = True
                    if picked is None and not vid_done and active_videos < video_conc_cap:
                        try:
                            mid, row = next(vid_iter)
                            picked = (mid, row, True)
                        except StopIteration:
                            vid_done = True
                    if picked is None:
                        break
                    mid, row, is_vid = picked
                    fut = asyncio.ensure_future(
                        loop.run_in_executor(thumbs_inst.fg_pool, thumbs_inst.get_or_create_thumb_bytes, row, tier, True)
                    )
                    pending[fut] = (mid, is_vid)
                    if is_vid:
                        active_videos += 1

            try:
                while True:
                    if await request.is_disconnected():
                        break
                    _fill()
                    if not pending:
                        break
                    done, _ = await asyncio.wait(pending.keys(), timeout=0.25, return_when=asyncio.FIRST_COMPLETED)
                    if done:
                        thumbs_inst.note_foreground_activity()
                    for fut in done:
                        mid, is_vid = pending.pop(fut)
                        if is_vid:
                            active_videos = max(0, active_videos - 1)
                        try:
                            data, mime, hit = fut.result()
                        except Exception:
                            data, mime, hit = None, "broken", False
                        yield _pack_thumb_frame(mid, data, mime, hit)
            finally:
                for fut in list(pending.keys()):
                    fut.cancel()

        return StreamingResponse(_stream(), media_type="application/x-folio-thumbs-v1", headers=batch_headers)

    async def api_video_preview(request: Request) -> Response:
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row or row["kind"] != "video" or not _can_read_media(request, row):
            return Response(status_code=404)

        loop = asyncio.get_running_loop()
        preview_file = await loop.run_in_executor(
            thumbs_inst.fg_pool, thumbs_inst.get_or_create_video_preview, row
        )
        if not preview_file:
            thumb_file, _ = await loop.run_in_executor(
                thumbs_inst.fg_pool, thumbs_inst.get_or_create_thumb, row, "sm", True
            )
            if thumb_file:
                return FileResponse(thumb_file, media_type="image/webp")
            return Response(status_code=404)

        return FileResponse(
            preview_file,
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    async def api_raw(request: Request) -> Response:
        thumbs_inst.note_foreground_activity()
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row:
            return JSONResponse({"error": "Not found"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        try:
            abs_path = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
        except ValueError:
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        if not os.path.isfile(abs_path):
            return JSONResponse({"error": "File missing on disk"}, status_code=404)

        st = os.stat(abs_path)
        file_size = st.st_size
        etag = f'"{st.st_ino}-{int(st.st_mtime)}-{file_size}"'
        ext = (row["ext"] or "").lower()
        mime_type = _VIDEO_MIMES.get(ext) or mimetypes.guess_type(abs_path)[0] or "application/octet-stream"

        base_headers = {
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Cache-Control": "public, max-age=86400",
        }
        if request.query_params.get("download") == "1":
            encoded_name = quote(row["name"])
            base_headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{encoded_name}"
        elif row["kind"] == "image" and ext in BROWSER_INCOMPATIBLE_IMAGE_EXTS and request.query_params.get("raw") != "1":
            loop = asyncio.get_running_loop()
            data, mime_out, src_tag = await loop.run_in_executor(
                thumbs_inst.fg_pool, thumbs_inst.get_or_create_browser_image_bytes, row, True
            )
            if not data:
                return JSONResponse({"error": "Image decode failed"}, status_code=500)
            return Response(
                content=data,
                media_type=mime_out,
                headers={**base_headers, "X-Folio-Cache": src_tag},
            )

        range_header = request.headers.get("range")
        if range_header:
            m = _RANGE_RE.match(range_header.strip())
            if m:
                start_s, end_s = m.groups()
                if start_s == "" and end_s != "":
                    suffix_len = int(end_s)
                    start = max(0, file_size - suffix_len)
                    end = file_size - 1
                else:
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else file_size - 1
                if start >= file_size or start > end:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})
                end = min(end, file_size - 1)
                length = end - start + 1

                hit_bytes: bytes | None = None
                is_full_hit = False
                if row["kind"] == "video":
                    hit_bytes, is_full_hit = thumbs_inst.get_video_hot_range(row, start, end)

                range_headers = {
                    **base_headers,
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Content-Length": str(length),
                }
                if hit_bytes is not None and is_full_hit:
                    return Response(
                        content=hit_bytes,
                        status_code=206,
                        media_type=mime_type,
                        headers={**range_headers, "X-Folio-Cache": "ram-vslice"},
                    )

                async def _range_gen():
                    disk_start = start
                    remaining = length
                    if hit_bytes:
                        take = hit_bytes if len(hit_bytes) <= remaining else hit_bytes[:remaining]
                        disk_start += len(take)
                        remaining -= len(take)
                        yield take
                    if remaining <= 0 or await request.is_disconnected():
                        return
                    with open(abs_path, "rb") as f:
                        f.seek(disk_start)
                        try:
                            os.posix_fadvise(
                                f.fileno(),
                                disk_start,
                                min(remaining, 16 * 1024 * 1024),
                                os.POSIX_FADV_SEQUENTIAL,
                            )
                        except (AttributeError, OSError):
                            pass
                        first_chunk = hit_bytes is None
                        while remaining > 0:
                            read_sz = min(262144 if first_chunk else 1048576, remaining)
                            first_chunk = False
                            chunk = await asyncio.to_thread(f.read, read_sz)
                            if not chunk:
                                break
                            remaining -= len(chunk)
                            yield chunk

                if row["kind"] == "video":
                    range_headers["X-Folio-Cache"] = "ram-vprefix" if hit_bytes else "disk"
                return StreamingResponse(_range_gen(), status_code=206, media_type=mime_type, headers=range_headers)

        if row["kind"] == "image" and request.query_params.get("download") != "1":
            ram_hit = thumbs_inst.get_ram_raw(row)
            if ram_hit is not None:
                return Response(
                    content=ram_hit[0],
                    media_type=ram_hit[1] or mime_type,
                    headers={**base_headers, "X-Folio-Cache": "ram"},
                )
            ram_fill_cap = min(16 * 1024 * 1024, max(thumbs_inst.get_raw_direct_bytes(), 8 * 1024 * 1024))
            if 0 < file_size <= ram_fill_cap:
                def _read_all(p: str = abs_path) -> bytes:
                    with open(p, "rb") as f:
                        return f.read()

                raw_data = await asyncio.to_thread(_read_all)
                key = make_cache_key(row["rel_path"], float(row["mtime"]), int(row["size"]))
                thumbs_inst.ram_cache.put(f"raw:{key}", raw_data, mime_type)
                return Response(
                    content=raw_data,
                    media_type=mime_type,
                    headers={**base_headers, "X-Folio-Cache": "ram-fill"},
                )

        return FileResponse(abs_path, media_type=mime_type, headers=base_headers)

    async def api_live_video(request: Request) -> Response:
        thumbs_inst.note_foreground_activity()
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row or not row.get("live_type"):
            return JSONResponse({"error": "Not a live photo"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)

        live_type = str(row["live_type"])
        if live_type == "apple":
            vp = row.get("live_video_path") or ""
            if not vp:
                return JSONResponse({"error": "Companion video missing"}, status_code=404)
            try:
                src_path = assert_within_allowed_roots(vp, allowed_roots=app_config.ALLOWED_ROOTS)
            except ValueError:
                return JSONResponse({"error": "Forbidden"}, status_code=403)
            if not os.path.isfile(src_path):
                return JSONResponse({"error": "Companion video missing on disk"}, status_code=404)
            slice_offset = 0
            slice_size = os.path.getsize(src_path)
            vext = os.path.splitext(src_path)[1].lower()
            mime_type = _VIDEO_MIMES.get(vext, "video/quicktime")
        elif live_type == "motion":
            try:
                src_path = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
            except ValueError:
                return JSONResponse({"error": "Forbidden"}, status_code=403)
            if not os.path.isfile(src_path):
                return JSONResponse({"error": "File missing on disk"}, status_code=404)
            fsize = os.path.getsize(src_path)
            slice_offset = max(0, int(row.get("live_video_offset") or 0))
            slice_size = int(row.get("live_video_size") or 0)
            if slice_offset <= 0 or slice_size <= 0 or slice_offset + slice_size > fsize:
                return JSONResponse({"error": "Invalid motion slice"}, status_code=404)
            mime_type = "video/mp4"
        else:
            return JSONResponse({"error": "Unsupported live photo type"}, status_code=400)

        if request.query_params.get("transcode") == "1":
            temp_path: str | None = None
            in_path = src_path
            if live_type == "motion":
                def _extract_slice() -> str:
                    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                        tname = tf.name
                        with open(src_path, "rb") as sf:
                            sf.seek(slice_offset)
                            rem = slice_size
                            while rem > 0:
                                chunk = sf.read(min(524288, rem))
                                if not chunk:
                                    break
                                tf.write(chunk)
                                rem -= len(chunk)
                    return tname

                temp_path = await asyncio.to_thread(_extract_slice)
                in_path = temp_path

            cmd = [
                "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-i", in_path,
                "-map", "0:v:0",
                "-map", "0:a:0?",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "128k",
                "-movflags", "frag_keyframe+empty_moov+default_base_moof",
                "-f", "mp4",
                "pipe:1",
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            async def _stream_live_mp4():
                try:
                    assert proc.stdout is not None
                    while True:
                        chunk = await proc.stdout.read(65536)
                        if not chunk:
                            break
                        yield chunk
                finally:
                    if proc.returncode is None:
                        try:
                            proc.terminate()
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                    if temp_path:
                        try:
                            os.unlink(temp_path)
                        except OSError:
                            pass

            return StreamingResponse(_stream_live_mp4(), media_type="video/mp4", headers={"Cache-Control": "no-store"})

        st = os.stat(src_path)
        etag = f'"{st.st_ino}-{int(st.st_mtime)}-{slice_offset}-{slice_size}"'
        base_headers = {
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Cache-Control": "public, max-age=86400",
        }

        def _make_slice_gen(abs_start: int, length: int):
            async def _gen():
                with open(src_path, "rb") as f:
                    f.seek(abs_start)
                    remaining = length
                    while remaining > 0:
                        chunk = await asyncio.to_thread(f.read, min(524288, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        yield chunk

            return _gen()

        range_header = request.headers.get("range")
        if range_header:
            m = _RANGE_RE.match(range_header.strip())
            if m:
                start_s, end_s = m.groups()
                if start_s == "" and end_s != "":
                    suffix_len = int(end_s)
                    start = max(0, slice_size - suffix_len)
                    end = slice_size - 1
                else:
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else slice_size - 1
                if start >= slice_size or start > end:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{slice_size}"})
                end = min(end, slice_size - 1)
                length = end - start + 1
                headers = {
                    **base_headers,
                    "Content-Range": f"bytes {start}-{end}/{slice_size}",
                    "Content-Length": str(length),
                }
                return StreamingResponse(_make_slice_gen(slice_offset + start, length), status_code=206, media_type=mime_type, headers=headers)

        if live_type == "apple":
            return FileResponse(src_path, media_type=mime_type, headers=base_headers)

        return StreamingResponse(
            _make_slice_gen(slice_offset, slice_size),
            status_code=200,
            media_type=mime_type,
            headers={**base_headers, "Content-Length": str(slice_size)},
        )

    async def api_transcode(request: Request) -> Response:
        thumbs_inst.note_foreground_activity()
        media_id = int(request.path_params["media_id"])
        row = db_inst.get_media_by_id(media_id)
        if not row or row["kind"] != "video":
            return JSONResponse({"error": "Not found"}, status_code=404)
        if not _can_read_media(request, row):
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        try:
            abs_path = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
        except ValueError:
            return JSONResponse({"error": "Forbidden"}, status_code=403)
        if not os.path.isfile(abs_path):
            return JSONResponse({"error": "File missing"}, status_code=404)

        try:
            seek = max(0.0, float(request.query_params.get("t", "0")))
        except ValueError:
            seek = 0.0
        mode = (request.query_params.get("mode") or "auto").strip().lower()
        if mode not in ("auto", "remux", "encode"):
            mode = "auto"

        can_remux = False
        if mode == "remux":
            can_remux = True
        elif mode == "auto":
            probe = await asyncio.to_thread(thumbs_inst.probe_video_streams, row, abs_path)
            v_codec = (probe.get("v_codec") or "").lower()
            v_pix_fmt = (probe.get("v_pix_fmt") or "").lower()
            can_remux = (v_codec == "h264") and (v_pix_fmt in ("yuv420p", "yuvj420p"))

        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
        if seek > 0:
            cmd.extend(["-ss", f"{seek:.2f}"])
        cmd.extend(["-i", abs_path, "-map", "0:v:0", "-map", "0:a:0?"])
        if can_remux:
            cmd.extend([
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "160k",
                "-ac", "2",
                "-avoid_negative_ts", "make_zero",
            ])
            transcode_tag = "remux"
        else:
            cmd.extend([
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "22",
                "-g", "48",
                "-pix_fmt", "yuv420p",
                "-vf", "scale='min(1920,iw)':-2",
                "-c:a", "aac",
                "-b:a", "128k",
                "-ac", "2",
            ])
            transcode_tag = "encode"
        cmd.extend(["-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"])

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        async def _stream_mp4():
            try:
                assert proc.stdout is not None
                while True:
                    chunk = await proc.stdout.read(65536)
                    if not chunk:
                        break
                    yield chunk
            finally:
                if proc.returncode is None:
                    try:
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=2.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

        return StreamingResponse(
            _stream_mp4(),
            media_type="video/mp4",
            headers={"Cache-Control": "no-store", "X-Folio-Transcode": transcode_tag},
        )

    async def index_page(_request: Request) -> FileResponse:
        return FileResponse(INDEX_HTML, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    async def favicon_ico(_request: Request) -> FileResponse:
        return FileResponse(FAVICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    routes = [
        Route("/", index_page),
        Route("/favicon.ico", favicon_ico, methods=["GET"]),
        Route("/api/health", api_health, methods=["GET"]),
        Route("/api/ui-state", api_ui_state_get, methods=["GET"]),
        Route("/api/ui-state", api_ui_state_save, methods=["PUT", "POST"]),
        Route("/api/ui-state", api_ui_state_delete, methods=["DELETE"]),
        Route("/api/ui-state/settings", api_ui_state_settings_patch, methods=["PATCH", "POST"]),
        Route("/api/timeline", api_timeline, methods=["GET"]),
        Route("/api/timeline/months", api_timeline_months, methods=["GET"]),
        Route("/api/tree", api_tree, methods=["GET"]),
        Route("/api/browse", api_browse, methods=["GET"]),
        Route("/api/discover", api_discover, methods=["GET"]),
        Route("/api/random-album", api_random_album, methods=["GET"]),
        Route("/api/search", api_search, methods=["GET"]),
        Route("/api/fs/dirs", api_fs_dirs, methods=["GET"]),
        Route("/api/libraries", api_libraries_list, methods=["GET"]),
        Route("/api/libraries", api_libraries_add, methods=["POST"]),
        Route("/api/libraries/{lib_id:int}", api_libraries_patch, methods=["PATCH"]),
        Route("/api/libraries/{lib_id:int}", api_libraries_delete, methods=["DELETE"]),
        Route("/api/albums", api_albums_list, methods=["GET"]),
        Route("/api/albums", api_albums_create, methods=["POST"]),
        Route("/api/albums/{album_id:int}", api_albums_detail, methods=["GET"]),
        Route("/api/albums/{album_id:int}", api_albums_patch, methods=["PATCH"]),
        Route("/api/albums/{album_id:int}", api_albums_delete, methods=["DELETE"]),
        Route("/api/albums/{album_id:int}/media", api_albums_add_media, methods=["POST"]),
        Route("/api/albums/{album_id:int}/media", api_albums_remove_media, methods=["DELETE"]),
        Route("/api/albums/{album_id:int}/sources", api_albums_sources_list, methods=["GET"]),
        Route("/api/albums/{album_id:int}/sources", api_albums_sources_remove, methods=["DELETE"]),
        Route("/api/albums/{album_id:int}/sources/sync", api_albums_sources_sync, methods=["POST"]),
        Route("/api/favorite/dir", api_favorite_dir, methods=["POST"]),
        Route("/api/favorite/media", api_favorite_media, methods=["POST"]),
        Route("/api/dir/cover", api_dir_cover, methods=["POST"]),
        Route("/api/media/rename", api_media_rename, methods=["POST"]),
        Route("/api/dir/rename", api_dir_rename, methods=["POST"]),
        Route("/api/media/move", api_media_move, methods=["POST"]),
        Route("/api/media/copy", api_media_copy, methods=["POST"]),
        Route("/api/media/{media_id:int}/exif", api_media_exif, methods=["GET"]),
        Route("/api/media/{media_id:int}/tags", api_media_tags_get, methods=["GET"]),
        Route("/api/media/{media_id:int}/tags", api_media_tags_add, methods=["POST"]),
        Route("/api/media/{media_id:int}/tags", api_media_tags_del, methods=["DELETE"]),
        Route("/api/thumb/{media_id:int}/refresh", api_thumb_refresh, methods=["POST"]),
        Route("/api/trash", api_trash_list, methods=["GET"]),
        Route("/api/trash/move", api_trash_move, methods=["POST"]),
        Route("/api/trash/restore", api_trash_restore, methods=["POST"]),
        Route("/api/trash/delete", api_trash_delete, methods=["POST"]),
        Route("/api/trash/empty", api_trash_empty, methods=["POST"]),
        Route("/api/scan", api_scan, methods=["POST"]),
        Route("/api/scan/status", api_scan_status, methods=["GET"]),
        Route("/api/watcher/status", api_watcher_status, methods=["GET"]),
        Route("/api/watcher/config", api_watcher_config_patch, methods=["PATCH"]),
        Route("/api/watcher/reload", api_watcher_reload, methods=["POST"]),
        Route("/api/tasks", api_tasks_list, methods=["GET"]),
        Route("/api/tasks/enqueue", api_tasks_enqueue, methods=["POST"]),
        Route("/api/tasks/reorder", api_tasks_reorder, methods=["POST"]),
        Route("/api/tasks/{job_id:int}/promote", api_tasks_promote, methods=["POST"]),
        Route("/api/tasks/{job_id:int}/cancel", api_tasks_cancel, methods=["POST"]),
        Route("/api/tasks/pause", api_tasks_pause, methods=["POST"]),
        Route("/api/tasks/clear", api_tasks_clear, methods=["POST"]),
        Route("/api/tasks/schedule", api_tasks_schedule_get, methods=["GET"]),
        Route("/api/tasks/schedule", api_tasks_schedule_patch, methods=["PATCH"]),
        Route("/api/warmup/toggle", api_warmup_toggle, methods=["POST"]),
        Route("/api/cache/config", api_cache_config_patch, methods=["PATCH"]),
        Route("/api/cache/clear-ram", api_cache_clear_ram, methods=["POST"]),
        Route("/api/cache/clear-lg", api_cache_clear_ram, methods=["POST"]),
        Route("/api/thumb/prefetch", api_thumb_prefetch, methods=["POST"]),
        Route("/api/thumbs/batch", api_thumbs_batch, methods=["POST"]),
        Route("/api/ai/status", api_ai_status, methods=["GET"]),
        Route("/api/ai/config", api_ai_config_patch, methods=["PATCH"]),
        Route("/api/ai/model/download", api_ai_model_download, methods=["POST"]),
        Route("/api/ai/model/probe", api_ai_model_probe, methods=["POST"]),
        Route("/api/ai/model/recheck", api_ai_model_recheck, methods=["POST"]),
        Route("/api/ai/index", api_ai_index, methods=["POST"]),
        Route("/api/ai/classify", api_ai_classify, methods=["POST"]),
        Route("/api/ai/reset", api_ai_reset, methods=["POST"]),
        Route("/api/ai/search", api_ai_search, methods=["GET"]),
        Route("/api/ai/similar/{media_id:int}", api_ai_similar, methods=["GET"]),
        Route("/api/ai/categories", api_ai_categories, methods=["GET"]),
        Route("/api/ai/categories/{category:path}", api_ai_category_media, methods=["GET"]),
        Route("/api/ai/duplicates", api_ai_duplicates, methods=["GET"]),
        Route("/api/map/summary", api_map_summary, methods=["GET"]),
        Route("/api/map/media", api_map_media, methods=["GET"]),
        Route("/api/map/index", api_map_index, methods=["POST"]),
        Route("/api/faces/status", api_faces_status, methods=["GET"]),
        Route("/api/faces/config", api_faces_config_patch, methods=["PATCH"]),
        Route("/api/faces/model/download", api_faces_download, methods=["POST"]),
        Route("/api/faces/model/probe", api_faces_probe, methods=["POST"]),
        Route("/api/faces/model/recheck", api_faces_recheck, methods=["POST"]),
        Route("/api/faces/index", api_faces_index, methods=["POST"]),
        Route("/api/faces/cluster", api_faces_cluster, methods=["POST"]),
        Route("/api/faces/reset", api_faces_reset, methods=["POST"]),
        Route("/api/faces/thumb/{face_id:int}", api_face_thumb, methods=["GET"]),
        Route("/api/people", api_people_list, methods=["GET"]),
        Route("/api/people/merge", api_people_merge, methods=["POST"]),
        Route("/api/people/{person_id:int}", api_person_detail, methods=["GET"]),
        Route("/api/people/{person_id:int}", api_person_patch, methods=["PATCH"]),
        Route("/api/media/{media_id:int}/faces", api_media_faces, methods=["GET"]),
        Route("/api/auth/status", api_auth_status, methods=["GET"]),
        Route("/api/auth/setup", api_auth_setup, methods=["POST"]),
        Route("/api/auth/login", api_auth_login, methods=["POST"]),
        Route("/api/auth/logout", api_auth_logout, methods=["POST"]),
        Route("/api/auth/password", api_auth_password, methods=["POST"]),
        Route("/api/auth/settings", api_auth_settings_patch, methods=["PATCH"]),
        Route("/api/users", api_users_list, methods=["GET"]),
        Route("/api/users", api_users_create, methods=["POST"]),
        Route("/api/users/{user_id:int}", api_users_patch, methods=["PATCH"]),
        Route("/api/users/{user_id:int}", api_users_delete, methods=["DELETE"]),
        Route("/api/thumb/{media_id:int}", api_thumb, methods=["GET"]),
        Route("/api/preview/{media_id:int}.webp", api_video_preview, methods=["GET"]),
        Route("/api/raw/{media_id:int}", api_raw, methods=["GET"]),
        Route("/api/live/{media_id:int}", api_live_video, methods=["GET"]),
        Route("/api/transcode/{media_id:int}", api_transcode, methods=["GET"]),
        Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"),
    ]

    class _AuthASGIFilter:
        def __init__(self, inner_app: Any) -> None:
            self.app = inner_app

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            if scope.get("type") != "http":
                await self.app(scope, receive, send)
                return
            req = Request(scope, receive)
            tok = req.cookies.get(SESSION_COOKIE_NAME)
            if not tok:
                hdr = req.headers.get("authorization", "")
                if hdr.lower().startswith("bearer "):
                    tok = hdr[7:].strip()
            user = auth_inst.get_user_by_token(tok) if tok else None
            scope.setdefault("state", {})["user"] = user
            if auth_inst.is_auth_enabled():
                p = scope.get("path", "")
                if p.startswith("/api/") and p not in (
                    "/api/health",
                    "/api/auth/status",
                    "/api/auth/setup",
                    "/api/auth/login",
                    "/api/auth/logout",
                ):
                    if user is None:
                        resp = JSONResponse({"error": "请先登录", "code": "auth_required"}, status_code=401)
                        await resp(scope, receive, send)
                        return
            await self.app(scope, receive, send)

    app_inst = Starlette(debug=False, routes=routes, lifespan=lifespan)
    app_inst.add_middleware(_AuthASGIFilter)
    return app_inst


app = create_app()


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, workers=1, access_log=False)
