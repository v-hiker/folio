"""Local multimodal AI engine (SigLIP 2 Base-256 INT8 ONNX) for semantic search, similarity, smart categories & deduplication."""

from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import subprocess
import threading
import time
from typing import Any, Callable

import httpx
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None

from . import config as app_config
from .config import (
    AI_MODEL_FILES,
    AI_MODEL_ID,
    AI_MODEL_REPO,
    MODELS_DIR,
    assert_within_allowed_roots,
    is_within,
    norm_abs_path,
)
from .db import FolioDB
from .thumbs import ThumbEngine, make_cache_key

DEFAULT_AI_CONFIG: dict[str, Any] = {
    "enabled": True,
    "video_enhanced": False,
    "threads": 4,
    "batch_size": 8,
    "min_score": 0.055,
    "cat_threshold": 0.095,
    "dup_threshold": 0.96,
    "mirror": "auto",  # "auto" | "modelscope" | "hf-mirror" | "hf"
}

AI_APPROX_SIZES: dict[str, int] = {
    "tokenizer.model": 4_200_000,
    "vision_model_int8.onnx": 94_700_000,
    "text_model_int8.onnx": 284_000_000,
}
AI_MIN_EXPECTED: dict[str, int] = {
    "tokenizer.model": 100_000,
    "vision_model_int8.onnx": 10_000_000,
    "text_model_int8.onnx": 10_000_000,
}


def build_repo_urls(repo: str, ms_branch: str = "master", hf_branch: str = "main") -> dict[str, str]:
    return {
        "modelscope": f"https://modelscope.cn/models/{repo}/files",
        "hf-mirror": f"https://hf-mirror.com/{repo}/tree/{hf_branch}",
        "hf": f"https://huggingface.co/{repo}/tree/{hf_branch}",
    }


def build_file_urls(repo: str, remote_rel: str, ms_branch: str = "master", hf_branch: str = "main") -> dict[str, str]:
    return {
        "modelscope": f"https://modelscope.cn/models/{repo}/resolve/{ms_branch}/{remote_rel}",
        "hf-mirror": f"https://hf-mirror.com/{repo}/resolve/{hf_branch}/{remote_rel}",
        "hf": f"https://huggingface.co/{repo}/resolve/{hf_branch}/{remote_rel}",
    }


def probe_model_mirrors(repo: str, probe_rel: str, timeout: float = 6.0) -> dict[str, Any]:
    """Concurrently probe HuggingFace official, HF-Mirror, and ModelScope URLs."""
    urls = build_file_urls(repo, probe_rel)
    specs = [
        ("hf", "Hugging Face (官方)", urls["hf"]),
        ("hf-mirror", "HF-Mirror (镜像)", urls["hf-mirror"]),
        ("modelscope", "ModelScope (镜像)", urls["modelscope"]),
    ]

    def _probe_one(spec: tuple[str, str, str]) -> dict[str, Any]:
        sid, label, url = spec
        t0 = time.perf_counter()
        try:
            with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                r = client.head(url, headers={"User-Agent": f"Folio/{app_config.VERSION}"})
                if r.status_code == 405:
                    r = client.get(url, headers={"User-Agent": f"Folio/{app_config.VERSION}", "Range": "bytes=0-0"})
                ms = int((time.perf_counter() - t0) * 1000)
                ct = (r.headers.get("content-type") or "").lower()
                ok = r.status_code in (200, 206) and not ct.startswith("text/html")
                return {
                    "id": sid,
                    "label": label,
                    "ok": ok,
                    "status_code": r.status_code,
                    "latency_ms": ms,
                    "url": url,
                    "error": "" if ok else f"HTTP {r.status_code}",
                }
        except Exception as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            return {
                "id": sid,
                "label": label,
                "ok": False,
                "status_code": 0,
                "latency_ms": ms,
                "url": url,
                "error": str(exc)[:100],
            }

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_probe_one, specs))
    ok_list = [x for x in results if x["ok"]]
    ok_list.sort(key=lambda x: x["latency_ms"])
    return {
        "results": results,
        "recommended": ok_list[0]["id"] if ok_list else None,
    }


def resolve_auto_source_order(repo: str, probe_rel: str, timeout: float = 4.0) -> list[str]:
    """Probe sources concurrently and return ordered source IDs from fastest reachable to fallbacks."""
    probe = probe_model_mirrors(repo, probe_rel, timeout=timeout)
    order: list[str] = []
    for item in sorted((r for r in probe.get("results") or [] if r.get("ok")), key=lambda x: x["latency_ms"]):
        order.append(item["id"])
    for fallback in ("hf", "modelscope", "hf-mirror"):
        if fallback not in order:
            order.append(fallback)
    return order

SMART_CATEGORIES: list[tuple[str, list[str]]] = [
    ("人像特写", ["特写人像面部照片", "close-up portrait of a person's face"]),
    ("全身穿搭", ["全身人像时尚穿搭", "full body fashion outfit portrait photo"]),
    ("传统服饰", ["穿着传统民族服饰古风写真", "traditional folk costume ethnic cultural attire portrait"]),
    ("室内居家", ["室内卧室客厅沙发居家环境", "indoor bedroom living room sofa cozy scene"]),
    ("街拍 / 城市", ["城市街道马路街头摄影", "urban street city architecture outdoor photo"]),
    ("建筑 / 地标", ["宏伟建筑城市天际线历史地标", "architecture buildings skyline landmark structure"]),
    ("自然风景", ["山川草原天空自然风光风景", "scenic natural landscape mountains sky outdoor"]),
    ("日落 / 晚霞", ["日出日落金色晚霞暮色天空", "sunset sunrise golden hour sky twilight glow"]),
    ("海边 / 水景", ["大海海浪海滩湖泊水景", "ocean sea waves beach water scenery"]),
    ("雪景 / 山脉", ["雪山冰川冬日雪景雾凇", "snowy mountain winter snow landscape glacier"]),
    ("夜景 / 霓虹", ["夜晚城市灯光霓虹灯夜景", "night scene city lights neon glow"]),
    ("花海 / 植物", ["鲜花花朵花园树叶植物", "blooming flowers garden plants botanical"]),
    ("镜前自拍", ["对着镜子拿手机自拍照", "mirror selfie holding smartphone"]),
    ("双人 / 合影", ["两个或多个人一起合影", "two or more people together group photo"]),
    ("二次元 / 插画", ["动漫二次元插画手绘风格", "anime illustration digital art 2d artwork"]),
    ("宠物 / 动物", ["可爱的猫狗宠物小动物", "cute cat dog pet animal photo"]),
    ("美食 / 饮品", ["美味食物甜点咖啡饮品", "delicious food dessert coffee drink meal"]),
    ("交通 / 载具", ["汽车火车飞机轮船交通工具", "car train airplane boat vehicle transportation"]),
    ("运动 / 健身", ["运动健身瑜伽球场", "sports fitness workout gym yoga"]),
    ("文字 / 截图", ["电脑手机屏幕截图文档文字海报", "screenshot text document poster graphic"]),
]


def _l2_normalize(arr: Any) -> Any:
    import numpy as np

    norm = np.linalg.norm(arr, axis=-1, keepdims=True)
    norm = np.maximum(norm, 1e-12)
    return arr / norm


class AIEngine:
    """Thread-safe local multimodal inference, vector index cache, and retrieval."""

    def __init__(
        self,
        db: FolioDB,
        thumbs: ThumbEngine,
        models_dir: str | None = None,
        encode_images_fn: Callable[[list[Image.Image]], Any] | None = None,
        encode_texts_fn: Callable[[list[str]], Any] | None = None,
    ) -> None:
        self.db = db
        self.thumbs = thumbs
        self.models_dir = models_dir or MODELS_DIR
        self.model_id = AI_MODEL_ID
        self.model_dir = os.path.join(self.models_dir, self.model_id)

        self._ext_encode_images = encode_images_fn
        self._ext_encode_texts = encode_texts_fn

        self._sess_lock = threading.Lock()
        self._vision_sess: Any = None
        self._text_sess: Any = None
        self._sp: Any = None
        self._loaded_threads: int = 0

        self._cache_lock = threading.RLock()
        self._cache_loaded = False
        self._media_ids: list[int] = []
        self._kinds: list[str] = []
        self._id_to_pos: dict[int, int] = {}
        self._vecs: Any = None  # float32 (N, D)
        self._frame_vecs: dict[int, Any] = {}  # media_id -> float32 (K, D)
        self._cat_vecs: Any = None  # float32 (C, D)

        self._dl_lock = threading.Lock()
        self._dl_state: dict[str, Any] = {
            "downloading": False,
            "current_file": "",
            "active_source": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "files_done": 0,
            "files_total": len(AI_MODEL_FILES),
            "error": None,
        }

    # --- Configuration ---
    def get_config(self) -> dict[str, Any]:
        raw = self.db.get_kv("ai_config")
        cfg = dict(DEFAULT_AI_CONFIG)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    cfg.update(parsed)
            except Exception:
                pass
        return cfg

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_config()
        if "enabled" in patch:
            cur["enabled"] = bool(patch["enabled"])
        if "video_enhanced" in patch:
            cur["video_enhanced"] = bool(patch["video_enhanced"])
        if "threads" in patch:
            try:
                cur["threads"] = max(1, min(16, int(patch["threads"])))
            except (TypeError, ValueError) as exc:
                raise ValueError("推理线程数须为 1~16 的整数") from exc
        if "batch_size" in patch:
            try:
                cur["batch_size"] = max(1, min(32, int(patch["batch_size"])))
            except (TypeError, ValueError) as exc:
                raise ValueError("批处理大小须为 1~32 的整数") from exc
        for key, lo, hi in (("min_score", 0.0, 0.5), ("cat_threshold", 0.02, 0.5), ("dup_threshold", 0.80, 0.999)):
            if key in patch:
                try:
                    val = float(patch[key])
                    cur[key] = round(max(lo, min(hi, val)), 4)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"参数 {key} 数值无效") from exc
        if "mirror" in patch:
            m = str(patch["mirror"]).strip().lower()
            if m not in ("auto", "modelscope", "hf", "hf-mirror"):
                raise ValueError("下载源仅支持 auto / modelscope / hf / hf-mirror")
            cur["mirror"] = m

        self.db.set_kv("ai_config", json.dumps(cur, ensure_ascii=False))
        if cur["threads"] != self._loaded_threads:
            self._unload_sessions()
        return cur

    def _unload_sessions(self) -> None:
        with self._sess_lock:
            self._vision_sess = None
            self._text_sess = None
            self._sp = None
            self._loaded_threads = 0

    # --- Model Presence & Download ---
    def _model_file_paths(self) -> dict[str, str]:
        return {k: os.path.join(self.model_dir, local_fn) for k, (_remote, local_fn) in AI_MODEL_FILES.items()}

    def is_model_ready(self) -> bool:
        if self._ext_encode_images is not None and self._ext_encode_texts is not None:
            return True
        for k, (_remote, local_fn) in AI_MODEL_FILES.items():
            p = os.path.join(self.model_dir, local_fn)
            if not (os.path.isfile(p) and os.path.getsize(p) >= AI_MIN_EXPECTED.get(local_fn, 100_000)):
                return False
        return True

    def describe_files(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for k, (remote_rel, local_fn) in AI_MODEL_FILES.items():
            p = os.path.join(self.model_dir, local_fn)
            sz = os.path.getsize(p) if os.path.isfile(p) else 0
            min_b = AI_MIN_EXPECTED.get(local_fn, 100_000)
            out.append({
                "key": k,
                "filename": local_fn,
                "remote_rel": remote_rel,
                "approx_bytes": AI_APPROX_SIZES.get(local_fn, 0),
                "min_bytes": min_b,
                "local_bytes": sz,
                "present": bool(os.path.isfile(p) and sz >= min_b),
                "urls": build_file_urls(AI_MODEL_REPO, remote_rel),
            })
        return out

    def probe_sources(self, timeout: float = 6.0) -> dict[str, Any]:
        first_rel = next(iter(AI_MODEL_FILES.values()))[0]
        return probe_model_mirrors(AI_MODEL_REPO, first_rel, timeout=timeout)

    def recheck_local(self) -> dict[str, Any]:
        with self._dl_lock:
            self._dl_state["error"] = None
        self._unload_sessions()
        return self.status()

    def model_disk_bytes(self) -> int:
        total = 0
        for p in self._model_file_paths().values():
            try:
                if os.path.isfile(p):
                    total += os.path.getsize(p)
            except OSError:
                pass
        return total

    def download_status(self) -> dict[str, Any]:
        with self._dl_lock:
            return dict(self._dl_state)

    def start_download(self, mirror: str | None = None) -> dict[str, Any]:
        if mirror is not None:
            self.update_config({"mirror": mirror})
        if self.is_model_ready():
            return {"started": False, "already_ready": True, "download": self.download_status()}
        with self._dl_lock:
            if self._dl_state["downloading"]:
                return {"started": False, "already_downloading": True, "download": dict(self._dl_state)}
            self._dl_state = {
                "downloading": True,
                "current_file": "",
                "active_source": "",
                "downloaded_bytes": 0,
                "total_bytes": sum(AI_APPROX_SIZES.values()),
                "files_done": 0,
                "files_total": len(AI_MODEL_FILES),
                "error": None,
            }
        t = threading.Thread(target=self._download_worker, name="folio-ai-dl", daemon=True)
        t.start()
        return {"started": True, "download": self.download_status()}

    def _candidate_url_pairs(self, remote_rel: str, source_order: list[str]) -> list[tuple[str, str]]:
        urls = build_file_urls(AI_MODEL_REPO, remote_rel)
        return [(sid, urls[sid]) for sid in source_order if sid in urls]

    def _download_worker(self) -> None:
        os.makedirs(self.model_dir, exist_ok=True)
        cfg = self.get_config()
        mirror = str(cfg.get("mirror", "auto"))
        items = list(AI_MODEL_FILES.items())
        approx_sizes = dict(AI_APPROX_SIZES)
        min_expected = dict(AI_MIN_EXPECTED)
        source_order: list[str] | None = None
        if mirror in ("modelscope", "hf-mirror", "hf"):
            source_order = [mirror]

        try:
            done_bytes_before = 0
            known_sizes: dict[str, int] = dict(approx_sizes)
            for idx, (_key, (remote_rel, local_fn)) in enumerate(items):
                dst = os.path.join(self.model_dir, local_fn)
                if os.path.isfile(dst) and os.path.getsize(dst) >= min_expected.get(local_fn, 100_000):
                    sz = os.path.getsize(dst)
                    known_sizes[local_fn] = sz
                    done_bytes_before += sz
                    with self._dl_lock:
                        self._dl_state["files_done"] = idx + 1
                        self._dl_state["downloaded_bytes"] = done_bytes_before
                    continue

                if source_order is None:
                    source_order = resolve_auto_source_order(AI_MODEL_REPO, items[0][1][0], timeout=4.0)

                part = dst + ".part"
                last_err: Exception | None = None
                success = False
                for src_id, url in self._candidate_url_pairs(remote_rel, source_order):
                    with self._dl_lock:
                        self._dl_state["current_file"] = local_fn
                        self._dl_state["active_source"] = src_id
                    try:
                        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0)) as client:
                            with client.stream("GET", url, headers={"User-Agent": f"Folio/{app_config.VERSION}"}) as resp:
                                resp.raise_for_status()
                                ctype = (resp.headers.get("content-type") or "").lower()
                                if ctype.startswith("text/html"):
                                    raise RuntimeError(f"镜像返回 HTML 页面而非模型文件 ({ctype})")
                                cl = int(resp.headers.get("content-length") or 0)
                                if cl > 0:
                                    known_sizes[local_fn] = cl
                                total_est = sum(known_sizes.values())
                                with self._dl_lock:
                                    self._dl_state["total_bytes"] = max(total_est, done_bytes_before + cl)
                                cur_file_bytes = 0
                                with open(part, "wb") as out_f:
                                    for chunk in resp.iter_bytes(chunk_size=262144):
                                        if not chunk:
                                            continue
                                        out_f.write(chunk)
                                        cur_file_bytes += len(chunk)
                                        with self._dl_lock:
                                            self._dl_state["downloaded_bytes"] = done_bytes_before + cur_file_bytes
                        if os.path.getsize(part) < min_expected.get(local_fn, 100_000):
                            raise RuntimeError(f"下载文件大小异常 ({os.path.getsize(part)} B)")
                        os.replace(part, dst)
                        done_bytes_before += os.path.getsize(dst)
                        with self._dl_lock:
                            self._dl_state["files_done"] = idx + 1
                            self._dl_state["downloaded_bytes"] = done_bytes_before
                        success = True
                        break
                    except Exception as exc:
                        last_err = exc
                        try:
                            if os.path.exists(part):
                                os.remove(part)
                        except OSError:
                            pass
                if not success:
                    raise RuntimeError(f"下载 {local_fn} 失败：{last_err}")

            with self._dl_lock:
                self._dl_state["downloading"] = False
                self._dl_state["current_file"] = ""
                self._dl_state["total_bytes"] = done_bytes_before
                self._dl_state["downloaded_bytes"] = done_bytes_before
                self._dl_state["error"] = None
        except Exception as exc:
            with self._dl_lock:
                self._dl_state["downloading"] = False
                self._dl_state["error"] = str(exc)

    # --- Status & Summary ---
    def status(self) -> dict[str, Any]:
        counts = self.db.get_ai_index_counts(self.model_id)
        pending_kv = int(self.db.get_kv("ai_pending_count", "0") or 0)
        return {
            "model_id": self.model_id,
            "model_repo": AI_MODEL_REPO,
            "model_dir": self.model_dir,
            "model_ready": self.is_model_ready(),
            "model_bytes": self.model_disk_bytes(),
            "files": self.describe_files(),
            "repo_urls": build_repo_urls(AI_MODEL_REPO),
            "download": self.download_status(),
            "config": self.get_config(),
            "counts": counts,
            "pending_kv": pending_kv,
        }

    def summary(self) -> dict[str, Any]:
        counts = self.db.get_ai_index_counts(self.model_id)
        dl = self.download_status()
        return {
            "model_id": self.model_id,
            "model_ready": self.is_model_ready(),
            "downloading": bool(dl["downloading"]),
            "enabled": bool(self.get_config().get("enabled", True)),
            "indexed_total": counts["indexed_total"],
            "total_media": counts["total_media"],
            "pending_total": counts["pending_total"],
        }

    # --- ONNX Sessions & Encoding ---
    def _ensure_sessions(self) -> None:
        if self._ext_encode_images is not None and self._ext_encode_texts is not None:
            return
        if not self.is_model_ready():
            raise RuntimeError("智能识别模型尚未下载，请先在「系统设置 → 智能识别」中一键下载模型")
        cfg = self.get_config()
        threads = max(1, int(cfg.get("threads", 4)))
        with self._sess_lock:
            if (
                self._vision_sess is not None
                and self._text_sess is not None
                and self._sp is not None
                and self._loaded_threads == threads
            ):
                return
            import onnxruntime as ort
            import sentencepiece as spm

            paths = self._model_file_paths()
            sp = spm.SentencePieceProcessor()
            sp.Load(paths["tokenizer"])

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = threads
            opts.inter_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            v_sess = ort.InferenceSession(paths["vision"], sess_options=opts, providers=["CPUExecutionProvider"])
            t_sess = ort.InferenceSession(paths["text"], sess_options=opts, providers=["CPUExecutionProvider"])

            self._sp = sp
            self._vision_sess = v_sess
            self._text_sess = t_sess
            self._loaded_threads = threads

    @staticmethod
    def _pick_2d_output(sess: Any, outputs: list[Any], preferred_names: tuple[str, ...]) -> Any:
        names = [o.name for o in sess.get_outputs()]
        for pref in preferred_names:
            if pref in names:
                return outputs[names.index(pref)]
        for arr in outputs:
            if hasattr(arr, "ndim") and arr.ndim == 2:
                return arr
        return outputs[0]

    def encode_images(self, images: list[Image.Image]) -> Any:
        import numpy as np

        if not images:
            return np.zeros((0, 768), dtype=np.float32)
        if self._ext_encode_images is not None:
            vecs = np.asarray(self._ext_encode_images(images), dtype=np.float32)
            return _l2_normalize(vecs).astype(np.float32)

        self._ensure_sessions()
        batch_tensors = []
        for im in images:
            rgb = im.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
            arr = np.asarray(rgb, dtype=np.float32) * (1.0 / 255.0)
            arr = (arr - 0.5) * 2.0
            batch_tensors.append(np.transpose(arr, (2, 0, 1)))
        pixel_values = np.stack(batch_tensors, axis=0).astype(np.float32)

        in_name = self._vision_sess.get_inputs()[0].name
        outs = self._vision_sess.run(None, {in_name: pixel_values})
        feats = self._pick_2d_output(self._vision_sess, outs, ("pooler_output", "image_embeds"))
        return _l2_normalize(np.asarray(feats, dtype=np.float32)).astype(np.float32)

    def encode_texts(self, texts: list[str]) -> Any:
        import numpy as np

        if not texts:
            return np.zeros((0, 768), dtype=np.float32)
        if self._ext_encode_texts is not None:
            vecs = np.asarray(self._ext_encode_texts(texts), dtype=np.float32)
            return _l2_normalize(vecs).astype(np.float32)

        self._ensure_sessions()
        eos_id = self._sp.eos_id()
        if eos_id < 0:
            eos_id = 1
        pad_id = self._sp.pad_id()
        if pad_id < 0:
            pad_id = 0

        seq_len = 64
        rows_ids = np.full((len(texts), seq_len), pad_id, dtype=np.int64)
        for i, txt in enumerate(texts):
            cleaned = (txt or "").strip().lower()
            ids = list(self._sp.EncodeAsIds(cleaned))[: seq_len - 1]
            ids.append(int(eos_id))
            rows_ids[i, : len(ids)] = ids

        feeds: dict[str, Any] = {}
        for inp in self._text_sess.get_inputs():
            if inp.name == "input_ids":
                feeds["input_ids"] = rows_ids
            elif inp.name == "attention_mask":
                feeds["attention_mask"] = (rows_ids != pad_id).astype(np.int64)
        if not feeds:
            feeds[self._text_sess.get_inputs()[0].name] = rows_ids

        outs = self._text_sess.run(None, feeds)
        feats = self._pick_2d_output(self._text_sess, outs, ("pooler_output", "text_embeds"))
        return _l2_normalize(np.asarray(feats, dtype=np.float32)).astype(np.float32)

    # --- Media Frame Acquisition ---
    def _load_image_for_row(self, row: dict[str, Any]) -> Image.Image | None:
        key = make_cache_key(row["rel_path"], float(row["mtime"]), int(row["size"]))
        sm_path = self.thumbs.thumb_path(key, "sm")
        if not (os.path.isfile(sm_path) and os.path.getsize(sm_path) > 0):
            sm_path, _status = self.thumbs.get_or_create_thumb(row, size_tier="sm", foreground=False)
        if sm_path and os.path.isfile(sm_path):
            try:
                with Image.open(sm_path) as im:
                    return im.convert("RGB")
            except Exception:
                pass
        if row["kind"] == "image":
            try:
                abs_p = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
                with Image.open(abs_p) as im:
                    im_rot = ImageOps.exif_transpose(im)
                    return im_rot.convert("RGB")
            except Exception:
                return None
        return None

    def _extract_video_keyframes(self, row: dict[str, Any], count: int = 4) -> list[Image.Image]:
        try:
            abs_p = assert_within_allowed_roots(row["rel_path"], allowed_roots=app_config.ALLOWED_ROOTS)
        except ValueError:
            return []
        if not os.path.isfile(abs_p):
            return []
        dur = float(row.get("duration") or 0.0)
        fracs = (0.15, 0.40, 0.65, 0.85)[: max(1, count)]
        frames: list[Image.Image] = []
        for idx, f in enumerate(fracs):
            ts = max(0.2, dur * f) if dur > 1.5 else (0.2 + idx * 0.4)
            try:
                proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-hide_banner",
                        "-loglevel", "error",
                        "-ss", f"{ts:.2f}",
                        "-i", abs_p,
                        "-frames:v", "1",
                        "-vf", "scale=256:256:force_original_aspect_ratio=increase,crop=256:256",
                        "-f", "image2pipe",
                        "-vcodec", "mjpeg",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=8.0,
                )
                if proc.returncode == 0 and proc.stdout:
                    with Image.open(io.BytesIO(proc.stdout)) as im:
                        frames.append(im.convert("RGB"))
            except Exception:
                continue
        return frames

    # --- Indexing & Cache Sync ---
    def _ensure_cache_loaded(self) -> None:
        import numpy as np

        with self._cache_lock:
            if self._cache_loaded:
                return
            raw_rows = self.db.load_all_embeddings(self.model_id)
            mids: list[int] = []
            kinds: list[str] = []
            vecs_list: list[Any] = []
            id_to_pos: dict[int, int] = {}
            frame_vecs: dict[int, Any] = {}
            for mid, kind, vblob, fblob in raw_rows:
                v = np.frombuffer(vblob, dtype=np.float16).astype(np.float32)
                if v.size == 0:
                    continue
                pos = len(mids)
                mids.append(mid)
                kinds.append(kind)
                id_to_pos[mid] = pos
                vecs_list.append(v)
                if fblob:
                    fv = np.frombuffer(fblob, dtype=np.float16).astype(np.float32)
                    dim = v.size
                    if fv.size >= dim and fv.size % dim == 0:
                        frame_vecs[mid] = fv.reshape(-1, dim)

            self._media_ids = mids
            self._kinds = kinds
            self._id_to_pos = id_to_pos
            self._frame_vecs = frame_vecs
            self._vecs = _l2_normalize(np.vstack(vecs_list)).astype(np.float32) if vecs_list else np.zeros((0, 768), dtype=np.float32)
            self._cache_loaded = True

    def invalidate_cache(self) -> None:
        with self._cache_lock:
            self._cache_loaded = False
            self._media_ids = []
            self._kinds = []
            self._id_to_pos = {}
            self._vecs = None
            self._frame_vecs = {}

    def _merge_into_cache(self, updates: list[tuple[int, str, Any, Any | None]]) -> None:
        import numpy as np

        with self._cache_lock:
            if not self._cache_loaded:
                return
            append_rows = []
            for mid, kind, vec, fvecs in updates:
                vec32 = _l2_normalize(np.asarray(vec, dtype=np.float32).reshape(-1)).astype(np.float32)
                pos = self._id_to_pos.get(mid)
                if pos is not None and self._vecs is not None:
                    self._vecs[pos] = vec32
                    self._kinds[pos] = kind
                else:
                    append_rows.append((mid, kind, vec32))
                if fvecs is not None:
                    self._frame_vecs[mid] = _l2_normalize(np.asarray(fvecs, dtype=np.float32)).astype(np.float32)

            if append_rows:
                new_vecs = np.stack([r[2] for r in append_rows], axis=0).astype(np.float32)
                if self._vecs is None or len(self._media_ids) == 0:
                    self._vecs = new_vecs
                else:
                    self._vecs = np.vstack([self._vecs, new_vecs])
                for mid, kind, _ in append_rows:
                    self._id_to_pos[mid] = len(self._media_ids)
                    self._media_ids.append(mid)
                    self._kinds.append(kind)

    def index_media_rows(self, rows: list[dict[str, Any]], video_enhanced: bool | None = None) -> list[int]:
        import numpy as np

        if not rows:
            return []
        cfg = self.get_config()
        use_vid_enh = bool(cfg.get("video_enhanced", False)) if video_enhanced is None else bool(video_enhanced)
        now = time.time()

        img_items: list[tuple[dict[str, Any], Image.Image]] = []
        enh_vid_rows: list[dict[str, Any]] = []

        for r in rows:
            if r["kind"] == "video" and use_vid_enh:
                enh_vid_rows.append(r)
                continue
            im = self._load_image_for_row(r)
            if im is not None:
                img_items.append((r, im))

        db_rows: list[tuple[int, str, int, bytes, bytes | None, int, float]] = []
        cache_updates: list[tuple[int, str, Any, Any | None]] = []
        indexed_ids: list[int] = []

        if img_items:
            vecs = self.encode_images([im for _, im in img_items])
            for idx, (r, _im) in enumerate(img_items):
                mid = int(r["id"])
                v32 = vecs[idx]
                v16 = v32.astype(np.float16)
                db_rows.append((mid, self.model_id, int(v16.size), v16.tobytes(), None, 0, now))
                cache_updates.append((mid, str(r["kind"]), v32, None))
                indexed_ids.append(mid)

        for vr in enh_vid_rows:
            mid = int(vr["id"])
            frames = self._extract_video_keyframes(vr, count=4)
            if not frames:
                fallback = self._load_image_for_row(vr)
                if fallback is None:
                    continue
                frames = [fallback]
                is_enh = 0
            else:
                is_enh = 1
            fvecs = self.encode_images(frames)
            mean_v = _l2_normalize(np.mean(fvecs, axis=0)).astype(np.float32)
            v16 = mean_v.astype(np.float16)
            f16 = fvecs.astype(np.float16) if is_enh else None
            db_rows.append((
                mid,
                self.model_id,
                int(v16.size),
                v16.tobytes(),
                f16.tobytes() if f16 is not None else None,
                is_enh,
                now,
            ))
            cache_updates.append((mid, "video", mean_v, fvecs if is_enh else None))
            indexed_ids.append(mid)

        if db_rows:
            self.db.upsert_media_embeddings_batch(db_rows)
            self._merge_into_cache(cache_updates)

        return indexed_ids

    # --- Retrieval: Text Search, Similar Image, Smart Categories, Duplicates ---
    def _ensure_category_vectors(self) -> Any:
        import numpy as np

        with self._cache_lock:
            if self._cat_vecs is not None:
                return self._cat_vecs
        all_prompts: list[str] = []
        slices: list[tuple[int, int]] = []
        for _cat, prompts in SMART_CATEGORIES:
            s = len(all_prompts)
            all_prompts.extend(prompts)
            slices.append((s, len(all_prompts)))
        prompt_vecs = self.encode_texts(all_prompts)
        cat_vecs = []
        for s, e in slices:
            avg = _l2_normalize(np.mean(prompt_vecs[s:e], axis=0)).astype(np.float32)
            cat_vecs.append(avg)
        mat = np.stack(cat_vecs, axis=0).astype(np.float32)
        with self._cache_lock:
            self._cat_vecs = mat
        return mat

    def recompute_smart_categories(self, media_ids: list[int] | None = None) -> list[dict[str, Any]]:
        import numpy as np

        self._ensure_cache_loaded()
        with self._cache_lock:
            if self._vecs is None or len(self._media_ids) == 0:
                if media_ids is None:
                    self.db.replace_ai_categories([], clear_all=True)
                return self.db.list_ai_categories()

            cat_mat = self._ensure_category_vectors()
            cfg = self.get_config()
            thresh = float(cfg.get("cat_threshold", 0.095))

            if media_ids is not None:
                positions = [self._id_to_pos[int(mid)] for mid in media_ids if int(mid) in self._id_to_pos]
                if not positions:
                    return self.db.list_ai_categories()
                sub_mids = [self._media_ids[p] for p in positions]
                sub_vecs = self._vecs[positions]
                clear_all = False
            else:
                sub_mids = list(self._media_ids)
                sub_vecs = self._vecs
                clear_all = True

        # Batched dot product to keep peak memory small even at 130k items
        cat_names = [c[0] for c in SMART_CATEGORIES]
        cat_rows: list[tuple[int, str, float]] = []
        n = len(sub_mids)
        for start in range(0, n, 4096):
            end = min(n, start + 4096)
            scores = sub_vecs[start:end] @ cat_mat.T  # (B, C)
            top2_idx = np.argsort(-scores, axis=1)[:, :2]
            for i in range(end - start):
                mid = sub_mids[start + i]
                for c_idx in top2_idx[i]:
                    sc = float(scores[i, c_idx])
                    if sc >= thresh:
                        cat_rows.append((mid, cat_names[int(c_idx)], round(sc, 4)))

        self.db.replace_ai_categories(cat_rows, clear_all=clear_all, media_ids=media_ids)
        return self.db.list_ai_categories()

    def search_text(self, query: str, media_kind: str = "all", limit: int = 80) -> list[dict[str, Any]]:
        import numpy as np

        q = (query or "").strip()
        if not q:
            return []
        self._ensure_cache_loaded()
        limit = max(1, min(200, int(limit)))
        cfg = self.get_config()
        min_score = float(cfg.get("min_score", 0.055))

        with self._cache_lock:
            if self._vecs is None or len(self._media_ids) == 0:
                return []
            q_vec = self.encode_texts([q])[0]
            scores = (self._vecs @ q_vec).copy()
            for mid, fvecs in self._frame_vecs.items():
                pos = self._id_to_pos.get(mid)
                if pos is not None:
                    best_f = float(np.max(fvecs @ q_vec))
                    if best_f > scores[pos]:
                        scores[pos] = best_f
            mids_snap = list(self._media_ids)
            kinds_snap = list(self._kinds)

        order = np.argsort(-scores)
        picked: list[tuple[int, float]] = []
        target_cap = limit * 6 if media_kind == "live" else limit
        for idx in order:
            sc = float(scores[idx])
            if sc < min_score:
                break
            k = kinds_snap[int(idx)]
            if media_kind in ("image", "video") and k != media_kind:
                continue
            elif media_kind == "live" and k != "image":
                continue
            picked.append((mids_snap[int(idx)], sc))
            if len(picked) >= target_cap:
                break

        if not picked:
            return []
        mmap = self.db.get_media_by_ids([mid for mid, _ in picked])
        out: list[dict[str, Any]] = []
        for mid, sc in picked:
            row = mmap.get(mid)
            if not row:
                continue
            if media_kind == "live" and not row.get("live_type"):
                continue
            row["ai_score"] = round(sc, 4)
            out.append(row)
            if len(out) >= limit:
                break
        return out

    def search_similar(self, media_id: int, limit: int = 80) -> list[dict[str, Any]]:
        import numpy as np

        self._ensure_cache_loaded()
        target_id = int(media_id)
        if target_id not in self._id_to_pos:
            row = self.db.get_media_by_id(target_id)
            if not row:
                raise FileNotFoundError("媒体不存在")
            self.index_media_rows([row])

        with self._cache_lock:
            pos = self._id_to_pos.get(target_id)
            if pos is None or self._vecs is None:
                return []
            target_vec = self._vecs[pos]
            scores = self._vecs @ target_vec
            mids_snap = list(self._media_ids)

        limit = max(1, min(200, int(limit)))
        order = np.argsort(-scores)
        picked: list[tuple[int, float]] = []
        for idx in order:
            mid = mids_snap[int(idx)]
            if mid == target_id:
                continue
            sc = float(scores[idx])
            if sc < 0.35 and len(picked) >= 12:
                break
            picked.append((mid, sc))
            if len(picked) >= limit:
                break

        mmap = self.db.get_media_by_ids([mid for mid, _ in picked])
        out: list[dict[str, Any]] = []
        for mid, sc in picked:
            row = mmap.get(mid)
            if row:
                row["ai_score"] = round(sc, 4)
                out.append(row)
        return out

    def find_duplicates(
        self,
        threshold: float | None = None,
        scope_path: str = "",
        max_groups: int = 60,
    ) -> dict[str, Any]:
        import numpy as np

        self._ensure_cache_loaded()
        cfg = self.get_config()
        thresh = float(threshold if threshold is not None else cfg.get("dup_threshold", 0.96))
        thresh = max(0.80, min(0.999, thresh))
        max_groups = max(1, min(120, int(max_groups)))
        norm_scope = norm_abs_path(scope_path)

        with self._cache_lock:
            if self._vecs is None or len(self._media_ids) == 0:
                return {"threshold": thresh, "scanned": 0, "groups": []}
            img_indices = [i for i, k in enumerate(self._kinds) if k == "image"]
            if not img_indices:
                return {"threshold": thresh, "scanned": 0, "groups": []}
            cand_mids = [self._media_ids[i] for i in img_indices]
            cand_vecs = self._vecs[img_indices]

        if norm_scope:
            mmap_scope = self.db.get_media_by_ids(cand_mids)
            keep_pos = [
                idx for idx, mid in enumerate(cand_mids)
                if (row := mmap_scope.get(mid)) and is_within(row["dir_path"], norm_scope)
            ]
            cand_mids = [cand_mids[i] for i in keep_pos]
            cand_vecs = cand_vecs[keep_pos] if keep_pos else cand_vecs[:0]

        # Cap vectorized O(N^2) matrix block scan at 20,000 items for interactive latency
        cap = 20000
        if len(cand_mids) > cap:
            cand_mids = cand_mids[-cap:]
            cand_vecs = cand_vecs[-cap:]

        n = len(cand_mids)
        if n < 2:
            return {"threshold": thresh, "scanned": n, "groups": []}

        parent = list(range(n))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        pair_max: dict[int, float] = {}
        chunk = 512
        for i0 in range(0, n, chunk):
            i1 = min(n, i0 + chunk)
            sim = cand_vecs[i0:i1] @ cand_vecs[i0:].T  # (B, n - i0)
            rows_idx, cols_idx = np.where(sim >= thresh)
            for r_l, c_off in zip(rows_idx.tolist(), cols_idx.tolist()):
                a = i0 + r_l
                b = i0 + c_off
                if b <= a:
                    continue
                sc = float(sim[r_l, c_off])
                union(a, b)
                if sc > pair_max.get(a, 0.0):
                    pair_max[a] = sc
                if sc > pair_max.get(b, 0.0):
                    pair_max[b] = sc

        clusters: dict[int, list[int]] = {}
        for i in range(n):
            r = find(i)
            clusters.setdefault(r, []).append(i)

        multi = [(root, idxs, max(pair_max.get(i, thresh) for i in idxs)) for root, idxs in clusters.items() if len(idxs) >= 2]
        if not multi:
            return {"threshold": thresh, "scanned": n, "groups": []}

        multi.sort(key=lambda kv: (-kv[2], -len(kv[1])))
        multi = multi[:max_groups]

        needed_mids: list[int] = []
        for _root, idxs, _score in multi:
            for idx in idxs:
                needed_mids.append(cand_mids[idx])
        mmap = self.db.get_media_by_ids(needed_mids)

        groups: list[dict[str, Any]] = []
        for _root, idxs, top_sc in multi:
            items = [mmap[cand_mids[i]] for i in idxs if cand_mids[i] in mmap]
            if len(items) < 2:
                continue
            items.sort(key=lambda x: (-int(x.get("size") or 0), -float(x.get("mtime") or 0)))
            groups.append({
                "score": round(top_sc, 4),
                "count": len(items),
                "media": items,
            })

        return {"threshold": thresh, "scanned": n, "groups": groups}

    def reset_index(self) -> None:
        self.db.clear_ai_index()
        self.invalidate_cache()
