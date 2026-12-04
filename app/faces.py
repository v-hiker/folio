"""Local ONNX face detection (SCRFD-500M) + ArcFace (MobileFaceNet) & clustering engine."""

import json
import os
import threading
from typing import Any, Callable

import httpx
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from . import config as app_config
from .ai import build_file_urls, build_repo_urls, probe_model_mirrors, resolve_auto_source_order
from .config import FACE_MODEL_FILES, FACE_MODEL_ID, FACE_MODEL_REPO, MODELS_DIR, assert_within_allowed_roots
from .db import FolioDB
from .thumbs import ThumbEngine, make_cache_key

DEFAULT_FACE_CONFIG: dict[str, Any] = {
    "enabled": True,
    "det_threshold": 0.50,
    "cluster_threshold": 0.45,
    "min_face_px": 28,
    "threads": 4,
    "mirror": "auto",  # "auto" | "modelscope" | "hf-mirror" | "hf"
}

FACE_APPROX_SIZES: dict[str, int] = {
    "det_500m.onnx": 2_525_000,
    "w600k_mbf.onnx": 13_620_000,
}
FACE_MIN_EXPECTED: dict[str, int] = {
    "det_500m.onnx": 500_000,
    "w600k_mbf.onnx": 1_000_000,
}

# Standard ArcFace 112x112 5-point reference landmarks
_ARCFACE_REF = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ],
    dtype=np.float32,
)


def _l2_norm_vec(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1e-12:
        return v.astype(np.float32)
    return (v / n).astype(np.float32)


def _nms_xyxy(boxes: np.ndarray, scores: np.ndarray, iou_thresh: float = 0.40) -> list[int]:
    if len(boxes) == 0:
        return []
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = np.argsort(-scores)
    keep: list[int] = []
    while len(order) > 0:
        i = int(order[0])
        keep.append(i)
        if len(order) == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = np.maximum(1e-6, areas[i] + areas[rest] - inter)
        iou = inter / union
        order = rest[iou <= iou_thresh]
    return keep


def _align_face_112(rgb_img: Image.Image, kps: np.ndarray, bbox: list[float]) -> Image.Image:
    """Align 5-point landmarks to standard 112x112 ArcFace crop via pure-NumPy similarity transform."""
    try:
        src = np.asarray(kps, dtype=np.float64).reshape(5, 2)
        dst = _ARCFACE_REF.astype(np.float64)
        # Solve inverse similarity transform: dst (x, y) -> src (X, Y)
        # X = a*x - b*y + tx, Y = b*x + a*y + ty
        A = np.zeros((10, 4), dtype=np.float64)
        rhs = np.zeros((10,), dtype=np.float64)
        for i in range(5):
            x, y = dst[i, 0], dst[i, 1]
            A[2 * i] = [x, -y, 1.0, 0.0]
            rhs[2 * i] = src[i, 0]
            A[2 * i + 1] = [y, x, 0.0, 1.0]
            rhs[2 * i + 1] = src[i, 1]
        params, _, _, _ = np.linalg.lstsq(A, rhs, rcond=None)
        a, b, tx, ty = [float(p) for p in params]
        if math_isfinite := (np.isfinite([a, b, tx, ty]).all() and (a * a + b * b) > 1e-6):
            _ = math_isfinite
            return rgb_img.transform(
                (112, 112),
                Image.Transform.AFFINE,
                (a, -b, tx, b, a, ty),
                resample=Image.Resampling.BILINEAR,
            )
    except Exception:
        pass
    w, h = rgb_img.size
    x1 = max(0, int(bbox[0]))
    y1 = max(0, int(bbox[1]))
    x2 = min(w, max(x1 + 2, int(bbox[2])))
    y2 = min(h, max(y1 + 2, int(bbox[3])))
    return rgb_img.crop((x1, y1, x2, y2)).resize((112, 112), Image.Resampling.BILINEAR)


class FaceEngine:
    """Thread-safe local face detector, ArcFace embedder, and incremental person clustering."""

    def __init__(
        self,
        db: FolioDB,
        thumbs: ThumbEngine,
        models_dir: str | None = None,
        detect_and_embed_fn: Callable[[Image.Image], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.db = db
        self.thumbs = thumbs
        self.models_dir = models_dir or MODELS_DIR
        self.model_id = FACE_MODEL_ID
        self.model_dir = os.path.join(self.models_dir, self.model_id)
        self._ext_detect_and_embed = detect_and_embed_fn

        self._sess_lock = threading.Lock()
        self._det_sess: Any = None
        self._rec_sess: Any = None
        self._loaded_threads: int = 0

        self._dl_lock = threading.Lock()
        self._dl_state: dict[str, Any] = {
            "downloading": False,
            "current_file": "",
            "active_source": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "files_done": 0,
            "files_total": len(FACE_MODEL_FILES),
            "error": None,
        }

    # --- Configuration ---
    def get_config(self) -> dict[str, Any]:
        raw = self.db.get_kv("face_config")
        cfg = dict(DEFAULT_FACE_CONFIG)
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
        for key, lo, hi in (("det_threshold", 0.25, 0.90), ("cluster_threshold", 0.25, 0.85)):
            if key in patch:
                try:
                    cur[key] = round(max(lo, min(hi, float(patch[key]))), 4)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"参数 {key} 无效") from exc
        if "min_face_px" in patch:
            try:
                cur["min_face_px"] = max(16, min(200, int(patch["min_face_px"])))
            except (TypeError, ValueError) as exc:
                raise ValueError("最小人脸像素无效") from exc
        if "threads" in patch:
            try:
                cur["threads"] = max(1, min(16, int(patch["threads"])))
            except (TypeError, ValueError) as exc:
                raise ValueError("线程数无效") from exc
        if "mirror" in patch:
            m = str(patch["mirror"]).strip().lower()
            if m not in ("auto", "modelscope", "hf", "hf-mirror"):
                raise ValueError("下载源仅支持 auto / modelscope / hf / hf-mirror")
            cur["mirror"] = m
        self.db.set_kv("face_config", json.dumps(cur, ensure_ascii=False))
        if cur["threads"] != self._loaded_threads:
            with self._sess_lock:
                self._det_sess = None
                self._rec_sess = None
                self._loaded_threads = 0
        return cur

    # --- Model Presence & Download ---
    def _model_file_paths(self) -> dict[str, str]:
        return {k: os.path.join(self.model_dir, local_fn) for k, (_remote, local_fn) in FACE_MODEL_FILES.items()}

    def is_model_ready(self) -> bool:
        if self._ext_detect_and_embed is not None:
            return True
        for _k, (_remote, local_fn) in FACE_MODEL_FILES.items():
            p = os.path.join(self.model_dir, local_fn)
            if not (os.path.isfile(p) and os.path.getsize(p) >= FACE_MIN_EXPECTED.get(local_fn, 100_000)):
                return False
        return True

    def describe_files(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for k, (remote_rel, local_fn) in FACE_MODEL_FILES.items():
            p = os.path.join(self.model_dir, local_fn)
            sz = os.path.getsize(p) if os.path.isfile(p) else 0
            min_b = FACE_MIN_EXPECTED.get(local_fn, 100_000)
            out.append({
                "key": k,
                "filename": local_fn,
                "remote_rel": remote_rel,
                "approx_bytes": FACE_APPROX_SIZES.get(local_fn, 0),
                "min_bytes": min_b,
                "local_bytes": sz,
                "present": bool(os.path.isfile(p) and sz >= min_b),
                "urls": build_file_urls(FACE_MODEL_REPO, remote_rel),
            })
        return out

    def probe_sources(self, timeout: float = 6.0) -> dict[str, Any]:
        first_rel = next(iter(FACE_MODEL_FILES.values()))[0]
        return probe_model_mirrors(FACE_MODEL_REPO, first_rel, timeout=timeout)

    def recheck_local(self) -> dict[str, Any]:
        with self._dl_lock:
            self._dl_state["error"] = None
        with self._sess_lock:
            self._det_sess = None
            self._rec_sess = None
            self._loaded_threads = 0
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

    def _candidate_url_pairs(self, remote_rel: str, source_order: list[str]) -> list[tuple[str, str]]:
        urls = build_file_urls(FACE_MODEL_REPO, remote_rel)
        return [(sid, urls[sid]) for sid in source_order if sid in urls]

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
                "total_bytes": sum(FACE_APPROX_SIZES.values()),
                "files_done": 0,
                "files_total": len(FACE_MODEL_FILES),
                "error": None,
            }
        t = threading.Thread(target=self._download_worker, name="folio-face-dl", daemon=True)
        t.start()
        return {"started": True, "download": self.download_status()}

    def _download_worker(self) -> None:
        os.makedirs(self.model_dir, exist_ok=True)
        mirror = str(self.get_config().get("mirror", "auto"))
        if mirror == "auto":
            ai_cfg_raw = self.db.get_kv("ai_config")
            if ai_cfg_raw:
                try:
                    m2 = str(json.loads(ai_cfg_raw).get("mirror", "auto"))
                    if m2 in ("modelscope", "hf-mirror", "hf"):
                        mirror = m2
                except Exception:
                    pass
        approx_sizes = dict(FACE_APPROX_SIZES)
        min_expected = dict(FACE_MIN_EXPECTED)
        items = list(FACE_MODEL_FILES.items())
        source_order: list[str] | None = [mirror] if mirror in ("modelscope", "hf-mirror", "hf") else None

        try:
            done_bytes_before = 0
            known_sizes = dict(approx_sizes)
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
                    source_order = resolve_auto_source_order(FACE_MODEL_REPO, items[0][1][0], timeout=4.0)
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
                                    raise RuntimeError(f"镜像返回 HTML 页面 ({ctype})")
                                cl = int(resp.headers.get("content-length") or 0)
                                if cl > 0:
                                    known_sizes[local_fn] = cl
                                with self._dl_lock:
                                    self._dl_state["total_bytes"] = max(sum(known_sizes.values()), done_bytes_before + cl)
                                cur_bytes = 0
                                with open(part, "wb") as out_f:
                                    for chunk in resp.iter_bytes(chunk_size=262144):
                                        if not chunk:
                                            continue
                                        out_f.write(chunk)
                                        cur_bytes += len(chunk)
                                        with self._dl_lock:
                                            self._dl_state["downloaded_bytes"] = done_bytes_before + cur_bytes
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

    # --- Status ---
    def status(self) -> dict[str, Any]:
        counts = self.db.get_face_index_counts()
        return {
            "model_id": self.model_id,
            "model_repo": FACE_MODEL_REPO,
            "model_dir": self.model_dir,
            "model_ready": self.is_model_ready(),
            "model_bytes": self.model_disk_bytes(),
            "files": self.describe_files(),
            "repo_urls": build_repo_urls(FACE_MODEL_REPO),
            "download": self.download_status(),
            "config": self.get_config(),
            "counts": counts,
        }

    def summary(self) -> dict[str, Any]:
        counts = self.db.get_face_index_counts()
        return {
            "model_ready": self.is_model_ready(),
            "enabled": bool(self.get_config().get("enabled", True)),
            "people_count": counts["people_count"],
            "faces_count": counts["faces_count"],
            "scanned_media": counts["scanned_media"],
            "pending_media": counts["pending_media"],
            "downloading": self.download_status()["downloading"],
        }

    # --- ONNX Sessions ---
    def _ensure_sessions(self) -> None:
        if not self.is_model_ready():
            raise RuntimeError("人脸识别模型尚未下载")
        if self._det_sess is not None and self._rec_sess is not None:
            return
        with self._sess_lock:
            if self._det_sess is not None and self._rec_sess is not None:
                return
            cfg = self.get_config()
            threads = max(1, min(16, int(cfg.get("threads", 4))))
            so = ort.SessionOptions()
            so.intra_op_num_threads = threads
            so.inter_op_num_threads = 1
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            paths = self._model_file_paths()
            self._det_sess = ort.InferenceSession(paths["det"], sess_options=so, providers=["CPUExecutionProvider"])
            self._rec_sess = ort.InferenceSession(paths["rec"], sess_options=so, providers=["CPUExecutionProvider"])
            self._loaded_threads = threads

    # --- SCRFD + MobileFaceNet Inference ---
    def _detect_and_embed_pil(self, pil_img: Image.Image) -> list[dict[str, Any]]:
        if pil_img.mode != "RGB":
            pil_img = pil_img.convert("RGB")
        if self._ext_detect_and_embed is not None:
            return self._ext_detect_and_embed(pil_img)

        self._ensure_sessions()
        cfg = self.get_config()
        det_thresh = float(cfg.get("det_threshold", 0.50))
        min_face_px = int(cfg.get("min_face_px", 28))

        orig_w, orig_h = pil_img.size
        if orig_w < min_face_px or orig_h < min_face_px:
            return []

        input_size = 640
        im_ratio = orig_h / float(orig_w)
        if im_ratio > 1.0:
            new_h = input_size
            new_w = max(1, int(round(new_h / im_ratio)))
        else:
            new_w = input_size
            new_h = max(1, int(round(new_w * im_ratio)))
        det_scale = new_h / float(orig_h)

        resized = pil_img.resize((new_w, new_h), Image.Resampling.BILINEAR)
        canvas = np.zeros((input_size, input_size, 3), dtype=np.float32)
        canvas[:new_h, :new_w, :] = np.asarray(resized, dtype=np.float32)
        blob = ((canvas - 127.5) / 128.0).transpose(2, 0, 1)[None, ...].astype(np.float32)

        in_name = self._det_sess.get_inputs()[0].name
        outputs = self._det_sess.run(None, {in_name: blob})

        # Group SCRFD outputs by anchor count for strides (8, 16, 32)
        by_anchors: dict[int, dict[int, np.ndarray]] = {}
        for raw_out in outputs:
            arr = np.asarray(raw_out)
            if arr.ndim == 3 and arr.shape[0] == 1:
                arr = arr[0]
            if arr.ndim != 2:
                continue
            by_anchors.setdefault(int(arr.shape[0]), {})[int(arr.shape[1])] = arr

        all_boxes: list[np.ndarray] = []
        all_scores: list[np.ndarray] = []
        all_kps: list[np.ndarray] = []
        for stride in (8, 16, 32):
            fh = input_size // stride
            fw = input_size // stride
            n_anc = fh * fw * 2
            grp = by_anchors.get(n_anc)
            if not grp or 1 not in grp or 4 not in grp:
                continue
            scores = grp[1][:, 0]
            keep_mask = scores >= det_thresh
            if not np.any(keep_mask):
                continue

            centers = np.stack(np.mgrid[:fh, :fw][::-1], axis=-1).astype(np.float32) * float(stride)
            centers = np.stack([centers, centers], axis=2).reshape(-1, 2)
            pos_centers = centers[keep_mask]
            pos_bbox = grp[4][keep_mask] * float(stride)
            pos_scores = scores[keep_mask]

            x1 = (pos_centers[:, 0] - pos_bbox[:, 0]) / det_scale
            y1 = (pos_centers[:, 1] - pos_bbox[:, 1]) / det_scale
            x2 = (pos_centers[:, 0] + pos_bbox[:, 2]) / det_scale
            y2 = (pos_centers[:, 1] + pos_bbox[:, 3]) / det_scale
            boxes = np.stack([x1, y1, x2, y2], axis=1)

            if 10 in grp:
                raw_kps = grp[10][keep_mask] * float(stride)
                kps = np.empty((len(pos_centers), 5, 2), dtype=np.float32)
                for k in range(5):
                    kps[:, k, 0] = (pos_centers[:, 0] + raw_kps[:, 2 * k]) / det_scale
                    kps[:, k, 1] = (pos_centers[:, 1] + raw_kps[:, 2 * k + 1]) / det_scale
            else:
                kps = np.zeros((len(pos_centers), 5, 2), dtype=np.float32)

            all_boxes.append(boxes)
            all_scores.append(pos_scores)
            all_kps.append(kps)

        if not all_boxes:
            return []

        boxes_cat = np.concatenate(all_boxes, axis=0)
        scores_cat = np.concatenate(all_scores, axis=0)
        kps_cat = np.concatenate(all_kps, axis=0)

        keep_idx = _nms_xyxy(boxes_cat, scores_cat, iou_thresh=0.40)
        if not keep_idx:
            return []

        rec_in_name = self._rec_sess.get_inputs()[0].name
        detections: list[dict[str, Any]] = []
        crops_batch: list[np.ndarray] = []
        meta_batch: list[tuple[list[float], float]] = []

        for idx in keep_idx[:24]:
            bx1 = max(0.0, min(float(orig_w), float(boxes_cat[idx, 0])))
            by1 = max(0.0, min(float(orig_h), float(boxes_cat[idx, 1])))
            bx2 = max(0.0, min(float(orig_w), float(boxes_cat[idx, 2])))
            by2 = max(0.0, min(float(orig_h), float(boxes_cat[idx, 3])))
            bw = bx2 - bx1
            bh = by2 - by1
            if min(bw, bh) < min_face_px:
                continue
            bbox_norm = [
                round(bx1 / orig_w, 5),
                round(by1 / orig_h, 5),
                round(bx2 / orig_w, 5),
                round(by2 / orig_h, 5),
            ]
            aligned = _align_face_112(pil_img, kps_cat[idx], [bx1, by1, bx2, by2])
            arr = (np.asarray(aligned, dtype=np.float32) - 127.5) / 127.5
            crops_batch.append(arr.transpose(2, 0, 1))
            meta_batch.append((bbox_norm, round(float(scores_cat[idx]), 4)))

        if not crops_batch:
            return []

        rec_in = np.stack(crops_batch, axis=0).astype(np.float32)
        embs = np.asarray(self._rec_sess.run(None, {rec_in_name: rec_in})[0], dtype=np.float32)
        for i, (bbox_norm, score) in enumerate(meta_batch):
            vec = _l2_norm_vec(embs[i])
            detections.append({
                "bbox": bbox_norm,
                "score": score,
                "vec": vec.tobytes(),
            })
        return detections

    def _load_pil_for_row(self, row: dict[str, Any]) -> Image.Image | None:
        if row["kind"] == "image":
            try:
                abs_path = assert_within_allowed_roots(
                    row["rel_path"],
                    allowed_roots=self.thumbs.allowed_roots or app_config.ALLOWED_ROOTS,
                )
            except ValueError:
                return None
            if not os.path.isfile(abs_path):
                return None
            try:
                with Image.open(abs_path) as im:
                    if im.format == "JPEG" and max(im.size) > 1600:
                        im.draft("RGB", (1400, 1400))
                        im.load()
                    im = ImageOps.exif_transpose(im)
                    if max(im.size) > 1600:
                        im = im.copy()
                        im.thumbnail((1600, 1600), Image.Resampling.BILINEAR)
                    return im.convert("RGB")
            except Exception:
                return None

        # Video: reuse generated sm WebP poster so spinning HDD stays gentle
        tp, status = self.thumbs.get_or_create_thumb(row, size_tier="sm", foreground=False)
        if tp and status != "broken" and os.path.isfile(tp):
            try:
                with Image.open(tp) as im:
                    return im.convert("RGB")
            except Exception:
                return None
        return None

    def index_media_rows(self, rows: list[dict[str, Any]]) -> tuple[int, int]:
        scanned = 0
        faces_found = 0
        for row in rows:
            mid = int(row["id"])
            img = self._load_pil_for_row(row)
            if img is None:
                self.db.save_media_faces(mid, [])
                scanned += 1
                continue
            try:
                dets = self._detect_and_embed_pil(img)
                self.db.save_media_faces(mid, dets)
                scanned += 1
                faces_found += len(dets)
            except Exception:
                self.db.save_media_faces(mid, [])
                scanned += 1
        return scanned, faces_found

    # --- Greedy Cosine Centroid Clustering ---
    def cluster_unassigned_faces(self, reset_all: bool = False) -> dict[str, Any]:
        cfg = self.get_config()
        thresh = float(cfg.get("cluster_threshold", 0.45))

        if reset_all:
            self.db.reset_people_keep_faces()

        all_faces = self.db.list_all_faces(only_unassigned=False)
        if not all_faces:
            return {"people": 0, "assigned": 0}

        # Build existing person centroids
        person_vecs: dict[int, list[np.ndarray]] = {}
        unassigned: list[dict[str, Any]] = []
        for f in all_faces:
            vec = np.frombuffer(f["vec"], dtype=np.float32)
            if len(vec) == 0:
                continue
            pid = f.get("person_id")
            if pid is not None:
                person_vecs.setdefault(int(pid), []).append(_l2_norm_vec(vec))
            else:
                unassigned.append({**f, "_v": _l2_norm_vec(vec)})

        centroids: dict[int, np.ndarray] = {
            pid: _l2_norm_vec(np.mean(vs, axis=0))
            for pid, vs in person_vecs.items()
            if vs
        }
        counts: dict[int, int] = {pid: len(vs) for pid, vs in person_vecs.items()}

        # Sort unassigned faces with higher score/area first for strong cluster seeds
        def _seed_weight(f: dict[str, Any]) -> float:
            try:
                b = json.loads(f.get("bbox_json") or "[0,0,0,0]")
                area = max(0.0, (b[2] - b[0]) * (b[3] - b[1]))
            except Exception:
                area = 0.0
            return float(f.get("score") or 0.5) * (0.5 + area)

        unassigned.sort(key=_seed_weight, reverse=True)

        next_idx = self.db.get_next_person_number()
        updates: list[tuple[int, int]] = []  # (person_id, face_id)
        for f in unassigned:
            v = f["_v"]
            best_pid: int | None = None
            best_sim = thresh
            for pid, cvec in centroids.items():
                if len(cvec) != len(v):
                    continue
                sim = float(np.dot(v, cvec))
                if sim >= best_sim:
                    best_sim = sim
                    best_pid = pid
            if best_pid is None:
                p = self.db.create_person(name=f"人物 {next_idx}", cover_face_id=int(f["id"]))
                next_idx += 1
                best_pid = int(p["id"])
                centroids[best_pid] = v.copy()
                counts[best_pid] = 1
            else:
                old_c = centroids[best_pid]
                n = counts[best_pid]
                centroids[best_pid] = _l2_norm_vec(old_c * n + v)
                counts[best_pid] = n + 1
            updates.append((best_pid, int(f["id"])))

        if updates:
            self.db.assign_faces_batch(updates)
        self.db.refresh_people_covers()
        return {"people": len(centroids), "assigned": len(updates)}

    # --- Face Crop Thumbnails ---
    def face_thumb_path(self, face_id: int) -> str:
        return os.path.join(self.thumbs.thumbs_dir, "faces", f"{int(face_id)}.webp")

    def get_or_create_face_thumb(self, face_id: int) -> str | None:
        out = self.face_thumb_path(face_id)
        if os.path.isfile(out) and os.path.getsize(out) > 0:
            return out
        face = self.db.get_face_with_media(int(face_id))
        if not face:
            return None
        try:
            abs_path = assert_within_allowed_roots(
                face["rel_path"],
                allowed_roots=self.thumbs.allowed_roots or app_config.ALLOWED_ROOTS,
            )
        except ValueError:
            return None

        src_img: Image.Image | None = None
        if face["kind"] == "image" and os.path.isfile(abs_path):
            try:
                with Image.open(abs_path) as im:
                    im = ImageOps.exif_transpose(im)
                    src_img = im.convert("RGB")
            except Exception:
                src_img = None
        else:
            key = make_cache_key(face["rel_path"], float(face["mtime"]), int(face["size"]))
            sm_p = self.thumbs.thumb_path(key, "sm")
            if os.path.isfile(sm_p):
                try:
                    with Image.open(sm_p) as im:
                        src_img = im.convert("RGB")
                except Exception:
                    src_img = None

        if src_img is None:
            return None

        try:
            b = json.loads(face.get("bbox_json") or "[0.2,0.2,0.8,0.8]")
            w, h = src_img.size
            x1, y1, x2, y2 = float(b[0]) * w, float(b[1]) * h, float(b[2]) * w, float(b[3]) * h
            bw = max(8.0, x2 - x1)
            bh = max(8.0, y2 - y1)
            cx = (x1 + x2) * 0.5
            cy = (y1 + y2) * 0.5
            side = max(bw, bh) * 1.45
            cx1 = max(0, int(cx - side * 0.5))
            cy1 = max(0, int(cy - side * 0.5))
            cx2 = min(w, int(cx + side * 0.5))
            cy2 = min(h, int(cy + side * 0.5))
            if cx2 <= cx1 or cy2 <= cy1:
                return None
            crop = src_img.crop((cx1, cy1, cx2, cy2))
            crop.thumbnail((192, 192), Image.Resampling.BILINEAR)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            tmp = f"{out}.{threading.get_ident()}.tmp"
            crop.save(tmp, format="WEBP", quality=82, method=0)
            os.replace(tmp, out)
            return out
        except Exception:
            return None
