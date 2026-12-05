"""SQLite WAL v2 index store: multi-library, timeline, albums, tags, and recycle bin."""

import json
import os
import posixpath
import sqlite3
import threading
import time
from typing import Any

from .config import DB_PATH, DEFAULT_LIBRARY, is_within, like_prefix_bounds, natural_sort_key, norm_abs_path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS libraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    root_path TEXT UNIQUE NOT NULL,
    writable INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    ignore_patterns TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS directories (
    path TEXT PRIMARY KEY,
    library_id INTEGER NOT NULL,
    parent_path TEXT NOT NULL,
    name TEXT NOT NULL,
    name_sort TEXT NOT NULL,
    depth INTEGER NOT NULL,
    mtime REAL NOT NULL,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    direct_images INTEGER NOT NULL DEFAULT 0,
    direct_videos INTEGER NOT NULL DEFAULT 0,
    total_images INTEGER NOT NULL DEFAULT 0,
    total_videos INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    latest_mtime REAL NOT NULL DEFAULT 0,
    direct_subdirs INTEGER NOT NULL DEFAULT 0,
    cover_media_ids TEXT NOT NULL DEFAULT '[]',
    custom_cover_id INTEGER,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    fav_at REAL,
    scan_gen INTEGER NOT NULL DEFAULT 0,
    live_type TEXT NOT NULL DEFAULT '',
    live_video_path TEXT NOT NULL DEFAULT '',
    live_video_offset INTEGER NOT NULL DEFAULT 0,
    live_video_size INTEGER NOT NULL DEFAULT 0,
    live_checked INTEGER NOT NULL DEFAULT 0,
    gps_lat REAL,
    gps_lon REAL,
    location_name TEXT NOT NULL DEFAULT '',
    gps_checked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL,
    rel_path TEXT UNIQUE NOT NULL,
    dir_path TEXT NOT NULL,
    name TEXT NOT NULL,
    name_sort TEXT NOT NULL,
    ext TEXT NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    day_key TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration REAL,
    codec TEXT,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    fav_at REAL,
    scan_gen INTEGER NOT NULL DEFAULT 0,
    live_type TEXT NOT NULL DEFAULT '',
    live_video_path TEXT NOT NULL DEFAULT '',
    live_video_offset INTEGER NOT NULL DEFAULT 0,
    live_video_size INTEGER NOT NULL DEFAULT 0,
    live_checked INTEGER NOT NULL DEFAULT 0,
    gps_lat REAL,
    gps_lon REAL,
    location_name TEXT NOT NULL DEFAULT '',
    gps_checked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_media_id INTEGER,
    owner_user_id INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS album_media (
    album_id INTEGER NOT NULL,
    media_id INTEGER NOT NULL,
    added_at REAL NOT NULL,
    PRIMARY KEY (album_id, media_id)
);

CREATE TABLE IF NOT EXISTS album_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    album_id INTEGER NOT NULL,
    dir_path TEXT NOT NULL,
    recursive INTEGER NOT NULL DEFAULT 1,
    added_at REAL NOT NULL,
    UNIQUE(album_id, dir_path)
);

CREATE TABLE IF NOT EXISTS media_tags (
    media_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (media_id, tag)
);

CREATE TABLE IF NOT EXISTS trash_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL,
    orig_path TEXT NOT NULL,
    orig_dir TEXT NOT NULL,
    trash_path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    is_dir INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0,
    item_count INTEGER NOT NULL DEFAULT 1,
    deleted_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    aux_orig_path TEXT NOT NULL DEFAULT '',
    aux_trash_path TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kv_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type TEXT NOT NULL,
    title TEXT NOT NULL,
    scope_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    priority INTEGER NOT NULL DEFAULT 100,
    progress INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);

CREATE INDEX IF NOT EXISTS idx_dirs_lib_parent ON directories(library_id, parent_path, name_sort);
CREATE INDEX IF NOT EXISTS idx_dirs_parent_name ON directories(parent_path, name_sort);
CREATE INDEX IF NOT EXISTS idx_dirs_parent_mtime ON directories(parent_path, latest_mtime DESC);
CREATE INDEX IF NOT EXISTS idx_dirs_latest_mtime ON directories(latest_mtime DESC);
CREATE INDEX IF NOT EXISTS idx_dirs_fav ON directories(is_favorite, fav_at DESC);

CREATE INDEX IF NOT EXISTS idx_media_lib ON media(library_id);
CREATE INDEX IF NOT EXISTS idx_media_dir_kind_name ON media(dir_path, kind, name_sort);
CREATE INDEX IF NOT EXISTS idx_media_dir_name ON media(dir_path, name_sort);
CREATE INDEX IF NOT EXISTS idx_media_dir_mtime ON media(dir_path, mtime DESC);
CREATE INDEX IF NOT EXISTS idx_media_dir_size ON media(dir_path, size DESC);
CREATE INDEX IF NOT EXISTS idx_media_mtime ON media(mtime DESC, name_sort ASC);
CREATE INDEX IF NOT EXISTS idx_media_day_mtime ON media(day_key DESC, mtime DESC);
CREATE INDEX IF NOT EXISTS idx_media_fav ON media(is_favorite, fav_at DESC);

CREATE INDEX IF NOT EXISTS idx_album_media_mid ON album_media(media_id);
CREATE INDEX IF NOT EXISTS idx_album_sources_album ON album_sources(album_id);
CREATE INDEX IF NOT EXISTS idx_media_tags_tag ON media_tags(tag);
CREATE INDEX IF NOT EXISTS idx_trash_expires ON trash_items(expires_at);

CREATE TABLE IF NOT EXISTS media_embeddings (
    media_id INTEGER PRIMARY KEY,
    model_id TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vec BLOB NOT NULL,
    frame_vecs BLOB,
    video_enhanced INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS media_ai_categories (
    media_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    score REAL NOT NULL,
    PRIMARY KEY (media_id, category)
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    cover_face_id INTEGER,
    hidden INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    media_id INTEGER NOT NULL,
    person_id INTEGER,
    bbox_json TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    vec BLOB NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS media_face_done (
    media_id INTEGER PRIMARY KEY,
    face_count INTEGER NOT NULL DEFAULT 0,
    scanned_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    last_login_at REAL
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    user_agent TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS user_libraries (
    user_id INTEGER NOT NULL,
    library_id INTEGER NOT NULL,
    can_write INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, library_id)
);

CREATE TABLE IF NOT EXISTS user_favorites (
    user_id INTEGER NOT NULL,
    target_type TEXT NOT NULL,
    target_key TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (user_id, target_type, target_key)
);

CREATE INDEX IF NOT EXISTS idx_media_emb_model ON media_embeddings(model_id);
CREATE INDEX IF NOT EXISTS idx_ai_cat_score ON media_ai_categories(category, score DESC);
CREATE INDEX IF NOT EXISTS idx_faces_media ON faces(media_id);
CREATE INDEX IF NOT EXISTS idx_faces_person ON faces(person_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_uid ON user_sessions(user_id);

CREATE TRIGGER IF NOT EXISTS media_ai_ad AFTER DELETE ON media BEGIN
    DELETE FROM media_embeddings WHERE media_id = old.id;
    DELETE FROM media_ai_categories WHERE media_id = old.id;
    DELETE FROM album_media WHERE media_id = old.id;
    DELETE FROM faces WHERE media_id = old.id;
    DELETE FROM media_face_done WHERE media_id = old.id;
    DELETE FROM user_favorites WHERE target_type = 'media' AND target_key = CAST(old.id AS TEXT);
END;
"""


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _lib_scope_sql(alias: str, allowed_lib_ids: set[int] | None) -> tuple[str, list[Any]]:
    if allowed_lib_ids is None:
        return "", []
    ids = sorted(int(x) for x in allowed_lib_ids)
    if not ids:
        return " AND 1 = 0", []
    ph = ",".join("?" for _ in ids)
    return f" AND {alias}.library_id IN ({ph})", ids


def _dir_subtree_range_sql(col: str, dir_path: str) -> tuple[str, list[Any]]:
    norm = norm_abs_path(dir_path)
    if norm == "/":
        return f"{col} >= ?", ["/"]
    return f"({col} = ? OR ({col} >= ? AND {col} < ?))", [norm, norm + "/", norm + "0"]


class FolioDB:
    """Thread-safe SQLite v2 store with thread-local read connections and a write lock."""

    def __init__(self, db_path: str = DB_PATH, seed_default_library: bool = True) -> None:
        self.db_path = db_path
        self._seed_default = seed_default_library
        self.fts_enabled: bool = False
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        self.init_schema()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            parent = os.path.dirname(self.db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            c = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30.0)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA temp_store=MEMORY")
            c.execute("PRAGMA mmap_size=268435456")
            c.execute("PRAGMA cache_size=-65536")
            c.execute("PRAGMA busy_timeout=15000")
            self._local.conn = c
            with self._conns_lock:
                self._conns.append(c)
        return c

    def close_all(self) -> None:
        with self._conns_lock:
            for c in self._conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._conns.clear()
        if hasattr(self._local, "conn"):
            delattr(self._local, "conn")

    def init_schema(self) -> None:
        with self._write_lock:
            c = self.conn()
            # Detect v1 schema and migrate cleanly to v2
            has_kv = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='kv_state'"
            ).fetchone()
            schema_ver = "0"
            if has_kv:
                row = c.execute("SELECT value FROM kv_state WHERE key='schema_version'").fetchone()
                if row:
                    schema_ver = str(row["value"])
            if schema_ver != "2":
                has_dirs = c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='directories'"
                ).fetchone()
                if has_dirs:
                    cols = {r["name"] for r in c.execute("PRAGMA table_info(directories)").fetchall()}
                    if "library_id" not in cols:
                        c.executescript("DROP TABLE IF EXISTS media_fts; DROP TABLE IF EXISTS directories; DROP TABLE IF EXISTS media;")
            c.executescript(SCHEMA_SQL)
            media_cols = {r["name"] for r in c.execute("PRAGMA table_info(media)").fetchall()}
            if "live_type" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN live_type TEXT NOT NULL DEFAULT ''")
            if "live_video_path" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN live_video_path TEXT NOT NULL DEFAULT ''")
            if "live_video_offset" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN live_video_offset INTEGER NOT NULL DEFAULT 0")
            if "live_video_size" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN live_video_size INTEGER NOT NULL DEFAULT 0")
            if "live_checked" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN live_checked INTEGER NOT NULL DEFAULT 0")
            if "gps_lat" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN gps_lat REAL")
            if "gps_lon" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN gps_lon REAL")
            if "location_name" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN location_name TEXT NOT NULL DEFAULT ''")
            if "gps_checked" not in media_cols:
                c.execute("ALTER TABLE media ADD COLUMN gps_checked INTEGER NOT NULL DEFAULT 0")
            c.execute("CREATE INDEX IF NOT EXISTS idx_media_live ON media(live_type)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_media_gps ON media(gps_lat, gps_lon)")

            lib_cols = {r["name"] for r in c.execute("PRAGMA table_info(libraries)").fetchall()}
            if "ignore_patterns" not in lib_cols:
                c.execute("ALTER TABLE libraries ADD COLUMN ignore_patterns TEXT NOT NULL DEFAULT ''")

            dir_cols = {r["name"] for r in c.execute("PRAGMA table_info(directories)").fetchall()}
            if "mtime_ns" not in dir_cols:
                c.execute("ALTER TABLE directories ADD COLUMN mtime_ns INTEGER NOT NULL DEFAULT 0")

            album_cols = {r["name"] for r in c.execute("PRAGMA table_info(albums)").fetchall()}
            if "owner_user_id" not in album_cols:
                c.execute("ALTER TABLE albums ADD COLUMN owner_user_id INTEGER NOT NULL DEFAULT 0")

            # Ensure trigger covers face & favorite cleanup even on migrated DBs
            c.execute("DROP TRIGGER IF EXISTS media_ai_ad")
            c.execute(
                """
                CREATE TRIGGER media_ai_ad AFTER DELETE ON media BEGIN
                    DELETE FROM media_embeddings WHERE media_id = old.id;
                    DELETE FROM media_ai_categories WHERE media_id = old.id;
                    DELETE FROM album_media WHERE media_id = old.id;
                    DELETE FROM faces WHERE media_id = old.id;
                    DELETE FROM media_face_done WHERE media_id = old.id;
                    DELETE FROM user_favorites WHERE target_type = 'media' AND target_key = CAST(old.id AS TEXT);
                END
                """
            )

            trash_cols = {r["name"] for r in c.execute("PRAGMA table_info(trash_items)").fetchall()}
            if "aux_orig_path" not in trash_cols:
                c.execute("ALTER TABLE trash_items ADD COLUMN aux_orig_path TEXT NOT NULL DEFAULT ''")
            if "aux_trash_path" not in trash_cols:
                c.execute("ALTER TABLE trash_items ADD COLUMN aux_trash_path TEXT NOT NULL DEFAULT ''")

            task_cols = {r["name"] for r in c.execute("PRAGMA table_info(task_jobs)").fetchall()}
            if "priority" not in task_cols:
                c.execute("ALTER TABLE task_jobs ADD COLUMN priority INTEGER NOT NULL DEFAULT 100")
                c.execute("UPDATE task_jobs SET priority = 300 WHERE status = 'queued' AND job_type = 'scan'")
                c.execute("DROP INDEX IF EXISTS idx_task_jobs_status")
            c.execute("CREATE INDEX IF NOT EXISTS idx_task_jobs_status ON task_jobs(status, priority DESC, id ASC)")
            c.execute(
                "INSERT INTO kv_state(key, value) VALUES ('schema_version', '2') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            ns_row = c.execute("SELECT value FROM kv_state WHERE key='name_sort_v'").fetchone()
            if not ns_row or str(ns_row["value"]) != "2":
                d_updates = [(natural_sort_key(r["name"]), r["path"]) for r in c.execute("SELECT path, name FROM directories").fetchall()]
                if d_updates:
                    c.executemany("UPDATE directories SET name_sort=? WHERE path=?", d_updates)
                m_updates = [(natural_sort_key(r["name"]), int(r["id"])) for r in c.execute("SELECT id, name FROM media").fetchall()]
                if m_updates:
                    c.executemany("UPDATE media SET name_sort=? WHERE id=?", m_updates)
                c.execute(
                    "INSERT INTO kv_state(key, value) VALUES ('name_sort_v', '2') "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                )
            lm_row = c.execute("SELECT value FROM kv_state WHERE key='latest_mtime_v'").fetchone()
            if not lm_row or str(lm_row["value"]) != "2":
                media_max: dict[str, float] = {}
                for r in c.execute("SELECT dir_path, MAX(mtime) AS mx FROM media WHERE mtime > 86400 GROUP BY dir_path").fetchall():
                    media_max[str(r["dir_path"])] = float(r["mx"] or 0.0)
                dir_rows = c.execute("SELECT path, parent_path, depth, mtime FROM directories").fetchall()
                children_by_parent: dict[str, list[str]] = {}
                dir_info: dict[str, tuple[int, float]] = {}
                for r in dir_rows:
                    p = str(r["path"])
                    pp = str(r["parent_path"])
                    dir_info[p] = (int(r["depth"]), float(r["mtime"] or 0.0))
                    children_by_parent.setdefault(pp, []).append(p)
                ordered = sorted(dir_info.keys(), key=lambda x: (-dir_info[x][0], x))
                computed: dict[str, float] = {}
                updates: list[tuple[float, str]] = []
                for p in ordered:
                    best = media_max.get(p, 0.0)
                    for ch in children_by_parent.get(p, ()):
                        cm = computed.get(ch, 0.0)
                        if cm > best:
                            best = cm
                    if best <= 0.0:
                        dm = dir_info[p][1]
                        if dm > 86400:
                            best = dm
                    computed[p] = best
                    updates.append((best, p))
                if updates:
                    c.executemany("UPDATE directories SET latest_mtime=? WHERE path=?", updates)
                c.execute(
                    "INSERT INTO kv_state(key, value) VALUES ('latest_mtime_v', '2') "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                )
            if self._seed_default:
                lib_cnt = int(c.execute("SELECT COUNT(*) AS c FROM libraries").fetchone()["c"])
                if lib_cnt == 0 and DEFAULT_LIBRARY and os.path.isdir(DEFAULT_LIBRARY):
                    real_def = os.path.realpath(DEFAULT_LIBRARY).rstrip("/")
                    c.execute(
                        "INSERT INTO libraries(name, root_path, writable, enabled, created_at) VALUES (?, ?, 1, 1, ?)",
                        (os.path.basename(real_def) or "Pic", real_def, time.time()),
                    )
            self.fts_enabled = False
            try:
                c.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(
                        name, rel_path, content='media', content_rowid='id', tokenize='trigram'
                    );
                    CREATE TRIGGER IF NOT EXISTS media_fts_ai AFTER INSERT ON media BEGIN
                        INSERT INTO media_fts(rowid, name, rel_path) VALUES (new.id, new.name, new.rel_path);
                    END;
                    CREATE TRIGGER IF NOT EXISTS media_fts_ad AFTER DELETE ON media BEGIN
                        INSERT INTO media_fts(media_fts, rowid, name, rel_path) VALUES ('delete', old.id, old.name, old.rel_path);
                    END;
                    DROP TRIGGER IF EXISTS media_fts_au;
                    CREATE TRIGGER media_fts_au AFTER UPDATE OF name, rel_path ON media
                    WHEN old.name IS NOT new.name OR old.rel_path IS NOT new.rel_path
                    BEGIN
                        INSERT INTO media_fts(media_fts, rowid, name, rel_path) VALUES ('delete', old.id, old.name, old.rel_path);
                        INSERT INTO media_fts(rowid, name, rel_path) VALUES (new.id, new.name, new.rel_path);
                    END;
                    """
                )
                fts_row = c.execute("SELECT value FROM kv_state WHERE key='fts5_trigram_v1'").fetchone()
                if not fts_row or str(fts_row["value"]) != "1":
                    c.execute("INSERT INTO media_fts(media_fts) VALUES('rebuild')")
                    c.execute(
                        "INSERT INTO kv_state(key, value) VALUES ('fts5_trigram_v1', '1') "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                    )
                self.fts_enabled = True
            except sqlite3.OperationalError:
                self.fts_enabled = False
            c.commit()

    # --- KV & Scan Gen ---
    def next_scan_gen(self) -> int:
        with self._write_lock:
            c = self.conn()
            row = c.execute("SELECT value FROM kv_state WHERE key='scan_gen'").fetchone()
            nxt = (int(row["value"]) if row else 0) + 1
            c.execute(
                "INSERT INTO kv_state(key, value) VALUES ('scan_gen', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(nxt),),
            )
            c.commit()
            return nxt

    def set_kv(self, key: str, value: str) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                "INSERT INTO kv_state(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            c.commit()

    def get_kv(self, key: str, default: str | None = None) -> str | None:
        row = self.conn().execute("SELECT value FROM kv_state WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def get_ui_state_enabled(self) -> bool:
        return self.get_kv("ui_state_enabled", "1") != "0"

    def set_ui_state_enabled(self, enabled: bool) -> bool:
        val = bool(enabled)
        self.set_kv("ui_state_enabled", "1" if val else "0")
        return val

    def get_ui_state(self) -> dict[str, Any]:
        raw = self.get_kv("ui_state")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def save_ui_state(self, payload: dict[str, Any], force: bool = False) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("ui_state 必须是 JSON 对象")
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 65536:
            raise ValueError("ui_state 数据过大")
        with self._write_lock:
            c = self.conn()
            if payload and not force:
                row = c.execute("SELECT value FROM kv_state WHERE key='ui_state'").fetchone()
                if row:
                    try:
                        existing = json.loads(row["value"])
                    except Exception:
                        existing = None
                    if isinstance(existing, dict):
                        new_ts = payload.get("updatedAt")
                        old_ts = existing.get("updatedAt")
                        if (
                            isinstance(new_ts, (int, float))
                            and not isinstance(new_ts, bool)
                            and isinstance(old_ts, (int, float))
                            and not isinstance(old_ts, bool)
                            and new_ts < old_ts
                        ):
                            return existing
            c.execute(
                "INSERT INTO kv_state(key, value) VALUES ('ui_state', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (encoded,),
            )
            c.commit()
        return payload

    def reset_ui_state(self) -> dict[str, Any]:
        with self._write_lock:
            c = self.conn()
            c.execute("DELETE FROM kv_state WHERE key='ui_state'")
            c.commit()
        return {}

    # --- Libraries ---
    def list_libraries(self, only_enabled: bool = False, allowed_lib_ids: set[int] | None = None) -> list[dict[str, Any]]:
        where_parts: list[str] = ["1 = 1"]
        params: list[Any] = []
        if only_enabled:
            where_parts.append("l.enabled = 1")
        if allowed_lib_ids is not None:
            ids = sorted(int(x) for x in allowed_lib_ids)
            if not ids:
                return []
            ph = ",".join("?" for _ in ids)
            where_parts.append(f"l.id IN ({ph})")
            params.extend(ids)
        rows = self.conn().execute(
            f"""
            SELECT l.*,
                   COALESCE(d.total_images, 0) AS total_images,
                   COALESCE(d.total_videos, 0) AS total_videos,
                   COALESCE(d.total_bytes, 0) AS total_bytes,
                   COALESCE(d.direct_subdirs, 0) AS direct_subdirs
            FROM libraries l
            LEFT JOIN directories d ON d.path = l.root_path
            WHERE {' AND '.join(where_parts)}
            ORDER BY l.created_at ASC, l.id ASC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def get_library(self, lib_id: int) -> dict[str, Any] | None:
        row = self.conn().execute("SELECT * FROM libraries WHERE id=?", (int(lib_id),)).fetchone()
        return _row_to_dict(row)

    def find_library_for_path(self, path: str, only_enabled: bool = True) -> dict[str, Any] | None:
        norm = norm_abs_path(path)
        if not norm:
            return None
        best: dict[str, Any] | None = None
        for lib in self.list_libraries(only_enabled=only_enabled):
            if is_within(norm, lib["root_path"]):
                if best is None or len(lib["root_path"]) > len(best["root_path"]):
                    best = lib
        return best

    def add_library(
        self,
        root_path: str,
        name: str | None = None,
        writable: bool = True,
        ignore_patterns: str = "",
    ) -> dict[str, Any]:
        norm = norm_abs_path(root_path)
        lib_name = (name or "").strip() or os.path.basename(norm) or norm
        clean_ignore = (ignore_patterns or "").strip()
        with self._write_lock:
            c = self.conn()
            for existing in c.execute("SELECT id, root_path FROM libraries").fetchall():
                if norm == existing["root_path"]:
                    raise ValueError("该目录已添加到图库")
                if is_within(norm, existing["root_path"]) or is_within(existing["root_path"], norm):
                    raise ValueError(f"与已有图库目录存在包含重叠：{existing['root_path']}")
            cur = c.execute(
                "INSERT INTO libraries(name, root_path, writable, enabled, ignore_patterns, created_at) VALUES (?, ?, ?, 1, ?, ?)",
                (lib_name, norm, 1 if writable else 0, clean_ignore, time.time()),
            )
            c.commit()
            return self.get_library(int(cur.lastrowid))  # type: ignore[return-value]

    def update_library(
        self,
        lib_id: int,
        name: str | None = None,
        writable: bool | None = None,
        enabled: bool | None = None,
        ignore_patterns: str | None = None,
    ) -> dict[str, Any] | None:
        with self._write_lock:
            c = self.conn()
            cur = self.get_library(lib_id)
            if cur is None:
                return None
            new_name = (name or "").strip() or cur["name"]
            new_w = (1 if writable else 0) if writable is not None else int(cur["writable"])
            new_e = (1 if enabled else 0) if enabled is not None else int(cur["enabled"])
            new_ign = (
                str(ignore_patterns).strip()
                if ignore_patterns is not None
                else str(cur.get("ignore_patterns") or "")
            )
            c.execute(
                "UPDATE libraries SET name=?, writable=?, enabled=?, ignore_patterns=? WHERE id=?",
                (new_name, new_w, new_e, new_ign, int(lib_id)),
            )
            if new_e == 0:
                c.execute("DELETE FROM media WHERE library_id=?", (int(lib_id),))
                c.execute("DELETE FROM directories WHERE library_id=?", (int(lib_id),))
            c.commit()
            return self.get_library(lib_id)

    def delete_library(self, lib_id: int) -> bool:
        with self._write_lock:
            c = self.conn()
            cur = c.execute("DELETE FROM libraries WHERE id=?", (int(lib_id),))
            c.execute("DELETE FROM directories WHERE library_id=?", (int(lib_id),))
            c.execute("DELETE FROM media WHERE library_id=?", (int(lib_id),))
            c.commit()
            return cur.rowcount > 0

    def list_dir_states_in_scope(
        self,
        lib_id: int,
        scope_path: str,
        is_lib_root: bool,
    ) -> dict[str, dict[str, Any]]:
        """Load cached directory metadata for fast mtime_ns pruning and diffing."""
        c = self.conn()
        cols = (
            "path, parent_path, name, name_sort, depth, mtime, mtime_ns, "
            "direct_subdirs, direct_images, direct_videos, total_images, total_videos, "
            "total_bytes, latest_mtime, cover_media_ids"
        )
        if is_lib_root:
            rows = c.execute(
                f"SELECT {cols} FROM directories WHERE library_id = ?",
                (int(lib_id),),
            ).fetchall()
        else:
            pat, esc = like_prefix_bounds(scope_path)
            rows = c.execute(
                f"SELECT {cols} FROM directories WHERE library_id = ? AND (path = ? OR path LIKE ? ESCAPE '{esc}')",
                (int(lib_id), scope_path, pat),
            ).fetchall()
        return {str(r["path"]): dict(r) for r in rows}

    def list_indexed_dirs_for_enabled_libraries(self) -> list[dict[str, Any]]:
        """Return indexed directories across enabled libraries ordered top-down."""
        rows = self.conn().execute(
            """
            SELECT d.path, d.library_id, l.root_path, l.ignore_patterns
            FROM directories d
            JOIN libraries l ON l.id = d.library_id
            WHERE l.enabled = 1
            ORDER BY d.depth ASC, d.path ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Media & Directory Lookup ---
    def get_media_by_id(self, media_id: int) -> dict[str, Any] | None:
        row = self.conn().execute(
            """
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM media m
            LEFT JOIN libraries l ON l.id = m.library_id
            WHERE m.id = ?
            """,
            (int(media_id),),
        ).fetchone()
        return _row_to_dict(row)

    def get_media_by_ids(self, ids: list[int]) -> dict[int, dict[str, Any]]:
        clean = [int(x) for x in ids if x is not None]
        if not clean:
            return {}
        out: dict[int, dict[str, Any]] = {}
        for start in range(0, len(clean), 500):
            chunk = clean[start:start + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = self.conn().execute(
                f"""
                SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
                FROM media m
                LEFT JOIN libraries l ON l.id = m.library_id
                WHERE m.id IN ({placeholders})
                """,
                chunk,
            ).fetchall()
            for r in rows:
                out[int(r["id"])] = dict(r)
        return out

    def _hydrate_dir_covers(self, dir_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not dir_rows:
            return []
        libs = {int(l["id"]): l for l in self.list_libraries(only_enabled=False)}
        needed_ids: list[int] = []
        parsed_ids: list[list[int]] = []
        for d in dir_rows:
            try:
                raw_ids = json.loads(d.get("cover_media_ids") or "[]")
            except Exception:
                raw_ids = []
            merged: list[int] = []
            ccid = d.get("custom_cover_id")
            if ccid is not None:
                merged.append(int(ccid))
            for mid in raw_ids:
                imid = int(mid)
                if imid not in merged:
                    merged.append(imid)
                if len(merged) >= 4:
                    break
            merged = merged[:4]
            parsed_ids.append(merged)
            needed_ids.extend(merged)

        media_map = self.get_media_by_ids(list(dict.fromkeys(needed_ids)))
        out: list[dict[str, Any]] = []
        for d, cids in zip(dir_rows, parsed_ids):
            item = dict(d)
            lib = libs.get(int(item["library_id"])) if item.get("library_id") else None
            item["writable"] = bool(lib["writable"]) if lib else False
            item["lib_name"] = lib["name"] if lib else ""
            item["lib_root"] = lib["root_path"] if lib else ""
            covers = []
            for mid in cids:
                m = media_map.get(mid)
                if m:
                    covers.append({
                        "id": m["id"],
                        "kind": m["kind"],
                        "name": m["name"],
                        "width": m["width"],
                        "height": m["height"],
                        "duration": m["duration"],
                    })
            item["covers"] = covers
            out.append(item)
        return out

    def get_directory(self, path: str) -> dict[str, Any] | None:
        norm = norm_abs_path(path)
        if not norm:
            return None
        row = self.conn().execute("SELECT * FROM directories WHERE path=?", (norm,)).fetchone()
        if row is None:
            return None
        return self._hydrate_dir_covers([dict(row)])[0]

    def get_tree_children(
        self,
        parent_path: str,
        sort: str = "name",
        order: str = "asc",
        allowed_lib_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        norm = norm_abs_path(parent_path)
        dir_dir = "ASC" if str(order or "asc").lower() != "desc" else "DESC"
        sort_map = {
            "name": f"d.name_sort {dir_dir}",
            "mtime": f"d.latest_mtime {dir_dir}, d.name_sort ASC",
            "count": f"(d.total_images + d.total_videos) {dir_dir}, d.name_sort ASC",
            "size": f"d.total_bytes {dir_dir}, d.name_sort ASC",
        }
        order_sql = sort_map.get(sort, f"d.name_sort {dir_dir}")
        lib_sql, lib_params = _lib_scope_sql("d", allowed_lib_ids)
        rows = self.conn().execute(
            f"""
            SELECT d.path, d.library_id, d.parent_path, d.name, d.depth,
                   d.direct_images, d.direct_videos,
                   d.total_images, d.total_videos, d.total_bytes,
                   d.latest_mtime, d.direct_subdirs, d.is_favorite
            FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            WHERE d.parent_path = ?{lib_sql}
            ORDER BY {order_sql}
            """,
            [norm, *lib_params],
        ).fetchall()
        return [dict(r) for r in rows]

    def list_subdirs(
        self,
        parent_path: str,
        sort: str = "name",
        order: str = "asc",
        allowed_lib_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        norm = norm_abs_path(parent_path)
        dir_dir = "ASC" if order.lower() != "desc" else "DESC"
        sort_map = {
            "name": f"d.name_sort {dir_dir}",
            "mtime": f"d.latest_mtime {dir_dir}, d.name_sort ASC",
            "count": f"(d.total_images + d.total_videos) {dir_dir}, d.name_sort ASC",
            "size": f"d.total_bytes {dir_dir}, d.name_sort ASC",
        }
        order_sql = sort_map.get(sort, f"d.name_sort {dir_dir}")
        lib_sql, lib_params = _lib_scope_sql("d", allowed_lib_ids)
        rows = self.conn().execute(
            f"""
            SELECT d.* FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            WHERE d.parent_path = ?{lib_sql}
            ORDER BY {order_sql}
            """,
            [norm, *lib_params],
        ).fetchall()
        return self._hydrate_dir_covers([dict(r) for r in rows])

    def get_sibling_neighbors(
        self,
        cur_dir: dict[str, Any],
        sort: str = "name",
        order: str = "asc",
        allowed_lib_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        """Return previous/next directories (with cover thumbnails), falling back cross-level within the same library."""
        parent = norm_abs_path(cur_dir.get("parent_path") or "")
        cur_path = norm_abs_path(cur_dir.get("path") or "")
        cur_lib_id = int(cur_dir.get("library_id") or 0)
        dir_dir = "ASC" if str(order or "asc").lower() != "desc" else "DESC"
        sort_map = {
            "name": f"d.name_sort {dir_dir}",
            "mtime": f"d.latest_mtime {dir_dir}, d.name_sort ASC",
            "count": f"(d.total_images + d.total_videos) {dir_dir}, d.name_sort ASC",
            "size": f"d.total_bytes {dir_dir}, d.name_sort ASC",
        }
        order_sql = sort_map.get(sort, f"d.name_sort {dir_dir}")
        lib_sql, lib_params = _lib_scope_sql("d", allowed_lib_ids)
        rows = self.conn().execute(
            f"""
            SELECT d.path, d.parent_path, d.library_id,
                   d.direct_images, d.direct_videos,
                   d.total_images, d.total_videos
            FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            WHERE d.parent_path = ?{lib_sql}
            ORDER BY {order_sql}
            """,
            [parent, *lib_params],
        ).fetchall()
        sib_rows = [dict(r) for r in rows]
        paths = [str(r["path"]) for r in sib_rows]
        total = len(paths)
        try:
            idx = paths.index(cur_path)
        except ValueError:
            return {
                "prev": None,
                "next": None,
                "prev_cross_level": False,
                "next_cross_level": False,
                "index": 0,
                "total": total,
            }
        prev_dir: dict[str, Any] | None = None
        next_dir: dict[str, Any] | None = None
        prev_cross_level = False
        next_cross_level = False

        def _query_children(
            p_path: str,
            require_non_empty: bool = False,
            lib_id_filter: int | None = cur_lib_id,
        ) -> list[dict[str, Any]]:
            non_empty_sql = " AND (d.total_images + d.total_videos) > 0" if require_non_empty else ""
            lib_filter_sql = " AND d.library_id = ?" if (lib_id_filter and lib_id_filter > 0) else ""
            q_params: list[Any] = [p_path]
            if lib_filter_sql:
                q_params.append(lib_id_filter)
            q_params.extend(lib_params)
            c_rows = self.conn().execute(
                f"""
                SELECT d.path, d.parent_path, d.library_id,
                       d.direct_images, d.direct_videos,
                       d.total_images, d.total_videos
                FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE d.parent_path = ?{lib_filter_sql}{non_empty_sql}{lib_sql}
                ORDER BY {order_sql}
                """,
                q_params,
            ).fetchall()
            return [dict(r) for r in c_rows]

        def _descend_media_dir(start_row: dict[str, Any], side: str) -> str:
            curr = start_row
            row_lib = int(curr.get("library_id") or cur_lib_id or 0)
            if side == "first":
                for _ in range(16):
                    if int(curr["direct_images"] or 0) + int(curr["direct_videos"] or 0) > 0:
                        return str(curr["path"])
                    children = _query_children(str(curr["path"]), require_non_empty=True, lib_id_filter=row_lib)
                    if not children:
                        break
                    curr = children[0]
                return str(curr["path"])
            for _ in range(16):
                children = _query_children(str(curr["path"]), require_non_empty=True, lib_id_filter=row_lib)
                if not children:
                    break
                curr = children[-1]
            return str(curr["path"])

        for cand in reversed(sib_rows[:idx]):
            if int(cand["total_images"] or 0) + int(cand["total_videos"] or 0) <= 0:
                continue
            target_path = _descend_media_dir(cand, "last")
            prev_dir = self.get_directory(target_path)
            if prev_dir is not None:
                prev_cross_level = str(target_path) != str(cand["path"])
                break

        for cand in sib_rows[idx + 1:]:
            if int(cand["total_images"] or 0) + int(cand["total_videos"] or 0) <= 0:
                continue
            target_path = _descend_media_dir(cand, "first")
            next_dir = self.get_directory(target_path)
            if next_dir is not None:
                next_cross_level = str(target_path) != str(cand["path"])
                break

        if prev_dir is None and parent != "" and cur_lib_id > 0:
            node_parent = parent
            for _ in range(16):
                p_row = self.conn().execute(
                    """
                    SELECT d.path, d.parent_path, d.library_id,
                           d.direct_images, d.direct_videos,
                           d.total_images, d.total_videos
                    FROM directories d
                    WHERE d.path = ?
                    """,
                    (node_parent,),
                ).fetchone()
                if p_row is None or int(p_row["library_id"]) != cur_lib_id:
                    break
                if int(p_row["direct_images"] or 0) + int(p_row["direct_videos"] or 0) > 0:
                    prev_dir = self.get_directory(str(p_row["path"]))
                    prev_cross_level = prev_dir is not None
                    break
                gp_path = norm_abs_path(p_row["parent_path"] or "")
                if not gp_path:
                    break
                p_sibs = _query_children(gp_path, require_non_empty=False)
                p_paths = [str(r["path"]) for r in p_sibs]
                try:
                    p_idx = p_paths.index(str(p_row["path"]))
                except ValueError:
                    break
                for cand in reversed(p_sibs[:p_idx]):
                    if int(cand["total_images"] or 0) + int(cand["total_videos"] or 0) <= 0:
                        continue
                    target_path = _descend_media_dir(cand, "last")
                    prev_dir = self.get_directory(target_path)
                    if prev_dir is not None:
                        prev_cross_level = True
                        break
                if prev_dir is not None:
                    break
                node_parent = gp_path

        if next_dir is None and parent != "" and cur_lib_id > 0:
            node_parent = parent
            for _ in range(16):
                p_row = self.conn().execute(
                    """
                    SELECT d.path, d.parent_path, d.library_id,
                           d.direct_images, d.direct_videos,
                           d.total_images, d.total_videos
                    FROM directories d
                    WHERE d.path = ?
                    """,
                    (node_parent,),
                ).fetchone()
                if p_row is None or int(p_row["library_id"]) != cur_lib_id:
                    break
                gp_path = norm_abs_path(p_row["parent_path"] or "")
                if not gp_path:
                    break
                p_sibs = _query_children(gp_path, require_non_empty=False)
                p_paths = [str(r["path"]) for r in p_sibs]
                try:
                    p_idx = p_paths.index(str(p_row["path"]))
                except ValueError:
                    break
                for cand in p_sibs[p_idx + 1:]:
                    if int(cand["total_images"] or 0) + int(cand["total_videos"] or 0) <= 0:
                        continue
                    target_path = _descend_media_dir(cand, "first")
                    next_dir = self.get_directory(target_path)
                    if next_dir is not None:
                        next_cross_level = True
                        break
                if next_dir is not None:
                    break
                node_parent = gp_path

        return {
            "prev": prev_dir,
            "next": next_dir,
            "prev_cross_level": prev_cross_level,
            "next_cross_level": next_cross_level,
            "index": idx + 1,
            "total": total,
        }

    def list_media(
        self,
        dir_path: str,
        kind: str = "all",
        sort: str = "name",
        order: str = "asc",
        page: int = 1,
        page_size: int = 120,
        limit_override: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        norm = norm_abs_path(dir_path)
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        if limit_override is not None:
            fetch_limit = max(1, min(3600, int(limit_override)))
            offset = 0
        else:
            fetch_limit = page_size
            offset = (page - 1) * page_size

        where = ["m.dir_path = ?"]
        params: list[Any] = [norm]
        if kind in ("image", "video"):
            where.append("m.kind = ?")
            params.append(kind)
        elif kind == "live":
            where.append("m.live_type != ''")
        where_sql = " AND ".join(where)

        dir_sql = "ASC" if order.lower() != "desc" else "DESC"
        sort_map = {
            "name": f"m.name_sort {dir_sql}",
            "mtime": f"m.mtime {dir_sql}, m.name_sort ASC",
            "size": f"m.size {dir_sql}, m.name_sort ASC",
        }
        order_sql = sort_map.get(sort, f"m.name_sort {dir_sql}")

        c = self.conn()
        total = int(c.execute(f"SELECT COUNT(*) AS c FROM media m WHERE {where_sql}", params).fetchone()["c"])
        rows = c.execute(
            f"""
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [fetch_limit, offset],
        ).fetchall()
        return [dict(r) for r in rows], total

    def locate_media_index(
        self,
        dir_path: str,
        media_id: int,
        kind: str = "all",
        sort: str = "name",
        order: str = "asc",
    ) -> int | None:
        norm = norm_abs_path(dir_path)
        where = ["m.dir_path = ?"]
        params: list[Any] = [norm]
        if kind in ("image", "video"):
            where.append("m.kind = ?")
            params.append(kind)
        elif kind == "live":
            where.append("m.live_type != ''")
        where_sql = " AND ".join(where)
        dir_sql = "ASC" if order.lower() != "desc" else "DESC"
        sort_map = {
            "name": f"m.name_sort {dir_sql}",
            "mtime": f"m.mtime {dir_sql}, m.name_sort ASC",
            "size": f"m.size {dir_sql}, m.name_sort ASC",
        }
        order_sql = sort_map.get(sort, f"m.name_sort {dir_sql}")
        c = self.conn()
        rows = c.execute(
            f"""
            SELECT m.id FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE {where_sql}
            ORDER BY {order_sql}
            """,
            params,
        ).fetchall()
        target = int(media_id)
        for idx, r in enumerate(rows):
            if int(r["id"]) == target:
                return idx
        return None

    # --- Timeline (图库) ---
    def list_timeline(
        self,
        kind: str = "all",
        day: str | None = None,
        month: str | None = None,
        page: int = 1,
        page_size: int = 120,
        allowed_lib_ids: set[int] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        offset = (page - 1) * page_size

        where = ["l.enabled = 1"]
        params: list[Any] = []
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        if lib_sql:
            where.append(lib_sql.removeprefix(" AND "))
            params.extend(lib_params)
        if kind in ("image", "video"):
            where.append("m.kind = ?")
            params.append(kind)
        elif kind == "live":
            where.append("m.live_type != ''")
        if day:
            where.append("m.day_key = ?")
            params.append(day.strip())
        elif month:
            where.append("m.day_key LIKE ?")
            params.append(f"{month.strip()}%")
        where_sql = " AND ".join(where)

        c = self.conn()
        total = int(
            c.execute(
                f"SELECT COUNT(*) AS c FROM media m JOIN libraries l ON l.id = m.library_id WHERE {where_sql}",
                params,
            ).fetchone()["c"]
        )
        rows = c.execute(
            f"""
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {where_sql}
            ORDER BY m.mtime DESC, m.name_sort ASC
            LIMIT ? OFFSET ?
            """,
            params + [page_size, offset],
        ).fetchall()
        return [dict(r) for r in rows], total

    def list_timeline_months(self, kind: str = "all", allowed_lib_ids: set[int] | None = None) -> list[dict[str, Any]]:
        where = ["l.enabled = 1"]
        params: list[Any] = []
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        if lib_sql:
            where.append(lib_sql.removeprefix(" AND "))
            params.extend(lib_params)
        if kind in ("image", "video"):
            where.append("m.kind = ?")
            params.append(kind)
        elif kind == "live":
            where.append("m.live_type != ''")
        where_sql = " AND ".join(where)
        rows = self.conn().execute(
            f"""
            SELECT substr(m.day_key, 1, 7) AS month, COUNT(*) AS count
            FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {where_sql}
            GROUP BY month
            ORDER BY month DESC
            """,
            params,
        ).fetchall()
        return [{"month": r["month"], "count": int(r["count"])} for r in rows if r["month"]]

    # --- Discover & Search ---
    def discover_recent(self, limit: int = 36, offset: int = 0, allowed_lib_ids: set[int] | None = None) -> tuple[list[dict[str, Any]], int]:
        limit = max(1, min(120, int(limit)))
        offset = max(0, int(offset))
        c = self.conn()
        lib_sql, lib_params = _lib_scope_sql("d", allowed_lib_ids)
        total = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE (d.direct_images + d.direct_videos) > 0{lib_sql}
                """,
                lib_params,
            ).fetchone()["c"]
        )
        rows = c.execute(
            f"""
            SELECT d.* FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            WHERE (d.direct_images + d.direct_videos) > 0{lib_sql}
            ORDER BY d.latest_mtime DESC, d.name_sort ASC
            LIMIT ? OFFSET ?
            """,
            [*lib_params, limit, offset],
        ).fetchall()
        return self._hydrate_dir_covers([dict(r) for r in rows]), total

    def discover_random(
        self,
        limit: int = 24,
        scope: str = "",
        exclude: str = "",
        allowed_lib_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(60, int(limit)))
        norm = norm_abs_path(scope)
        excl = norm_abs_path(exclude)
        c = self.conn()
        lib_sql, lib_params = _lib_scope_sql("d", allowed_lib_ids)

        def _query(target_scope: str, target_excl: str) -> list[Any]:
            where = ["(d.direct_images + d.direct_videos) > 0"]
            params: list[Any] = []
            if lib_sql:
                where.append(lib_sql.removeprefix(" AND "))
                params.extend(lib_params)
            if target_scope:
                pat, esc = like_prefix_bounds(target_scope)
                where.append(f"(d.path = ? OR d.path LIKE ? ESCAPE '{esc}')")
                params.extend([target_scope, pat])
            if target_excl:
                where.append("d.path != ?")
                params.append(target_excl)
            params.append(limit)
            return c.execute(
                f"""
                SELECT d.* FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE {' AND '.join(where)}
                ORDER BY RANDOM()
                LIMIT ?
                """,
                params,
            ).fetchall()

        rows = _query(norm, excl)
        if not rows and norm:
            rows = _query("", excl)
        if not rows and excl:
            rows = _query("", "")
        return self._hydrate_dir_covers([dict(r) for r in rows])

    def discover_favorites(
        self,
        user_id: int = 0,
        allowed_lib_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        c = self.conn()
        lib_d_sql, lib_d_params = _lib_scope_sql("d", allowed_lib_ids)
        lib_m_sql, lib_m_params = _lib_scope_sql("m", allowed_lib_ids)
        if int(user_id or 0) > 0:
            dir_rows = c.execute(
                f"""
                SELECT d.* FROM user_favorites uf
                JOIN directories d ON d.path = uf.target_key
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE uf.user_id = ? AND uf.target_type = 'dir'{lib_d_sql}
                ORDER BY uf.created_at DESC, d.name_sort ASC
                """,
                [int(user_id), *lib_d_params],
            ).fetchall()
            media_rows = c.execute(
                f"""
                SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
                FROM user_favorites uf
                JOIN media m ON CAST(m.id AS TEXT) = uf.target_key
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE uf.user_id = ? AND uf.target_type = 'media'{lib_m_sql}
                ORDER BY uf.created_at DESC, m.name_sort ASC
                LIMIT 500
                """,
                [int(user_id), *lib_m_params],
            ).fetchall()
        else:
            dir_rows = c.execute(
                f"""
                SELECT d.* FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE d.is_favorite = 1{lib_d_sql}
                ORDER BY d.fav_at DESC, d.name_sort ASC
                """,
                lib_d_params,
            ).fetchall()
            media_rows = c.execute(
                f"""
                SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
                FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE m.is_favorite = 1{lib_m_sql}
                ORDER BY m.fav_at DESC, m.name_sort ASC
                LIMIT 500
                """,
                lib_m_params,
            ).fetchall()
        return {
            "dirs": self._hydrate_dir_covers([dict(r) for r in dir_rows]),
            "media": [dict(r) for r in media_rows],
        }

    def search(
        self,
        query: str,
        limit: int = 40,
        allowed_lib_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        q = (query or "").strip()
        if not q:
            return {"dirs": [], "media": []}
        limit = max(1, min(100, int(limit)))
        q_lower = q.casefold()
        like_pat = f"%{_escape_like(q_lower)}%"
        c = self.conn()
        lib_d_sql, lib_d_params = _lib_scope_sql("d", allowed_lib_ids)
        lib_m_sql, lib_m_params = _lib_scope_sql("m", allowed_lib_ids)

        dir_rows = c.execute(
            f"""
            SELECT d.* FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            WHERE (LOWER(d.name) LIKE ? ESCAPE '\\' OR LOWER(d.path) LIKE ? ESCAPE '\\'){lib_d_sql}
            ORDER BY CASE WHEN LOWER(d.name) LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END,
                     d.latest_mtime DESC, d.name_sort ASC
            LIMIT ?
            """,
            [like_pat, like_pat, *lib_d_params, like_pat, limit],
        ).fetchall()

        cand_cap = limit * 4
        cand_ids: list[int] = []
        seen_ids: set[int] = set()

        def _add_ids(ids_iter: Any) -> None:
            for r in ids_iter:
                mid = int(r[0])
                if mid not in seen_ids:
                    seen_ids.add(mid)
                    cand_ids.append(mid)
                    if len(cand_ids) >= cand_cap:
                        return

        # 1. Exact/substring tag & offline city location matches
        _add_ids(
            c.execute(
                "SELECT DISTINCT media_id FROM media_tags WHERE LOWER(tag) LIKE ? ESCAPE '\\' LIMIT ?",
                (like_pat, cand_cap),
            ).fetchall()
        )
        if len(cand_ids) < cand_cap:
            _add_ids(
                c.execute(
                    f"SELECT m.id FROM media m WHERE LOWER(m.location_name) LIKE ? ESCAPE '\\'{lib_m_sql} LIMIT ?",
                    [like_pat, *lib_m_params, cand_cap - len(cand_ids)],
                ).fetchall()
            )

        # 2. SQLite FTS5 trigram match (O(log N) for 3+ char queries)
        if self.fts_enabled and len(q) >= 3 and len(cand_ids) < cand_cap:
            fts_q = '"' + q.replace('"', '""') + '"'
            try:
                _add_ids(
                    c.execute(
                        "SELECT rowid FROM media_fts WHERE media_fts MATCH ? LIMIT ?",
                        (fts_q, cand_cap),
                    ).fetchall()
                )
            except sqlite3.OperationalError:
                pass

        # 3. Short query (<3 chars) or supplement fallback without expensive LEFT JOIN + ORDER BY
        if (not self.fts_enabled or len(q) < 3 or len(cand_ids) < limit) and len(cand_ids) < cand_cap:
            dir_paths = [d["path"] for d in dir_rows[:30]]
            if dir_paths:
                ph = ",".join("?" for _ in dir_paths)
                _add_ids(
                    c.execute(
                        f"SELECT m.id FROM media m WHERE m.dir_path IN ({ph}){lib_m_sql} ORDER BY m.mtime DESC LIMIT ?",
                        [*dir_paths, *lib_m_params, cand_cap - len(cand_ids)],
                    ).fetchall()
                )
            if len(cand_ids) < limit:
                _add_ids(
                    c.execute(
                        f"SELECT m.id FROM media m WHERE LOWER(m.name) LIKE ? ESCAPE '\\'{lib_m_sql} LIMIT ?",
                        [like_pat, *lib_m_params, cand_cap - len(cand_ids)],
                    ).fetchall()
                )

        media_rows: list[dict[str, Any]] = []
        if cand_ids:
            ph = ",".join("?" for _ in cand_ids)
            fetched = c.execute(
                f"""
                SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
                FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE m.id IN ({ph}){lib_m_sql}
                """,
                [*cand_ids, *lib_m_params],
            ).fetchall()
            media_rows = [dict(r) for r in fetched]
            media_rows.sort(
                key=lambda r: (
                    0 if q_lower in (r["name"] or "").casefold() else 1,
                    -float(r["mtime"]),
                    r["name_sort"],
                )
            )
            media_rows = media_rows[:limit]

        return {
            "dirs": self._hydrate_dir_covers([dict(r) for r in dir_rows]),
            "media": media_rows,
        }

    # --- Custom Albums (相册) ---
    @staticmethod
    def _path_covered_by(dir_path: str, sources: list[tuple[str, bool]]) -> bool:
        for src_dp, rec in sources:
            if dir_path == src_dp:
                return True
            if rec and (src_dp == "/" or dir_path.startswith(src_dp + "/")):
                return True
        return False

    def _compute_album_source_counts(
        self, album_ids: list[int], allowed_lib_ids: set[int] | None = None
    ) -> dict[int, int]:
        clean_ids = sorted({int(x) for x in album_ids if x is not None})
        if not clean_ids:
            return {}
        c = self.conn()
        ph = ",".join("?" for _ in clean_ids)
        linked_by_album: dict[int, list[tuple[str, bool]]] = {aid: [] for aid in clean_ids}
        linked_rows = c.execute(
            f"SELECT album_id, dir_path, recursive FROM album_sources WHERE album_id IN ({ph})",
            clean_ids,
        ).fetchall()
        for r in linked_rows:
            linked_by_album.setdefault(int(r["album_id"]), []).append((str(r["dir_path"]), bool(r["recursive"])))

        if allowed_lib_ids is not None and linked_rows:
            all_dps = sorted({str(r["dir_path"]) for r in linked_rows})
            dp_ph = ",".join("?" for _ in all_dps)
            lib_map = {
                str(dr["path"]): int(dr["library_id"])
                for dr in c.execute(f"SELECT path, library_id FROM directories WHERE path IN ({dp_ph})", all_dps).fetchall()
            }
            for aid, lst in list(linked_by_album.items()):
                linked_by_album[aid] = [
                    (dp, rec) for dp, rec in lst if dp not in lib_map or lib_map[dp] in allowed_lib_ids
                ]

        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        media_dir_rows = c.execute(
            f"""
            SELECT DISTINCT am.album_id, m.dir_path
            FROM album_media am
            JOIN media m ON m.id = am.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE am.album_id IN ({ph}){lib_sql}
            """,
            [*clean_ids, *lib_params],
        ).fetchall()
        extra_counts: dict[int, int] = {aid: 0 for aid in clean_ids}
        for r in media_dir_rows:
            aid = int(r["album_id"])
            dp = str(r["dir_path"])
            if not self._path_covered_by(dp, linked_by_album.get(aid, [])):
                extra_counts[aid] = extra_counts.get(aid, 0) + 1
        return {aid: len(linked_by_album.get(aid, [])) + extra_counts.get(aid, 0) for aid in clean_ids}

    def list_albums(
        self,
        owner_user_id: int | None = None,
        include_shared: bool = True,
        allowed_lib_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        where = "1 = 1"
        params: list[Any] = []
        if owner_user_id is not None and int(owner_user_id) > 0:
            if include_shared:
                where = "a.owner_user_id IN (0, ?)"
            else:
                where = "a.owner_user_id = ?"
            params.append(int(owner_user_id))
        rows = self.conn().execute(
            f"""
            SELECT a.*, COUNT(am.media_id) AS item_count
            FROM albums a
            LEFT JOIN album_media am ON am.album_id = a.id
            WHERE {where}
            GROUP BY a.id
            ORDER BY a.updated_at DESC, a.id DESC
            """,
            params,
        ).fetchall()
        albums = [dict(r) for r in rows]
        src_counts = self._compute_album_source_counts(
            [int(a["id"]) for a in albums], allowed_lib_ids=allowed_lib_ids
        )
        cover_ids: list[int] = []
        album_cover_pick: dict[int, int] = {}
        for a in albums:
            aid = int(a["id"])
            a["source_count"] = src_counts.get(aid, 0)
            cid = a.get("cover_media_id")
            if cid is None:
                first = self.conn().execute(
                    "SELECT media_id FROM album_media WHERE album_id=? ORDER BY added_at DESC LIMIT 1",
                    (aid,),
                ).fetchone()
                cid = int(first["media_id"]) if first else None
            if cid is not None:
                album_cover_pick[aid] = int(cid)
                cover_ids.append(int(cid))
        mmap = self.get_media_by_ids(cover_ids)
        for a in albums:
            cid = album_cover_pick.get(int(a["id"]))
            cm = mmap.get(cid) if cid else None
            a["cover"] = (
                {
                    "id": cm["id"],
                    "kind": cm["kind"],
                    "name": cm["name"],
                }
                if cm
                else None
            )
        return albums

    def create_album(self, name: str, description: str = "", owner_user_id: int = 0) -> dict[str, Any]:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("相册名称不能为空")
        now = time.time()
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                "INSERT INTO albums(name, description, cover_media_id, owner_user_id, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, ?)",
                (clean, (description or "").strip(), int(owner_user_id or 0), now, now),
            )
            c.commit()
            return self.get_album(int(cur.lastrowid))  # type: ignore[return-value]

    def get_album(
        self,
        album_id: int,
        allowed_lib_ids: set[int] | None = None,
        compute_source_count: bool = True,
    ) -> dict[str, Any] | None:
        row = self.conn().execute(
            """
            SELECT a.*, COUNT(am.media_id) AS item_count
            FROM albums a
            LEFT JOIN album_media am ON am.album_id = a.id
            WHERE a.id = ?
            GROUP BY a.id
            """,
            (int(album_id),),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["source_count"] = (
            self._compute_album_source_counts([int(album_id)], allowed_lib_ids=allowed_lib_ids).get(int(album_id), 0)
            if compute_source_count
            else 0
        )
        cid = d.get("cover_media_id")
        if cid is None:
            first = self.conn().execute(
                "SELECT media_id FROM album_media WHERE album_id=? ORDER BY added_at DESC LIMIT 1",
                (int(album_id),),
            ).fetchone()
            cid = int(first["media_id"]) if first else None
        cm = self.get_media_by_id(int(cid)) if cid else None
        d["cover"] = {"id": cm["id"], "kind": cm["kind"], "name": cm["name"]} if cm else None
        return d

    def list_album_media(
        self,
        album_id: int,
        page: int = 1,
        page_size: int = 120,
        allowed_lib_ids: set[int] | None = None,
        source_dir: str = "",
        source_recursive: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        offset = (page - 1) * page_size
        c = self.conn()
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        src_sql = ""
        src_params: list[Any] = []
        sd = norm_abs_path(source_dir)
        if sd:
            if source_recursive:
                sub_sql, src_params = _dir_subtree_range_sql("m.dir_path", sd)
                src_sql = f" AND {sub_sql}"
            else:
                src_sql = " AND m.dir_path = ?"
                src_params = [sd]
        total = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM album_media am
                JOIN media m ON m.id = am.media_id
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE am.album_id = ?{lib_sql}{src_sql}
                """,
                [int(album_id), *lib_params, *src_params],
            ).fetchone()["c"]
        )
        rows = c.execute(
            f"""
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM album_media am
            JOIN media m ON m.id = am.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE am.album_id = ?{lib_sql}{src_sql}
            ORDER BY am.added_at DESC, m.name_sort ASC
            LIMIT ? OFFSET ?
            """,
            [int(album_id), *lib_params, *src_params, page_size, offset],
        ).fetchall()
        return [dict(r) for r in rows], total

    def update_album(
        self,
        album_id: int,
        name: str | None = None,
        description: str | None = None,
        cover_media_id: int | None = None,
    ) -> dict[str, Any] | None:
        with self._write_lock:
            cur = self.get_album(album_id)
            if cur is None:
                return None
            new_name = (name or "").strip() or cur["name"]
            new_desc = cur["description"] if description is None else description.strip()
            new_cover = cur["cover_media_id"] if cover_media_id is None else int(cover_media_id)
            c = self.conn()
            c.execute(
                "UPDATE albums SET name=?, description=?, cover_media_id=?, updated_at=? WHERE id=?",
                (new_name, new_desc, new_cover, time.time(), int(album_id)),
            )
            c.commit()
            return self.get_album(album_id)

    def delete_album(self, album_id: int) -> bool:
        with self._write_lock:
            c = self.conn()
            cur = c.execute("DELETE FROM albums WHERE id=?", (int(album_id),))
            c.execute("DELETE FROM album_media WHERE album_id=?", (int(album_id),))
            c.execute("DELETE FROM album_sources WHERE album_id=?", (int(album_id),))
            c.commit()
            return cur.rowcount > 0

    def add_media_to_album(self, album_id: int, media_ids: list[int]) -> int:
        now = time.time()
        clean = [int(x) for x in media_ids if x is not None]
        if not clean:
            return 0
        with self._write_lock:
            c = self.conn()
            c.execute("UPDATE albums SET updated_at=? WHERE id=?", (now, int(album_id)))
            added = 0
            for idx, mid in enumerate(clean):
                cur = c.execute(
                    "INSERT OR IGNORE INTO album_media(album_id, media_id, added_at) VALUES (?, ?, ?)",
                    (int(album_id), mid, now + idx * 0.0001),
                )
                added += cur.rowcount
            c.commit()
            return added

    def add_dir_to_album(
        self,
        album_id: int,
        dir_path: str,
        recursive: bool = True,
        allowed_lib_ids: set[int] | None = None,
    ) -> int:
        """Virtually link a directory (and optionally subdirs) into an album and record it in album_sources."""
        norm = norm_abs_path(dir_path)
        if not norm:
            return 0
        now = time.time()
        rec_int = 1 if recursive else 0
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        with self._write_lock:
            c = self.conn()
            c.execute(
                """
                INSERT INTO album_sources(album_id, dir_path, recursive, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(album_id, dir_path) DO UPDATE SET
                    recursive = CASE WHEN excluded.recursive = 1 THEN 1 ELSE album_sources.recursive END,
                    added_at = excluded.added_at
                """,
                (int(album_id), norm, rec_int, now),
            )
            c.execute("UPDATE albums SET updated_at=? WHERE id=?", (now, int(album_id)))
            c.commit()

        c = self.conn()
        if recursive:
            sub_sql, sub_params = _dir_subtree_range_sql("m.dir_path", norm)
            rows = c.execute(
                f"""
                SELECT m.id FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE {sub_sql}{lib_sql}
                ORDER BY m.dir_path ASC, m.name_sort ASC
                """,
                [*sub_params, *lib_params],
            ).fetchall()
        else:
            rows = c.execute(
                f"""
                SELECT m.id FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE m.dir_path = ?{lib_sql}
                ORDER BY m.name_sort ASC
                """,
                [norm, *lib_params],
            ).fetchall()
        return self.add_media_to_album(album_id, [int(r["id"]) for r in rows])

    def _clear_stale_album_cover(self, c: sqlite3.Connection, album_id: int) -> None:
        alb_row = c.execute("SELECT cover_media_id FROM albums WHERE id=?", (int(album_id),)).fetchone()
        if alb_row and alb_row["cover_media_id"] is not None:
            has_cov = c.execute(
                "SELECT 1 FROM album_media WHERE album_id=? AND media_id=? LIMIT 1",
                (int(album_id), int(alb_row["cover_media_id"])),
            ).fetchone()
            if not has_cov:
                c.execute("UPDATE albums SET cover_media_id=NULL WHERE id=?", (int(album_id),))

    def remove_media_from_album(self, album_id: int, media_ids: list[int]) -> int:
        clean = [int(x) for x in media_ids if x is not None]
        if not clean:
            return 0
        with self._write_lock:
            c = self.conn()
            placeholders = ",".join("?" for _ in clean)
            cur = c.execute(
                f"DELETE FROM album_media WHERE album_id=? AND media_id IN ({placeholders})",
                [int(album_id)] + clean,
            )
            self._clear_stale_album_cover(c, album_id)
            c.execute("UPDATE albums SET updated_at=? WHERE id=?", (time.time(), int(album_id)))
            c.commit()
            return cur.rowcount

    def list_album_sources(
        self, album_id: int, allowed_lib_ids: set[int] | None = None
    ) -> list[dict[str, Any]]:
        c = self.conn()
        linked_rows = c.execute(
            "SELECT id, dir_path, recursive, added_at FROM album_sources WHERE album_id = ? ORDER BY added_at DESC, id DESC",
            (int(album_id),),
        ).fetchall()
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        stat_rows = c.execute(
            f"""
            SELECT m.dir_path, COUNT(*) AS cnt, MIN(m.id) AS sample_id, MAX(am.added_at) AS last_added_at
            FROM album_media am
            JOIN media m ON m.id = am.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE am.album_id = ?{lib_sql}
            GROUP BY m.dir_path
            ORDER BY last_added_at DESC, m.dir_path ASC
            """,
            [int(album_id), *lib_params],
        ).fetchall()
        dir_stats: dict[str, dict[str, Any]] = {str(r["dir_path"]): dict(r) for r in stat_rows}

        all_paths = sorted({str(r["dir_path"]) for r in linked_rows} | set(dir_stats.keys()))
        dir_meta_map: dict[str, dict[str, Any]] = {}
        if all_paths:
            for i in range(0, len(all_paths), 400):
                chunk = all_paths[i : i + 400]
                ph = ",".join("?" for _ in chunk)
                for dr in c.execute(
                    f"SELECT path, name, library_id, direct_images, direct_videos, total_images, total_videos, custom_cover_id, cover_media_ids FROM directories WHERE path IN ({ph})",
                    chunk,
                ).fetchall():
                    dir_meta_map[str(dr["path"])] = dict(dr)

        covered_dirs: set[str] = set()
        linked_list: list[dict[str, Any]] = []
        for lr in linked_rows:
            dp = str(lr["dir_path"])
            rec = bool(lr["recursive"])
            dm = dir_meta_map.get(dp)
            if allowed_lib_ids is not None and dm and int(dm["library_id"]) not in allowed_lib_ids:
                continue
            matched_dirs = [
                d_path for d_path in dir_stats
                if d_path == dp or (rec and (dp == "/" or d_path.startswith(dp + "/")))
            ]
            covered_dirs.update(matched_dirs)
            album_count = sum(int(dir_stats[d]["cnt"]) for d in matched_dirs)
            subdir_count = len(matched_dirs)
            if dm:
                dir_total = (
                    int(dm["total_images"] or 0) + int(dm["total_videos"] or 0)
                    if rec
                    else int(dm["direct_images"] or 0) + int(dm["direct_videos"] or 0)
                )
                exists = True
            else:
                exists = os.path.isdir(dp)
                dir_total = album_count

            if rec:
                match_sql, match_params = _dir_subtree_range_sql("m.dir_path", dp)
            else:
                match_sql = "m.dir_path = ?"
                match_params = [dp]
            new_row = c.execute(
                f"""
                SELECT COUNT(*) AS c FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                LEFT JOIN album_media am ON am.album_id = ? AND am.media_id = m.id
                WHERE {match_sql} AND am.media_id IS NULL{lib_sql}
                """,
                [int(album_id), *match_params, *lib_params],
            ).fetchone()
            new_avail = int(new_row["c"]) if new_row else 0

            cover_mid = None
            for d in matched_dirs:
                sid = dir_stats[d].get("sample_id")
                if sid:
                    cover_mid = int(sid)
                    break
            if cover_mid is None and dm:
                if dm.get("custom_cover_id"):
                    cover_mid = int(dm["custom_cover_id"])
                else:
                    try:
                        cids = json.loads(dm.get("cover_media_ids") or "[]")
                        if cids:
                            cover_mid = int(cids[0])
                    except Exception:
                        pass

            name = (dm["name"] if dm else None) or posixpath.basename(dp.rstrip("/")) or dp
            linked_list.append({
                "source_id": int(lr["id"]),
                "kind": "linked",
                "dir_path": dp,
                "name": name,
                "recursive": rec,
                "album_count": album_count,
                "dir_total": dir_total,
                "new_available": new_avail,
                "subdir_count": subdir_count,
                "exists": exists,
                "added_at": float(lr["added_at"] or 0.0),
                "cover_media_id": cover_mid,
            })

        derived_list: list[dict[str, Any]] = []
        for d_path, st in dir_stats.items():
            if d_path in covered_dirs:
                continue
            dm = dir_meta_map.get(d_path)
            cnt = int(st["cnt"])
            dir_total = (int(dm["direct_images"] or 0) + int(dm["direct_videos"] or 0)) if dm else cnt
            exists = bool(dm) or os.path.isdir(d_path)
            name = (dm["name"] if dm else None) or posixpath.basename(d_path.rstrip("/")) or d_path
            derived_list.append({
                "source_id": None,
                "kind": "derived",
                "dir_path": d_path,
                "name": name,
                "recursive": False,
                "album_count": cnt,
                "dir_total": dir_total,
                "new_available": max(0, dir_total - cnt),
                "subdir_count": 1,
                "exists": exists,
                "added_at": float(st.get("last_added_at") or 0.0),
                "cover_media_id": int(st["sample_id"]) if st.get("sample_id") else None,
            })
        return linked_list + derived_list

    def remove_album_source(
        self,
        album_id: int,
        source_id: int | None = None,
        dir_path: str = "",
        recursive: bool | None = None,
        remove_media: bool = True,
    ) -> dict[str, Any]:
        with self._write_lock:
            c = self.conn()
            row = None
            if source_id is not None:
                row = c.execute(
                    "SELECT id, dir_path, recursive FROM album_sources WHERE id=? AND album_id=?",
                    (int(source_id), int(album_id)),
                ).fetchone()
            elif dir_path:
                norm_in = norm_abs_path(dir_path)
                row = c.execute(
                    "SELECT id, dir_path, recursive FROM album_sources WHERE album_id=? AND dir_path=?",
                    (int(album_id), norm_in),
                ).fetchone()

            if source_id is not None and row is None and not dir_path:
                raise FileNotFoundError("来源目录不存在")

            if row is not None:
                target_dp = str(row["dir_path"])
                target_rec = bool(row["recursive"]) if recursive is None else bool(recursive)
                c.execute("DELETE FROM album_sources WHERE id=?", (int(row["id"]),))
                deleted_source = True
            else:
                target_dp = norm_abs_path(dir_path)
                if not target_dp:
                    raise ValueError("缺少来源目录路径")
                target_rec = bool(recursive) if recursive is not None else False
                deleted_source = False

            removed_media = 0
            if remove_media:
                rem_sources = [
                    (str(r["dir_path"]), bool(r["recursive"]))
                    for r in c.execute(
                        "SELECT dir_path, recursive FROM album_sources WHERE album_id=?", (int(album_id),)
                    ).fetchall()
                ]
                if target_rec:
                    match_sql, match_params = _dir_subtree_range_sql("m.dir_path", target_dp)
                else:
                    match_sql = "m.dir_path = ?"
                    match_params = [target_dp]
                cand_rows = c.execute(
                    f"""
                    SELECT am.media_id, m.dir_path
                    FROM album_media am
                    JOIN media m ON m.id = am.media_id
                    WHERE am.album_id = ? AND {match_sql}
                    """,
                    [int(album_id), *match_params],
                ).fetchall()
                del_ids = [
                    int(cr["media_id"])
                    for cr in cand_rows
                    if not self._path_covered_by(str(cr["dir_path"]), rem_sources)
                ]
                for i in range(0, len(del_ids), 500):
                    chunk = del_ids[i : i + 500]
                    ph = ",".join("?" for _ in chunk)
                    cur = c.execute(
                        f"DELETE FROM album_media WHERE album_id=? AND media_id IN ({ph})",
                        [int(album_id), *chunk],
                    )
                    removed_media += cur.rowcount
                self._clear_stale_album_cover(c, album_id)

            c.execute("UPDATE albums SET updated_at=? WHERE id=?", (time.time(), int(album_id)))
            c.commit()
            return {
                "removed_source": deleted_source,
                "removed_media": removed_media,
                "dir_path": target_dp,
            }

    def sync_album_sources(
        self,
        album_id: int,
        source_id: int | None = None,
        dir_path: str = "",
        recursive: bool = True,
        allowed_lib_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        c = self.conn()
        targets: list[tuple[str, bool]] = []
        if source_id is not None:
            row = c.execute(
                "SELECT dir_path, recursive FROM album_sources WHERE id=? AND album_id=?",
                (int(source_id), int(album_id)),
            ).fetchone()
            if not row:
                raise FileNotFoundError("来源目录不存在")
            targets.append((str(row["dir_path"]), bool(row["recursive"])))
        elif dir_path:
            norm = norm_abs_path(dir_path)
            if not norm:
                raise ValueError("缺少来源目录路径")
            row = c.execute(
                "SELECT recursive FROM album_sources WHERE album_id=? AND dir_path=?",
                (int(album_id), norm),
            ).fetchone()
            rec = bool(row["recursive"]) if row is not None else bool(recursive)
            targets.append((norm, rec))
        else:
            rows = c.execute(
                "SELECT dir_path, recursive FROM album_sources WHERE album_id=? ORDER BY added_at DESC, id DESC",
                (int(album_id),),
            ).fetchall()
            targets = [(str(r["dir_path"]), bool(r["recursive"])) for r in rows]

        total_added = 0
        synced = 0
        for dp, rec in targets:
            total_added += self.add_dir_to_album(
                album_id, dp, recursive=rec, allowed_lib_ids=allowed_lib_ids
            )
            synced += 1
        return {"added": total_added, "synced_sources": synced}

    # --- Tags ---
    def get_media_tags(self, media_id: int) -> list[str]:
        rows = self.conn().execute(
            "SELECT tag FROM media_tags WHERE media_id=? ORDER BY created_at ASC", (int(media_id),)
        ).fetchall()
        return [str(r["tag"]) for r in rows]

    def add_media_tag(self, media_id: int, tag: str) -> list[str]:
        clean = (tag or "").strip()
        if not clean:
            raise ValueError("标签不能为空")
        with self._write_lock:
            c = self.conn()
            c.execute(
                "INSERT OR IGNORE INTO media_tags(media_id, tag, created_at) VALUES (?, ?, ?)",
                (int(media_id), clean, time.time()),
            )
            c.commit()
        return self.get_media_tags(media_id)

    def remove_media_tag(self, media_id: int, tag: str) -> list[str]:
        with self._write_lock:
            c = self.conn()
            c.execute("DELETE FROM media_tags WHERE media_id=? AND tag=?", (int(media_id), (tag or "").strip()))
            c.commit()
        return self.get_media_tags(media_id)

    # --- Trash (回收站) ---
    def list_trash(self) -> list[dict[str, Any]]:
        rows = self.conn().execute(
            "SELECT * FROM trash_items ORDER BY deleted_at DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_trash_item(self, trash_id: int) -> dict[str, Any] | None:
        row = self.conn().execute("SELECT * FROM trash_items WHERE id=?", (int(trash_id),)).fetchone()
        return _row_to_dict(row)

    def add_trash_item(self, item: dict[str, Any]) -> int:
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                """
                INSERT INTO trash_items(
                    library_id, orig_path, orig_dir, trash_path, name, kind,
                    is_dir, size, item_count, deleted_at, expires_at,
                    aux_orig_path, aux_trash_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(item["library_id"]),
                    item["orig_path"],
                    item["orig_dir"],
                    item["trash_path"],
                    item["name"],
                    item["kind"],
                    1 if item.get("is_dir") else 0,
                    int(item.get("size", 0)),
                    int(item.get("item_count", 1)),
                    float(item["deleted_at"]),
                    float(item["expires_at"]),
                    item.get("aux_orig_path", "") or "",
                    item.get("aux_trash_path", "") or "",
                ),
            )
            c.commit()
            return int(cur.lastrowid)

    def remove_trash_item(self, trash_id: int) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("DELETE FROM trash_items WHERE id=?", (int(trash_id),))
            c.commit()

    def list_expired_trash(self, now_ts: float | None = None) -> list[dict[str, Any]]:
        ts = now_ts if now_ts is not None else time.time()
        rows = self.conn().execute(
            "SELECT * FROM trash_items WHERE expires_at <= ?", (ts,)
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Probes, Favorites, Covers, Stats ---
    def update_media_probe(
        self,
        media_id: int,
        width: int | None,
        height: int | None,
        duration: float | None = None,
        codec: str | None = None,
    ) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                """
                UPDATE media SET
                    width = COALESCE(?, width),
                    height = COALESCE(?, height),
                    duration = COALESCE(?, duration),
                    codec = COALESCE(?, codec)
                WHERE id = ?
                """,
                (width, height, duration, codec, int(media_id)),
            )
            c.commit()

    def update_media_live(
        self,
        media_id: int,
        live_type: str,
        live_video_path: str = "",
        live_video_offset: int = 0,
        live_video_size: int = 0,
        live_checked: int = 1,
    ) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                """
                UPDATE media SET
                    live_type = ?,
                    live_video_path = ?,
                    live_video_offset = ?,
                    live_video_size = ?,
                    live_checked = ?
                WHERE id = ?
                """,
                (
                    live_type or "",
                    live_video_path or "",
                    int(live_video_offset or 0),
                    int(live_video_size or 0),
                    int(live_checked),
                    int(media_id),
                ),
            )
            c.commit()

    def set_dir_favorite(self, path: str, fav: bool) -> dict[str, Any] | None:
        norm = norm_abs_path(path)
        ts = time.time() if fav else None
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                "UPDATE directories SET is_favorite=?, fav_at=? WHERE path=?",
                (1 if fav else 0, ts, norm),
            )
            c.commit()
            if cur.rowcount == 0:
                return None
        return self.get_directory(norm)

    def set_media_favorite(self, media_id: int, fav: bool) -> dict[str, Any] | None:
        ts = time.time() if fav else None
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                "UPDATE media SET is_favorite=?, fav_at=? WHERE id=?",
                (1 if fav else 0, ts, int(media_id)),
            )
            c.commit()
            if cur.rowcount == 0:
                return None
        return self.get_media_by_id(media_id)

    def set_dir_custom_cover(self, path: str, media_id: int | None) -> dict[str, Any] | None:
        norm = norm_abs_path(path)
        with self._write_lock:
            c = self.conn()
            if media_id is not None:
                m = c.execute("SELECT id FROM media WHERE id=?", (int(media_id),)).fetchone()
                if m is None:
                    return None
            cur = c.execute(
                "UPDATE directories SET custom_cover_id=? WHERE path=?",
                (int(media_id) if media_id is not None else None, norm),
            )
            c.commit()
            if cur.rowcount == 0:
                return None
        return self.get_directory(norm)

    def get_all_cover_ids(self) -> list[int]:
        rows = self.conn().execute(
            """
            SELECT d.cover_media_ids, d.custom_cover_id
            FROM directories d
            JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
            ORDER BY d.depth ASC, d.latest_mtime DESC
            """
        ).fetchall()
        seen: set[int] = set()
        out: list[int] = []
        for r in rows:
            first_id = r["custom_cover_id"]
            if first_id is None:
                try:
                    cids = json.loads(r["cover_media_ids"] or "[]")
                    first_id = cids[0] if cids else None
                except Exception:
                    first_id = None
            if first_id is not None:
                mid = int(first_id)
                if mid not in seen:
                    seen.add(mid)
                    out.append(mid)
        return out

    def get_stats(self, allowed_lib_ids: set[int] | None = None) -> dict[str, Any]:
        c = self.conn()
        lib_w_sql = ""
        lib_params: list[Any] = []
        if allowed_lib_ids is not None:
            ids = sorted(int(x) for x in allowed_lib_ids)
            if not ids:
                return {
                    "total_images": 0, "total_videos": 0, "total_bytes": 0,
                    "media_dirs": 0, "total_dirs": 0, "libraries": 0,
                    "albums": 0, "trash_count": 0,
                    "last_scan_at": self.get_kv("last_scan_at"),
                    "last_scan_sec": float(self.get_kv("last_scan_sec", "0") or 0),
                }
            ph = ",".join("?" for _ in ids)
            lib_w_sql = f" AND l.id IN ({ph})"
            lib_params = ids
        totals = c.execute(
            f"""
            SELECT
                COALESCE(SUM(d.total_images), 0) AS imgs,
                COALESCE(SUM(d.total_videos), 0) AS vids,
                COALESCE(SUM(d.total_bytes), 0) AS bytes
            FROM libraries l
            LEFT JOIN directories d ON d.path = l.root_path
            WHERE l.enabled = 1{lib_w_sql}
            """,
            lib_params,
        ).fetchone()
        media_dir_cnt = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE (d.direct_images + d.direct_videos) > 0{lib_w_sql}
                """,
                lib_params,
            ).fetchone()["c"]
        )
        all_dir_cnt = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM directories d
                JOIN libraries l ON l.id = d.library_id AND l.enabled = 1
                WHERE 1 = 1{lib_w_sql}
                """,
                lib_params,
            ).fetchone()["c"]
        )
        trash_cnt = int(c.execute("SELECT COUNT(*) AS c FROM trash_items").fetchone()["c"])
        album_cnt = int(c.execute("SELECT COUNT(*) AS c FROM albums").fetchone()["c"])
        lib_cnt = int(c.execute(f"SELECT COUNT(*) AS c FROM libraries l WHERE l.enabled = 1{lib_w_sql}", lib_params).fetchone()["c"])
        return {
            "total_images": int(totals["imgs"] or 0),
            "total_videos": int(totals["vids"] or 0),
            "total_bytes": int(totals["bytes"] or 0),
            "media_dirs": media_dir_cnt,
            "total_dirs": all_dir_cnt,
            "libraries": lib_cnt,
            "albums": album_cnt,
            "trash_count": trash_cnt,
            "last_scan_at": self.get_kv("last_scan_at"),
            "last_scan_sec": float(self.get_kv("last_scan_sec", "0") or 0),
        }

    def get_db_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = f"{self.db_path}{suffix}"
            try:
                if os.path.isfile(p):
                    total += os.path.getsize(p)
            except OSError:
                pass
        return total

    def get_media_ids_for_warmup(self, limit: int = 500, offset: int = 0) -> list[int]:
        rows = self.conn().execute(
            """
            SELECT m.id
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            ORDER BY m.mtime DESC
            LIMIT ? OFFSET ?
            """,
            (max(1, int(limit)), max(0, int(offset))),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def get_dir_media_ids(self, dir_path: str, limit: int = 200) -> list[int]:
        rows = self.conn().execute(
            "SELECT id FROM media WHERE dir_path=? ORDER BY name_sort ASC LIMIT ?",
            (norm_abs_path(dir_path), max(1, int(limit))),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def count_large_images(self, min_bytes: int = 2097152) -> int:
        row = self.conn().execute(
            "SELECT COUNT(*) AS c FROM media m JOIN libraries l ON l.id = m.library_id AND l.enabled = 1 "
            "WHERE m.kind = 'image' AND m.size > ?",
            (int(min_bytes),),
        ).fetchone()
        return int(row["c"]) if row else 0

    def get_large_image_ids_for_warmup(
        self, min_bytes: int = 2097152, limit: int = 500, offset: int = 0
    ) -> list[int]:
        rows = self.conn().execute(
            """
            SELECT m.id
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE m.kind = 'image' AND m.size > ?
            ORDER BY m.mtime DESC
            LIMIT ? OFFSET ?
            """,
            (int(min_bytes), max(1, int(limit)), max(0, int(offset))),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    # --- Task Queue ---
    @staticmethod
    def _decode_task_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        try:
            d["payload"] = json.loads(d.get("payload_json") or "{}")
        except Exception:
            d["payload"] = {}
        return d

    def create_task_job(
        self,
        job_type: str,
        title: str,
        scope_path: str = "",
        total: int = 0,
        payload: dict[str, Any] | None = None,
        status: str = "queued",
        message: str = "",
        priority: int = 100,
    ) -> dict[str, Any]:
        now = time.time()
        payload_s = json.dumps(payload or {}, ensure_ascii=False)
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                """
                INSERT INTO task_jobs(
                    job_type, title, scope_path, status, priority, progress, total, message,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (job_type, title, scope_path, status, int(priority), int(total), message, payload_s, now),
            )
            c.commit()
            return self.get_task_job(int(cur.lastrowid))  # type: ignore[return-value]

    def update_task_job(self, job_id: int, **fields: Any) -> None:
        allowed = {"status", "priority", "progress", "total", "message", "started_at", "finished_at"}
        cols: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k in allowed:
                cols.append(f"{k}=?")
                vals.append(v)
        if not cols:
            return
        vals.append(int(job_id))
        with self._write_lock:
            c = self.conn()
            c.execute(f"UPDATE task_jobs SET {', '.join(cols)} WHERE id=?", vals)
            c.commit()

    def get_task_job(self, job_id: int) -> dict[str, Any] | None:
        row = self.conn().execute("SELECT * FROM task_jobs WHERE id=?", (int(job_id),)).fetchone()
        return self._decode_task_row(row)

    def list_task_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn().execute(
            """
            SELECT * FROM task_jobs
            ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END,
                     CASE status WHEN 'queued' THEN -priority ELSE 0 END ASC,
                     CASE status WHEN 'queued' THEN id ELSE -id END ASC
            LIMIT ?
            """,
            (max(1, min(200, int(limit))),),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            dec = self._decode_task_row(r)
            if dec is not None:
                out.append(dec)
        return out

    def pop_next_queued_job(self) -> dict[str, Any] | None:
        row = self.conn().execute(
            "SELECT * FROM task_jobs WHERE status='queued' ORDER BY priority DESC, id ASC LIMIT 1"
        ).fetchone()
        return self._decode_task_row(row)

    def get_max_queued_priority(self) -> int:
        row = self.conn().execute(
            "SELECT COALESCE(MAX(priority), 100) AS mp FROM task_jobs WHERE status IN ('queued', 'running')"
        ).fetchone()
        return int(row["mp"] or 100) if row else 100

    def reorder_queued_jobs(self, ordered_ids: list[int]) -> list[dict[str, Any]]:
        clean_ids: list[int] = []
        seen: set[int] = set()
        for jid in ordered_ids:
            val = int(jid)
            if val not in seen:
                seen.add(val)
                clean_ids.append(val)
        with self._write_lock:
            c = self.conn()
            rows = c.execute(
                "SELECT id FROM task_jobs WHERE status='queued' ORDER BY priority DESC, id ASC"
            ).fetchall()
            existing_ids = [int(r["id"]) for r in rows]
            existing_set = set(existing_ids)
            final_order = [jid for jid in clean_ids if jid in existing_set]
            for jid in existing_ids:
                if jid not in seen:
                    final_order.append(jid)
            if final_order:
                top_prio = max(self.get_max_queued_priority(), 500 + len(final_order) * 10)
                c.execute("BEGIN")
                for idx, jid in enumerate(final_order):
                    c.execute(
                        "UPDATE task_jobs SET priority=? WHERE id=? AND status='queued'",
                        (top_prio - idx * 10, jid),
                    )
                c.commit()
        return self.list_task_jobs(50)

    def recover_interrupted_jobs(self) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                """
                UPDATE task_jobs
                SET status='queued', message='服务重启后自动续跑', started_at=NULL
                WHERE status='running'
                """
            )
            c.commit()

    def clear_finished_task_jobs(self) -> int:
        with self._write_lock:
            c = self.conn()
            cur = c.execute("DELETE FROM task_jobs WHERE status IN ('done', 'failed', 'cancelled')")
            c.commit()
            return cur.rowcount

    # --- AI Multimodal Embeddings & Smart Categories ---
    def upsert_media_embeddings_batch(
        self,
        rows: list[tuple[int, str, int, bytes, bytes | None, int, float]],
    ) -> None:
        if not rows:
            return
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.executemany(
                """
                INSERT INTO media_embeddings(media_id, model_id, dim, vec, frame_vecs, video_enhanced, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    model_id = excluded.model_id,
                    dim = excluded.dim,
                    vec = excluded.vec,
                    frame_vecs = excluded.frame_vecs,
                    video_enhanced = excluded.video_enhanced,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
            c.commit()

    def get_media_embedding(self, media_id: int, model_id: str) -> dict[str, Any] | None:
        row = self.conn().execute(
            "SELECT * FROM media_embeddings WHERE media_id=? AND model_id=?",
            (int(media_id), model_id),
        ).fetchone()
        return _row_to_dict(row)

    def load_all_embeddings(self, model_id: str) -> list[tuple[int, str, bytes, bytes | None]]:
        rows = self.conn().execute(
            """
            SELECT e.media_id, m.kind, e.vec, e.frame_vecs
            FROM media_embeddings e
            JOIN media m ON m.id = e.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE e.model_id = ?
            """,
            (model_id,),
        ).fetchall()
        return [(int(r["media_id"]), str(r["kind"]), bytes(r["vec"]), bytes(r["frame_vecs"]) if r["frame_vecs"] is not None else None) for r in rows]

    def get_unindexed_media_ids(
        self,
        model_id: str,
        scope_path: str = "",
        only_videos_unenhanced: bool = False,
        limit: int = 0,
    ) -> list[int]:
        where = ["l.enabled = 1"]
        params: list[Any] = [model_id]
        if only_videos_unenhanced:
            where.append("m.kind = 'video'")
            where.append("(e.media_id IS NULL OR e.video_enhanced = 0)")
        else:
            where.append("e.media_id IS NULL")
        norm = norm_abs_path(scope_path)
        if norm:
            pat, esc = like_prefix_bounds(norm)
            where.append(f"(m.dir_path = ? OR m.dir_path LIKE ? ESCAPE '{esc}')")
            params.extend([norm, pat])
        lim_sql = f"LIMIT {max(1, int(limit))}" if limit and limit > 0 else ""
        rows = self.conn().execute(
            f"""
            SELECT m.id
            FROM media m
            JOIN libraries l ON l.id = m.library_id
            LEFT JOIN media_embeddings e ON e.media_id = m.id AND e.model_id = ?
            WHERE {' AND '.join(where)}
            ORDER BY m.mtime DESC, m.id DESC
            {lim_sql}
            """,
            params,
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def get_ai_index_counts(self, model_id: str) -> dict[str, int]:
        c = self.conn()
        tot_row = c.execute(
            """
            SELECT
                COUNT(*) AS total_media,
                COALESCE(SUM(CASE WHEN m.kind = 'image' THEN 1 ELSE 0 END), 0) AS total_images,
                COALESCE(SUM(CASE WHEN m.kind = 'video' THEN 1 ELSE 0 END), 0) AS total_videos
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            """
        ).fetchone()
        emb_row = c.execute(
            """
            SELECT
                COUNT(*) AS indexed_total,
                COALESCE(SUM(CASE WHEN m.kind = 'image' THEN 1 ELSE 0 END), 0) AS indexed_images,
                COALESCE(SUM(CASE WHEN m.kind = 'video' THEN 1 ELSE 0 END), 0) AS indexed_videos,
                COALESCE(SUM(CASE WHEN m.kind = 'video' AND e.video_enhanced = 1 THEN 1 ELSE 0 END), 0) AS enhanced_videos
            FROM media_embeddings e
            JOIN media m ON m.id = e.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE e.model_id = ?
            """,
            (model_id,),
        ).fetchone()
        cat_cnt = int(c.execute("SELECT COUNT(DISTINCT category) AS c FROM media_ai_categories").fetchone()["c"])
        total_media = int(tot_row["total_media"] or 0)
        indexed_total = int(emb_row["indexed_total"] or 0)
        return {
            "total_media": total_media,
            "total_images": int(tot_row["total_images"] or 0),
            "total_videos": int(tot_row["total_videos"] or 0),
            "indexed_total": indexed_total,
            "indexed_images": int(emb_row["indexed_images"] or 0),
            "indexed_videos": int(emb_row["indexed_videos"] or 0),
            "enhanced_videos": int(emb_row["enhanced_videos"] or 0),
            "pending_total": max(0, total_media - indexed_total),
            "categories_count": cat_cnt,
        }

    def replace_ai_categories(
        self,
        rows: list[tuple[int, str, float]],
        clear_all: bool = False,
        media_ids: list[int] | None = None,
    ) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            if clear_all:
                c.execute("DELETE FROM media_ai_categories")
            elif media_ids:
                clean = [int(x) for x in media_ids if x is not None]
                for start in range(0, len(clean), 500):
                    chunk = clean[start:start + 500]
                    ph = ",".join("?" for _ in chunk)
                    c.execute(f"DELETE FROM media_ai_categories WHERE media_id IN ({ph})", chunk)
            if rows:
                c.executemany(
                    """
                    INSERT INTO media_ai_categories(media_id, category, score)
                    VALUES (?, ?, ?)
                    ON CONFLICT(media_id, category) DO UPDATE SET score=excluded.score
                    """,
                    rows,
                )
            c.commit()

    def list_ai_categories(self) -> list[dict[str, Any]]:
        c = self.conn()
        rows = c.execute(
            """
            SELECT ac.category, COUNT(*) AS cnt, MAX(ac.score) AS top_score
            FROM media_ai_categories ac
            JOIN media m ON m.id = ac.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            GROUP BY ac.category
            ORDER BY cnt DESC, top_score DESC
            """
        ).fetchall()
        out: list[dict[str, Any]] = []
        cover_ids: list[int] = []
        cat_cover_map: dict[str, int] = {}
        for r in rows:
            cat = str(r["category"])
            best = c.execute(
                """
                SELECT ac.media_id
                FROM media_ai_categories ac
                JOIN media m ON m.id = ac.media_id
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE ac.category = ?
                ORDER BY ac.score DESC, m.mtime DESC
                LIMIT 1
                """,
                (cat,),
            ).fetchone()
            if best:
                mid = int(best["media_id"])
                cat_cover_map[cat] = mid
                cover_ids.append(mid)
            out.append({"category": cat, "count": int(r["cnt"]), "top_score": round(float(r["top_score"]), 4)})
        mmap = self.get_media_by_ids(cover_ids)
        for item in out:
            cm = mmap.get(cat_cover_map.get(item["category"], -1))
            item["cover"] = {"id": cm["id"], "kind": cm["kind"], "name": cm["name"]} if cm else None
        return out

    def list_ai_category_media(self, category: str, page: int = 1, page_size: int = 120) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        offset = (page - 1) * page_size
        c = self.conn()
        total = int(
            c.execute(
                """
                SELECT COUNT(*) AS c
                FROM media_ai_categories ac
                JOIN media m ON m.id = ac.media_id
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE ac.category = ?
                """,
                (category,),
            ).fetchone()["c"]
        )
        rows = c.execute(
            """
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root,
                   ac.score AS ai_score
            FROM media_ai_categories ac
            JOIN media m ON m.id = ac.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE ac.category = ?
            ORDER BY ac.score DESC, m.mtime DESC
            LIMIT ? OFFSET ?
            """,
            (category, page_size, offset),
        ).fetchall()
        return [dict(r) for r in rows], total

    def clear_ai_index(self) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM media_embeddings")
            c.execute("DELETE FROM media_ai_categories")
            c.execute(
                "INSERT INTO kv_state(key, value) VALUES ('ai_pending_count', '0') "
                "ON CONFLICT(key) DO UPDATE SET value='0'"
            )
            c.commit()

    # --- Phase 3: GPS Map Methods ---
    def update_media_gps(
        self,
        media_id: int,
        lat: float | None,
        lon: float | None,
        location_name: str = "",
        gps_checked: int = 1,
    ) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                "UPDATE media SET gps_lat = ?, gps_lon = ?, location_name = ?, gps_checked = ? WHERE id = ?",
                (lat, lon, location_name or "", int(gps_checked), int(media_id)),
            )
            c.commit()

    def update_media_gps_batch(
        self,
        updates: list[tuple[float | None, float | None, str, int, int]],
    ) -> None:
        """Batch commit `(gps_lat, gps_lon, location_name, gps_checked, media_id)` rows in one transaction."""
        if not updates:
            return
        with self._write_lock:
            c = self.conn()
            c.executemany(
                "UPDATE media SET gps_lat = ?, gps_lon = ?, location_name = ?, gps_checked = ? WHERE id = ?",
                updates,
            )
            c.commit()

    def get_gps_unchecked_media_ids(self, scope_path: str = "", limit: int = 20000) -> list[int]:
        where = ["l.enabled = 1", "m.gps_checked = 0"]
        params: list[Any] = []
        norm = norm_abs_path(scope_path)
        if norm:
            pat, esc = like_prefix_bounds(norm)
            where.append(f"(m.dir_path = ? OR m.dir_path LIKE ? ESCAPE '{esc}')")
            params.extend([norm, pat])
        lim = max(1, int(limit))
        params.append(lim)
        rows = self.conn().execute(
            f"""
            SELECT m.id FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {' AND '.join(where)}
            ORDER BY m.dir_path ASC, m.id ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def get_gps_unchecked_media(self, scope_path: str = "", limit: int = 200000) -> list[tuple[int, str, str]]:
        """Return `(id, rel_path, kind)` ordered by `dir_path ASC, id ASC` for sequential disk reads."""
        where = ["l.enabled = 1", "m.gps_checked = 0"]
        params: list[Any] = []
        norm = norm_abs_path(scope_path)
        if norm:
            pat, esc = like_prefix_bounds(norm)
            where.append(f"(m.dir_path = ? OR m.dir_path LIKE ? ESCAPE '{esc}')")
            params.extend([norm, pat])
        lim = max(1, int(limit))
        params.append(lim)
        rows = self.conn().execute(
            f"""
            SELECT m.id, m.rel_path, m.kind FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {' AND '.join(where)}
            ORDER BY m.dir_path ASC, m.id ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [(int(r["id"]), str(r["rel_path"]), str(r["kind"] or "image")) for r in rows]

    def get_meta_unchecked_media(
        self,
        scope_path: str = "",
        media_ids: list[int] | None = None,
        limit: int = 200000,
    ) -> list[tuple[int, str, str, int, int, int, str]]:
        """Return `(id, rel_path, kind, size, live_checked, gps_checked, live_type)` needing deferred GPS or Motion Photo probing."""
        c = self.conn()
        unchecked_cond = "(m.gps_checked = 0 OR (m.kind = 'image' AND m.live_checked = 0 AND m.live_type != 'apple'))"
        if media_ids is not None:
            clean_ids = [int(x) for x in media_ids]
            if not clean_ids:
                return []
            out: list[tuple[int, str, str, int, int, int, str]] = []
            for start in range(0, len(clean_ids), 500):
                chunk = clean_ids[start:start + 500]
                ph = ",".join("?" for _ in chunk)
                rows = c.execute(
                    f"""
                    SELECT m.id, m.rel_path, m.kind, m.size, m.live_checked, m.gps_checked, m.live_type
                    FROM media m
                    JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                    WHERE m.id IN ({ph}) AND {unchecked_cond}
                    ORDER BY m.dir_path ASC, m.id ASC
                    """,
                    chunk,
                ).fetchall()
                for r in rows:
                    out.append((
                        int(r["id"]),
                        str(r["rel_path"]),
                        str(r["kind"] or "image"),
                        int(r["size"] or 0),
                        int(r["live_checked"] or 0),
                        int(r["gps_checked"] or 0),
                        str(r["live_type"] or ""),
                    ))
            out.sort(key=lambda x: (x[1], x[0]))
            return out

        where = ["l.enabled = 1", unchecked_cond]
        params: list[Any] = []
        norm = norm_abs_path(scope_path)
        if norm:
            pat, esc = like_prefix_bounds(norm)
            where.append(f"(m.dir_path = ? OR m.dir_path LIKE ? ESCAPE '{esc}')")
            params.extend([norm, pat])
        params.append(max(1, int(limit)))
        rows = c.execute(
            f"""
            SELECT m.id, m.rel_path, m.kind, m.size, m.live_checked, m.gps_checked, m.live_type
            FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {' AND '.join(where)}
            ORDER BY m.dir_path ASC, m.id ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [
            (
                int(r["id"]),
                str(r["rel_path"]),
                str(r["kind"] or "image"),
                int(r["size"] or 0),
                int(r["live_checked"] or 0),
                int(r["gps_checked"] or 0),
                str(r["live_type"] or ""),
            )
            for r in rows
        ]

    def update_media_live_batch(
        self,
        updates: list[tuple[str, int, int, int, int]],
    ) -> None:
        """Batch commit `(live_type, live_video_offset, live_video_size, live_checked, media_id)` without overwriting Apple pairs."""
        if not updates:
            return
        with self._write_lock:
            c = self.conn()
            c.executemany(
                """
                UPDATE media
                SET live_type = CASE WHEN live_type = 'apple' THEN live_type ELSE ? END,
                    live_video_offset = CASE WHEN live_type = 'apple' THEN live_video_offset ELSE ? END,
                    live_video_size = CASE WHEN live_type = 'apple' THEN live_video_size ELSE ? END,
                    live_checked = ?
                WHERE id = ?
                """,
                updates,
            )
            c.commit()

    def get_map_summary(self, allowed_lib_ids: set[int] | None = None) -> dict[str, Any]:
        c = self.conn()
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        total_gps = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE m.gps_lat IS NOT NULL AND m.gps_lon IS NOT NULL{lib_sql}
                """,
                lib_params,
            ).fetchone()["c"]
        )
        pending_gps = int(
            c.execute(
                f"""
                SELECT COUNT(*) AS c FROM media m
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE m.gps_checked = 0{lib_sql}
                """,
                lib_params,
            ).fetchone()["c"]
        )
        loc_rows = c.execute(
            f"""
            SELECT m.location_name, COUNT(*) AS cnt,
                   AVG(m.gps_lat) AS lat, AVG(m.gps_lon) AS lon,
                   MAX(m.id) AS sample_id
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE m.gps_lat IS NOT NULL AND m.gps_lon IS NOT NULL{lib_sql}
            GROUP BY m.location_name
            ORDER BY cnt DESC, m.location_name ASC
            """,
            lib_params,
        ).fetchall()
        locations = [
            {
                "location_name": str(r["location_name"] or "未知地点"),
                "count": int(r["cnt"]),
                "lat": round(float(r["lat"]), 6),
                "lon": round(float(r["lon"]), 6),
                "cover_id": int(r["sample_id"]) if r["sample_id"] else None,
            }
            for r in loc_rows
        ]
        pt_rows = c.execute(
            f"""
            SELECT ROUND(m.gps_lat, 2) AS rlat, ROUND(m.gps_lon, 2) AS rlon,
                   MAX(m.location_name) AS loc, COUNT(*) AS cnt, MAX(m.id) AS cover_id
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE m.gps_lat IS NOT NULL AND m.gps_lon IS NOT NULL{lib_sql}
            GROUP BY ROUND(m.gps_lat, 2), ROUND(m.gps_lon, 2)
            ORDER BY cnt DESC
            LIMIT 2500
            """,
            lib_params,
        ).fetchall()
        points = [
            {
                "lat": float(r["rlat"]),
                "lon": float(r["rlon"]),
                "location_name": str(r["loc"] or ""),
                "count": int(r["cnt"]),
                "cover_id": int(r["cover_id"]),
            }
            for r in pt_rows
        ]
        return {
            "total_gps": total_gps,
            "pending_gps": pending_gps,
            "locations": locations,
            "points": points,
        }

    def list_map_media(
        self,
        location: str | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        page: int = 1,
        page_size: int = 120,
        allowed_lib_ids: set[int] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        offset = (page - 1) * page_size
        where = ["l.enabled = 1", "m.gps_lat IS NOT NULL", "m.gps_lon IS NOT NULL"]
        params: list[Any] = []
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        if lib_sql:
            where.append(lib_sql.removeprefix(" AND "))
            params.extend(lib_params)
        if location:
            where.append("m.location_name = ?")
            params.append(location.strip())
        if bbox:
            min_lat, max_lat, min_lon, max_lon = bbox
            where.append("m.gps_lat BETWEEN ? AND ? AND m.gps_lon BETWEEN ? AND ?")
            params.extend([float(min_lat), float(max_lat), float(min_lon), float(max_lon)])
        where_sql = " AND ".join(where)
        c = self.conn()
        total = int(
            c.execute(
                f"SELECT COUNT(*) AS c FROM media m JOIN libraries l ON l.id = m.library_id WHERE {where_sql}",
                params,
            ).fetchone()["c"]
        )
        rows = c.execute(
            f"""
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM media m
            JOIN libraries l ON l.id = m.library_id
            WHERE {where_sql}
            ORDER BY m.mtime DESC, m.name_sort ASC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()
        return [dict(r) for r in rows], total

    # --- Phase 4: Face Recognition & People Methods ---
    def get_face_index_counts(self) -> dict[str, int]:
        c = self.conn()
        tot = int(
            c.execute(
                "SELECT COUNT(*) AS c FROM media m JOIN libraries l ON l.id = m.library_id AND l.enabled = 1"
            ).fetchone()["c"]
        )
        scanned = int(
            c.execute(
                """
                SELECT COUNT(*) AS c FROM media_face_done f
                JOIN media m ON m.id = f.media_id
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                """
            ).fetchone()["c"]
        )
        faces_cnt = int(c.execute("SELECT COUNT(*) AS c FROM faces").fetchone()["c"])
        people_cnt = int(c.execute("SELECT COUNT(*) AS c FROM people WHERE hidden = 0").fetchone()["c"])
        return {
            "total_media": tot,
            "scanned_media": scanned,
            "pending_media": max(0, tot - scanned),
            "faces_count": faces_cnt,
            "people_count": people_cnt,
        }

    def get_unscanned_face_media_ids(self, scope_path: str = "", limit: int = 0) -> list[int]:
        where = ["l.enabled = 1", "fd.media_id IS NULL"]
        params: list[Any] = []
        norm = norm_abs_path(scope_path)
        if norm:
            pat, esc = like_prefix_bounds(norm)
            where.append(f"(m.dir_path = ? OR m.dir_path LIKE ? ESCAPE '{esc}')")
            params.extend([norm, pat])
        lim_sql = f"LIMIT {max(1, int(limit))}" if limit and limit > 0 else ""
        rows = self.conn().execute(
            f"""
            SELECT m.id FROM media m
            JOIN libraries l ON l.id = m.library_id
            LEFT JOIN media_face_done fd ON fd.media_id = m.id
            WHERE {' AND '.join(where)}
            ORDER BY CASE WHEN m.kind = 'image' THEN 0 ELSE 1 END, m.mtime DESC
            {lim_sql}
            """,
            params,
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def save_media_faces(self, media_id: int, detections: list[dict[str, Any]]) -> None:
        now = time.time()
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM faces WHERE media_id = ?", (int(media_id),))
            for d in detections:
                c.execute(
                    "INSERT INTO faces(media_id, person_id, bbox_json, score, vec, created_at) VALUES (?, NULL, ?, ?, ?, ?)",
                    (
                        int(media_id),
                        json.dumps(d["bbox"]),
                        float(d.get("score") or 0.0),
                        bytes(d["vec"]),
                        now,
                    ),
                )
            c.execute(
                """
                INSERT INTO media_face_done(media_id, face_count, scanned_at)
                VALUES (?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET face_count=excluded.face_count, scanned_at=excluded.scanned_at
                """,
                (int(media_id), len(detections), now),
            )
            c.commit()

    def list_all_faces(self, only_unassigned: bool = False) -> list[dict[str, Any]]:
        where = "WHERE person_id IS NULL" if only_unassigned else ""
        rows = self.conn().execute(f"SELECT id, media_id, person_id, bbox_json, score, vec FROM faces {where} ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]

    def get_face_with_media(self, face_id: int) -> dict[str, Any] | None:
        row = self.conn().execute(
            """
            SELECT f.*, m.rel_path, m.kind, m.mtime, m.size
            FROM faces f
            JOIN media m ON m.id = f.media_id
            WHERE f.id = ?
            """,
            (int(face_id),),
        ).fetchone()
        return _row_to_dict(row)

    def get_next_person_number(self) -> int:
        row = self.conn().execute("SELECT COALESCE(MAX(id), 0) AS mx FROM people").fetchone()
        return int(row["mx"] or 0) + 1

    def create_person(self, name: str, cover_face_id: int | None = None) -> dict[str, Any]:
        now = time.time()
        with self._write_lock:
            c = self.conn()
            cur = c.execute(
                "INSERT INTO people(name, cover_face_id, hidden, created_at, updated_at) VALUES (?, ?, 0, ?, ?)",
                ((name or "").strip() or "未命名人物", cover_face_id, now, now),
            )
            c.commit()
            return self.get_person(int(cur.lastrowid))  # type: ignore[return-value]

    def assign_faces_batch(self, updates: list[tuple[int, int]]) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.executemany("UPDATE faces SET person_id = ? WHERE id = ?", updates)
            c.commit()

    def refresh_people_covers(self) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM people WHERE id NOT IN (SELECT DISTINCT person_id FROM faces WHERE person_id IS NOT NULL)")
            prows = c.execute("SELECT id, cover_face_id FROM people").fetchall()
            for pr in prows:
                pid = int(pr["id"])
                cov = pr["cover_face_id"]
                valid = None
                if cov is not None:
                    valid = c.execute("SELECT id FROM faces WHERE id=? AND person_id=?", (int(cov), pid)).fetchone()
                if valid is None:
                    best = c.execute(
                        "SELECT id FROM faces WHERE person_id=? ORDER BY score DESC, id ASC LIMIT 1",
                        (pid,),
                    ).fetchone()
                    if best:
                        c.execute("UPDATE people SET cover_face_id=? WHERE id=?", (int(best["id"]), pid))
            c.commit()

    def reset_people_keep_faces(self) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("UPDATE faces SET person_id = NULL")
            c.execute("DELETE FROM people")
            c.commit()

    def reset_all_faces(self) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM faces")
            c.execute("DELETE FROM people")
            c.execute("DELETE FROM media_face_done")
            c.commit()

    def list_people(self, include_hidden: bool = False, allowed_lib_ids: set[int] | None = None) -> list[dict[str, Any]]:
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        hidden_sql = "" if include_hidden else "AND p.hidden = 0"
        rows = self.conn().execute(
            f"""
            SELECT p.*, COUNT(DISTINCT f.media_id) AS media_count, COUNT(f.id) AS face_count
            FROM people p
            JOIN faces f ON f.person_id = p.id
            JOIN media m ON m.id = f.media_id
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE 1 = 1 {hidden_sql}{lib_sql}
            GROUP BY p.id
            ORDER BY media_count DESC, p.id ASC
            """,
            lib_params,
        ).fetchall()
        return [dict(r) for r in rows]

    def get_person(self, person_id: int) -> dict[str, Any] | None:
        row = self.conn().execute(
            """
            SELECT p.*, COUNT(DISTINCT f.media_id) AS media_count, COUNT(f.id) AS face_count
            FROM people p
            LEFT JOIN faces f ON f.person_id = p.id
            WHERE p.id = ?
            GROUP BY p.id
            """,
            (int(person_id),),
        ).fetchone()
        return _row_to_dict(row)

    def update_person(self, person_id: int, name: str | None = None, hidden: bool | None = None, cover_face_id: int | None = None) -> dict[str, Any] | None:
        cur = self.get_person(person_id)
        if not cur:
            return None
        new_name = cur["name"] if name is None else ((name or "").strip() or cur["name"])
        new_hidden = cur["hidden"] if hidden is None else (1 if hidden else 0)
        new_cov = cur["cover_face_id"] if cover_face_id is None else int(cover_face_id)
        with self._write_lock:
            c = self.conn()
            c.execute(
                "UPDATE people SET name=?, hidden=?, cover_face_id=?, updated_at=? WHERE id=?",
                (new_name, new_hidden, new_cov, time.time(), int(person_id)),
            )
            c.commit()
        return self.get_person(person_id)

    def merge_people(self, source_ids: list[int], target_id: int) -> dict[str, Any] | None:
        tgt = int(target_id)
        srcs = [int(x) for x in source_ids if int(x) != tgt]
        if not self.get_person(tgt):
            raise FileNotFoundError("目标人物不存在")
        if srcs:
            with self._write_lock:
                c = self.conn()
                c.execute("BEGIN")
                ph = ",".join("?" for _ in srcs)
                c.execute(f"UPDATE faces SET person_id = ? WHERE person_id IN ({ph})", [tgt, *srcs])
                c.execute(f"DELETE FROM people WHERE id IN ({ph})", srcs)
                c.execute("UPDATE people SET updated_at = ? WHERE id = ?", (time.time(), tgt))
                c.commit()
            self.refresh_people_covers()
        return self.get_person(tgt)

    def list_person_media(
        self,
        person_id: int,
        page: int = 1,
        page_size: int = 120,
        allowed_lib_ids: set[int] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        page = max(1, int(page))
        page_size = max(1, min(500, int(page_size)))
        offset = (page - 1) * page_size
        lib_sql, lib_params = _lib_scope_sql("m", allowed_lib_ids)
        c = self.conn()
        total = int(
            c.execute(
                f"""
                SELECT COUNT(DISTINCT m.id) AS c
                FROM faces f
                JOIN media m ON m.id = f.media_id
                JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
                WHERE f.person_id = ?{lib_sql}
                """,
                [int(person_id), *lib_params],
            ).fetchone()["c"]
        )
        rows = c.execute(
            f"""
            SELECT m.*, l.writable AS lib_writable, l.name AS lib_name, l.root_path AS lib_root
            FROM media m
            JOIN libraries l ON l.id = m.library_id AND l.enabled = 1
            WHERE m.id IN (SELECT DISTINCT media_id FROM faces WHERE person_id = ?){lib_sql}
            ORDER BY m.mtime DESC, m.name_sort ASC
            LIMIT ? OFFSET ?
            """,
            [int(person_id), *lib_params, page_size, offset],
        ).fetchall()
        return [dict(r) for r in rows], total

    def list_media_faces(self, media_id: int) -> list[dict[str, Any]]:
        rows = self.conn().execute(
            """
            SELECT f.id, f.media_id, f.person_id, f.bbox_json, f.score,
                   p.name AS person_name, p.cover_face_id AS person_cover_face_id
            FROM faces f
            LEFT JOIN people p ON p.id = f.person_id
            WHERE f.media_id = ?
            ORDER BY f.score DESC, f.id ASC
            """,
            (int(media_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    # --- Phase 5: Users, Sessions, ACLs & Per-User Favorites ---
    def count_users(self) -> int:
        return int(self.conn().execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])

    def count_active_admins(self) -> int:
        return int(self.conn().execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND enabled = 1").fetchone()["c"])

    def create_user(
        self,
        username: str,
        display_name: str,
        password_hash: str,
        role: str = "user",
        enabled: bool = True,
    ) -> dict[str, Any]:
        now = time.time()
        with self._write_lock:
            c = self.conn()
            try:
                cur = c.execute(
                    "INSERT INTO users(username, display_name, password_hash, role, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (username, display_name, password_hash, role, 1 if enabled else 0, now),
                )
                c.commit()
            except sqlite3.IntegrityError as exc:
                raise FileExistsError(f"用户名已存在：{username}") from exc
            return self.get_user_by_id(int(cur.lastrowid))  # type: ignore[return-value]

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        return _row_to_dict(self.conn().execute("SELECT * FROM users WHERE id=?", (int(user_id),)).fetchone())

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        return _row_to_dict(self.conn().execute("SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (username,)).fetchone())

    def get_user_with_perms(self, user_id: int) -> dict[str, Any] | None:
        u = self.get_user_by_id(user_id)
        if not u:
            return None
        rows = self.conn().execute("SELECT library_id, can_write FROM user_libraries WHERE user_id=?", (int(user_id),)).fetchall()
        u["library_permissions"] = {int(r["library_id"]): bool(r["can_write"]) for r in rows}
        return u

    def list_users(self) -> list[dict[str, Any]]:
        rows = self.conn().execute("SELECT * FROM users ORDER BY id ASC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            u = dict(r)
            prows = self.conn().execute("SELECT library_id, can_write FROM user_libraries WHERE user_id=?", (int(u["id"]),)).fetchall()
            u["library_permissions"] = {int(pr["library_id"]): bool(pr["can_write"]) for pr in prows}
            out.append(u)
        return out

    def update_user(self, user_id: int, **kwargs: Any) -> None:
        if not kwargs:
            return
        allowed = {"display_name", "password_hash", "role", "enabled"}
        sets = []
        vals: list[Any] = []
        for k, v in kwargs.items():
            if k in allowed:
                sets.append(f"{k}=?")
                vals.append(v)
        if not sets:
            return
        vals.append(int(user_id))
        with self._write_lock:
            c = self.conn()
            c.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", vals)
            c.commit()

    def touch_user_login(self, user_id: int) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("UPDATE users SET last_login_at=? WHERE id=?", (time.time(), int(user_id)))
            c.commit()

    def delete_user(self, user_id: int) -> bool:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM user_sessions WHERE user_id=?", (int(user_id),))
            c.execute("DELETE FROM user_libraries WHERE user_id=?", (int(user_id),))
            c.execute("DELETE FROM user_favorites WHERE user_id=?", (int(user_id),))
            cur = c.execute("DELETE FROM users WHERE id=?", (int(user_id),))
            c.commit()
            return cur.rowcount > 0

    def set_user_library_permissions(self, user_id: int, perms: list[dict[str, Any]]) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN")
            c.execute("DELETE FROM user_libraries WHERE user_id=?", (int(user_id),))
            for p in perms:
                if not p or "library_id" not in p:
                    continue
                c.execute(
                    "INSERT INTO user_libraries(user_id, library_id, can_write) VALUES (?, ?, ?)",
                    (int(user_id), int(p["library_id"]), 1 if p.get("can_write") else 0),
                )
            c.commit()

    def create_user_session(self, token_hash: str, user_id: int, created_at: float, expires_at: float, user_agent: str = "") -> None:
        with self._write_lock:
            c = self.conn()
            c.execute(
                "INSERT INTO user_sessions(token_hash, user_id, created_at, expires_at, user_agent) VALUES (?, ?, ?, ?, ?)",
                (token_hash, int(user_id), float(created_at), float(expires_at), user_agent),
            )
            c.commit()

    def get_valid_user_session(self, token_hash: str) -> dict[str, Any] | None:
        now = time.time()
        row = self.conn().execute(
            "SELECT * FROM user_sessions WHERE token_hash = ? AND expires_at > ?",
            (token_hash, now),
        ).fetchone()
        return _row_to_dict(row)

    def delete_user_session(self, token_hash: str) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("DELETE FROM user_sessions WHERE token_hash=?", (token_hash,))
            c.commit()

    def delete_sessions_for_user(self, user_id: int) -> None:
        with self._write_lock:
            c = self.conn()
            c.execute("DELETE FROM user_sessions WHERE user_id=?", (int(user_id),))
            c.commit()

    def set_user_favorite(self, user_id: int, target_type: str, target_key: str, fav: bool) -> None:
        with self._write_lock:
            c = self.conn()
            if fav:
                c.execute(
                    """
                    INSERT INTO user_favorites(user_id, target_type, target_key, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, target_type, target_key) DO UPDATE SET created_at=excluded.created_at
                    """,
                    (int(user_id), target_type, str(target_key), time.time()),
                )
            else:
                c.execute(
                    "DELETE FROM user_favorites WHERE user_id=? AND target_type=? AND target_key=?",
                    (int(user_id), target_type, str(target_key)),
                )
            c.commit()

    def get_user_fav_sets(self, user_id: int) -> tuple[set[str], set[int]]:
        if int(user_id or 0) <= 0:
            return set(), set()
        rows = self.conn().execute(
            "SELECT target_type, target_key FROM user_favorites WHERE user_id=?",
            (int(user_id),),
        ).fetchall()
        dirs: set[str] = set()
        mids: set[int] = set()
        for r in rows:
            if r["target_type"] == "dir":
                dirs.add(str(r["target_key"]))
            elif r["target_type"] == "media":
                try:
                    mids.add(int(r["target_key"]))
                except ValueError:
                    pass
        return dirs, mids
