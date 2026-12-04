"""File management, graphical host browsing, and 30-day same-volume Recycle Bin."""

import os
import posixpath
import shutil
import time
import uuid
from typing import Any

from . import config as app_config
from .config import (
    IGNORE_NAMES,
    IMAGE_EXTS,
    TRASH_DIR_NAME,
    TRASH_RETENTION_DAYS,
    VIDEO_EXTS,
    VOLUME_LABELS,
    assert_within_allowed_roots,
    is_within,
    like_prefix_bounds,
    natural_sort_key,
    norm_abs_path,
    parent_of,
    validate_single_name,
    volume_root_for,
)
from .db import FolioDB
from .scanner import Scanner


def _match_parent_ownership(target_path: str, parent_dir: str) -> None:
    try:
        st = os.stat(parent_dir)
        os.chown(target_path, st.st_uid, st.st_gid)
    except OSError:
        pass


def _unique_dest_path(target_dir: str, filename: str) -> str:
    candidate = posixpath.join(target_dir, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = posixpath.splitext(filename)
    idx = 1
    while True:
        cand = posixpath.join(target_dir, f"{stem} ({idx}){ext}")
        if not os.path.exists(cand):
            return cand
        idx += 1


def _require_writable_library(db: FolioDB, abs_path: str, allowed_roots: list[str] | None = None) -> dict[str, Any]:
    resolved = assert_within_allowed_roots(abs_path, allowed_roots=allowed_roots)
    lib = db.find_library_for_path(resolved, only_enabled=True)
    if lib is None:
        raise ValueError("该路径不属于任何已启用的图库")
    if not lib.get("writable"):
        raise PermissionError("该图库目录已设为只读，请在「设置 → 图库目录管理」中开启文件管理权限")
    return lib


def list_host_dirs(
    db: FolioDB,
    abs_path: str = "",
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    roots = allowed_roots if allowed_roots is not None else app_config.ALLOWED_ROOTS
    libs = db.list_libraries(only_enabled=False)
    lib_roots = {l["root_path"]: l for l in libs}

    norm = norm_abs_path(abs_path)
    if not norm:
        items = []
        for r in roots:
            rn = norm_abs_path(r)
            if not os.path.isdir(rn):
                continue
            items.append({
                "name": VOLUME_LABELS.get(rn, os.path.basename(rn) or rn),
                "path": rn,
                "is_volume": True,
                "is_library": rn in lib_roots,
            })
        return {"path": "", "parent": "", "items": items}

    resolved = assert_within_allowed_roots(norm, allowed_roots=roots)
    if not os.path.isdir(resolved):
        raise FileNotFoundError(f"目录不存在：{resolved}")

    items = []
    try:
        with os.scandir(resolved) as it:
            entries = []
            for entry in it:
                ename = entry.name
                if ename.startswith(".") or ename in IGNORE_NAMES:
                    continue
                try:
                    if entry.is_dir(follow_symlinks=True):
                        cpath = f"{resolved}/{ename}" if resolved != "/" else f"/{ename}"
                        entries.append((natural_sort_key(ename), ename, cpath))
                except OSError:
                    continue
            entries.sort(key=lambda x: x[0])
            for _, ename, cpath in entries:
                items.append({
                    "name": ename,
                    "path": cpath,
                    "is_volume": False,
                    "is_library": cpath in lib_roots,
                })
    except PermissionError as exc:
        raise PermissionError(f"无权读取目录：{resolved}") from exc

    vol = volume_root_for(resolved, allowed_roots=roots)
    par = "" if resolved == vol else parent_of(resolved)
    return {"path": resolved, "parent": par, "items": items}


def rename_media(
    db: FolioDB,
    thumbs: Any,
    media_id: int,
    new_name: str,
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    clean_name = validate_single_name(new_name)
    row = db.get_media_by_id(media_id)
    if not row:
        raise FileNotFoundError("文件不存在")
    old_abs = row["rel_path"]
    _require_writable_library(db, old_abs, allowed_roots=allowed_roots)
    if not os.path.isfile(old_abs):
        raise FileNotFoundError("磁盘上找不到原始文件")

    parent_dir = row["dir_path"]
    new_abs = posixpath.join(parent_dir, clean_name)
    if new_abs == old_abs:
        return row
    if os.path.exists(new_abs):
        raise FileExistsError(f"同目录下已存在同名文件：{clean_name}")

    ext = os.path.splitext(clean_name)[1].lower()
    if ext in IMAGE_EXTS:
        kind = "image"
    elif ext in VIDEO_EXTS:
        kind = "video"
    else:
        raise ValueError(f"不支持的文件扩展名：{ext or '无'}")

    os.rename(old_abs, new_abs)
    new_live_vp = row.get("live_video_path") or ""
    if row.get("live_type") == "apple" and new_live_vp and os.path.isfile(new_live_vp):
        comp_ext = posixpath.splitext(new_live_vp)[1]
        cand_comp = posixpath.join(parent_dir, posixpath.splitext(clean_name)[0] + comp_ext)
        if cand_comp != new_live_vp and not os.path.exists(cand_comp):
            try:
                os.rename(new_live_vp, cand_comp)
                new_live_vp = cand_comp
            except OSError:
                pass
    if thumbs is not None:
        try:
            thumbs.invalidate_media_cache(row)
        except Exception:
            pass

    with db._write_lock:
        c = db.conn()
        c.execute(
            "UPDATE media SET rel_path=?, name=?, name_sort=?, ext=?, kind=?, live_video_path=? WHERE id=?",
            (new_abs, clean_name, natural_sort_key(clean_name), ext, kind, new_live_vp, int(media_id)),
        )
        c.commit()
    return db.get_media_by_id(media_id)  # type: ignore[return-value]


def rename_directory(
    db: FolioDB,
    scanner: Scanner,
    abs_path: str,
    new_name: str,
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    clean_name = validate_single_name(new_name)
    old_abs = norm_abs_path(abs_path)
    lib = _require_writable_library(db, old_abs, allowed_roots=allowed_roots)
    if old_abs == lib["root_path"]:
        raise ValueError("不能直接重命名图库根目录本身，可在设置中修改图库显示名称")
    if not os.path.isdir(old_abs):
        raise FileNotFoundError("目录不存在")

    par = parent_of(old_abs)
    new_abs = posixpath.join(par, clean_name)
    if new_abs == old_abs:
        return db.get_directory(old_abs) or {}
    if os.path.exists(new_abs):
        raise FileExistsError(f"上级目录下已存在同名文件夹：{clean_name}")

    os.rename(old_abs, new_abs)

    pat, esc = like_prefix_bounds(old_abs)
    old_prefix_len = len(old_abs)
    with db._write_lock:
        c = db.conn()
        c.execute("BEGIN")
        # Rewrite directories
        sub_dirs = c.execute(
            f"SELECT path, parent_path FROM directories WHERE path = ? OR path LIKE ? ESCAPE '{esc}'",
            (old_abs, pat),
        ).fetchall()
        for dr in sub_dirs:
            op = dr["path"]
            np = new_abs + op[old_prefix_len:]
            npar = par if op == old_abs else (new_abs + dr["parent_path"][old_prefix_len:])
            if op == old_abs:
                c.execute(
                    "UPDATE directories SET path=?, parent_path=?, name=?, name_sort=? WHERE path=?",
                    (np, npar, clean_name, natural_sort_key(clean_name), op),
                )
            else:
                c.execute(
                    "UPDATE directories SET path=?, parent_path=? WHERE path=?",
                    (np, npar, op),
                )
        # Rewrite media rows preserving IDs, favorites, albums, tags
        m_rows = c.execute(
            f"SELECT id, rel_path, dir_path, live_video_path FROM media WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}'",
            (old_abs, pat),
        ).fetchall()
        for mr in m_rows:
            nrp = new_abs + mr["rel_path"][old_prefix_len:]
            ndp = new_abs + mr["dir_path"][old_prefix_len:]
            lvp = mr["live_video_path"] or ""
            nlvp = (new_abs + lvp[old_prefix_len:]) if lvp.startswith(old_abs + "/") else lvp
            c.execute("UPDATE media SET rel_path=?, dir_path=?, live_video_path=? WHERE id=?", (nrp, ndp, nlvp, int(mr["id"])))
        as_rows = c.execute(
            f"SELECT id, dir_path FROM album_sources WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}'",
            (old_abs, pat),
        ).fetchall()
        for ar in as_rows:
            ndp = new_abs + ar["dir_path"][old_prefix_len:]
            cur = c.execute("UPDATE OR IGNORE album_sources SET dir_path=? WHERE id=?", (ndp, int(ar["id"])))
            if cur.rowcount == 0:
                c.execute("DELETE FROM album_sources WHERE id=?", (int(ar["id"]),))
        c.commit()

    scanner.recompute_ancestors(par, lib["root_path"])
    return db.get_directory(new_abs) or {}


def move_media_items(
    db: FolioDB,
    scanner: Scanner,
    media_ids: list[int],
    target_dir: str,
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    dst_abs = assert_within_allowed_roots(target_dir, allowed_roots=allowed_roots)
    if not os.path.isdir(dst_abs):
        raise FileNotFoundError("目标目录不存在")
    dst_lib = _require_writable_library(db, dst_abs, allowed_roots=allowed_roots)

    moved = 0
    touched_dirs: set[tuple[str, str]] = {(dst_abs, dst_lib["root_path"])}
    for mid in media_ids:
        row = db.get_media_by_id(int(mid))
        if not row or not os.path.isfile(row["rel_path"]):
            continue
        src_abs = row["rel_path"]
        src_lib = _require_writable_library(db, src_abs, allowed_roots=allowed_roots)
        if row["dir_path"] == dst_abs:
            continue
        final_dst = _unique_dest_path(dst_abs, row["name"])
        try:
            os.rename(src_abs, final_dst)
        except OSError:
            shutil.copy2(src_abs, final_dst)
            _match_parent_ownership(final_dst, dst_abs)
            if os.path.getsize(final_dst) != os.path.getsize(src_abs):
                os.unlink(final_dst)
                raise IOError("跨盘移动校验大小不一致，已中止")
            os.unlink(src_abs)

        final_name = posixpath.basename(final_dst)
        final_live_vp = row.get("live_video_path") or ""
        if row.get("live_type") == "apple" and final_live_vp and os.path.isfile(final_live_vp):
            comp_ext = posixpath.splitext(final_live_vp)[1]
            comp_name = posixpath.splitext(final_name)[0] + comp_ext
            comp_dst = _unique_dest_path(dst_abs, comp_name)
            try:
                os.rename(final_live_vp, comp_dst)
                final_live_vp = comp_dst
            except OSError:
                try:
                    shutil.copy2(final_live_vp, comp_dst)
                    _match_parent_ownership(comp_dst, dst_abs)
                    if os.path.getsize(comp_dst) == os.path.getsize(final_live_vp):
                        os.unlink(final_live_vp)
                        final_live_vp = comp_dst
                    else:
                        os.unlink(comp_dst)
                except OSError:
                    pass
        with db._write_lock:
            c = db.conn()
            c.execute(
                "UPDATE media SET library_id=?, rel_path=?, dir_path=?, name=?, name_sort=?, live_video_path=? WHERE id=?",
                (int(dst_lib["id"]), final_dst, dst_abs, final_name, natural_sort_key(final_name), final_live_vp, int(mid)),
            )
            c.commit()
        touched_dirs.add((row["dir_path"], src_lib["root_path"]))
        moved += 1

    # Ensure destination directory row exists if scanning newly created/unindexed target
    if db.get_directory(dst_abs) is None:
        scanner.scan(dst_abs)
    for dpath, lroot in touched_dirs:
        scanner.recompute_ancestors(dpath, lroot)
    return {"moved": moved, "target_dir": dst_abs}


def copy_media_items(
    db: FolioDB,
    scanner: Scanner,
    media_ids: list[int],
    target_dir: str,
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    dst_abs = assert_within_allowed_roots(target_dir, allowed_roots=allowed_roots)
    if not os.path.isdir(dst_abs):
        raise FileNotFoundError("目标目录不存在")
    _require_writable_library(db, dst_abs, allowed_roots=allowed_roots)

    copied = 0
    for mid in media_ids:
        row = db.get_media_by_id(int(mid))
        if not row or not os.path.isfile(row["rel_path"]):
            continue
        src_abs = row["rel_path"]
        final_dst = _unique_dest_path(dst_abs, row["name"])
        shutil.copy2(src_abs, final_dst)
        _match_parent_ownership(final_dst, dst_abs)
        comp_vp = row.get("live_video_path") or ""
        if row.get("live_type") == "apple" and comp_vp and os.path.isfile(comp_vp):
            comp_ext = posixpath.splitext(comp_vp)[1]
            comp_name = posixpath.splitext(posixpath.basename(final_dst))[0] + comp_ext
            comp_dst = posixpath.join(dst_abs, comp_name)
            if not os.path.exists(comp_dst):
                shutil.copy2(comp_vp, comp_dst)
                _match_parent_ownership(comp_dst, dst_abs)
        copied += 1

    if copied > 0:
        scanner.scan(dst_abs)
    return {"copied": copied, "target_dir": dst_abs}


def _trash_root_for(abs_path: str, allowed_roots: list[str] | None = None) -> str:
    vol = volume_root_for(abs_path, allowed_roots=allowed_roots)
    trash_root = posixpath.join(vol, TRASH_DIR_NAME)
    os.makedirs(trash_root, exist_ok=True)
    _match_parent_ownership(trash_root, vol)
    return trash_root


def trash_media_items(
    db: FolioDB,
    scanner: Scanner,
    media_ids: list[int],
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    now = time.time()
    expires = now + TRASH_RETENTION_DAYS * 86400
    trashed = 0
    touched_dirs: set[tuple[str, str]] = set()

    for mid in media_ids:
        row = db.get_media_by_id(int(mid))
        if not row:
            continue
        src_abs = row["rel_path"]
        lib = _require_writable_library(db, src_abs, allowed_roots=allowed_roots)
        trash_root = _trash_root_for(src_abs, allowed_roots=allowed_roots)
        token = f"{int(now)}_{uuid.uuid4().hex[:8]}_{row['name']}"
        trash_abs = posixpath.join(trash_root, token)

        if os.path.isfile(src_abs):
            os.rename(src_abs, trash_abs)

        aux_orig = ""
        aux_trash = ""
        comp_vp = row.get("live_video_path") or ""
        if row.get("live_type") == "apple" and comp_vp and os.path.isfile(comp_vp):
            aux_orig = comp_vp
            aux_name = posixpath.basename(comp_vp)
            aux_trash = posixpath.join(trash_root, f"{int(now)}_{uuid.uuid4().hex[:8]}_{aux_name}")
            os.rename(comp_vp, aux_trash)

        db.add_trash_item({
            "library_id": int(lib["id"]),
            "orig_path": src_abs,
            "orig_dir": row["dir_path"],
            "trash_path": trash_abs,
            "name": row["name"],
            "kind": row["kind"],
            "is_dir": 0,
            "size": int(row["size"]),
            "item_count": 1,
            "deleted_at": now,
            "expires_at": expires,
            "aux_orig_path": aux_orig,
            "aux_trash_path": aux_trash,
        })
        with db._write_lock:
            c = db.conn()
            c.execute("DELETE FROM media WHERE id=?", (int(mid),))
            c.execute("DELETE FROM album_media WHERE media_id=?", (int(mid),))
            c.execute("DELETE FROM media_tags WHERE media_id=?", (int(mid),))
            c.commit()
        touched_dirs.add((row["dir_path"], lib["root_path"]))
        trashed += 1

    for dpath, lroot in touched_dirs:
        scanner.recompute_ancestors(dpath, lroot)
    return {"trashed": trashed}


def trash_directory(
    db: FolioDB,
    scanner: Scanner,
    abs_path: str,
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    target = norm_abs_path(abs_path)
    lib = _require_writable_library(db, target, allowed_roots=allowed_roots)
    if target == lib["root_path"]:
        raise ValueError("不能删除图库根目录本身；如需移除请在「设置」中移除该图库映射")
    if not os.path.isdir(target):
        raise FileNotFoundError("目录不存在")

    dir_info = db.get_directory(target)
    total_size = int(dir_info["total_bytes"]) if dir_info else 0
    item_cnt = (int(dir_info["total_images"]) + int(dir_info["total_videos"])) if dir_info else 0

    now = time.time()
    expires = now + TRASH_RETENTION_DAYS * 86400
    trash_root = _trash_root_for(target, allowed_roots=allowed_roots)
    dname = posixpath.basename(target)
    trash_abs = posixpath.join(trash_root, f"{int(now)}_{uuid.uuid4().hex[:8]}_{dname}")
    os.rename(target, trash_abs)

    orig_par = parent_of(target)
    tid = db.add_trash_item({
        "library_id": int(lib["id"]),
        "orig_path": target,
        "orig_dir": orig_par,
        "trash_path": trash_abs,
        "name": dname,
        "kind": "dir",
        "is_dir": 1,
        "size": total_size,
        "item_count": max(1, item_cnt),
        "deleted_at": now,
        "expires_at": expires,
    })

    pat, esc = like_prefix_bounds(target)
    with db._write_lock:
        c = db.conn()
        c.execute("BEGIN")
        m_ids = [
            int(r["id"]) for r in c.execute(
                f"SELECT id FROM media WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}'",
                (target, pat),
            ).fetchall()
        ]
        for start in range(0, len(m_ids), 500):
            chunk = m_ids[start:start + 500]
            ph = ",".join("?" for _ in chunk)
            c.execute(f"DELETE FROM album_media WHERE media_id IN ({ph})", chunk)
            c.execute(f"DELETE FROM media_tags WHERE media_id IN ({ph})", chunk)
        c.execute(f"DELETE FROM media WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}'", (target, pat))
        c.execute(f"DELETE FROM directories WHERE path = ? OR path LIKE ? ESCAPE '{esc}'", (target, pat))
        c.commit()

    scanner.recompute_ancestors(orig_par, lib["root_path"])
    return {"trashed": 1, "trash_id": tid}


def restore_trash_items(
    db: FolioDB,
    scanner: Scanner,
    trash_ids: list[int],
) -> dict[str, Any]:
    restored = 0
    rescan_dirs: set[str] = set()
    for tid in trash_ids:
        item = db.get_trash_item(int(tid))
        if not item:
            continue
        tpath = item["trash_path"]
        orig_dir = item["orig_dir"]
        orig_path = item["orig_path"]
        os.makedirs(orig_dir, exist_ok=True)
        _match_parent_ownership(orig_dir, parent_of(orig_dir))

        dest = orig_path
        if os.path.exists(dest):
            dest = _unique_dest_path(orig_dir, item["name"])

        if os.path.exists(tpath):
            os.rename(tpath, dest)
        aux_tpath = item.get("aux_trash_path") or ""
        aux_opath = item.get("aux_orig_path") or ""
        if aux_tpath and os.path.exists(aux_tpath):
            dest_stem = posixpath.splitext(posixpath.basename(dest))[0]
            aux_ext = posixpath.splitext(aux_opath or aux_tpath)[1]
            aux_dest = posixpath.join(orig_dir, dest_stem + aux_ext)
            if os.path.exists(aux_dest):
                aux_dest = _unique_dest_path(orig_dir, posixpath.basename(aux_dest))
            os.rename(aux_tpath, aux_dest)
        db.remove_trash_item(int(tid))
        rescan_dirs.add(orig_dir)
        restored += 1

    for d in sorted(rescan_dirs):
        lib = db.find_library_for_path(d, only_enabled=True)
        if lib and os.path.isdir(d):
            scanner.scan(d)
    return {"restored": restored}


def _safe_delete_trash_path(trash_path: str, allowed_roots: list[str] | None = None) -> None:
    norm = norm_abs_path(trash_path)
    roots = allowed_roots if allowed_roots is not None else app_config.ALLOWED_ROOTS
    valid = any(
        is_within(norm, posixpath.join(norm_abs_path(r), TRASH_DIR_NAME))
        and norm != posixpath.join(norm_abs_path(r), TRASH_DIR_NAME)
        for r in roots
    )
    if not valid:
        raise ValueError(f"拒绝删除非回收站安全路径：{trash_path}")
    if os.path.isdir(norm) and not os.path.islink(norm):
        shutil.rmtree(norm, ignore_errors=False)
    elif os.path.lexists(norm):
        os.unlink(norm)


def delete_trash_permanently(
    db: FolioDB,
    trash_ids: list[int],
    allowed_roots: list[str] | None = None,
) -> dict[str, Any]:
    deleted = 0
    for tid in trash_ids:
        item = db.get_trash_item(int(tid))
        if not item:
            continue
        _safe_delete_trash_path(item["trash_path"], allowed_roots=allowed_roots)
        if item.get("aux_trash_path"):
            _safe_delete_trash_path(item["aux_trash_path"], allowed_roots=allowed_roots)
        db.remove_trash_item(int(tid))
        deleted += 1
    return {"deleted": deleted}


def empty_trash(db: FolioDB, allowed_roots: list[str] | None = None) -> dict[str, Any]:
    items = db.list_trash()
    return delete_trash_permanently(db, [int(i["id"]) for i in items], allowed_roots=allowed_roots)


def purge_expired_trash(db: FolioDB, allowed_roots: list[str] | None = None) -> int:
    expired = db.list_expired_trash()
    if not expired:
        return 0
    res = delete_trash_permanently(db, [int(i["id"]) for i in expired], allowed_roots=allowed_roots)
    return int(res["deleted"])
