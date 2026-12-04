"""Persistent task queue, daily scheduled scanning, and 4-stage media pipeline."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import json
import os
import re
import threading
import time
from typing import Any

from .ai import AIEngine
from .config import get_tz, norm_abs_path, now_iso
from .db import FolioDB
from .geo import extract_media_gps
from .livephoto import LIVE_IMAGE_EXTS, detect_embedded_motion_photo
from .scanner import Scanner
from .thumbs import ThumbEngine, make_cache_key

VALID_JOB_TYPES = {"scan", "thumb_sm", "thumb_lg", "ai_index", "gps_index", "meta_index", "face_index"}
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

DEFAULT_SCHEDULE: dict[str, Any] = {
    "enabled": True,
    "mode": "daily",          # "off" | "daily" | "interval"
    "daily_time": "03:00",
    "interval_hours": 12,
    "daily_scan_mode": "deep",
    "interval_scan_mode": "fast",
    "auto_thumb_sm": True,    # Stage 2: thumbnail generation for new files
    "auto_thumb_lg": False,   # Stage 3: 2048px cache for >2MB new images
    "auto_meta": True,        # Stage 2.5: deferred GPS & embedded Motion Photo probe
    "auto_ai": False,         # Stage 4: v2.2 AI multimodal queue hook
}


class TaskManager:
    """Sequential spinning-HDD-safe background pipeline & daily cron scheduler."""

    def __init__(self, db: FolioDB, scanner: Scanner, thumbs: ThumbEngine, ai: AIEngine | None = None, faces: Any = None) -> None:
        self.db = db
        self.scanner = scanner
        self.thumbs = thumbs
        self.ai = ai
        self.faces = faces
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._paused = False
        self._running_job_id: int | None = None
        self._running_job_priority: int = 0
        self._running_job_type: str = ""
        self._cancel_ids: set[int] = set()
        self._preempt_ids: set[int] = set()
        self._lock = threading.Lock()
        self._scan_launch_lock = threading.Lock()
        self._scan_active = False
        self._started = False
        self._worker_thread: threading.Thread | None = None
        self._sched_thread: threading.Thread | None = None

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.db.recover_interrupted_jobs()
        self._worker_thread = threading.Thread(target=self._worker_loop, name="folio-task-worker", daemon=True)
        self._sched_thread = threading.Thread(target=self._scheduler_loop, name="folio-task-sched", daemon=True)
        self._worker_thread.start()
        self._sched_thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        for t in (self._worker_thread, self._sched_thread):
            if t and t.is_alive():
                t.join(timeout=1.5)

    # --- Schedule Config ---
    def get_schedule(self) -> dict[str, Any]:
        raw = self.db.get_kv("schedule_config")
        cfg = dict(DEFAULT_SCHEDULE)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    cfg.update(parsed)
            except Exception:
                pass
        cfg["last_scheduled_at"] = self.db.get_kv("last_scheduled_at") or ""
        cfg["next_run_at"] = self._compute_next_run_str(cfg)
        return cfg

    def update_schedule(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_schedule()
        cur.pop("last_scheduled_at", None)
        cur.pop("next_run_at", None)
        if "enabled" in patch:
            cur["enabled"] = bool(patch["enabled"])
        if "mode" in patch:
            mode = str(patch["mode"]).strip().lower()
            if mode not in ("off", "daily", "interval"):
                raise ValueError("不支持的定时模式")
            cur["mode"] = mode
            cur["enabled"] = mode != "off"
        if "daily_time" in patch:
            dt = str(patch["daily_time"]).strip()
            if not _TIME_RE.match(dt):
                raise ValueError("时间格式须为 HH:MM（如 03:00）")
            cur["daily_time"] = dt
        if "interval_hours" in patch:
            try:
                hrs = max(1, min(168, int(patch["interval_hours"])))
            except (TypeError, ValueError) as exc:
                raise ValueError("间隔小时数必须为 1~168 之间的整数") from exc
            cur["interval_hours"] = hrs
        for key in ("daily_scan_mode", "interval_scan_mode"):
            if key in patch:
                sm = str(patch[key]).strip().lower()
                if sm not in ("fast", "deep"):
                    raise ValueError("扫描模式须为 fast 或 deep")
                cur[key] = sm
        for key in ("auto_thumb_sm", "auto_thumb_lg", "auto_meta", "auto_ai"):
            if key in patch:
                cur[key] = bool(patch[key])
        self.db.set_kv("schedule_config", json.dumps(cur, ensure_ascii=False))
        return self.get_schedule()

    def _compute_next_run_str(self, cfg: dict[str, Any]) -> str:
        if not cfg.get("enabled") or cfg.get("mode") == "off":
            return "未开启"
        tz = get_tz()
        now_dt = datetime.datetime.now(tz=tz)
        if cfg.get("mode") == "daily":
            m = _TIME_RE.match(str(cfg.get("daily_time", "03:00")))
            hh, mm = (int(m.group(1)), int(m.group(2))) if m else (3, 0)
            target = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
            last_day = self.db.get_kv("last_scheduled_day", "")
            if target <= now_dt or last_day == now_dt.strftime("%Y-%m-%d"):
                target += datetime.timedelta(days=1)
            return target.strftime("%Y-%m-%d %H:%M")
        hrs = max(1, int(cfg.get("interval_hours", 12)))
        last_ts = float(self.db.get_kv("last_scheduled_ts", "0") or 0)
        nxt_ts = (last_ts + hrs * 3600) if last_ts > 0 else (time.time() + hrs * 3600)
        return datetime.datetime.fromtimestamp(nxt_ts, tz=tz).strftime("%Y-%m-%d %H:%M")

    # --- Queue Operations ---
    def _default_priority(self, job_type: str, scope_path: str, media_ids: list[int] | None) -> int:
        if job_type == "scan":
            return 400 if scope_path else 300
        return 260 if (scope_path or media_ids) else 100

    def _maybe_preempt(self, incoming_priority: int) -> None:
        preempt_id: int | None = None
        with self._lock:
            if (
                self._running_job_id is not None
                and self._running_job_type in ("ai_index", "thumb_sm", "thumb_lg")
                and int(incoming_priority) > self._running_job_priority
            ):
                self._preempt_ids.add(self._running_job_id)
                preempt_id = self._running_job_id
        if preempt_id is not None:
            self.db.update_task_job(preempt_id, message="正在为高优先级任务让位…")
        self._wake_event.set()

    def enqueue(
        self,
        job_type: str,
        scope_path: str = "",
        media_ids: list[int] | None = None,
        title: str | None = None,
        trigger_pipeline: bool = True,
        extra_payload: dict[str, Any] | None = None,
        priority: int | None = None,
        preempt: bool = False,
    ) -> dict[str, Any]:
        jt = str(job_type or "").strip()
        if jt not in VALID_JOB_TYPES:
            raise ValueError(f"未知任务类型：{jt}")

        eff_prio = int(priority) if priority is not None else self._default_priority(jt, scope_path or "", media_ids)

        if not media_ids:
            for existing in self.db.list_task_jobs(40):
                if (
                    existing["status"] in ("queued", "running")
                    and existing["job_type"] == jt
                    and existing["scope_path"] == (scope_path or "")
                    and not (existing.get("payload") or {}).get("media_ids")
                ):
                    if existing["status"] == "queued" and eff_prio > int(existing.get("priority", 100)):
                        self.db.update_task_job(int(existing["id"]), priority=eff_prio)
                        existing = self.db.get_task_job(int(existing["id"])) or existing
                    if preempt or existing["status"] == "queued":
                        self._maybe_preempt(eff_prio)
                    return existing

        default_titles = {
            "scan": f"目录增量扫描{f' ({os.path.basename(scope_path)})' if scope_path else ' (全库)'}",
            "thumb_sm": "生成网格缩略图缓存 (480px WebP)",
            "thumb_lg": "预缓存高清预览图 (2048px WebP)",
            "ai_index": f"智能识别特征提取{f' ({os.path.basename(scope_path)})' if scope_path else ' (SigLIP 2)'}",
            "gps_index": f"GPS 地理位置解析{f' ({os.path.basename(scope_path)})' if scope_path else ' (全库存量)'}",
            "meta_index": f"GPS 与实况元数据解析{f' ({os.path.basename(scope_path)})' if scope_path else ''}",
            "face_index": f"人脸识别与人物聚类{f' ({os.path.basename(scope_path)})' if scope_path else ''}",
        }
        payload: dict[str, Any] = {"trigger_pipeline": bool(trigger_pipeline)}
        if extra_payload:
            payload.update(extra_payload)
        if media_ids:
            payload["media_ids"] = [int(x) for x in media_ids]
        total = len(media_ids) if media_ids else 0
        job = self.db.create_task_job(
            job_type=jt,
            title=title or default_titles[jt],
            scope_path=scope_path or "",
            total=total,
            payload=payload,
            status="queued",
            message="等待执行…",
            priority=eff_prio,
        )
        if preempt or eff_prio > self._running_job_priority:
            self._maybe_preempt(eff_prio)
        else:
            self._wake_event.set()
        return job

    def promote_job(self, job_id: int, preempt: bool = True) -> dict[str, Any] | None:
        job = self.db.get_task_job(job_id)
        if not job:
            return None
        if job["status"] != "queued":
            return job
        new_prio = max(self.db.get_max_queued_priority(), 500) + 10
        self.db.update_task_job(job_id, priority=new_prio, message="高优插队，等待当前批次让位…")
        if preempt:
            self._maybe_preempt(new_prio)
        else:
            self._wake_event.set()
        return self.db.get_task_job(job_id)

    def _is_root_like_scope(self, norm_scope: str) -> bool:
        if not norm_scope:
            return True
        return any(norm_scope == str(lib.get("root_path") or "") for lib in self.db.list_libraries(only_enabled=True))

    def _format_scan_done_msg(self, res: dict[str, Any], eff_mode: str) -> str:
        scanned = int(res.get("files_scanned", 0))
        skipped = int(res.get("dirs_skipped", 0))
        new_ids = list(res.get("new_media_ids") or [])
        deleted = int(res.get("files_deleted", 0))
        elapsed = res.get("elapsed_sec", 0.0)
        mode_lbl = "深度校验" if eff_mode == "deep" else "快速增量"
        parts = [f"{mode_lbl}扫描 {scanned} 项"]
        if skipped > 0:
            parts.append(f"跳过 {skipped} 个未变目录")
        delta = f"新增/变更 {len(new_ids)}"
        if deleted > 0:
            delta += f" · 移除 {deleted}"
        parts.append(f"{delta} ({elapsed}s)")
        return "，".join(parts)

    def _dispatch_post_scan_pipeline(
        self,
        scope_path: str,
        new_ids: list[int],
        deferred_ids: list[int],
        *,
        preempt: bool = True,
    ) -> None:
        cfg = self.get_schedule()
        if new_ids:
            if cfg.get("auto_thumb_sm", True):
                self.enqueue(
                    "thumb_sm",
                    scope_path=scope_path,
                    media_ids=new_ids,
                    title=f"新扫描缩略图 ({len(new_ids)} 项)",
                    priority=320,
                    preempt=preempt,
                )
            if cfg.get("auto_thumb_lg", False):
                self.enqueue(
                    "thumb_lg",
                    scope_path=scope_path,
                    media_ids=new_ids,
                    title=f"新扫描高清预览缓存 ({len(new_ids)} 项)",
                    priority=310,
                    preempt=preempt,
                )
            if cfg.get("auto_ai", False):
                self.enqueue(
                    "ai_index",
                    scope_path=scope_path,
                    media_ids=new_ids,
                    title=f"新扫描智能识别 ({len(new_ids)} 项)",
                    priority=300,
                    preempt=preempt,
                )
        if deferred_ids and cfg.get("auto_meta", True):
            self.enqueue(
                "meta_index",
                scope_path=scope_path,
                media_ids=deferred_ids,
                title=f"新扫描 GPS/实况解析 ({len(deferred_ids)} 项)",
                priority=290,
                preempt=False,
            )
        self.thumbs.start_background_cover_warmup()

    def run_scan_fast(
        self,
        scope_path: str = "",
        trigger_pipeline: bool = True,
        sync_wait_sec: float = 0.65,
        mode: str = "fast",
    ) -> dict[str, Any]:
        """Run directory or full incremental scan immediately on an independent fast lane without waiting behind heavy tasks."""
        norm_scope = norm_abs_path(scope_path or "")
        eff_mode = "deep" if str(mode or "fast").strip().lower() == "deep" else "fast"
        with self._scan_launch_lock:
            if self._scan_active or self.scanner._run_lock.locked():
                return {
                    "started": False,
                    "already_running": True,
                    "completed": False,
                    "new_files": 0,
                    "scan": self.scanner.status(),
                    "job": None,
                }
            self._scan_active = True
            self.scanner._update_status(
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
            )

        mode_tag = "深度校验" if eff_mode == "deep" else "快速增量"
        title = f"目录{mode_tag} ({os.path.basename(norm_scope)})" if norm_scope else f"全库{mode_tag}"
        job = self.db.create_task_job(
            job_type="scan",
            title=title,
            scope_path=norm_scope,
            total=0,
            payload={"trigger_pipeline": bool(trigger_pipeline), "fast_lane": True, "mode": eff_mode},
            status="running",
            message=f"{mode_tag}扫描中…",
            priority=450 if norm_scope else 350,
        )
        jid = int(job["id"])
        done_evt = threading.Event()
        result_box: dict[str, Any] = {}
        defer_probes: bool | None = True if self._is_root_like_scope(norm_scope) else None

        def _runner() -> None:
            try:
                with self.thumbs.yield_warmup():
                    res = self.scanner.scan(
                        scope_path=norm_scope,
                        mode=eff_mode,
                        defer_heavy_probes=defer_probes,
                    )
                scanned = int(res.get("files_scanned", 0))
                new_ids = list(res.get("new_media_ids") or [])
                deferred_ids = list(res.get("deferred_probe_ids") or [])
                self.db.update_task_job(
                    jid,
                    status="done",
                    progress=scanned,
                    total=scanned,
                    message=self._format_scan_done_msg(res, eff_mode),
                    finished_at=time.time(),
                )
                if new_ids:
                    self.thumbs.prioritize_media_ids(new_ids[:120])
                if trigger_pipeline:
                    self._dispatch_post_scan_pipeline(norm_scope, new_ids, deferred_ids, preempt=True)
                result_box["res"] = res
                result_box["new_files"] = len(new_ids)
            except Exception as exc:
                self.db.update_task_job(jid, status="failed", message=str(exc), finished_at=time.time())
                result_box["error"] = exc
            finally:
                with self._scan_launch_lock:
                    self._scan_active = False
                done_evt.set()

        t = threading.Thread(target=_runner, name="folio-scan-fast", daemon=True)
        t.start()
        finished = done_evt.wait(timeout=max(0.0, float(sync_wait_sec)))
        if finished and "error" in result_box:
            raise result_box["error"]
        latest_job = self.db.get_task_job(jid) or job
        return {
            "started": True,
            "already_running": False,
            "completed": bool(finished),
            "new_files": int(result_box.get("new_files", 0)),
            "scan": self.scanner.status(),
            "job": latest_job,
        }

    def run_watcher_scan(self, scope_path: str, mode: str = "fast") -> dict[str, Any]:
        """Execute a lightweight watcher-triggered scan without spamming empty task history."""
        norm_scope = norm_abs_path(scope_path or "")
        eff_mode = "deep" if str(mode or "fast").strip().lower() == "deep" else "fast"
        with self._scan_launch_lock:
            if self._scan_active or self.scanner._run_lock.locked():
                return {"busy": True, "started": False}
            self._scan_active = True

        try:
            with self.thumbs.yield_warmup():
                res = self.scanner.scan(
                    scope_path=norm_scope,
                    mode=eff_mode,
                    defer_heavy_probes=(True if self._is_root_like_scope(norm_scope) else None),
                )
            scanned = int(res.get("files_scanned", 0))
            new_ids = list(res.get("new_media_ids") or [])
            deferred_ids = list(res.get("deferred_probe_ids") or [])
            deleted = int(res.get("files_deleted", 0))
            if new_ids or deleted > 0:
                title = f"实时监听同步 ({os.path.basename(norm_scope) or '全库'})"
                job = self.db.create_task_job(
                    job_type="scan",
                    title=title,
                    scope_path=norm_scope,
                    total=scanned,
                    payload={"trigger_pipeline": True, "watcher": True, "mode": eff_mode},
                    status="done",
                    message=self._format_scan_done_msg(res, eff_mode),
                    priority=450,
                )
                self.db.update_task_job(
                    int(job["id"]),
                    progress=scanned,
                    total=scanned,
                    finished_at=time.time(),
                )
                if new_ids:
                    self.thumbs.prioritize_media_ids(new_ids[:120])
                self._dispatch_post_scan_pipeline(norm_scope, new_ids, deferred_ids, preempt=False)
            return {"busy": False, "started": True, "scan": res}
        finally:
            with self._scan_launch_lock:
                self._scan_active = False

    def reorder_queued(self, job_ids: list[int]) -> dict[str, Any]:
        self.db.reorder_queued_jobs(job_ids)
        self._wake_event.set()
        return self.status()

    def set_paused(self, paused: bool | None = None) -> dict[str, Any]:
        with self._lock:
            self._paused = (not self._paused) if paused is None else bool(paused)
            p = self._paused
        self.thumbs.set_warmup_paused(p)
        if not p:
            self._wake_event.set()
        return self.status()

    def cancel_job(self, job_id: int) -> dict[str, Any] | None:
        job = self.db.get_task_job(job_id)
        if not job:
            return None
        if job["status"] == "queued":
            self.db.update_task_job(job_id, status="cancelled", message="用户取消", finished_at=time.time())
        elif job["status"] == "running":
            self._cancel_ids.add(int(job_id))
            self.db.update_task_job(job_id, message="正在取消…")
        return self.db.get_task_job(job_id)

    def clear_history(self) -> int:
        return self.db.clear_finished_task_jobs()

    def status(self) -> dict[str, Any]:
        jobs = self.db.list_task_jobs(40)
        running = next((j for j in jobs if j["status"] == "running"), None)
        queued = sum(1 for j in jobs if j["status"] == "queued")
        return {
            "paused": self._paused,
            "running_job": running,
            "queued_count": queued,
            "schedule": self.get_schedule(),
            "jobs": jobs,
        }

    def summary(self) -> dict[str, Any]:
        jobs = self.db.list_task_jobs(20)
        running = next((j for j in jobs if j["status"] == "running"), None)
        queued = sum(1 for j in jobs if j["status"] == "queued")
        return {
            "paused": self._paused,
            "running_job": running,
            "queued_count": queued,
            "schedule": self.get_schedule(),
        }

    # --- Loops ---
    def _scheduler_loop(self) -> None:
        while not self._stop_event.wait(30.0):
            try:
                cfg = self.get_schedule()
                if not cfg.get("enabled") or cfg.get("mode") == "off" or self._paused:
                    continue
                tz = get_tz()
                now_dt = datetime.datetime.now(tz=tz)
                today = now_dt.strftime("%Y-%m-%d")
                if cfg.get("mode") == "daily":
                    target_hm = str(cfg.get("daily_time", "03:00"))
                    cur_hm = now_dt.strftime("%H:%M")
                    if cur_hm >= target_hm and self.db.get_kv("last_scheduled_day", "") != today:
                        self.db.set_kv("last_scheduled_day", today)
                        self.db.set_kv("last_scheduled_ts", str(time.time()))
                        self.db.set_kv("last_scheduled_at", now_iso())
                        dmode = str(cfg.get("daily_scan_mode", "deep"))
                        self.enqueue(
                            "scan",
                            scope_path="",
                            title=f"定时每日扫描 ({today})",
                            trigger_pipeline=True,
                            extra_payload={"mode": dmode},
                        )
                elif cfg.get("mode") == "interval":
                    hrs = max(1, int(cfg.get("interval_hours", 12)))
                    last_ts = float(self.db.get_kv("last_scheduled_ts", "0") or 0)
                    if time.time() - last_ts >= hrs * 3600:
                        self.db.set_kv("last_scheduled_day", today)
                        self.db.set_kv("last_scheduled_ts", str(time.time()))
                        self.db.set_kv("last_scheduled_at", now_iso())
                        imode = str(cfg.get("interval_scan_mode", "fast"))
                        self.enqueue(
                            "scan",
                            scope_path="",
                            title=f"定时周期扫描 ({now_dt.strftime('%H:%M')})",
                            trigger_pipeline=True,
                            extra_payload={"mode": imode},
                        )
            except Exception:
                pass

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._paused:
                self._wake_event.wait(timeout=1.0)
                self._wake_event.clear()
                continue
            job = self.db.pop_next_queued_job()
            if not job:
                self._wake_event.wait(timeout=2.0)
                self._wake_event.clear()
                continue
            self._run_job(job)

    def _is_cancelled(self, job_id: int) -> bool:
        return self._stop_event.is_set() or int(job_id) in self._cancel_ids

    def _is_preempted(self, job_id: int) -> bool:
        return int(job_id) in self._preempt_ids

    def _wait_if_paused_or_fg(self, job_id: int) -> bool:
        while not self._is_cancelled(job_id) and not self._is_preempted(job_id):
            if not self._paused and not self._scan_active and not self.thumbs.is_fg_busy():
                return True
            time.sleep(0.25)
        return False

    def _run_job(self, job: dict[str, Any]) -> None:
        jid = int(job["id"])
        jt = job["job_type"]
        payload = job.get("payload") or {}
        with self._lock:
            self._running_job_id = jid
            self._running_job_priority = int(job.get("priority", 100))
            self._running_job_type = jt
            self._preempt_ids.discard(jid)
        self.db.update_task_job(jid, status="running", started_at=time.time(), message="执行中…")
        try:
            if jt == "scan":
                self._exec_scan(
                    jid,
                    job["scope_path"],
                    bool(payload.get("trigger_pipeline", True)),
                    mode=str(payload.get("mode", "fast")),
                )
            elif jt == "thumb_sm":
                self._exec_thumbs(jid, tier="sm", media_ids=payload.get("media_ids"))
            elif jt == "thumb_lg":
                self._exec_thumbs(jid, tier="lg", media_ids=payload.get("media_ids"))
            elif jt == "ai_index":
                self._exec_ai_index(jid, job["scope_path"], payload.get("media_ids"), payload)
            elif jt == "gps_index":
                self._exec_gps_index(jid, job["scope_path"], payload.get("media_ids"))
            elif jt == "meta_index":
                self._exec_meta_index(jid, job["scope_path"], payload.get("media_ids"))
            elif jt == "face_index":
                self._exec_face_index(jid, job["scope_path"], payload.get("media_ids"))

            if jid in self._cancel_ids:
                self._cancel_ids.discard(jid)
                self.db.update_task_job(jid, status="cancelled", message="已取消", finished_at=time.time())
            elif jid in self._preempt_ids:
                self._preempt_ids.discard(jid)
                self.db.update_task_job(jid, status="queued", message="已为高优任务让位，完成后自动续跑")
        except Exception as exc:
            self.db.update_task_job(jid, status="failed", message=str(exc), finished_at=time.time())
        finally:
            with self._lock:
                self._running_job_id = None
                self._running_job_priority = 0
                self._running_job_type = ""

    def _exec_scan(self, jid: int, scope_path: str, trigger_pipeline: bool, mode: str = "fast") -> None:
        eff_mode = "deep" if str(mode or "fast").strip().lower() == "deep" else "fast"
        norm_scope = norm_abs_path(scope_path or "")
        with self._scan_launch_lock:
            self._scan_active = True
        try:
            with self.thumbs.yield_warmup():
                res = self.scanner.scan(
                    scope_path=norm_scope,
                    mode=eff_mode,
                    defer_heavy_probes=(True if self._is_root_like_scope(norm_scope) else None),
                )
        finally:
            with self._scan_launch_lock:
                self._scan_active = False

        scanned = int(res.get("files_scanned", 0))
        new_ids = list(res.get("new_media_ids") or [])
        deferred_ids = list(res.get("deferred_probe_ids") or [])
        self.db.update_task_job(
            jid,
            status="done",
            progress=scanned,
            total=scanned,
            message=self._format_scan_done_msg(res, eff_mode),
            finished_at=time.time(),
        )
        if new_ids:
            self.thumbs.prioritize_media_ids(new_ids[:120])
        if trigger_pipeline:
            self._dispatch_post_scan_pipeline(norm_scope, new_ids, deferred_ids, preempt=True)

    def _exec_thumbs(self, jid: int, tier: str, media_ids: list[int] | None) -> None:
        if tier == "lg":
            self.db.update_task_job(
                jid,
                status="done",
                progress=0,
                total=0,
                message="2K 高清预览已升级为纯内存按需加速，无需占用 SSD 预生成",
                finished_at=time.time(),
            )
            return
        workers = self.thumbs.get_thumb_workers()

        def _process_one(mid: int) -> bool:
            if not self._wait_if_paused_or_fg(jid):
                return False
            row = self.db.get_media_by_id(mid)
            if not row:
                return False
            key = make_cache_key(row["rel_path"], float(row["mtime"]), int(row["size"]))
            out_p = self.thumbs.thumb_path(key, tier)
            if os.path.isfile(out_p) and os.path.getsize(out_p) > 0:
                return False
            created_p, _ = self.thumbs.get_or_create_thumb(row, size_tier=tier, foreground=False)
            return created_p is not None

        if media_ids is not None:
            id_list = [int(x) for x in media_ids]
            if tier == "lg":
                mmap = self.db.get_media_by_ids(id_list)
                id_list = [mid for mid in id_list if mmap.get(mid) and mmap[mid]["kind"] == "image" and int(mmap[mid]["size"]) > 2_097_152]
            total = len(id_list)
            self.db.update_task_job(jid, total=total, progress=0)
            done = 0
            built = 0
            chunk_sz = max(16, workers * 4)
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="folio-task-th") as pool:
                for start in range(0, total, chunk_sz):
                    if self._is_cancelled(jid) or self._is_preempted(jid):
                        return
                    chunk = id_list[start:start + chunk_sz]
                    futs = [pool.submit(_process_one, mid) for mid in chunk]
                    for fut in as_completed(futs):
                        if fut.result():
                            built += 1
                        done += 1
                        if done % 20 == 0 or done == total:
                            self.db.update_task_job(jid, progress=done, total=total, message=f"已处理 {done}/{total}（新生成 {built}）")
            if self._is_cancelled(jid) or self._is_preempted(jid):
                return
            self.db.update_task_job(jid, status="done", progress=total, total=total, message=f"已完成 {total} 项（新缓存 {built}）", finished_at=time.time())
            return

        # Full-library pass
        total = int(self.db.count_large_images() if tier == "lg" else (self.db.get_stats()["total_images"] + self.db.get_stats()["total_videos"]))
        self.db.update_task_job(jid, total=total, progress=0)
        offset = 0
        done = 0
        built = 0
        chunk_sz = max(16, workers * 4)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="folio-task-th") as pool:
            while not self._is_cancelled(jid) and not self._is_preempted(jid):
                batch = (
                    self.db.get_large_image_ids_for_warmup(limit=500, offset=offset)
                    if tier == "lg"
                    else self.db.get_media_ids_for_warmup(limit=500, offset=offset)
                )
                if not batch:
                    break
                offset += len(batch)
                for start in range(0, len(batch), chunk_sz):
                    if self._is_cancelled(jid) or self._is_preempted(jid):
                        return
                    chunk = batch[start:start + chunk_sz]
                    futs = [pool.submit(_process_one, mid) for mid in chunk]
                    for fut in as_completed(futs):
                        if fut.result():
                            built += 1
                        done += 1
                        if done % 25 == 0:
                            self.db.update_task_job(jid, progress=done, message=f"已扫描 {done}/{total} 项，新缓存 {built} 个")
        if self._is_cancelled(jid) or self._is_preempted(jid):
            return
        self.db.update_task_job(jid, status="done", progress=done, total=max(done, total), message=f"全部完成：处理 {done} 项，新生成 {built} 个", finished_at=time.time())

    def _exec_ai_index(
        self,
        jid: int,
        scope_path: str,
        media_ids: list[int] | None,
        payload: dict[str, Any],
    ) -> None:
        if self.ai is None or not self.ai.is_model_ready():
            raise RuntimeError("智能识别模型尚未下载，请先在「系统设置 → 智能识别」中一键下载模型")

        cfg = self.ai.get_config()
        if not cfg.get("enabled", True):
            self.db.update_task_job(jid, status="done", progress=0, total=0, message="智能识别开关当前为关闭，已跳过", finished_at=time.time())
            return

        only_vid_enh = bool(payload.get("only_videos_unenhanced", False))
        if media_ids is not None:
            id_list = [int(x) for x in media_ids]
        else:
            id_list = self.db.get_unindexed_media_ids(
                self.ai.model_id,
                scope_path=scope_path or "",
                only_videos_unenhanced=only_vid_enh,
            )

        total = len(id_list)
        if total == 0:
            self.db.set_kv("ai_pending_count", "0")
            self.db.update_task_job(jid, status="done", progress=0, total=0, message="所有目标媒体均已完成智能识别", finished_at=time.time())
            return

        batch_size = max(1, min(32, int(cfg.get("batch_size", 8))))
        self.db.update_task_job(jid, total=total, progress=0, message=f"准备识别 {total} 项…")
        done = 0
        indexed_ids: list[int] = []
        t0 = time.time()

        for start in range(0, total, batch_size):
            if not self._wait_if_paused_or_fg(jid):
                if self._is_preempted(jid) and indexed_ids:
                    self.ai.recompute_smart_categories(media_ids=indexed_ids)
                return
            chunk_ids = id_list[start:start + batch_size]
            mmap = self.db.get_media_by_ids(chunk_ids)
            rows = [mmap[mid] for mid in chunk_ids if mid in mmap]
            if rows:
                ok_ids = self.ai.index_media_rows(rows)
                indexed_ids.extend(ok_ids)
            done += len(chunk_ids)
            elapsed = max(0.1, time.time() - t0)
            rate = done / elapsed
            self.db.update_task_job(
                jid,
                progress=done,
                total=total,
                message=f"正在识别 {done}/{total} 项（已特征化 {len(indexed_ids)} · {rate:.1f} 项/秒）",
            )
            time.sleep(0.02)

        if self._is_cancelled(jid) or self._is_preempted(jid):
            if self._is_preempted(jid) and indexed_ids:
                self.ai.recompute_smart_categories(media_ids=indexed_ids)
            return

        if indexed_ids:
            self.db.update_task_job(jid, message=f"正在更新 {len(indexed_ids)} 项智能分类标签…")
            self.ai.recompute_smart_categories(media_ids=indexed_ids)

        counts = self.db.get_ai_index_counts(self.ai.model_id)
        self.db.set_kv("ai_pending_count", str(counts["pending_total"]))
        self.db.update_task_job(
            jid,
            status="done",
            progress=done,
            total=total,
            message=f"识别完成：新增特征 {len(indexed_ids)} 项（全库已识别 {counts['indexed_total']}/{counts['total_media']}）",
            finished_at=time.time(),
        )

    def _exec_gps_index(self, jid: int, scope_path: str, media_ids: list[int] | None) -> None:
        if media_ids is not None:
            clean_ids = [int(x) for x in media_ids]
            mmap: dict[int, dict[str, Any]] = {}
            for i in range(0, len(clean_ids), 500):
                mmap.update(self.db.get_media_by_ids(clean_ids[i : i + 500]))
            rows = sorted(
                (mmap[mid] for mid in clean_ids if mid in mmap),
                key=lambda r: (str(r.get("dir_path") or ""), int(r["id"])),
            )
            items: list[tuple[int, str, str]] = [
                (int(r["id"]), str(r["rel_path"]), str(r.get("kind") or "image")) for r in rows
            ]
        else:
            items = self.db.get_gps_unchecked_media(scope_path=scope_path or "", limit=200000)

        total = len(items)
        if total == 0:
            self.db.update_task_job(jid, status="done", progress=0, total=0, message="所有目标媒体均已完成 GPS 解析", finished_at=time.time())
            return

        self.db.update_task_job(jid, total=total, progress=0, message=f"准备并发解析 {total} 项位置元数据…")
        done = 0
        located = 0
        workers = max(2, min(4, self.thumbs.get_thumb_workers()))
        batch_size = 256
        t_start = time.monotonic()

        def _probe_one(item: tuple[int, str, str]) -> tuple[int, float | None, float | None, str]:
            mid, rel_path, kind = item
            lat, lon, loc = extract_media_gps(rel_path, kind)
            return mid, lat, lon, loc

        with self.thumbs.yield_warmup():
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="folio-gps") as pool:
                for start in range(0, total, batch_size):
                    if not self._wait_if_paused_or_fg(jid):
                        return
                    chunk = items[start : start + batch_size]
                    updates: list[tuple[float | None, float | None, str, int, int]] = []
                    for mid, lat, lon, loc in pool.map(_probe_one, chunk):
                        updates.append((lat, lon, loc, 1, mid))
                        if lat is not None and lon is not None:
                            located += 1
                    self.db.update_media_gps_batch(updates)
                    done += len(chunk)
                    elapsed = max(0.05, time.monotonic() - t_start)
                    rate = int(round(done / elapsed))
                    self.db.update_task_job(
                        jid,
                        progress=done,
                        total=total,
                        message=f"正在解析 GPS {done}/{total}（命中坐标 {located} 项 · {rate} 项/秒）",
                    )

        if self._is_cancelled(jid) or self._is_preempted(jid):
            return
        total_elapsed = max(0.05, time.monotonic() - t_start)
        self.db.update_task_job(
            jid,
            status="done",
            progress=done,
            total=total,
            message=f"位置解析完成：共扫描 {done} 项，命中 GPS 坐标 {located} 项（耗时 {total_elapsed:.1f}s）",
            finished_at=time.time(),
        )

    def _exec_meta_index(self, jid: int, scope_path: str, media_ids: list[int] | None) -> None:
        """Deferred background probe for GPS coordinates and embedded Motion Photo payloads."""
        items = self.db.get_meta_unchecked_media(scope_path=scope_path or "", media_ids=media_ids, limit=200000)
        total = len(items)
        if total == 0:
            self.db.update_task_job(
                jid,
                status="done",
                progress=0,
                total=0,
                message="所有目标媒体均已完成 GPS 与实况解析",
                finished_at=time.time(),
            )
            return

        self.db.update_task_job(jid, total=total, progress=0, message=f"准备并发解析 {total} 项 GPS/实况元数据…")
        done = 0
        located = 0
        motions = 0
        workers = max(2, min(4, self.thumbs.get_thumb_workers()))
        batch_size = 256
        t_start = time.monotonic()

        def _probe_meta(item: tuple[int, str, str, int, int, int, str]) -> tuple[int, tuple[float | None, float | None, str] | None, tuple[str, int, int] | None]:
            mid, rel_path, kind, fsize, live_chk, gps_chk, live_type = item
            gps_res: tuple[float | None, float | None, str] | None = None
            live_res: tuple[str, int, int] | None = None
            if gps_chk == 0:
                gps_res = extract_media_gps(rel_path, kind)
            if kind == "image" and live_chk == 0 and live_type != "apple":
                ext = os.path.splitext(rel_path)[1].lower()
                if ext in LIVE_IMAGE_EXTS:
                    off, vsz = detect_embedded_motion_photo(rel_path, fsize)
                    if off > 0 and vsz > 0:
                        live_res = ("motion", off, vsz)
                    else:
                        live_res = ("", 0, 0)
                else:
                    live_res = ("", 0, 0)
            return mid, gps_res, live_res

        with self.thumbs.yield_warmup():
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="folio-meta") as pool:
                for start in range(0, total, batch_size):
                    if not self._wait_if_paused_or_fg(jid):
                        return
                    chunk = items[start : start + batch_size]
                    gps_updates: list[tuple[float | None, float | None, str, int, int]] = []
                    live_updates: list[tuple[str, int, int, int, int]] = []
                    for mid, gps_res, live_res in pool.map(_probe_meta, chunk):
                        if gps_res is not None:
                            lat, lon, loc = gps_res
                            gps_updates.append((lat, lon, loc, 1, mid))
                            if lat is not None and lon is not None:
                                located += 1
                        if live_res is not None:
                            lt, off, vsz = live_res
                            live_updates.append((lt, off, vsz, 1, mid))
                            if lt == "motion":
                                motions += 1
                    if gps_updates:
                        self.db.update_media_gps_batch(gps_updates)
                    if live_updates:
                        self.db.update_media_live_batch(live_updates)
                    done += len(chunk)
                    elapsed = max(0.05, time.monotonic() - t_start)
                    rate = int(round(done / elapsed))
                    self.db.update_task_job(
                        jid,
                        progress=done,
                        total=total,
                        message=f"元数据解析 {done}/{total}（GPS {located} · 实况 {motions} · {rate} 项/秒）",
                    )

        if self._is_cancelled(jid) or self._is_preempted(jid):
            return
        total_elapsed = max(0.05, time.monotonic() - t_start)
        self.db.update_task_job(
            jid,
            status="done",
            progress=done,
            total=total,
            message=f"元数据解析完成：{done} 项（命中 GPS {located} · 实况 {motions} · {total_elapsed:.1f}s）",
            finished_at=time.time(),
        )

    def _exec_face_index(self, jid: int, scope_path: str, media_ids: list[int] | None) -> None:
        if self.faces is None or not self.faces.is_model_ready():
            raise RuntimeError("人脸识别模型尚未下载，请先在「系统设置 → 智能识别」中下载人脸模型")

        if media_ids is not None:
            id_list = [int(x) for x in media_ids]
        else:
            id_list = self.db.get_unscanned_face_media_ids(scope_path=scope_path or "", limit=0)

        total = len(id_list)
        if total == 0:
            self.db.update_task_job(jid, message="所有照片均已扫描，正在执行人物聚类…")
            cl = self.faces.cluster_unassigned_faces()
            self.db.update_task_job(
                jid,
                status="done",
                progress=0,
                total=0,
                message=f"人脸聚类完成：共 {cl['people']} 位人物",
                finished_at=time.time(),
            )
            return

        self.db.update_task_job(jid, total=total, progress=0, message=f"准备检测 {total} 张照片中的人脸…")
        done = 0
        total_faces = 0
        t0 = time.time()
        batch_sz = 12
        for start in range(0, total, batch_sz):
            if not self._wait_if_paused_or_fg(jid):
                if self._is_preempted(jid) and total_faces > 0:
                    self.faces.cluster_unassigned_faces()
                return
            chunk = id_list[start:start + batch_sz]
            mmap = self.db.get_media_by_ids(chunk)
            rows = [mmap[mid] for mid in chunk if mid in mmap]
            if rows:
                _scanned, f_cnt = self.faces.index_media_rows(rows)
                total_faces += f_cnt
            done += len(chunk)
            elapsed = max(0.1, time.time() - t0)
            rate = done / elapsed
            self.db.update_task_job(
                jid,
                progress=done,
                total=total,
                message=f"人脸识别中 {done}/{total}（检测到 {total_faces} 张人脸 · {rate:.1f} 张/秒）",
            )
            time.sleep(0.01)

        if self._is_cancelled(jid) or self._is_preempted(jid):
            if self._is_preempted(jid) and total_faces > 0:
                self.faces.cluster_unassigned_faces()
            return

        self.db.update_task_job(jid, message="正在聚合同人物人脸…")
        cl = self.faces.cluster_unassigned_faces()
        self.db.update_task_job(
            jid,
            status="done",
            progress=done,
            total=total,
            message=f"人脸识别完成：处理 {done} 项，检出 {total_faces} 张人脸，共 {cl['people']} 位人物",
            finished_at=time.time(),
        )
