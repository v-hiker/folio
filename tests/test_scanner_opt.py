import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("FOLIO_DATA_DIR", tempfile.mkdtemp(prefix="folio_scan_opt_import_"))

from PIL import Image

from app import config
from app.db import FolioDB
from app.scanner import Scanner
from app.tasks import TaskManager
from app.thumbs import ThumbEngine
from app.watcher import DirWatcher


def _make_jpg(path: str, color: tuple[int, int, int] = (120, 140, 160), exif_gps: bool = False) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", (120, 90), color=color)
    if exif_gps:
        ex = im.getexif()
        ex[0x8825] = {1: "N", 2: (39.0, 54.0, 15.12), 3: "E", 4: (116.0, 24.0, 26.64)}
        im.save(path, format="JPEG", exif=ex.tobytes())
    else:
        im.save(path, format="JPEG")


def _make_motion_jpg(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    jpg_buf = io.BytesIO()
    Image.new("RGB", (120, 90), color=(90, 140, 200)).save(jpg_buf, format="JPEG")
    jpg_raw = jpg_buf.getvalue()
    ftyp = (20).to_bytes(4, "big") + b"ftypisom\x00\x00\x02\x00isom"
    moov = (16).to_bytes(4, "big") + b"moov" + b"\x00" * 8
    mp4_bytes = ftyp + moov + b"\x00" * 1600
    xmp_xml = (
        b"http://ns.adobe.com/xap/1.0/\x00"
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description GCamera:MotionPhoto="1">'
        b"<Container:Directory><rdf:Seq><rdf:li>"
        b'<Container:Item Item:Mime="video/mp4" Item:Semantic="MotionPhoto" '
        + f'Item:Length="{len(mp4_bytes)}"/>'.encode("ascii")
        + b"</rdf:li></rdf:Seq></Container:Directory>"
        b"</rdf:Description></rdf:RDF></x:xmpmeta>"
    )
    app1 = b"\xff\xe1" + (len(xmp_xml) + 2).to_bytes(2, "big") + xmp_xml
    with open(path, "wb") as f:
        f.write(jpg_raw[:2] + app1 + jpg_raw[2:] + mp4_bytes)


class ScannerOptimizationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="folio_scan_opt_")
        self.vol1 = os.path.realpath(os.path.join(self.tmp, "vol1"))
        self.vol2 = os.path.realpath(os.path.join(self.tmp, "vol2"))
        self.lib1_dir = os.path.join(self.vol1, "Pic1")
        self.lib2_dir = os.path.join(self.vol2, "Pic2")
        self.data_dir = os.path.join(self.tmp, "data")
        for d in (self.lib1_dir, self.lib2_dir, self.data_dir):
            os.makedirs(d, exist_ok=True)

        self._orig_roots = list(config.ALLOWED_ROOTS)
        config.ALLOWED_ROOTS = [self.vol1, self.vol2]

        self.db = FolioDB(os.path.join(self.data_dir, "folio.db"), seed_default_library=False)
        self.lib1 = self.db.add_library(self.lib1_dir, name="Lib1", writable=True)
        self.scanner = Scanner(self.db)
        self.thumbs = ThumbEngine(
            self.db,
            thumbs_dir=os.path.join(self.data_dir, "thumbs"),
            previews_dir=os.path.join(self.data_dir, "previews"),
            allowed_roots=[self.vol1, self.vol2],
        )
        self.tasks = TaskManager(self.db, self.scanner, self.thumbs)

    def tearDown(self) -> None:
        self.tasks.shutdown()
        self.thumbs.shutdown()
        self.db.close_all()
        config.ALLOWED_ROOTS = self._orig_roots
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _age_dir_tree(self, root: str, ts: float) -> None:
        for cur, dirs, _ in os.walk(root, topdown=False):
            for d in dirs:
                try:
                    os.utime(os.path.join(cur, d), (ts, ts))
                except OSError:
                    pass
            try:
                os.utime(cur, (ts, ts))
            except OSError:
                pass

    def test_fast_mode_skips_unchanged_dirs_and_detects_nested_and_deep_changes(self) -> None:
        d_a = os.path.join(self.lib1_dir, "AlbumA")
        d_b = os.path.join(self.lib1_dir, "AlbumB", "Nested")
        _make_jpg(os.path.join(d_a, "a1.jpg"))
        _make_jpg(os.path.join(d_a, "a2.jpg"))
        _make_jpg(os.path.join(d_b, "b1.jpg"))

        old_ts = time.time() - 120.0
        self._age_dir_tree(self.lib1_dir, old_ts)

        r1 = self.scanner.scan("", mode="fast")
        self.assertEqual(r1["files_scanned"], 3)
        self.assertEqual(r1["files_written"], 3)
        self.assertEqual(r1["dirs_skipped"], 0)

        # Second fast scan must skip all unchanged directories without calling os.scandir on them
        scandir_calls: list[str] = []
        orig_scandir = os.scandir

        def _tracking_scandir(path="."):
            scandir_calls.append(os.path.realpath(str(path)))
            return orig_scandir(path)

        with mock.patch("app.scanner.os.scandir", side_effect=_tracking_scandir):
            r2 = self.scanner.scan("", mode="fast")

        self.assertEqual(r2["files_scanned"], 3)
        self.assertEqual(r2["files_unchanged"], 3)
        self.assertEqual(r2["files_written"], 0)
        self.assertGreaterEqual(r2["dirs_skipped"], 4)
        self.assertEqual(scandir_calls, [])

        # Add a file inside deep nested directory (d_b updates mtime, AlbumA stays untouched)
        _make_jpg(os.path.join(d_b, "b2.jpg"))
        os.utime(d_b, (time.time() - 30.0, time.time() - 30.0))

        scandir_calls.clear()
        with mock.patch("app.scanner.os.scandir", side_effect=_tracking_scandir):
            r3 = self.scanner.scan("", mode="fast")

        self.assertEqual(r3["files_scanned"], 4)
        self.assertEqual(r3["files_written"], 1)
        self.assertEqual(len(r3["new_media_ids"]), 1)
        self.assertNotIn(os.path.realpath(d_a), scandir_calls)
        self.assertIn(os.path.realpath(d_b), scandir_calls)

        # Delete a file in d_b
        os.unlink(os.path.join(d_b, "b1.jpg"))
        os.utime(d_b, (time.time() - 20.0, time.time() - 20.0))
        r4 = self.scanner.scan("", mode="fast")
        self.assertEqual(r4["files_deleted"], 1)
        self.assertEqual(self.db.get_directory(self.lib1_dir)["total_images"], 3)

        # In-place file overwrite WITHOUT changing directory mtime -> fast skips, deep catches!
        a1_path = os.path.join(d_a, "a1.jpg")
        saved_dir_stat = os.stat(d_a)
        with open(a1_path, "ab") as f:
            f.write(b"\x00\x00EXTRA")
        os.utime(d_a, ns=(saved_dir_stat.st_atime_ns, saved_dir_stat.st_mtime_ns))

        r5_fast = self.scanner.scan("", mode="fast")
        self.assertEqual(r5_fast["new_files"], 0)

        r5_deep = self.scanner.scan("", mode="deep")
        self.assertEqual(r5_deep["new_files"], 1)
        self.assertEqual(r5_deep["files_written"], 1)

    def test_zero_write_amplification_and_latest_mtime_preserved(self) -> None:
        d_m = os.path.join(self.lib1_dir, "MtimeDir")
        p1 = os.path.join(d_m, "img1.jpg")
        _make_jpg(p1)
        media_ts = 1700000000.0
        fut_dir_ts = 1796000000.0
        os.utime(p1, (media_ts, media_ts))
        os.utime(d_m, (fut_dir_ts, fut_dir_ts))
        os.utime(self.lib1_dir, (time.time() - 120.0, time.time() - 120.0))

        self.scanner.scan("", mode="deep")
        drow = self.db.get_directory(d_m)
        self.assertIsNotNone(drow)
        self.assertAlmostEqual(float(drow["latest_mtime"]), media_ts, delta=2.0)

        r_deep2 = self.scanner.scan("", mode="deep")
        self.assertEqual(r_deep2["files_written"], 0)
        self.assertEqual(r_deep2["files_unchanged"], 1)

    def test_apple_live_photo_negative_cache(self) -> None:
        pair_dir = os.path.join(self.lib1_dir, "LiveNeg")
        _make_jpg(os.path.join(pair_dir, "clip.jpg"))
        # Plain dummy mp4 without Apple QuickTime metadata and too short/small/invalid for live photo
        with open(os.path.join(pair_dir, "clip.mp4"), "wb") as f:
            f.write(b"NOT_A_VALID_MOV_HEADER" * 20)

        r1 = self.scanner.scan(pair_dir, mode="deep")
        self.assertEqual(r1["files_scanned"], 2)

        with mock.patch("app.scanner.is_apple_live_mov", side_effect=AssertionError("should use negative cache")) as m_live:
            r2 = self.scanner.scan(pair_dir, mode="deep")
        m_live.assert_not_called()
        self.assertEqual(r2["files_unchanged"], 2)
        self.assertEqual(r2["files_written"], 0)

    def test_deferred_heavy_probes_and_meta_index(self) -> None:
        meta_dir = os.path.join(self.lib1_dir, "MetaBatch")
        gps_jpg = os.path.join(meta_dir, "beijing.jpg")
        mot_jpg = os.path.join(meta_dir, "mvimg.jpg")
        _make_jpg(gps_jpg, exif_gps=True)
        _make_motion_jpg(mot_jpg)

        res = self.scanner.scan("", mode="deep", defer_heavy_probes=True)
        self.assertEqual(len(res["deferred_probe_ids"]), 2)

        # Should not have run GPS or Motion Photo detection yet
        items = self.db.get_meta_unchecked_media(media_ids=res["deferred_probe_ids"])
        self.assertEqual(len(items), 2)

        job = self.db.create_task_job("meta_index", "Test Meta", scope_path="", total=2, status="running")
        self.tasks._exec_meta_index(int(job["id"]), "", res["deferred_probe_ids"])

        items_after = self.db.get_meta_unchecked_media(media_ids=res["deferred_probe_ids"])
        self.assertEqual(items_after, [])

        all_m = {m["name"]: m for m in self.db.list_media(meta_dir)[0]}
        self.assertEqual(all_m["beijing.jpg"]["location_name"], "中国 · 北京")
        self.assertEqual(all_m["mvimg.jpg"]["live_type"], "motion")

    def test_ignore_patterns_and_folioignore_pruning(self) -> None:
        keep_dir = os.path.join(self.lib1_dir, "Keep")
        skip_dir = os.path.join(self.lib1_dir, "BuildCache")
        local_skip_dir = os.path.join(keep_dir, "RawTemp")
        _make_jpg(os.path.join(keep_dir, "ok.jpg"))
        _make_jpg(os.path.join(keep_dir, "skip_me.jpg"))
        _make_jpg(os.path.join(skip_dir, "cached.jpg"))
        _make_jpg(os.path.join(local_skip_dir, "tmp.jpg"))
        with open(os.path.join(keep_dir, ".folioignore"), "w", encoding="utf-8") as f:
            f.write("# comment\nRawTemp\nskip_*.jpg\n")

        self._age_dir_tree(self.lib1_dir, time.time() - 120.0)
        # First scan without library ignore_patterns: BuildCache gets indexed, RawTemp & skip_me.jpg ignored by .folioignore
        r1 = self.scanner.scan("", mode="fast")
        self.assertEqual(r1["files_scanned"], 2)
        self.assertIsNotNone(self.db.get_directory(skip_dir))

        # Now add BuildCache to library ignore_patterns; next fast scan auto-switches to deep and prunes BuildCache!
        self.db.update_library(int(self.lib1["id"]), ignore_patterns="BuildCache")
        r2 = self.scanner.scan("", mode="fast")
        self.assertIsNone(self.db.get_directory(skip_dir))
        self.assertEqual(self.db.get_directory(self.lib1_dir)["total_images"], 1)
        self.assertEqual(r2["files_scanned"], 1)

    def test_multi_volume_parallel_and_io_yield(self) -> None:
        self.db.add_library(self.lib2_dir, name="Lib2", writable=True)
        _make_jpg(os.path.join(self.lib1_dir, "v1", "p1.jpg"))
        _make_jpg(os.path.join(self.lib2_dir, "v2", "p2.jpg"))

        r = self.scanner.scan("", mode="deep")
        self.assertEqual(r["files_scanned"], 2)
        self.assertEqual(self.db.get_stats()["total_images"], 2)

        # Verify worker pauses when _scan_active is True and resumes once cleared
        self.tasks._scan_active = True
        j = self.db.create_task_job("thumb_sm", "PauseCheck", status="running")
        jid = int(j["id"])
        resumed = []

        def _waiter():
            resumed.append(self.tasks._wait_if_paused_or_fg(jid))

        import threading
        t = threading.Thread(target=_waiter, daemon=True)
        t.start()
        time.sleep(0.1)
        self.assertEqual(resumed, [])
        self.tasks._scan_active = False
        t.join(timeout=2.0)
        self.assertEqual(resumed, [True])

    def test_watcher_filtering_debounce_burst_and_linux_inotify(self) -> None:
        w_dir = os.path.join(self.lib1_dir, "WatchBox")
        _make_jpg(os.path.join(w_dir, "init.jpg"))
        self.scanner.scan("", mode="fast")

        self.db.update_library(int(self.lib1["id"]), ignore_patterns="IgnoredSub")
        watcher = DirWatcher(self.db, self.tasks)
        watcher.update_config({"enabled": True, "debounce_sec": 1.0})

        # Non-media, dotfile, and ignored events are rejected
        self.assertFalse(watcher.notify_event(w_dir, "notes.txt", is_dir=False))
        self.assertFalse(watcher.notify_event(w_dir, ".hidden.jpg", is_dir=False))
        self.assertFalse(watcher.notify_event(w_dir, "IgnoredSub", is_dir=True))

        # Media event is queued and debounced
        new_fp = os.path.join(w_dir, "added_via_evt.jpg")
        _make_jpg(new_fp)
        t0 = 1000.0
        self.assertTrue(watcher.notify_event(w_dir, "added_via_evt.jpg", is_dir=False, now_ts=t0))
        self.assertEqual(watcher.flush_ready(now_ts=t0 + 0.3), 0)  # still within debounce
        self.assertEqual(watcher.flush_ready(now_ts=t0 + 1.2), 1)
        names = [m["name"] for m in self.db.list_media(w_dir)[0]]
        self.assertIn("added_via_evt.jpg", names)

        # >50 dirs burst collapses into single library scan
        with mock.patch.object(self.tasks, "run_watcher_scan", return_value={"busy": False, "started": True}) as m_ws:
            for i in range(60):
                d_i = os.path.join(self.lib1_dir, f"Burst_{i}")
                watcher.notify_event(d_i, f"p_{i}.jpg", is_dir=False, now_ts=2000.0)
            triggered = watcher.flush_ready(now_ts=2002.0)
        self.assertEqual(triggered, 1)
        m_ws.assert_called_once_with(config.norm_abs_path(self.lib1_dir), mode="fast")

        # Real Linux kernel inotify test inside Docker / Linux host
        if sys.platform.startswith("linux"):
            real_watcher = DirWatcher(self.db, self.tasks)
            real_watcher.update_config({"enabled": True, "debounce_sec": 1.0})
            real_watcher.start()
            try:
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    st = real_watcher.status()
                    if st["running"] and st["watches_count"] >= 2:
                        break
                    time.sleep(0.05)
                st = real_watcher.status()
                self.assertTrue(st["running"])
                self.assertGreaterEqual(st["watches_count"], 2)

                live_dir = os.path.join(w_dir, "InotifySub")
                os.makedirs(live_dir, exist_ok=True)
                time.sleep(0.2)
                _make_jpg(os.path.join(live_dir, "auto_caught.jpg"))

                found = False
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    ms = self.db.list_media(live_dir)[0]
                    if any(m["name"] == "auto_caught.jpg" for m in ms):
                        found = True
                        break
                    time.sleep(0.15)
                self.assertTrue(found, f"Linux inotify failed to auto-index file; status={real_watcher.status()}")
            finally:
                real_watcher.stop()


if __name__ == "__main__":
    unittest.main()
