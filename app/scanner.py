"""Multi-library incremental directory-tree & media scanner for Folio v2."""

from collections import defaultdict
import json
import os
import threading
import time
from typing import Any

from .config import (
    IGNORE_NAMES,
    IMAGE_EXTS,
    VIDEO_EXTS,
    format_day_key,
    is_within,
    like_prefix_bounds,
    natural_sort_key,
    norm_abs_path,
    now_iso,
    parent_of,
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
    path, library_id, parent_path, name, name_sort, depth, mtime,
    direct_images, direct_videos, total_images, total_videos, total_bytes,
    latest_mtime, direct_subdirs, cover_media_ids, scan_gen
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(path) DO UPDATE SET
    library_id = excluded.library_id,
    parent_path = excluded.parent_path,
    name = excluded.name,
    name_sort = excluded.name_sort,
    depth = excluded.depth,
    mtime = excluded.mtime,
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


class Scanner:
    """Fast os.scandir incremental scanner supporting multi-library & subtree scopes."""

    def __init__(self, db: FolioDB) -> None:
        self.db = db
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self.last_changed_ids: list[int] = []
        self._status: dict[str, Any] = {
            "running": False,
            "scope_path": "",
            "phase": "idle",
            "dirs_scanned": 0,
            "files_scanned": 0,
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

    def start_async(self, scope_path: str = "", on_complete: Any = None) -> bool:
        if self._run_lock.locked():
            return False

        def _worker() -> None:
            try:
                self.scan(scope_path=scope_path)
            finally:
                if on_complete:
                    try:
                        on_complete()
                    except Exception:
                        pass

        t = threading.Thread(target=_worker, name="folio-scanner", daemon=True)
        t.start()
        return True

    def scan(self, scope_path: str = "") -> dict[str, Any]:
        norm_scope = norm_abs_path(scope_path)
        with self._run_lock:
            t0 = time.time()
            self.last_changed_ids = []
            self._update_status(
                running=True,
                scope_path=norm_scope,
                phase="walking",
                dirs_scanned=0,
                files_scanned=0,
                new_files=0,
                elapsed_sec=0.0,
                last_error=None,
                _started_at=t0,
            )
            try:
                gen = self.db.next_scan_gen()
                dirs_cnt = 0
                files_cnt = 0
                all_changed_ids: list[int] = []

                if not norm_scope:
                    libs = self.db.list_libraries(only_enabled=True)
                    for lib in libs:
                        if not os.path.isdir(lib["root_path"]):
                            continue
                        d_c, f_c, c_ids = self._scan_subtree(
                            lib=lib,
                            root_scope=lib["root_path"],
                            is_lib_root=True,
                            gen=gen,
                            base_dirs=dirs_cnt,
                            base_files=files_cnt,
                        )
                        dirs_cnt += d_c
                        files_cnt += f_c
                        all_changed_ids.extend(c_ids)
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
                    d_c, f_c, c_ids = self._scan_subtree(
                        lib=lib,
                        root_scope=norm_scope,
                        is_lib_root=(norm_scope == lib["root_path"]),
                        gen=gen,
                        base_dirs=0,
                        base_files=0,
                    )
                    dirs_cnt = d_c
                    files_cnt = f_c
                    all_changed_ids.extend(c_ids)

                elapsed = round(time.time() - t0, 2)
                done_iso = now_iso()
                self.last_changed_ids = all_changed_ids
                if not norm_scope:
                    self.db.set_kv("last_scan_at", done_iso)
                    self.db.set_kv("last_scan_sec", str(elapsed))
                self._update_status(
                    running=False,
                    phase="idle",
                    dirs_scanned=dirs_cnt,
                    files_scanned=files_cnt,
                    new_files=len(all_changed_ids),
                    elapsed_sec=elapsed,
                    last_completed_at=done_iso,
                    last_elapsed_sec=elapsed,
                )
                return {**self.status(), "new_media_ids": all_changed_ids}
            except Exception as exc:
                self._update_status(running=False, phase="error", last_error=str(exc))
                raise

    def _scan_subtree(
        self,
        lib: dict[str, Any],
        root_scope: str,
        is_lib_root: bool,
        gen: int,
        base_dirs: int,
        base_files: int,
    ) -> tuple[int, int, list[int]]:
        lib_id = int(lib["id"])
        lib_root = lib["root_path"]
        lib_depth_base = lib_root.count("/")
        dir_meta: dict[str, dict[str, Any]] = {}
        batch: list[tuple[Any, ...]] = []
        changed_paths: list[str] = []
        dirs_cnt = 0
        files_cnt = 0

        # Snapshot existing (mtime, size, live fields, gps fields) to spot newly added, modified, or unpaired media files
        existing_map: dict[str, tuple[float, int, str, str, int, int, int, Any, Any, str, int]] = {}
        c_read = self.db.conn()
        if is_lib_root:
            ex_rows = c_read.execute(
                "SELECT rel_path, mtime, size, live_type, live_video_path, live_video_offset, live_video_size, live_checked, gps_lat, gps_lon, location_name, gps_checked FROM media WHERE library_id = ?",
                (lib_id,),
            ).fetchall()
        else:
            pat, esc = like_prefix_bounds(root_scope)
            ex_rows = c_read.execute(
                f"SELECT rel_path, mtime, size, live_type, live_video_path, live_video_offset, live_video_size, live_checked, gps_lat, gps_lon, location_name, gps_checked FROM media WHERE library_id = ? AND (dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}')",
                (lib_id, root_scope, pat),
            ).fetchall()
        for r in ex_rows:
            existing_map[str(r["rel_path"])] = (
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

        def _probe_dur(vp: str) -> float | None:
            _, _, dur, _ = ffprobe_video(vp, timeout=4.0)
            return dur

        stack: list[str] = [root_scope]
        while stack:
            cur_abs = stack.pop()
            try:
                cur_stat = os.stat(cur_abs)
                dir_mtime = float(cur_stat.st_mtime)
            except OSError:
                dir_mtime = 0.0

            is_this_lib_root = cur_abs == lib_root
            depth = 1 if is_this_lib_root else (cur_abs.count("/") - lib_depth_base + 1)
            parent_path = "" if is_this_lib_root else parent_of(cur_abs)
            name = lib["name"] if is_this_lib_root else cur_abs.rsplit("/", 1)[-1]

            dir_meta[cur_abs] = {
                "path": cur_abs,
                "library_id": lib_id,
                "parent_path": parent_path,
                "name": name,
                "name_sort": natural_sort_key(name),
                "depth": depth,
                "mtime": dir_mtime,
                "direct_subdirs": 0,
                "direct_images": 0,
                "direct_videos": 0,
                "direct_bytes": 0,
                "direct_latest_mtime": 0.0,
            }
            dirs_cnt += 1

            sub_list: list[str] = []
            dir_media: list[tuple[str, str, str, str, int, float]] = []
            try:
                with os.scandir(cur_abs) as it:
                    for entry in it:
                        ename = entry.name
                        if ename.startswith(".") or ename in IGNORE_NAMES:
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=True):
                                child_abs = f"{cur_abs}/{ename}" if cur_abs != "/" else f"/{ename}"
                                sub_list.append(child_abs)
                            elif entry.is_file(follow_symlinks=True):
                                ext = os.path.splitext(ename)[1].lower()
                                if ext in IMAGE_EXTS:
                                    kind = "image"
                                elif ext in VIDEO_EXTS:
                                    kind = "video"
                                else:
                                    continue
                                st = entry.stat(follow_symlinks=True)
                                if st.st_size <= 0:
                                    continue
                                file_abs = f"{cur_abs}/{ename}" if cur_abs != "/" else f"/{ename}"
                                dir_media.append((ename, ext, kind, file_abs, int(st.st_size), float(st.st_mtime)))
                        except OSError:
                            continue
            except OSError:
                pass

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

                prev_img = existing_map.get(img_abs)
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

            dm = dir_meta[cur_abs]
            check_motion_now = not is_lib_root and len(dir_media) <= 2000
            for idx_m, (ename, ext, kind, file_abs, fsize, fmtime) in enumerate(dir_media):
                if idx_m in paired_vid_indices:
                    dm["direct_bytes"] += fsize
                    if fmtime > 86400 and fmtime > dm["direct_latest_mtime"]:
                        dm["direct_latest_mtime"] = fmtime
                    continue

                if kind == "image":
                    dm["direct_images"] += 1
                else:
                    dm["direct_videos"] += 1
                dm["direct_bytes"] += fsize
                if fmtime > 86400 and fmtime > dm["direct_latest_mtime"]:
                    dm["direct_latest_mtime"] = fmtime

                prev = existing_map.get(file_abs)
                unchanged = prev is not None and prev[0] == fmtime and prev[1] == fsize
                live_type = ""
                live_video_path = ""
                live_video_offset = 0
                live_video_size = 0
                live_checked = 1

                if idx_m in img_to_live_pair:
                    vid_abs, vid_size, _ = img_to_live_pair[idx_m]
                    live_type = "apple"
                    live_video_path = vid_abs
                    live_video_offset = 0
                    live_video_size = vid_size
                    live_checked = 1
                elif kind == "image":
                    if unchanged and prev[2] == "apple":
                        # Companion video disappeared or stopped matching; re-check embedded Motion Photo
                        if ext in LIVE_IMAGE_EXTS:
                            off, vsz = detect_embedded_motion_photo(file_abs, fsize)
                            if off > 0 and vsz > 0:
                                live_type = "motion"
                                live_video_offset = off
                                live_video_size = vsz
                        live_checked = 1
                    elif unchanged and prev[6] == 1:
                        live_type, live_video_path, live_video_offset, live_video_size, live_checked = (
                            prev[2],
                            prev[3],
                            prev[4],
                            prev[5],
                            1,
                        )
                    elif ext in LIVE_IMAGE_EXTS and ((not unchanged) or check_motion_now):
                        off, vsz = detect_embedded_motion_photo(file_abs, fsize)
                        if off > 0 and vsz > 0:
                            live_type = "motion"
                            live_video_offset = off
                            live_video_size = vsz
                        live_checked = 1
                    elif unchanged:
                        live_type, live_video_path, live_video_offset, live_video_size, live_checked = (
                            prev[2],
                            prev[3],
                            prev[4],
                            prev[5],
                            prev[6],
                        )
                else:
                    live_checked = 1

                pair_changed = (
                    unchanged
                    and (
                        (prev[2] != live_type)
                        or (prev[3] != live_video_path)
                        or (prev[5] != live_video_size)
                    )
                )
                if not unchanged or pair_changed:
                    changed_paths.append(file_abs)

                gps_lat: float | None = None
                gps_lon: float | None = None
                location_name = ""
                gps_checked = 0
                if unchanged and prev[10] == 1:
                    gps_lat, gps_lon, location_name, gps_checked = prev[7], prev[8], prev[9], 1
                elif (not unchanged) or check_motion_now:
                    gps_lat, gps_lon, location_name = extract_media_gps(file_abs, kind)
                    gps_checked = 1
                elif unchanged:
                    gps_lat, gps_lon, location_name, gps_checked = prev[7], prev[8], prev[9], prev[10]

                batch.append((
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
                files_cnt += 1
                if len(batch) >= 2000:
                    self._flush_media(batch)
                    batch.clear()
                    self._update_status(
                        dirs_scanned=base_dirs + dirs_cnt,
                        files_scanned=base_files + files_cnt,
                    )

            dir_meta[cur_abs]["direct_subdirs"] = len(sub_list)
            for sub_p in reversed(sub_list):
                stack.append(sub_p)
            if dirs_cnt % 100 == 0:
                self._update_status(
                    dirs_scanned=base_dirs + dirs_cnt,
                    files_scanned=base_files + files_cnt,
                )

        if batch:
            self._flush_media(batch)
            batch.clear()

        self._update_status(
            phase="aggregating",
            dirs_scanned=base_dirs + dirs_cnt,
            files_scanned=base_files + files_cnt,
        )
        self._prune_and_aggregate(lib, root_scope, is_lib_root, dir_meta, gen)
        changed_ids: list[int] = []
        if changed_paths:
            c_id = self.db.conn()
            for start in range(0, len(changed_paths), 500):
                chunk = changed_paths[start:start + 500]
                ph = ",".join("?" for _ in chunk)
                for r in c_id.execute(
                    f"SELECT id FROM media WHERE rel_path IN ({ph})", chunk
                ).fetchall():
                    changed_ids.append(int(r["id"]))
        return dirs_cnt, files_cnt, changed_ids

    def _flush_media(self, batch: list[tuple[Any, ...]]) -> None:
        with self.db._write_lock:
            c = self.db.conn()
            c.execute("BEGIN")
            c.executemany(UPSERT_MEDIA_SQL, batch)
            c.commit()

    def _prune_and_aggregate(
        self,
        lib: dict[str, Any],
        root_scope: str,
        is_lib_root: bool,
        scanned_dirs: dict[str, dict[str, Any]],
        gen: int,
    ) -> None:
        lib_id = int(lib["id"])
        lib_root = lib["root_path"]
        with self.db._write_lock:
            c = self.db.conn()
            c.execute("BEGIN")

            pat, esc = like_prefix_bounds(root_scope)
            if is_lib_root:
                c.execute("DELETE FROM media WHERE library_id = ? AND scan_gen < ?", (lib_id, gen))
            else:
                c.execute(
                    f"DELETE FROM media WHERE library_id = ? AND (dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}') AND scan_gen < ?",
                    (lib_id, root_scope, pat, gen),
                )

            dir_ids_img: dict[str, list[int]] = defaultdict(list)
            dir_ids_vid: dict[str, list[int]] = defaultdict(list)
            if is_lib_root:
                media_cursor = c.execute(
                    "SELECT id, dir_path, kind FROM media WHERE library_id = ? ORDER BY dir_path, name_sort ASC",
                    (lib_id,),
                )
            else:
                media_cursor = c.execute(
                    f"SELECT id, dir_path, kind FROM media WHERE library_id = ? AND (dir_path = ? OR dir_path LIKE ? ESCAPE '{esc}') ORDER BY dir_path, name_sort ASC",
                    (lib_id, root_scope, pat),
                )
            for mrow in media_cursor:
                if mrow["kind"] == "image":
                    dir_ids_img[mrow["dir_path"]].append(int(mrow["id"]))
                else:
                    dir_ids_vid[mrow["dir_path"]].append(int(mrow["id"]))

            children_map: dict[str, list[str]] = defaultdict(list)
            for p, info in scanned_dirs.items():
                if info["parent_path"] in scanned_dirs:
                    children_map[info["parent_path"]].append(p)
            for p in children_map:
                children_map[p].sort(key=lambda x: scanned_dirs[x]["name_sort"])

            ordered_paths = sorted(scanned_dirs.keys(), key=lambda p: (-scanned_dirs[p]["depth"], p))
            agg_rows: list[tuple[Any, ...]] = []
            dir_covers: dict[str, list[int]] = {}
            dir_totals: dict[str, tuple[int, int, int, float]] = {}

            for p in ordered_paths:
                info = scanned_dirs[p]
                d_imgs = info["direct_images"]
                d_vids = info["direct_videos"]
                t_imgs = d_imgs
                t_vids = d_vids
                t_bytes = info["direct_bytes"]
                l_mtime = info["direct_latest_mtime"]

                covers = list(_pick_even_ids(dir_ids_img.get(p, []), 4))
                vid_candidates = _pick_even_ids(dir_ids_vid.get(p, []), 4)

                child_covers_pool: list[int] = []
                for ch in children_map.get(p, []):
                    ci, cv, cb, cm = dir_totals[ch]
                    t_imgs += ci
                    t_vids += cv
                    t_bytes += cb
                    if cm > l_mtime:
                        l_mtime = cm
                    for cid in dir_covers.get(ch, []):
                        if cid not in child_covers_pool:
                            child_covers_pool.append(cid)

                if l_mtime <= 0.0 and info["mtime"] > 86400:
                    l_mtime = info["mtime"]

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
                agg_rows.append((
                    p,
                    lib_id,
                    info["parent_path"],
                    info["name"],
                    info["name_sort"],
                    info["depth"],
                    info["mtime"],
                    d_imgs,
                    d_vids,
                    t_imgs,
                    t_vids,
                    t_bytes,
                    l_mtime,
                    info["direct_subdirs"],
                    json.dumps(covers),
                    gen,
                ))

            c.executemany(UPSERT_DIR_SQL, agg_rows)
            if is_lib_root:
                c.execute("DELETE FROM directories WHERE library_id = ? AND scan_gen < ?", (lib_id, gen))
            else:
                c.execute(
                    f"DELETE FROM directories WHERE library_id = ? AND (path = ? OR path LIKE ? ESCAPE '{esc}') AND scan_gen < ?",
                    (lib_id, root_scope, pat, gen),
                )

            if not is_lib_root:
                self.recompute_ancestors_in_tx(c, parent_of(root_scope), lib_root, gen)

            c.commit()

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
        direct_row = c.execute(
            """
            SELECT
                SUM(CASE WHEN kind='image' THEN 1 ELSE 0 END) AS di,
                SUM(CASE WHEN kind='video' THEN 1 ELSE 0 END) AS dv,
                COALESCE(SUM(size), 0) AS db,
                COALESCE(MAX(mtime), 0) AS dm
            FROM media WHERE dir_path = ?
            """,
            (dir_path,),
        ).fetchone()
        di = int(direct_row["di"] or 0)
        dv = int(direct_row["dv"] or 0)
        db = int(direct_row["db"] or 0)
        dm = float(direct_row["dm"] or 0)

        sub_rows = c.execute(
            """
            SELECT total_images, total_videos, total_bytes, latest_mtime, cover_media_ids
            FROM directories WHERE parent_path = ?
            ORDER BY name_sort ASC
            """,
            (dir_path,),
        ).fetchall()

        ti, tv, tb, lm = di, dv, db, dm
        covers: list[int] = [
            int(r["id"]) for r in c.execute(
                "SELECT id FROM media WHERE dir_path = ? AND kind = 'image' ORDER BY name_sort ASC LIMIT 4",
                (dir_path,),
            ).fetchall()
        ]
        for sr in sub_rows:
            ti += int(sr["total_images"])
            tv += int(sr["total_videos"])
            tb += int(sr["total_bytes"])
            if float(sr["latest_mtime"]) > lm:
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
            for r in c.execute(
                "SELECT id FROM media WHERE dir_path = ? AND kind = 'video' ORDER BY name_sort ASC LIMIT 4",
                (dir_path,),
            ).fetchall():
                if int(r["id"]) not in covers:
                    covers.append(int(r["id"]))
                if len(covers) >= 4:
                    break

        if scan_gen is not None:
            c.execute(
                """
                UPDATE directories SET
                    direct_images = ?, direct_videos = ?,
                    total_images = ?, total_videos = ?, total_bytes = ?,
                    latest_mtime = MAX(mtime, ?), direct_subdirs = ?,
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
                    latest_mtime = MAX(mtime, ?), direct_subdirs = ?,
                    cover_media_ids = ?
                WHERE path = ?
                """,
                (di, dv, ti, tv, tb, lm, len(sub_rows), json.dumps(covers[:4]), dir_path),
            )
