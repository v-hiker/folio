import os
import shutil
import subprocess
import tempfile
import unittest

os.environ.setdefault("FOLIO_DATA_DIR", tempfile.mkdtemp(prefix="folio_import_v2_"))

from PIL import Image
from starlette.testclient import TestClient

from app import config
from app.ai import AIEngine
from app.db import FolioDB
from app.scanner import Scanner
from app.server import create_app
from app.thumbs import ThumbEngine


def _stub_encode_images(images):
    import numpy as np

    vecs = np.zeros((len(images), 768), dtype=np.float32)
    for idx, im in enumerate(images):
        arr = np.asarray(im.convert("RGB").resize((16, 16)), dtype=np.float32)
        mean_rgb = arr.mean(axis=(0, 1)) / 255.0
        vecs[idx, 0:3] = mean_rgb
        vecs[idx, 3] = 0.25
    return vecs


def _stub_encode_texts(texts):
    import numpy as np

    vecs = np.zeros((len(texts), 768), dtype=np.float32)
    for idx, txt in enumerate(texts):
        vecs[idx, 0] = 0.45 if "红" in txt or "人像" in txt else 0.25
        vecs[idx, 1] = 0.45
        vecs[idx, 2] = 0.70 if "蓝" in txt or "人像" in txt else 0.35
        vecs[idx, 3] = 0.25
    return vecs


class FolioV2IntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="folio_v2_test_")
        self.vol_root = os.path.realpath(os.path.join(self.tmp, "vol_sim"))
        self.lib_dir = os.path.join(self.vol_root, "Pic")
        self.pt_dir = os.path.join(self.vol_root, "PT_seed")
        self.lib2_dir = os.path.join(self.vol_root, "Pic_RO")
        self.data_dir = os.path.join(self.tmp, "data")
        for d in (self.lib_dir, self.pt_dir, self.lib2_dir, self.data_dir):
            os.makedirs(d, exist_ok=True)

        self._orig_roots = list(config.ALLOWED_ROOTS)
        config.ALLOWED_ROOTS = [self.vol_root]

        self.db = FolioDB(os.path.join(self.data_dir, "folio.db"), seed_default_library=False)
        self.lib1 = self.db.add_library(self.lib_dir, name="主图库", writable=True)
        self.lib2 = self.db.add_library(self.lib2_dir, name="只读库", writable=False)

        self.scanner = Scanner(self.db)
        self.thumbs = ThumbEngine(
            self.db,
            thumbs_dir=os.path.join(self.data_dir, "thumbs"),
            previews_dir=os.path.join(self.data_dir, "previews"),
            allowed_roots=[self.vol_root],
        )
        self.ai = AIEngine(
            self.db,
            self.thumbs,
            models_dir=os.path.join(self.data_dir, "models"),
            encode_images_fn=_stub_encode_images,
            encode_texts_fn=_stub_encode_texts,
        )
        self._build_sample_media()
        self.app = create_app(db=self.db, scanner=self.scanner, thumbs=self.thumbs, ai=self.ai, auto_scan=False)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.thumbs.shutdown()
        self.db.close_all()
        config.ALLOWED_ROOTS = self._orig_roots
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build_sample_media(self) -> None:
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        set_b = os.path.join(self.lib_dir, "作者A", "02_视频")
        set_dst = os.path.join(self.lib_dir, "整理完成")
        ro_sub = os.path.join(self.lib2_dir, "只读子册")
        for d in (set_a, set_b, set_dst, ro_sub):
            os.makedirs(d, exist_ok=True)

        # Create PT seed file hardlinked into set_a (1.jpg)
        seed_file = os.path.join(self.pt_dir, "seed_orig.jpg")
        img1 = Image.new("RGB", (640, 480), color=(210, 120, 90))
        img1.save(seed_file, format="JPEG")
        os.link(seed_file, os.path.join(set_a, "1.jpg"))

        for fn in ("2.jpg", "10.jpg"):
            img = Image.new("RGB", (640, 480), color=(90, 140, 210))
            exif = img.getexif()
            if fn == "10.jpg":
                exif[274] = 6  # Rotate 90 CW -> 480x640
            img.save(os.path.join(set_a, fn), format="JPEG", exif=exif)

        rgba = Image.new("RGBA", (300, 300), color=(20, 140, 220, 160))
        rgba.save(os.path.join(set_a, "alpha.png"), format="PNG")
        with open(os.path.join(set_a, "corrupt.jpg"), "wb") as f:
            f.write(b"broken")

        # Read-only library sample
        Image.new("RGB", (320, 240), (40, 40, 40)).save(os.path.join(ro_sub, "ro_pic.jpg"))

        if shutil.which("ffmpeg"):
            # H.264 mp4
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", os.path.join(set_b, "clip.mp4"),
                ],
                check=True,
                capture_output=True,
            )
            # HEVC mp4 -> verify prefer_transcode is False (native Chrome HDR/decode first)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=15",
                    "-c:v", "libx265", "-pix_fmt", "yuv420p", os.path.join(set_b, "hevc_clip.mp4"),
                ],
                check=True,
                capture_output=True,
            )

    def test_multi_library_browse_timeline_albums_tags_and_exif(self) -> None:
        res = self.scanner.scan("")
        self.assertGreaterEqual(res["files_scanned"], 6)

        # Host dir picker
        fs_root = self.client.get("/api/fs/dirs").json()
        self.assertEqual(len(fs_root["items"]), 1)
        fs_sub = self.client.get(f"/api/fs/dirs?path={self.vol_root}").json()
        self.assertTrue(any(i["name"] == "Pic" and i["is_library"] for i in fs_sub["items"]))

        # Timeline & months
        tl = self.client.get("/api/timeline?media_kind=all").json()
        self.assertGreaterEqual(tl["pagination"]["total"], 6)
        months = self.client.get("/api/timeline/months").json()
        self.assertGreaterEqual(len(months["months"]), 1)
        day_key = tl["media"][0]["day_key"]
        tl_day = self.client.get(f"/api/timeline?day={day_key}").json()
        self.assertGreaterEqual(tl_day["pagination"]["total"], 1)

        # Browse set_a & sibling navigation
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        b = self.client.get(f"/api/browse?path={set_a}&sort=name&order=asc").json()
        names = [m["name"] for m in b["media"]]
        self.assertEqual(names, ["1.jpg", "2.jpg", "10.jpg", "alpha.png", "corrupt.jpg"])
        self.assertEqual(b["siblings"]["index"], 1)
        self.assertEqual(b["siblings"]["total"], 2)
        self.assertIsNone(b["siblings"]["prev"])
        self.assertEqual(b["siblings"]["next"]["name"], "02_视频")
        set_b = os.path.join(self.lib_dir, "作者A", "02_视频")
        b2 = self.client.get(f"/api/browse?path={set_b}&sort=name&order=asc").json()
        self.assertEqual(b2["siblings"]["index"], 2)
        self.assertEqual(b2["siblings"]["prev"]["name"], "01_套图")
        self.assertGreaterEqual(len(b2["siblings"]["prev"]["covers"]), 1)
        self.assertIn("thumb_sm", b2["siblings"]["prev"]["covers"][0])
        self.assertIsNone(b2["siblings"]["next"])
        b2_desc = self.client.get(f"/api/browse?path={set_b}&sort=name&order=desc").json()
        self.assertEqual(b2_desc["siblings"]["index"], 1)
        self.assertIsNone(b2_desc["siblings"]["prev"])
        self.assertEqual(b2_desc["siblings"]["next"]["name"], "01_套图")
        m1 = b["media"][0]
        self.assertGreaterEqual(len(m1["path_segments"]), 3)
        m_last = b["media"][-1]
        b_loc = self.client.get(f"/api/browse?path={set_a}&sort=name&order=asc&page_size=2&locate_id={m_last['id']}").json()
        self.assertEqual(b_loc["located_index"], len(b["media"]) - 1)
        self.assertEqual(b_loc["pagination"]["page"], 3)
        self.assertEqual(len(b_loc["media"]), len(b["media"]))

        # Custom Album + Tags + Tag Search
        alb = self.client.post("/api/albums", json={"name": "精选集", "media_ids": [m1["id"]]}).json()["album"]
        self.assertEqual(alb["item_count"], 1)
        alb_detail = self.client.get(f"/api/albums/{alb['id']}").json()
        self.assertEqual(len(alb_detail["media"]), 1)

        t_res = self.client.post(f"/api/media/{m1['id']}/tags", json={"tag": "极品特写"}).json()
        self.assertEqual(t_res["tags"], ["极品特写"])
        sr = self.client.get("/api/search?q=极品特写").json()
        self.assertEqual([m["id"] for m in sr["media"]], [m1["id"]])

        # Health cache/FTS5 telemetry, libraries volume_label & is_default, static icons, short & 3+ char FTS5 search
        h = self.client.get("/api/health").json()
        self.assertEqual(h["version"], config.VERSION)
        self.assertTrue(h["ui_state_enabled"])
        self.assertEqual(h["ui_state"], {})
        self.assertTrue(h["cache"]["fts_enabled"])
        self.assertGreaterEqual(h["cache"]["db_bytes"], 0)
        self.assertIn("tasks", h)
        self.assertIn("ai", h)

        # Verify task queue & daily schedule pipeline APIs
        with TestClient(self.app) as tc:
            s0 = tc.get("/api/tasks/schedule").json()["schedule"]
            self.assertEqual(s0["mode"], "daily")
            s1 = tc.patch(
                "/api/tasks/schedule",
                json={
                    "mode": "daily",
                    "daily_time": "04:30",
                    "auto_thumb_sm": True,
                    "auto_thumb_lg": True,
                    "auto_ai": True,
                },
            ).json()["schedule"]
            self.assertEqual(s1["daily_time"], "04:30")
            self.assertTrue(s1["auto_thumb_lg"])
            self.assertTrue(s1["auto_ai"])

            enq = tc.post("/api/tasks/enqueue", json={"job_type": "ai_index"}).json()["job"]
            import time as _t
            cur = None
            for _ in range(120):
                tl = tc.get("/api/tasks").json()
                cur = next((j for j in tl["jobs"] if j["id"] == enq["id"]), None)
                if cur and cur["status"] in ("done", "failed", "cancelled"):
                    break
                _t.sleep(0.05)
            self.assertIsNotNone(cur)
            self.assertEqual(cur["status"], "done", msg=f"Unexpected task state: {cur}")

            p_res = tc.post("/api/tasks/pause", json={"paused": True}).json()
            self.assertTrue(p_res["paused"])
            tc.post("/api/tasks/pause", json={"paused": False})
            clr = tc.post("/api/tasks/clear").json()
            self.assertGreaterEqual(clr["cleared"], 1)

        # Verify warmup pause/resume API
        wt1 = self.client.post("/api/warmup/toggle", json={"paused": True}).json()
        self.assertTrue(wt1["warmup"]["paused"])
        wt2 = self.client.post("/api/warmup/toggle", json={"paused": False}).json()
        self.assertFalse(wt2["warmup"]["paused"])

        # Verify thumb_lg is served from pure RAM cache (zero _lg disk file) while emitting sm on SSD
        self.assertIn("size=lg", m1["thumb_lg"])
        lg_res = self.client.get(m1["thumb_lg"])
        self.assertEqual(lg_res.status_code, 200)
        self.assertEqual(lg_res.headers["content-type"], "image/jpeg")
        self.assertIn(lg_res.headers.get("x-folio-cache"), ("ram", "generated"))
        from app.thumbs import make_cache_key
        m1_row = self.db.get_media_by_id(m1["id"])
        k1 = make_cache_key(m1_row["rel_path"], float(m1_row["mtime"]), int(m1_row["size"]))
        self.assertFalse(os.path.exists(self.thumbs.thumb_path(k1, "lg")))
        self.assertFalse(os.path.exists(os.path.join(self.thumbs.thumbs_dir, k1[:2], f"{k1}_lg.jpg")))
        self.assertTrue(os.path.isfile(self.thumbs.thumb_path(k1, "sm")))
        lg_hit = self.client.get(m1["thumb_lg"])
        self.assertEqual(lg_hit.headers.get("x-folio-cache"), "ram")

        libs_res = self.client.get("/api/libraries").json()["libraries"]
        self.assertTrue(all("volume_label" in x and "is_default" in x for x in libs_res))

        ico_js = self.client.get("/static/icons.js")
        self.assertEqual(ico_js.status_code, 200)
        self.assertIn("FolioIcons", ico_js.text)

        sr_short = self.client.get("/api/search?q=套图").json()
        self.assertGreaterEqual(len(sr_short["dirs"]), 1)
        self.assertGreaterEqual(len(sr_short["media"]), 1)

        sr_fts = self.client.get("/api/search?q=alpha.png").json()
        self.assertTrue(any(m["name"] == "alpha.png" for m in sr_fts["media"]))

        # EXIF + thumb refresh
        ex = self.client.get(f"/api/media/{m1['id']}/exif")
        self.assertEqual(ex.status_code, 200)
        self.assertGreaterEqual(len(ex.json()["fields"]), 2)
        ref = self.client.post(f"/api/thumb/{m1['id']}/refresh")
        self.assertEqual(ref.status_code, 200)

        # Read-only library rejects rename & trash with 403
        ro_b = self.client.get(f"/api/browse?path={os.path.join(self.lib2_dir, '只读子册')}").json()
        ro_id = ro_b["media"][0]["id"]
        self.assertEqual(self.client.post("/api/media/rename", json={"id": ro_id, "new_name": "hack.jpg"}).status_code, 403)
        self.assertEqual(self.client.post("/api/trash/move", json={"media_ids": [ro_id]}).status_code, 403)

    def test_file_management_and_hardlink_safe_trash_restore(self) -> None:
        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        dst_dir = os.path.join(self.lib_dir, "整理完成")
        b = self.client.get(f"/api/browse?path={set_a}").json()
        m_seed = next(m for m in b["media"] if m["name"] == "1.jpg")
        m_two = next(m for m in b["media"] if m["name"] == "2.jpg")

        # Mark fav & add to album before folder rename to verify preservation
        self.client.post("/api/favorite/media", json={"id": m_two["id"], "favorite": True})
        alb = self.client.post("/api/albums", json={"name": "重命名测试", "media_ids": [m_two["id"]]}).json()["album"]

        # Rename file 2.jpg -> 02_renamed.jpg
        r_file = self.client.post("/api/media/rename", json={"id": m_two["id"], "new_name": "02_renamed.jpg"})
        self.assertEqual(r_file.status_code, 200)
        self.assertTrue(os.path.isfile(os.path.join(set_a, "02_renamed.jpg")))

        # Rename folder 01_套图 -> 01_套图新版
        r_dir = self.client.post("/api/dir/rename", json={"path": set_a, "new_name": "01_套图新版"})
        self.assertEqual(r_dir.status_code, 200)
        new_set_a = os.path.join(self.lib_dir, "作者A", "01_套图新版")
        b_new = self.client.get(f"/api/browse?path={new_set_a}").json()
        kept_two = next(m for m in b_new["media"] if m["id"] == m_two["id"])
        self.assertTrue(kept_two["is_favorite"])
        self.assertEqual(self.client.get(f"/api/albums/{alb['id']}").json()["album"]["item_count"], 1)

        # Copy & Move
        self.assertEqual(self.client.post("/api/media/copy", json={"media_ids": [m_two["id"]], "target_dir": dst_dir}).status_code, 200)
        self.assertTrue(os.path.isfile(os.path.join(dst_dir, "02_renamed.jpg")))
        self.assertEqual(self.client.post("/api/media/move", json={"media_ids": [m_two["id"]], "target_dir": dst_dir}).status_code, 200)
        self.assertFalse(os.path.isfile(os.path.join(new_set_a, "02_renamed.jpg")))

        # Move hardlinked 1.jpg into Recycle Bin -> restore -> move back -> permanently delete
        # Confirm PT seed_orig.jpg survives intact the entire time!
        t_res = self.client.post("/api/trash/move", json={"media_ids": [m_seed["id"]]}).json()
        self.assertEqual(t_res["trashed"], 1)
        trash_list = self.client.get("/api/trash").json()["items"]
        self.assertEqual(len(trash_list), 1)
        tid = trash_list[0]["id"]
        self.assertEqual(trash_list[0]["days_left"], 30)

        # Restore 1.jpg
        self.assertEqual(self.client.post("/api/trash/restore", json={"trash_ids": [tid]}).status_code, 200)
        self.assertTrue(os.path.isfile(os.path.join(new_set_a, "1.jpg")))

        # Trash again and permanently empty -> PT seed file MUST remain untouched!
        b_after = self.client.get(f"/api/browse?path={new_set_a}").json()
        m_seed2 = next(m for m in b_after["media"] if m["name"] == "1.jpg")
        self.client.post("/api/trash/move", json={"media_ids": [m_seed2["id"]]})
        self.assertEqual(self.client.post("/api/trash/empty", json={}).status_code, 200)
        self.assertTrue(os.path.isfile(os.path.join(self.pt_dir, "seed_orig.jpg")))

    def test_video_hevc_native_hdr_and_transcode_fallback(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        self.scanner.scan("")
        set_b = os.path.join(self.lib_dir, "作者A", "02_视频")
        bv = self.client.get(f"/api/browse?path={set_b}").json()
        hevc = next(m for m in bv["media"] if m["name"] == "hevc_clip.mp4")
        # HEVC .mp4 defaults to native direct playback so Chrome HDR / RTX Video HDR activates
        self.assertFalse(hevc["prefer_transcode"])

        vt = self.client.get(f"/api/thumb/{hevc['id']}?size=sm")
        self.assertEqual(vt.status_code, 200)
        self.assertEqual(vt.headers["content-type"], "image/webp")

        vp = self.client.get(f"/api/preview/{hevc['id']}.webp")
        self.assertEqual(vp.status_code, 200)
        self.assertEqual(vp.headers["content-type"], "image/webp")

        rr = self.client.get(f"/api/raw/{hevc['id']}", headers={"Range": "bytes=0-1023"})
        self.assertEqual(rr.status_code, 206)

        vtc = self.client.get(f"/api/transcode/{hevc['id']}")
        self.assertEqual(vtc.status_code, 200)
        self.assertIn(b"ftyp", vtc.content[:64])

    def test_ai_search_similar_categories_duplicates_and_runtime_imports(self) -> None:
        import numpy as np  # noqa: F401
        import onnxruntime as ort  # noqa: F401
        import sentencepiece as spm  # noqa: F401

        self.scanner.scan("")
        st0 = self.client.get("/api/ai/status").json()
        self.assertTrue(st0["model_ready"])
        cfg = self.client.patch("/api/ai/config", json={"threads": 4, "min_score": 0.01, "cat_threshold": 0.01}).json()["config"]
        self.assertEqual(cfg["threads"], 4)

        with TestClient(self.app) as tc:
            enq = tc.post("/api/ai/index", json={"scope_path": ""}).json()["job"]
            import time as _t
            cur = None
            for _ in range(120):
                tl = tc.get("/api/tasks").json()
                cur = next((j for j in tl["jobs"] if j["id"] == enq["id"]), None)
                if cur and cur["status"] in ("done", "failed", "cancelled"):
                    break
                _t.sleep(0.05)
            self.assertIsNotNone(cur)
            self.assertEqual(cur["status"], "done", msg=f"Unexpected AI index state: {cur}")

            st1 = tc.get("/api/ai/status").json()
            self.assertGreaterEqual(st1["counts"]["indexed_images"], 4)

            sr = tc.get("/api/ai/search?q=人像").json()
            self.assertGreaterEqual(len(sr["media"]), 3)
            self.assertIn("ai_score", sr["media"][0])

            first_id = sr["media"][0]["id"]
            sim = tc.get(f"/api/ai/similar/{first_id}").json()
            self.assertGreaterEqual(len(sim["media"]), 2)

            cl = tc.post("/api/ai/classify").json()
            self.assertGreaterEqual(len(cl["categories"]), 1)
            cats = tc.get("/api/ai/categories").json()["categories"]
            self.assertGreaterEqual(len(cats), 1)
            cat_name = cats[0]["category"]
            from urllib.parse import quote
            cat_items = tc.get(f"/api/ai/categories/{quote(cat_name, safe='')}").json()
            self.assertGreaterEqual(cat_items["pagination"]["total"], 1)

            dups = tc.get("/api/ai/duplicates?threshold=0.95").json()
            self.assertGreaterEqual(len(dups["groups"]), 1)

            rst = tc.post("/api/ai/reset").json()
            self.assertEqual(rst["status"]["counts"]["indexed_total"], 0)

    def test_natural_sort_key_and_queue_reorder_promote(self) -> None:
        cases = [
            (["10.jpg", "2.jpg", "13.jpg", "1.jpg", "12.jpg", "3.jpg"], ["1.jpg", "2.jpg", "3.jpg", "10.jpg", "12.jpg", "13.jpg"]),
            (
                ["202612041200010.jpg", "20261204120002.jpg", "202612041200013.jpg", "20261204120001.jpg", "202612041200012.jpg"],
                ["20261204120001.jpg", "20261204120002.jpg", "202612041200010.jpg", "202612041200012.jpg", "202612041200013.jpg"],
            ),
            (["10.1.jpg", "10.10.jpg", "10.jpg", "10.2.jpg"], ["10.jpg", "10.1.jpg", "10.2.jpg", "10.10.jpg"]),
            (["1 (10).jpg", "1 (2).jpg", "1.jpg", "1 (1).jpg"], ["1.jpg", "1 (1).jpg", "1 (2).jpg", "1 (10).jpg"]),
            (["图１０.jpg", "图２.jpg", "图１.jpg"], ["图１.jpg", "图２.jpg", "图１０.jpg"]),
        ]
        for raw, expected in cases:
            self.assertEqual(sorted(raw, key=config.natural_sort_key), expected)

        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        with TestClient(self.app) as tc:
            tc.post("/api/tasks/pause", json={"paused": True})
            j1 = tc.post("/api/tasks/enqueue", json={"job_type": "thumb_sm", "scope_path": set_a}).json()["job"]
            j2 = tc.post("/api/tasks/enqueue", json={"job_type": "thumb_lg", "scope_path": set_a}).json()["job"]
            j3 = tc.post("/api/tasks/enqueue", json={"job_type": "ai_index", "scope_path": set_a}).json()["job"]

            ro = tc.post("/api/tasks/reorder", json={"job_ids": [j3["id"], j2["id"], j1["id"]]}).json()
            q_ids = [j["id"] for j in ro["jobs"] if j["status"] == "queued"]
            self.assertEqual(q_ids[:3], [j3["id"], j2["id"], j1["id"]])

            pr = tc.post(f"/api/tasks/{j1['id']}/promote", json={"preempt": True}).json()
            q_ids2 = [j["id"] for j in pr["jobs"] if j["status"] == "queued"]
            self.assertEqual(q_ids2[0], j1["id"])
            tc.post("/api/tasks/pause", json={"paused": False})

    def test_ui_state_persistence_toggle_and_tree_sorting(self) -> None:
        import json as _json

        self.scanner.scan("")
        s0 = self.client.get("/api/ui-state").json()
        self.assertTrue(s0["enabled"])
        self.assertEqual(s0["ui_state"], {})

        snap2000 = {
            "v": 1,
            "updatedAt": 2000,
            "view": "browse",
            "path": os.path.join(self.lib_dir, "作者A", "01_套图"),
            "treeSort": "size",
            "treeOrder": "desc",
            "folderScrolls": {"": {"y": 120, "pages": 1, "ts": 2000}},
        }
        r_put = self.client.put("/api/ui-state", json=snap2000)
        self.assertEqual(r_put.status_code, 200)
        self.assertEqual(r_put.json()["ui_state"]["updatedAt"], 2000)

        h = self.client.get("/api/health").json()
        self.assertTrue(h["ui_state_enabled"])
        self.assertEqual(h["ui_state"]["updatedAt"], 2000)
        self.assertEqual(h["ui_state"]["treeSort"], "size")

        # Stale POST via sendBeacon text/plain must not overwrite newer snapshot
        r_stale = self.client.post(
            "/api/ui-state",
            content=_json.dumps({"v": 1, "updatedAt": 1000, "view": "timeline"}),
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(r_stale.status_code, 200)
        self.assertEqual(r_stale.json()["ui_state"]["updatedAt"], 2000)

        # Newer POST updates snapshot
        r_new = self.client.post(
            "/api/ui-state",
            content=_json.dumps({"v": 1, "updatedAt": 3000, "view": "recent", "treeSort": "mtime"}),
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(r_new.status_code, 200)
        self.assertEqual(r_new.json()["ui_state"]["updatedAt"], 3000)
        self.assertEqual(r_new.json()["ui_state"]["view"], "recent")

        # Validation: >64KB & non-dict rejected with 400
        self.assertEqual(self.client.put("/api/ui-state", json={"v": 1, "pad": "x" * 70000}).status_code, 400)
        self.assertEqual(self.client.put("/api/ui-state", content="[1,2,3]").status_code, 400)

        # Toggle off -> prevents writes & hides cached state from /api/health
        t_off = self.client.patch("/api/ui-state/settings", json={"enabled": False}).json()
        self.assertFalse(t_off["enabled"])
        h_off = self.client.get("/api/health").json()
        self.assertFalse(h_off["ui_state_enabled"])
        self.assertEqual(h_off["ui_state"], {})
        r_ignored = self.client.put("/api/ui-state", json={"v": 1, "updatedAt": 4000, "view": "trash"}).json()
        self.assertFalse(r_ignored["saved"])

        # Re-enable and clear cache
        t_on = self.client.patch("/api/ui-state/settings", json={"enabled": True}).json()
        self.assertTrue(t_on["enabled"])
        self.assertEqual(t_on["ui_state"]["updatedAt"], 3000)
        d_res = self.client.delete("/api/ui-state").json()
        self.assertEqual(d_res["ui_state"], {})

        # Tree sorting across name/count/size/mtime & asc/desc
        author_dir = os.path.join(self.lib_dir, "作者A")
        t_name_asc = self.client.get(f"/api/tree?parent={author_dir}&sort=name&order=asc").json()
        t_name_desc = self.client.get(f"/api/tree?parent={author_dir}&sort=name&order=desc").json()
        self.assertEqual([c["name"] for c in t_name_asc["children"]], ["01_套图", "02_视频"])
        self.assertEqual([c["name"] for c in t_name_desc["children"]], ["02_视频", "01_套图"])
        self.assertIn("total_bytes", t_name_asc["children"][0])
        self.assertIn("latest_mtime", t_name_asc["children"][0])
        t_count_asc = self.client.get(f"/api/tree?parent={author_dir}&sort=count&order=asc").json()
        t_count_desc = self.client.get(f"/api/tree?parent={author_dir}&sort=count&order=desc").json()
        self.assertEqual([c["name"] for c in t_count_desc["children"]][0], "01_套图")
        self.assertNotEqual([c["name"] for c in t_count_asc["children"]], [c["name"] for c in t_count_desc["children"]])

    def test_ram_cache_prefetch_policy_and_latest_mtime_fix(self) -> None:
        from app.thumbs import RamLruCache, make_cache_key

        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        b = self.client.get(f"/api/browse?path={set_a}").json()
        m1 = b["media"][0]
        m2 = b["media"][1]

        # 1. Cache policy config persists and reflects in health
        cfg = self.client.patch(
            "/api/cache/config",
            json={"ram_cache_mb": 256, "raw_direct_mb": 8, "thumb_workers": 6},
        ).json()
        self.assertEqual(cfg["config"]["ram_cache_mb"], 256)
        self.assertEqual(cfg["config"]["raw_direct_mb"], 8)
        self.assertEqual(cfg["config"]["thumb_workers"], 6)
        h = self.client.get("/api/health").json()
        self.assertEqual(h["cache"]["ram_cache_mb"], 256)
        self.assertEqual(h["cache"]["thumb_workers"], 6)

        # 2. Server prefetch loads small raw image into RAM; /api/raw serves straight from RAM
        pf = self.client.post("/api/thumb/prefetch", json={"media_ids": [m2["id"]], "mode": "auto"}).json()
        self.assertEqual(pf["scheduled"], 1)
        import time as _t
        raw_res = None
        for _ in range(40):
            raw_res = self.client.get(m2["raw_url"])
            if raw_res.headers.get("x-folio-cache") == "ram":
                break
            _t.sleep(0.05)
        self.assertIsNotNone(raw_res)
        self.assertEqual(raw_res.status_code, 200)
        self.assertEqual(raw_res.headers.get("x-folio-cache"), "ram")

        # 3. Clear RAM cache + legacy disk lg while preserving sm on SSD
        self.client.get(m1["thumb_sm"])
        m1_row = self.db.get_media_by_id(m1["id"])
        k1 = make_cache_key(m1_row["rel_path"], float(m1_row["mtime"]), int(m1_row["size"]))
        sm_p = self.thumbs.thumb_path(k1, "sm")
        legacy_lg = os.path.join(self.thumbs.thumbs_dir, k1[:2], f"{k1}_lg.webp")
        os.makedirs(os.path.dirname(legacy_lg), exist_ok=True)
        with open(legacy_lg, "wb") as f:
            f.write(b"legacy-lg-placeholder")
        clr = self.client.post("/api/cache/clear-ram").json()
        self.assertGreaterEqual(clr["ram_removed"], 1)
        self.assertGreaterEqual(clr["disk_removed"], 1)
        self.assertFalse(os.path.exists(legacy_lg))
        self.assertTrue(os.path.isfile(sm_p))

        # 4. RamLruCache evicts oldest entry when exceeding budget
        lru = RamLruCache(limit_bytes=100)
        self.assertTrue(lru.put("a", b"x" * 40, "image/jpeg"))
        self.assertTrue(lru.put("b", b"y" * 40, "image/jpeg"))
        self.assertIsNotNone(lru.get("a"))  # promote 'a'
        self.assertTrue(lru.put("c", b"z" * 40, "image/jpeg"))
        self.assertIsNone(lru.get("b"))  # 'b' evicted as LRU
        self.assertIsNotNone(lru.get("a"))
        self.assertIsNotNone(lru.get("c"))

        # 5. Directory latest_mtime tracks actual media mtime, NOT directory shell touch or <=0 epoch
        old_ts = 1700000000.0
        fut_shell_ts = 1796000000.0
        for fn in ("1.jpg", "2.jpg", "10.jpg", "alpha.png", "corrupt.jpg"):
            fp = os.path.join(set_a, fn)
            os.utime(fp, (-10.0, -10.0) if fn == "2.jpg" else (old_ts, old_ts))
        os.utime(set_a, (fut_shell_ts, fut_shell_ts))
        os.utime(os.path.join(self.lib_dir, "作者A"), (fut_shell_ts, fut_shell_ts))
        self.scanner.scan("")
        dir_row = self.db.get_directory(set_a)
        self.assertIsNotNone(dir_row)
        self.assertAlmostEqual(float(dir_row["latest_mtime"]), old_ts, delta=2.0)

    def test_fast_lane_scoped_scan_bypasses_paused_queue(self) -> None:
        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        new_fp = os.path.join(set_a, "new_fast.jpg")
        Image.new("RGB", (320, 240), color=(40, 180, 120)).save(new_fp, format="JPEG")

        with TestClient(self.app) as tc:
            p = tc.post("/api/tasks/pause", json={"paused": True}).json()
            self.assertTrue(p["paused"])

            res = tc.post("/api/scan", json={"path": set_a}).json()
            self.assertTrue(res["started"])
            self.assertTrue(res["completed"], msg=f"Scoped scan should finish immediately: {res}")
            self.assertEqual(res["new_files"], 1)
            self.assertEqual(res["job"]["status"], "done")

            b = tc.get(f"/api/browse?path={set_a}&sort=name&order=asc").json()
            names = [m["name"] for m in b["media"]]
            self.assertIn("new_fast.jpg", names)
            tc.post("/api/tasks/pause", json={"paused": False})

    def test_album_add_dir_and_remove_media(self) -> None:
        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        created = self.client.post("/api/albums", json={"name": "整目录导入测试"}).json()
        alb_id = created["album"]["id"]

        add_res = self.client.post(f"/api/albums/{alb_id}/media", json={"dir_path": set_a, "recursive": True}).json()
        self.assertGreaterEqual(add_res["added"], 5)

        detail = self.client.get(f"/api/albums/{alb_id}").json()
        self.assertEqual(len(detail["media"]), add_res["added"])
        first_item = detail["media"][0]

        rm_res = self.client.request("DELETE", f"/api/albums/{alb_id}/media", json={"media_ids": [first_item["id"]]}).json()
        self.assertEqual(rm_res["removed"], 1)
        detail2 = self.client.get(f"/api/albums/{alb_id}").json()
        self.assertEqual(len(detail2["media"]), add_res["added"] - 1)
        self.assertTrue(os.path.isfile(os.path.join(set_a, first_item["name"])))

    def test_album_multi_folder_sources_filter_sync_and_remove(self) -> None:
        parent_dir = os.path.join(self.lib_dir, "作者S", "父合集")
        child_dir = os.path.join(parent_dir, "子图集")
        extra_dir = os.path.join(self.lib_dir, "作者S", "散图目录")
        other_dir = os.path.join(self.lib_dir, "作者S", "其他套图")
        for d in (parent_dir, child_dir, extra_dir, other_dir):
            os.makedirs(d, exist_ok=True)
        for p, col in (
            (os.path.join(parent_dir, "p1.jpg"), (200, 80, 80)),
            (os.path.join(child_dir, "c1.jpg"), (80, 200, 80)),
            (os.path.join(other_dir, "o1.jpg"), (80, 80, 200)),
            (os.path.join(extra_dir, "e1.jpg"), (200, 200, 80)),
            (os.path.join(extra_dir, "e2.jpg"), (180, 120, 60)),
        ):
            Image.new("RGB", (64, 64), col).save(p, format="JPEG")

        self.scanner.scan("")
        parent_norm = os.path.realpath(parent_dir).replace("\\", "/")
        child_norm = os.path.realpath(child_dir).replace("\\", "/")
        extra_norm = os.path.realpath(extra_dir).replace("\\", "/")
        other_norm = os.path.realpath(other_dir).replace("\\", "/")

        created = self.client.post("/api/albums", json={"name": "多文件夹聚合测试", "dir_path": other_dir, "recursive": True}).json()
        alb_id = created["album"]["id"]
        self.client.post(f"/api/albums/{alb_id}/media", json={"dir_path": parent_dir, "recursive": True})

        # Add 1 single photo manually from extra_dir -> becomes derived source
        b_extra = self.client.get(f"/api/browse?path={extra_dir}").json()
        e1_id = next(m["id"] for m in b_extra["media"] if m["name"] == "e1.jpg")
        self.client.post(f"/api/albums/{alb_id}/media", json={"media_ids": [e1_id]})

        # Verify source_count == 3 and detail sources list (2 linked, 1 derived)
        list_res = self.client.get("/api/albums").json()["albums"]
        alb_entry = next(a for a in list_res if a["id"] == alb_id)
        self.assertEqual(alb_entry["source_count"], 3)

        detail = self.client.get(f"/api/albums/{alb_id}").json()
        self.assertEqual(len(detail["sources"]), 3)
        linked_map = {s["dir_path"]: s for s in detail["sources"] if s["kind"] == "linked"}
        derived_map = {s["dir_path"]: s for s in detail["sources"] if s["kind"] == "derived"}
        self.assertIn(other_norm, linked_map)
        self.assertIn(parent_norm, linked_map)
        self.assertEqual(linked_map[parent_norm]["album_count"], 2)
        self.assertIn(extra_norm, derived_map)
        self.assertEqual(derived_map[extra_norm]["album_count"], 1)
        self.assertEqual(derived_map[extra_norm]["new_available"], 1)

        # Source filtering via source_dir
        filt_res = self.client.get(
            f"/api/albums/{alb_id}",
            params={"source_dir": parent_norm, "source_recursive": "1"},
        ).json()
        self.assertEqual(filt_res["pagination"]["total"], 2)
        self.assertEqual({m["name"] for m in filt_res["media"]}, {"p1.jpg", "c1.jpg"})

        # Add a new file into other_dir and rescan -> detect new_available == 1 -> sync it
        Image.new("RGB", (64, 64), (50, 180, 180)).save(os.path.join(other_dir, "o2.jpg"), format="JPEG")
        self.scanner.scan(other_dir)
        src_res = self.client.get(f"/api/albums/{alb_id}/sources").json()["sources"]
        other_src = next(s for s in src_res if s["dir_path"] == other_norm)
        self.assertEqual(other_src["new_available"], 1)

        sync_res = self.client.post(f"/api/albums/{alb_id}/sources/sync", json={"source_id": other_src["source_id"]}).json()
        self.assertEqual(sync_res["added"], 1)
        other_src_after = next(s for s in sync_res["sources"] if s["dir_path"] == other_norm)
        self.assertEqual(other_src_after["new_available"], 0)
        self.assertEqual(other_src_after["album_count"], 2)

        # Folder rename updates album_sources.dir_path seamlessly
        rn_res = self.client.post("/api/dir/rename", json={"path": other_dir, "new_name": "其他套图新版"})
        self.assertEqual(rn_res.status_code, 200)
        other_renamed = os.path.realpath(os.path.join(self.lib_dir, "作者S", "其他套图新版")).replace("\\", "/")
        src_after_rn = self.client.get(f"/api/albums/{alb_id}/sources").json()["sources"]
        self.assertTrue(any(s["dir_path"] == other_renamed and s["album_count"] == 2 for s in src_after_rn))

        # Overlap protection: link child_dir explicitly, then remove parent_dir -> c1.jpg remains
        self.client.post(f"/api/albums/{alb_id}/media", json={"dir_path": child_dir, "recursive": True})
        b_parent = self.client.get(f"/api/browse?path={parent_dir}").json()
        p1_id = next(m["id"] for m in b_parent["media"] if m["name"] == "p1.jpg")
        # Pin cover to p1.jpg so removing parent_dir clears stale cover_media_id
        self.client.patch(f"/api/albums/{alb_id}", json={"cover_media_id": p1_id})

        src_before_rm = self.client.get(f"/api/albums/{alb_id}/sources").json()["sources"]
        parent_src = next(s for s in src_before_rm if s["dir_path"] == parent_norm)
        rm_parent = self.client.request(
            "DELETE",
            f"/api/albums/{alb_id}/sources",
            json={"source_id": parent_src["source_id"], "remove_media": True},
        ).json()
        self.assertEqual(rm_parent["removed_media"], 1)  # only p1.jpg, c1.jpg protected by child_dir link
        self.assertIsNone(rm_parent["album"]["cover_media_id"])
        rem_names = {m["name"] for m in self.client.get(f"/api/albums/{alb_id}").json()["media"]}
        self.assertNotIn("p1.jpg", rem_names)
        self.assertIn("c1.jpg", rem_names)

        # Verify fast on-demand flags on /api/albums/{id} and strict prefix isolation on B-tree range SQL
        no_src = self.client.get(f"/api/albums/{alb_id}?include_sources=0").json()
        self.assertNotIn("sources", no_src)
        self.assertGreaterEqual(len(no_src["media"]), 1)

        only_src = self.client.get(f"/api/albums/{alb_id}?include_media=0&include_sources=1").json()
        self.assertEqual(only_src["media"], [])
        self.assertFalse(only_src["pagination"]["has_more"])
        self.assertEqual(len(only_src["sources"]), only_src["album"]["source_count"])

        # Prefix isolation: create sibling directory sharing prefix with child_dir ("子图集" vs "子图集_extra")
        prefix_sib = os.path.join(parent_dir, "子图集_extra")
        os.makedirs(prefix_sib, exist_ok=True)
        Image.new("RGB", (64, 64), (10, 20, 30)).save(os.path.join(prefix_sib, "ps1.jpg"), format="JPEG")
        self.scanner.scan(parent_dir)
        b_ps = self.client.get(f"/api/browse?path={prefix_sib}").json()
        ps1_id = b_ps["media"][0]["id"]
        self.client.post(f"/api/albums/{alb_id}/media", json={"media_ids": [ps1_id]})
        filt_child = self.client.get(
            f"/api/albums/{alb_id}?source_dir={child_dir}&source_recursive=1"
        ).json()
        self.assertEqual({m["name"] for m in filt_child["media"]}, {"c1.jpg"})
        # Clean up prefix_sib media from album before remaining assertions if any
        self.client.request("DELETE", f"/api/albums/{alb_id}/media", json={"media_ids": [ps1_id]})

        # Remove derived source extra_dir and ensure disk files are untouched
        rm_derived = self.client.request(
            "DELETE",
            f"/api/albums/{alb_id}/sources",
            json={"dir_path": extra_norm, "recursive": False, "remove_media": True},
        ).json()
        self.assertEqual(rm_derived["removed_media"], 1)
        self.assertTrue(os.path.isfile(os.path.join(parent_dir, "p1.jpg")))
        self.assertTrue(os.path.isfile(os.path.join(extra_dir, "e1.jpg")))

        # Batch multi-folder create / add (`dir_paths`) and batch remove (`items`)
        batch_d1 = os.path.join(self.lib_dir, "作者Batch", "目录1")
        batch_d2 = os.path.join(self.lib_dir, "作者Batch", "目录2")
        os.makedirs(batch_d1, exist_ok=True)
        os.makedirs(batch_d2, exist_ok=True)
        Image.new("RGB", (100, 100), (10, 80, 140)).save(os.path.join(batch_d1, "b1.jpg"))
        Image.new("RGB", (100, 100), (20, 90, 150)).save(os.path.join(batch_d2, "b2.jpg"))
        self.scanner.scan(os.path.join(self.lib_dir, "作者Batch"))

        balb = self.client.post(
            "/api/albums",
            json={"name": "BatchAlbum", "dir_paths": [batch_d1, batch_d2], "recursive": True},
        ).json()
        self.assertEqual(balb["added"], 2)
        self.assertEqual(len(balb["sources"]), 2)
        b_id = balb["album"]["id"]

        badd = self.client.post(
            f"/api/albums/{b_id}/media",
            json={"dir_paths": [extra_dir], "recursive": True},
        ).json()
        self.assertEqual(badd["added"], 2)
        self.assertEqual(len(badd["sources"]), 3)

        brm = self.client.request(
            "DELETE",
            f"/api/albums/{b_id}/sources",
            json={
                "items": [
                    {"dir_path": batch_d1},
                    {"dir_path": batch_d2},
                ],
                "remove_media": True,
            },
        ).json()
        self.assertEqual(brm["removed_sources"], 2)
        self.assertEqual(brm["removed_media"], 2)
        self.assertEqual(len(brm["sources"]), 1)

    def test_lucky_random_excludes_current_and_escapes_leaf_dir(self) -> None:
        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        set_a_real = os.path.realpath(set_a).replace("\\", "/")

        # Passing leaf dir as scope & exclude must escape to a different directory
        res1 = self.client.get("/api/random-album", params={"scope": set_a_real, "exclude": set_a_real})
        self.assertEqual(res1.status_code, 200)
        d1 = res1.json()["directory"]["path"]
        self.assertNotEqual(d1, set_a_real)

        # Consecutive picks excluding current directory must return a different one
        res2 = self.client.get("/api/random-album", params={"scope": "", "exclude": d1})
        self.assertEqual(res2.status_code, 200)
        d2 = res2.json()["directory"]["path"]
        self.assertNotEqual(d2, d1)

    def test_live_photo_apple_motion_and_heic(self) -> None:
        import io
        import shutil
        import subprocess
        from app.livephoto import HEIF_ENABLED

        live_dir = os.path.join(self.lib_dir, "作者Live", "01_实况测试")
        os.makedirs(live_dir, exist_ok=True)

        # Build a tiny real MP4 / MOV sample via ffmpeg (fallback to valid ftyp+moov stub if absent)
        mp4_tmp = os.path.join(live_dir, "_tmp_sample.mp4")
        mov_path = os.path.join(live_dir, "IMG_LIVE.mov")
        if shutil.which("ffmpeg"):
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=navy:s=160x120:d=1.0",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mp4", mp4_tmp,
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=teal:s=160x120:d=1.0",
                    "-movflags", "use_metadata_tags",
                    "-metadata", "com.apple.quicktime.content.identifier=FOLIO-LIVE-UUID",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mov", mov_path,
                ],
                check=True,
            )
            with open(mp4_tmp, "rb") as f:
                mp4_bytes = f.read()
            os.unlink(mp4_tmp)
        else:
            ftyp = (20).to_bytes(4, "big") + b"ftypisom\x00\x00\x02\x00isom"
            moov = (16).to_bytes(4, "big") + b"moov" + b"\x00" * 8
            mp4_bytes = ftyp + moov + b"\x00" * 600
            with open(mov_path, "wb") as f:
                f.write(ftyp + moov + b"com.apple.quicktime.content.identifier" + b"\x00" * 600)

        with open(mov_path, "rb") as f:
            mov_bytes = f.read()

        # 1. Apple Live Photo pair: IMG_LIVE.jpg + IMG_LIVE.mov
        img_live_path = os.path.join(live_dir, "IMG_LIVE.jpg")
        Image.new("RGB", (320, 240), color=(210, 120, 80)).save(img_live_path, format="JPEG")

        # 2. Android Motion Photo: MVIMG_001.jpg with XMP Container:Item length + appended MP4
        jpg_buf = io.BytesIO()
        Image.new("RGB", (320, 240), color=(90, 140, 200)).save(jpg_buf, format="JPEG")
        jpg_raw = jpg_buf.getvalue()
        xmp_xml = (
            b'http://ns.adobe.com/xap/1.0/\x00'
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            b'<rdf:Description GCamera:MotionPhoto="1">'
            b'<Container:Directory><rdf:Seq><rdf:li>'
            b'<Container:Item Item:Mime="video/mp4" Item:Semantic="MotionPhoto" '
            + f'Item:Length="{len(mp4_bytes)}"/>'.encode("ascii")
            + b'</rdf:li></rdf:Seq></Container:Directory>'
            b'</rdf:Description></rdf:RDF></x:xmpmeta>'
        )
        app1 = b"\xff\xe1" + (len(xmp_xml) + 2).to_bytes(2, "big") + xmp_xml
        motion_jpg = jpg_raw[:2] + app1 + jpg_raw[2:] + mp4_bytes
        motion_path = os.path.join(live_dir, "MVIMG_001.jpg")
        with open(motion_path, "wb") as f:
            f.write(motion_jpg)

        # 3. HEIC image (when pillow-heif is installed)
        heic_path = os.path.join(live_dir, "PHOTO.heic")
        if HEIF_ENABLED:
            import pillow_heif
            hf = pillow_heif.from_pillow(Image.new("RGB", (320, 240), color=(120, 200, 140)))
            hf.save(heic_path, quality=80)

        self.scanner.scan("")
        b = self.client.get(f"/api/browse?path={live_dir}&sort=name&order=asc").json()
        names = [m["name"] for m in b["media"]]
        self.assertNotIn("IMG_LIVE.mov", names)
        self.assertIn("IMG_LIVE.jpg", names)
        self.assertIn("MVIMG_001.jpg", names)
        if HEIF_ENABLED:
            self.assertIn("PHOTO.heic", names)

        by_name = {m["name"]: m for m in b["media"]}
        apple_m = by_name["IMG_LIVE.jpg"]
        motion_m = by_name["MVIMG_001.jpg"]
        self.assertTrue(apple_m["is_live"])
        self.assertEqual(apple_m["live_type"], "apple")
        self.assertTrue(motion_m["is_live"])
        self.assertEqual(motion_m["live_type"], "motion")

        # media_kind=live filter
        blive = self.client.get(f"/api/browse?path={live_dir}&media_kind=live").json()
        self.assertEqual({m["name"] for m in blive["media"]}, {"IMG_LIVE.jpg", "MVIMG_001.jpg"})

        # Stream /api/live/{id} full & Range 206
        r_apple = self.client.get(f"/api/live/{apple_m['id']}")
        self.assertEqual(r_apple.status_code, 200)
        self.assertEqual(r_apple.content, mov_bytes)
        r_apple_range = self.client.get(f"/api/live/{apple_m['id']}", headers={"Range": "bytes=0-15"})
        self.assertEqual(r_apple_range.status_code, 206)
        self.assertEqual(r_apple_range.content, mov_bytes[:16])

        r_motion = self.client.get(f"/api/live/{motion_m['id']}")
        self.assertEqual(r_motion.status_code, 200)
        self.assertEqual(r_motion.content, mp4_bytes)
        r_motion_range = self.client.get(f"/api/live/{motion_m['id']}", headers={"Range": "bytes=4-7"})
        self.assertEqual(r_motion_range.status_code, 206)
        self.assertEqual(r_motion_range.content, b"ftyp")

        # Rename Apple Live Photo keeps companion .mov synced
        rn = self.client.post("/api/media/rename", json={"id": apple_m["id"], "new_name": "IMG_RENAMED.jpg"}).json()
        self.assertTrue(rn["ok"])
        self.assertFalse(os.path.exists(mov_path))
        renamed_mov = os.path.join(live_dir, "IMG_RENAMED.mov")
        self.assertTrue(os.path.isfile(renamed_mov))

        # Trash + Restore Apple Live Photo handles companion .mov cleanly
        tr = self.client.post("/api/trash/move", json={"media_ids": [apple_m["id"]]}).json()
        self.assertEqual(tr["trashed"], 1)
        self.assertFalse(os.path.exists(renamed_mov))
        trash_items = self.client.get("/api/trash").json()["items"]
        self.assertGreaterEqual(len(trash_items), 1)
        tid = trash_items[0]["id"]
        rs = self.client.post("/api/trash/restore", json={"trash_ids": [tid]}).json()
        self.assertEqual(rs["restored"], 1)
        self.assertTrue(os.path.isfile(os.path.join(live_dir, "IMG_RENAMED.jpg")))
        self.assertTrue(os.path.isfile(renamed_mov))

        # HEIC transparent browser conversion + raw download
        if HEIF_ENABLED:
            heic_m = by_name["PHOTO.heic"]
            self.assertTrue(heic_m["needs_browser_convert"])
            rt = self.client.get(heic_m["thumb_sm"])
            self.assertEqual(rt.status_code, 200)
            self.assertEqual(rt.headers["content-type"], "image/webp")
            rv = self.client.get(heic_m["raw_url"])
            self.assertEqual(rv.status_code, 200)
            self.assertEqual(rt.headers["content-type"] if False else rv.headers["content-type"], "image/jpeg")
            rd = self.client.get(f"{heic_m['raw_url']}?download=1")
            self.assertEqual(rd.status_code, 200)
            with open(heic_path, "rb") as hf:
                self.assertEqual(rd.content, hf.read())

    def test_gps_map_extraction_offline_geocode_and_queries(self) -> None:
        from app.geo import extract_media_gps, reverse_geocode_offline

        self.assertEqual(reverse_geocode_offline(39.9042, 116.4074), "中国 · 北京")
        self.assertEqual(reverse_geocode_offline(35.6762, 139.6503), "日本 · 东京")

        gps_dir = os.path.join(self.lib_dir, "旅行足迹")
        os.makedirs(gps_dir, exist_ok=True)
        bj_path = os.path.join(gps_dir, "beijing.jpg")
        tk_path = os.path.join(gps_dir, "tokyo.jpg")

        def _save_gps_jpg(dst: str, lat_dms: tuple, lat_ref: str, lon_dms: tuple, lon_ref: str, color: tuple) -> None:
            im = Image.new("RGB", (320, 240), color=color)
            ex = im.getexif()
            ex[0x8825] = {1: lat_ref, 2: lat_dms, 3: lon_ref, 4: lon_dms}
            im.save(dst, format="JPEG", exif=ex.tobytes())

        _save_gps_jpg(bj_path, (39.0, 54.0, 15.12), "N", (116.0, 24.0, 26.64), "E", (200, 110, 90))
        _save_gps_jpg(tk_path, (35.0, 40.0, 34.32), "N", (139.0, 39.0, 1.08), "E", (90, 140, 200))

        lat_b, lon_b, loc_b = extract_media_gps(bj_path, "image")
        self.assertIsNotNone(lat_b)
        self.assertEqual(loc_b, "中国 · 北京")

        self.scanner.scan(scope_path=gps_dir)

        msum = self.client.get("/api/map/summary").json()
        self.assertEqual(msum["total_gps"], 2)
        locs = {x["location_name"]: x["count"] for x in msum["locations"]}
        self.assertEqual(locs.get("中国 · 北京"), 1)
        self.assertEqual(locs.get("日本 · 东京"), 1)

        bj_media = self.client.get("/api/map/media", params={"location": "中国 · 北京"}).json()
        self.assertEqual(bj_media["pagination"]["total"], 1)
        self.assertEqual(bj_media["media"][0]["name"], "beijing.jpg")
        self.assertEqual(bj_media["media"][0]["location_name"], "中国 · 北京")

        ex_info = self.client.get(f"/api/media/{bj_media['media'][0]['id']}/exif").json()
        self.assertIn("gps", ex_info)
        self.assertEqual(ex_info["gps"]["location"], "中国 · 北京")

        # Fast 64KB pre-filter zero-false-negative checks
        from app.geo import _jpeg_has_gps_candidate, extract_gps_from_image

        plain_jpg = os.path.join(gps_dir, "plain.jpg")
        Image.new("RGB", (80, 80), color=(10, 20, 30)).save(plain_jpg, format="JPEG")
        self.assertFalse(_jpeg_has_gps_candidate(plain_jpg))

        no_gps_exif_jpg = os.path.join(gps_dir, "make_only.jpg")
        im_mk = Image.new("RGB", (80, 80), color=(40, 50, 60))
        ex_mk = im_mk.getexif()
        ex_mk[0x010F] = "TestCam"
        im_mk.save(no_gps_exif_jpg, format="JPEG", exif=ex_mk.tobytes())
        self.assertFalse(_jpeg_has_gps_candidate(no_gps_exif_jpg))
        self.assertTrue(_jpeg_has_gps_candidate(bj_path))

        gif_p = os.path.join(gps_dir, "anim.gif")
        webp_p = os.path.join(gps_dir, "plain.webp")
        Image.new("RGB", (40, 40), color=(90, 90, 90)).save(gif_p, format="GIF")
        Image.new("RGB", (40, 40), color=(90, 90, 90)).save(webp_p, format="WEBP")
        self.assertEqual(extract_gps_from_image(gif_p), (None, None))
        self.assertEqual(extract_gps_from_image(webp_p), (None, None))

        # Sequential dir_path ordering & batch GPS commit
        seq_a = os.path.join(self.lib_dir, "GPS_Seq", "A_dir")
        seq_b = os.path.join(self.lib_dir, "GPS_Seq", "B_dir")
        os.makedirs(seq_a, exist_ok=True)
        os.makedirs(seq_b, exist_ok=True)
        b_file = os.path.join(seq_b, "b1.jpg")
        a_file = os.path.join(seq_a, "a1.jpg")
        Image.new("RGB", (40, 40), color=(1, 2, 3)).save(b_file, format="JPEG")
        Image.new("RGB", (40, 40), color=(4, 5, 6)).save(a_file, format="JPEG")
        self.scanner.scan(scope_path=os.path.join(self.lib_dir, "GPS_Seq"))
        with self.db._write_lock:
            self.db.conn().execute(
                "UPDATE media SET gps_checked = 0, gps_lat = NULL, gps_lon = NULL, location_name = '' WHERE rel_path IN (?, ?)",
                (
                    os.path.realpath(a_file).replace("\\", "/"),
                    os.path.realpath(b_file).replace("\\", "/"),
                ),
            )
            self.db.conn().commit()

        unchecked = self.db.get_gps_unchecked_media(scope_path=os.path.join(self.lib_dir, "GPS_Seq"))
        self.assertEqual(len(unchecked), 2)
        self.assertTrue(unchecked[0][1].endswith("a1.jpg"))
        self.assertTrue(unchecked[1][1].endswith("b1.jpg"))

        self.db.update_media_gps_batch([
            (31.2304, 121.4737, "中国 · 上海", 1, unchecked[0][0]),
            (None, None, "", 1, unchecked[1][0]),
        ])
        self.assertEqual(self.db.get_gps_unchecked_media(scope_path=os.path.join(self.lib_dir, "GPS_Seq")), [])
        self.assertEqual(self.db.get_media_by_id(unchecked[0][0])["location_name"], "中国 · 上海")

        # Warmup yield coordination without pausing or blocking foreground
        self.assertFalse(self.thumbs._should_yield())
        with self.thumbs.yield_warmup():
            self.assertTrue(self.thumbs._should_yield())
            self.assertFalse(self.thumbs.warmup_status()["paused"])
            self.assertTrue(self.thumbs.warmup_status()["yielding"])
            self.assertFalse(self.thumbs.is_fg_busy())
        self.assertFalse(self.thumbs._should_yield())

    def test_face_indexing_clustering_rename_and_merge(self) -> None:
        import numpy as np
        from app.faces import FaceEngine

        face_dir = os.path.join(self.lib_dir, "人物合影")
        os.makedirs(face_dir, exist_ok=True)
        p1 = os.path.join(face_dir, "personA_1.jpg")
        p2 = os.path.join(face_dir, "personA_2.jpg")
        p3 = os.path.join(face_dir, "personB_1.jpg")
        Image.new("RGB", (360, 360), color=(220, 40, 40)).save(p1, format="JPEG")
        Image.new("RGB", (360, 360), color=(215, 45, 45)).save(p2, format="JPEG")
        Image.new("RGB", (360, 360), color=(40, 60, 220)).save(p3, format="JPEG")

        self.scanner.scan(scope_path=face_dir)
        br = self.client.get(f"/api/browse?path={face_dir}").json()
        rows = br["media"]
        self.assertEqual(len(rows), 3)

        vec_a = np.zeros(512, dtype=np.float32)
        vec_a[0] = 1.0
        vec_b = np.zeros(512, dtype=np.float32)
        vec_b[1] = 1.0

        def _stub_detect(pil_img: Image.Image) -> list[dict]:
            arr = np.asarray(pil_img.resize((8, 8)), dtype=np.float32)
            r_mean = float(arr[:, :, 0].mean())
            v = vec_a if r_mean > 150.0 else vec_b
            return [{"bbox": [0.2, 0.2, 0.8, 0.8], "score": 0.96, "vec": v.tobytes()}]

        faces_eng = FaceEngine(
            self.db,
            self.thumbs,
            models_dir=os.path.join(self.data_dir, "models"),
            detect_and_embed_fn=_stub_detect,
        )
        scanned, found = faces_eng.index_media_rows(rows)
        self.assertEqual(scanned, 3)
        self.assertEqual(found, 3)
        cl = faces_eng.cluster_unassigned_faces()
        self.assertEqual(cl["people"], 2)

        app_f = create_app(
            db=self.db,
            scanner=self.scanner,
            thumbs=self.thumbs,
            ai=self.ai,
            faces=faces_eng,
            auto_scan=False,
        )
        with TestClient(app_f) as fc:
            ppl = fc.get("/api/people").json()["people"]
            self.assertEqual(len(ppl), 2)
            ppl.sort(key=lambda x: x["face_count"], reverse=True)
            p_major, p_minor = ppl[0], ppl[1]
            self.assertEqual(p_major["face_count"], 2)
            self.assertEqual(p_minor["face_count"], 1)

            ft = fc.get(p_major["cover_thumb"])
            self.assertEqual(ft.status_code, 200)
            self.assertEqual(ft.headers["content-type"], "image/webp")

            rn = fc.patch(f"/api/people/{p_major['id']}", json={"name": "张三"}).json()
            self.assertEqual(rn["person"]["name"], "张三")

            mg = fc.post(
                "/api/people/merge",
                json={"target_id": p_major["id"], "source_ids": [p_minor["id"]]},
            ).json()
            self.assertTrue(mg["ok"])
            self.assertEqual(mg["person"]["face_count"], 3)

            ppl_after = fc.get("/api/people").json()["people"]
            self.assertEqual(len(ppl_after), 1)
            self.assertEqual(ppl_after[0]["name"], "张三")

            mid_a = next(m["id"] for m in rows if m["name"] == "personA_1.jpg")
            mfaces = fc.get(f"/api/media/{mid_a}/faces").json()["faces"]
            self.assertEqual(len(mfaces), 1)
            self.assertEqual(mfaces[0]["person_name"], "张三")

            ai_st = fc.get("/api/ai/status").json()
            self.assertEqual(len(ai_st.get("files") or []), 3)
            self.assertIn("hf", ai_st["files"][0]["urls"])
            self.assertIn("modelscope", ai_st["files"][0]["urls"])
            self.assertEqual(fc.post("/api/ai/model/recheck").status_code, 200)

            f_st = fc.get("/api/faces/status").json()
            self.assertEqual(len(f_st.get("files") or []), 2)
            self.assertIn("hf", f_st["files"][0]["urls"])
            self.assertIn("hf-mirror", f_st["files"][0]["urls"])
            f_cfg = fc.patch("/api/faces/config", json={"mirror": "modelscope"}).json()
            self.assertEqual(f_cfg["config"]["mirror"], "modelscope")
            self.assertEqual(fc.post("/api/faces/model/recheck").status_code, 200)

    def test_auth_multi_user_permissions_and_isolation(self) -> None:
        self.scanner.scan()

        # Default single-user mode must keep auth disabled
        h0 = self.client.get("/api/health").json()
        self.assertFalse(h0["auth"]["enabled"])
        self.assertEqual(len(self.client.get("/api/libraries").json()["libraries"]), 2)

        with TestClient(self.app) as admin_c:
            # First-run setup creates admin and turns auth on
            su = admin_c.post(
                "/api/auth/setup",
                json={"username": "admin", "display_name": "管理员", "password": "secret123", "enable_auth": True},
            )
            self.assertEqual(su.status_code, 200)
            self.assertTrue(su.json()["enabled"])
            self.assertEqual(su.json()["user"]["role"], "admin")

            # Unauthenticated visitor gets minimal /api/health and 401 on protected APIs
            with TestClient(self.app) as anon_c:
                ah = anon_c.get("/api/health")
                self.assertEqual(ah.status_code, 200)
                self.assertNotIn("stats", ah.json())
                self.assertEqual(anon_c.get("/api/browse").status_code, 401)

            # Create read-only user restricted ONLY to lib1
            cu = admin_c.post(
                "/api/users",
                json={
                    "username": "alice",
                    "display_name": "Alice",
                    "password": "alicepass",
                    "role": "user",
                    "library_permissions": [{"library_id": self.lib1["id"], "can_write": False}],
                },
            )
            self.assertEqual(cu.status_code, 200)

            # Admin favorites a lib1 photo & creates a private album
            lib1_media = admin_c.get(f"/api/browse?path={os.path.join(self.lib_dir, '作者A', '01_套图')}").json()["media"]
            m_lib1 = lib1_media[0]
            lib2_media = admin_c.get(f"/api/browse?path={os.path.join(self.lib2_dir, '只读子册')}").json()["media"]
            m_lib2 = lib2_media[0]

            admin_c.post("/api/favorite/media", json={"id": m_lib1["id"], "favorite": True})
            admin_c.post("/api/albums", json={"name": "AdminPrivate", "media_ids": [m_lib1["id"]]})

            # Log in as Alice in a separate client cookie jar
            with TestClient(self.app) as alice_c:
                lg = alice_c.post("/api/auth/login", json={"username": "alice", "password": "alicepass"})
                self.assertEqual(lg.status_code, 200)

                # Library isolation: Alice sees lib1 only, blocked from lib2
                libs = alice_c.get("/api/libraries").json()["libraries"]
                self.assertEqual([l["id"] for l in libs], [self.lib1["id"]])
                self.assertEqual(alice_c.get(f"/api/browse?path={self.lib2_dir}").status_code, 403)
                self.assertEqual(alice_c.get(f"/api/raw/{m_lib2['id']}").status_code, 403)

                # Read-only permission on lib1: browse succeeds with writable=False, rename/trash/admin return 403
                b1 = alice_c.get(f"/api/browse?path={os.path.join(self.lib_dir, '作者A', '01_套图')}").json()
                self.assertFalse(b1["media"][0]["writable"])
                self.assertEqual(
                    alice_c.post("/api/media/rename", json={"id": m_lib1["id"], "new_name": "hacked.jpg"}).status_code,
                    403,
                )
                self.assertEqual(
                    alice_c.post("/api/trash/move", json={"media_ids": [m_lib1["id"]]}).status_code,
                    403,
                )
                self.assertEqual(alice_c.get("/api/users").status_code, 403)

                # Favorites & Private Albums isolation between users
                alice_favs = alice_c.get("/api/discover?mode=favorites").json()
                self.assertEqual(len(alice_favs["media"]), 0)
                alice_albums = alice_c.get("/api/albums").json()["albums"]
                self.assertEqual(len(alice_albums), 0)

            # Turn auth back off cleanly so subsequent tests remain isolated
            off = admin_c.patch("/api/auth/settings", json={"enabled": False})
            self.assertEqual(off.status_code, 200)
            self.assertFalse(off.json()["enabled"])

    def test_scan_modes_ignore_rules_and_watcher_api(self) -> None:
        self.scanner.scan("", mode="deep")
        with TestClient(self.app) as tc:
            # 1. Fast & deep scan API endpoints
            r_fast = tc.post("/api/scan", json={"path": "", "mode": "fast"}).json()
            self.assertTrue(r_fast["completed"])
            self.assertEqual(r_fast["scan"]["mode"], "fast")

            r_deep = tc.post("/api/scan", json={"path": "", "mode": "deep"}).json()
            self.assertTrue(r_deep["completed"])
            self.assertEqual(r_deep["scan"]["mode"], "deep")

            # 2. Library ignore_patterns persisted & exposed
            patch_lib = tc.patch(
                f"/api/libraries/{self.lib1['id']}",
                json={"ignore_patterns": "temp_cache, *.tmp"},
            ).json()
            self.assertEqual(patch_lib["library"]["ignore_count"], 2)
            self.assertIn("temp_cache", patch_lib["library"]["ignore_patterns"])

            # 3. Watcher status & config API
            wst = tc.get("/api/watcher/status").json()
            self.assertIn("supported", wst)
            wcfg = tc.patch("/api/watcher/config", json={"debounce_sec": 5, "enabled": False}).json()
            self.assertEqual(wcfg["debounce_sec"], 5.0)
            self.assertFalse(wcfg["enabled"])

            # 4. Schedule daily_scan_mode & auto_meta persistence
            sched = tc.patch(
                "/api/tasks/schedule",
                json={"daily_scan_mode": "fast", "auto_meta": False},
            ).json()["schedule"]
            self.assertEqual(sched["daily_scan_mode"], "fast")
            self.assertFalse(sched["auto_meta"])

    def test_batch_thumb_streaming_hot_cold_and_rbac(self) -> None:
        import struct

        self.scanner.scan("")
        set_a = os.path.join(self.lib_dir, "作者A", "01_套图")
        ro_sub = os.path.join(self.lib2_dir, "只读子册")
        b = self.client.get(f"/api/browse?path={set_a}&sort=name&order=asc").json()
        m1, m2, m3 = b["media"][0], b["media"][1], b["media"][2]
        ro_m = self.client.get(f"/api/browse?path={ro_sub}").json()["media"][0]

        for m_item in (m1, m2, m3):
            row = self.db.get_media_by_id(m_item["id"])
            if row:
                self.thumbs.invalidate_media_cache(row)

        def _parse_stream(raw: bytes) -> list[tuple[int, int, int, bytes]]:
            self.assertTrue(raw.startswith(b"FTHB\x01\x00\x00\x00"))
            pos = 8
            frames: list[tuple[int, int, int, bytes]] = []
            while pos < len(raw):
                self.assertLessEqual(pos + 12, len(raw))
                mid, status, cache_hit, _resv, plen = struct.unpack(">IBBHI", raw[pos:pos + 12])
                pos += 12
                self.assertLessEqual(pos + plen, len(raw))
                payload = raw[pos:pos + plen]
                pos += plen
                frames.append((mid, status, cache_hit, payload))
            self.assertEqual(pos, len(raw))
            return frames

        # 1. Cold miss + dedup + invalid ID
        res1 = self.client.post(
            "/api/thumbs/batch",
            json={"ids": [m1["id"], m2["id"], m1["id"], 999999], "size": "sm"},
        )
        self.assertEqual(res1.status_code, 200)
        self.assertTrue(res1.headers["content-type"].startswith("application/x-folio-thumbs-v1"))
        f1 = _parse_stream(res1.content)
        self.assertEqual([x[0] for x in f1].count(m1["id"]), 1)
        by_id1 = {mid: (st, hit, pl) for mid, st, hit, pl in f1}
        self.assertEqual(by_id1[999999][0], 2)
        self.assertEqual(by_id1[999999][2], b"")
        self.assertEqual(by_id1[m1["id"]][0], 0)
        self.assertEqual(by_id1[m1["id"]][1], 0)
        self.assertEqual(by_id1[m1["id"]][2][:4], b"RIFF")
        self.assertEqual(by_id1[m2["id"]][0], 0)
        self.assertEqual(by_id1[m2["id"]][1], 0)

        # 2. Mixed hot (m1) + cold (m3): hot frame must stream BEFORE cold frame
        res2 = self.client.post(
            "/api/thumbs/batch",
            json={"ids": [m3["id"], m1["id"]], "size": "sm"},
        )
        self.assertEqual(res2.status_code, 200)
        f2 = _parse_stream(res2.content)
        self.assertEqual(len(f2), 2)
        self.assertEqual(f2[0][0], m1["id"])
        self.assertEqual(f2[0][1], 0)
        self.assertEqual(f2[0][2], 1)  # hot cache hit
        self.assertEqual(f2[1][0], m3["id"])
        self.assertEqual(f2[1][1], 0)
        self.assertEqual(f2[1][2], 0)  # cold generated

        # 3. Max batch cap (<= 64)
        many_ids = [m1["id"]] + list(range(10000, 10090))
        res_cap = self.client.post("/api/thumbs/batch", json={"ids": many_ids, "size": "sm"})
        self.assertEqual(res_cap.status_code, 200)
        f_cap = _parse_stream(res_cap.content)
        self.assertEqual(len(f_cap), 64)

        # 4. Multi-user RBAC isolation: unauthorized media_id emits status=2 broken frame
        with TestClient(self.app) as admin_c:
            st = admin_c.post(
                "/api/auth/setup",
                json={"username": "admin", "password": "secret123", "display_name": "Admin"},
            )
            self.assertEqual(st.status_code, 200)
            u_res = admin_c.post(
                "/api/users",
                json={
                    "username": "alice_batch",
                    "password": "user1234",
                    "role": "user",
                    "library_permissions": [{"library_id": self.lib1["id"], "can_write": False}],
                },
            )
            self.assertEqual(u_res.status_code, 200)
            try:
                with TestClient(self.app) as alice_c:
                    self.assertEqual(
                        alice_c.post("/api/auth/login", json={"username": "alice_batch", "password": "user1234"}).status_code,
                        200,
                    )
                    rbac_res = alice_c.post(
                        "/api/thumbs/batch",
                        json={"ids": [m1["id"], ro_m["id"]], "size": "sm"},
                    )
                    self.assertEqual(rbac_res.status_code, 200)
                    f_rbac = {mid: (st_v, hit, pl) for mid, st_v, hit, pl in _parse_stream(rbac_res.content)}
                    self.assertEqual(f_rbac[m1["id"]][0], 0)
                    self.assertGreater(len(f_rbac[m1["id"]][2]), 100)
                    self.assertEqual(f_rbac[ro_m["id"]][0], 2)
                    self.assertEqual(f_rbac[ro_m["id"]][2], b"")
            finally:
                admin_c.patch("/api/auth/settings", json={"enabled": False})

    def test_cross_level_folder_navigation(self) -> None:
        nav_lib_dir = os.path.join(self.vol_root, "CrossNav")
        artist = os.path.join(nav_lib_dir, "Artist")
        a_inner = os.path.join(artist, "A_Wrapper", "A_Inner")
        b_p1 = os.path.join(artist, "B_Wrapper", "B_Mid", "B_Part1")
        b_p2 = os.path.join(artist, "B_Wrapper", "B_Mid", "B_Part2")
        c_inner = os.path.join(artist, "C_Wrapper", "C_Inner")
        d_direct = os.path.join(artist, "D_Direct")
        e_empty = os.path.join(artist, "E_Empty")
        f_inner = os.path.join(artist, "F_Wrapper", "F_Inner")

        for d in (a_inner, b_p1, b_p2, c_inner, d_direct, e_empty, f_inner):
            os.makedirs(d, exist_ok=True)
        for d in (a_inner, b_p1, b_p2, c_inner, d_direct, f_inner):
            Image.new("RGB", (320, 240), (120, 160, 200)).save(os.path.join(d, "pic.jpg"), format="JPEG")

        nav_lib = self.db.add_library(nav_lib_dir, name="跨级测试库", writable=True)
        self.scanner.scan(nav_lib["root_path"])

        ordered = [a_inner, b_p1, b_p2, c_inner, d_direct, f_inner]
        res_by_path = {
            p: self.client.get(f"/api/browse?path={p}&sort=name&order=asc").json()
            for p in ordered
        }

        # Verify forward chain & skipped empty directory E_Empty & library boundary at F_Inner
        for i, p in enumerate(ordered):
            sib = res_by_path[p]["siblings"]
            if i == 0:
                self.assertIsNone(sib["prev"])
                self.assertFalse(sib["prev_cross_level"])
            else:
                self.assertIsNotNone(sib["prev"], f"expected prev for {p}")
                self.assertEqual(os.path.realpath(sib["prev"]["path"]), os.path.realpath(ordered[i - 1]))
                expect_cross_prev = not (p == b_p2)
                self.assertEqual(sib["prev_cross_level"], expect_cross_prev)

            if i == len(ordered) - 1:
                self.assertIsNone(sib["next"])
                self.assertFalse(sib["next_cross_level"])
            else:
                self.assertIsNotNone(sib["next"], f"expected next for {p}")
                self.assertEqual(os.path.realpath(sib["next"]["path"]), os.path.realpath(ordered[i + 1]))
                expect_cross_next = not (p == b_p1)
                self.assertEqual(sib["next_cross_level"], expect_cross_next)

    def test_video_hot_slice_ram_cache_and_range_streaming(self) -> None:
        from app.thumbs import locate_mp4_moov_box

        vid_dir = os.path.join(self.lib_dir, "视频测试")
        os.makedirs(vid_dir, exist_ok=True)
        mp4_path = os.path.join(vid_dir, "tail_moov.mp4")
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                mp4_path,
            ],
            check=True,
            capture_output=True,
            timeout=20,
        )

        self.scanner.scan(vid_dir)
        br = self.client.get(f"/api/browse?path={vid_dir}").json()
        vitem = next(m for m in br["media"] if m["name"] == "tail_moov.mp4")
        vrow = self.db.get_media_by_id(vitem["id"])
        self.assertIsNotNone(vrow)

        moov_loc = locate_mp4_moov_box(mp4_path)
        self.assertIsNotNone(moov_loc)
        moov_off, moov_sz = moov_loc
        self.assertGreater(moov_off, 0)
        self.assertGreater(moov_sz, 8)

        # Prefetch API accepts video IDs too
        pf = self.client.post("/api/thumb/prefetch", json={"media_ids": [vitem["id"]], "mode": "auto"})
        self.assertEqual(pf.status_code, 200)

        # Deterministic warm into RAM LRU and verify exact 206 Range hits
        self.assertTrue(self.thumbs.prefetch_video_hot_slices(vrow))
        with open(mp4_path, "rb") as f:
            raw_bytes = f.read()

        r_head = self.client.get(f"/api/raw/{vitem['id']}", headers={"Range": "bytes=0-1023"})
        self.assertEqual(r_head.status_code, 206)
        self.assertEqual(r_head.headers.get("x-folio-cache"), "ram-vslice")
        self.assertEqual(r_head.content, raw_bytes[:1024])

        r_moov = self.client.get(
            f"/api/raw/{vitem['id']}",
            headers={"Range": f"bytes={moov_off}-{moov_off + moov_sz - 1}"},
        )
        self.assertEqual(r_moov.status_code, 206)
        self.assertEqual(r_moov.headers.get("x-folio-cache"), "ram-vslice")
        self.assertEqual(r_moov.content, raw_bytes[moov_off:moov_off + moov_sz])

        r_open = self.client.get(f"/api/raw/{vitem['id']}", headers={"Range": "bytes=0-"})
        self.assertEqual(r_open.status_code, 206)
        self.assertEqual(r_open.content, raw_bytes)

    def test_transcode_remux_fast_path_and_encode_fallback(self) -> None:
        vid_dir = os.path.join(self.lib_dir, "封装转码")
        os.makedirs(vid_dir, exist_ok=True)
        mkv_path = os.path.join(vid_dir, "clip_h264.mkv")
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=520:duration=1.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                mkv_path,
            ],
            check=True,
            capture_output=True,
            timeout=20,
        )

        self.scanner.scan(vid_dir)
        br = self.client.get(f"/api/browse?path={vid_dir}").json()
        mkv_item = next(m for m in br["media"] if m["name"] == "clip_h264.mkv")
        self.assertTrue(mkv_item["prefer_transcode"])

        res_remux = self.client.get(f"/api/transcode/{mkv_item['id']}")
        self.assertEqual(res_remux.status_code, 200)
        self.assertEqual(res_remux.headers.get("x-folio-transcode"), "remux")
        self.assertIn(b"ftyp", res_remux.content[:32])

        res_enc = self.client.get(f"/api/transcode/{mkv_item['id']}?mode=encode")
        self.assertEqual(res_enc.status_code, 200)
        self.assertEqual(res_enc.headers.get("x-folio-transcode"), "encode")
        self.assertIn(b"ftyp", res_enc.content[:32])


if __name__ == "__main__":
    unittest.main()
