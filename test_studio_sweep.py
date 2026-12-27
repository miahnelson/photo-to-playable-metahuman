"""Exercise the complete sweep packager with procedural frames, without UE."""
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import studio_sweep
from scripts.ue import mhp_sweep
from reference_views import read, save


class SweepTests(unittest.TestCase):
    def test_suit_modes_and_board(self):
        clay = mhp_sweep.clay_views(10)
        self.assertEqual([a for _,_,a,_ in clay],sorted(set(range(0,181,10)) | {135}))
        self.assertIn(("clay_body_040","body",40,0),mhp_sweep.clay_views(None))
        cfg = dict(snapshot=dict(studio=True, sweep_step_deg=10), conform=dict(match_silhouette=True),
                   play=dict(measuring_suit=True), input=dict(height_cm=161.))
        self.assertTrue(mhp_sweep.inspect_suit(cfg))
        cfg["play"].clear()
        with self.assertRaises(ValueError):
            mhp_sweep.inspect_suit(cfg)
        cfg["snapshot"]["inspect_suit"] = False
        self.assertFalse(mhp_sweep.inspect_suit(cfg))
        with self.assertRaises(ValueError):
            studio_sweep.suit_board(self.work)
        for n,(name, mode, angle, _) in enumerate(mhp_sweep.inspections()):
            self.meta["views"].append(name)
            save(self.shots/(name+".png"), np.full((720,1280,3),30+n,np.uint8))
        (self.shots/"capture.json").write_text(json.dumps(self.meta))
        board = read(studio_sweep.suit_board(self.work))
        for i in range(9):
            self.assertEqual(board[200+i//3*791,200+i%3*517,0],30+i)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.shots = self.work/"shots"
        self.shots.mkdir()
        self.meta = dict(studio=True, profile="left", sweep_step_deg=10, views=[], sweep=[])
        for n, (angle, name) in enumerate(mhp_sweep.frames(10)):
            path = self.shots/f"{name}.png"
            image = np.full((144, 256, 3), 126, np.uint8)
            image[8:136, 90+n:155+n] = [83, 52, 37]
            save(path, image)
            self.meta["views"].append(name)
            self.meta["sweep"].append(dict(angle_deg=angle, view=name,
                                            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        self.write_manifest()

    def write_manifest(self):
        (self.shots/"capture.json").write_text(json.dumps(self.meta), encoding="utf-8")

    def test_capture_selection(self):
        face = ("face_front", "face", 0, 34)
        plan = mhp_sweep.views([face, ("body_side", "body", 90, 0)], 10)
        self.assertEqual(plan[0], face)
        self.assertEqual([view[2] for view in plan[1:]], list(range(0, 181, 10)))
        self.assertEqual([plan[i][0] for i in (1, 10, 19)], ["body_front", "body_side", "body_back"])
        self.assertEqual(mhp_sweep.views([face], 10), plan)
        for invalid in (True, 0, -1, 8, 11., 180):
            with self.assertRaisesRegex(ValueError, "divisor"):
                mhp_sweep.frames(invalid)

    def test_incomplete_and_stale_capture(self):
        self.meta["sweep"].pop()
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            studio_sweep.run(self.work)
        self.meta.pop("sweep")
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "latest"):
            studio_sweep.run(self.work)

    def test_replaced_frame(self):
        (self.shots/"body_030.png").write_bytes((self.shots/"body_040.png").read_bytes())
        with self.assertRaisesRegex(ValueError, "changed"):
            studio_sweep.run(self.work)
        self.assertFalse((self.work/"studio_sweep.html").exists())

    def test_clay_turn_is_separate_and_verified(self):
        self.meta["clay_sweep"] = []
        for entry in self.meta["sweep"]:
            name = "clay_" + entry["view"]
            path = self.shots/(name+".png")
            save(path, 255-read(self.shots/(entry["view"]+".png")))
            self.meta["views"].append(name)
            self.meta["clay_sweep"].append(dict(entry, view=name,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        self.write_manifest()
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            studio_sweep.run(self.work)
        self.assertFalse((self.work/"studio_sweep.html").exists())
        save(path, 255-read(self.shots/"body_back.png"))
        report = studio_sweep.run(self.work)
        clay = report["clay"]
        self.assertEqual(clay["frame_count"], 19)
        self.assertEqual(Path(clay["video"]).stem, "clay_turn")
        self.assertNotEqual(Path(clay["video"]).read_bytes(),Path(report["video"]).read_bytes())
        page = Path(clay["html"]).read_text(encoding="utf-8")
        self.assertIn(base64.b64encode(path.read_bytes()).decode(), page)

    def test_package_and_frame_order(self):
        report = studio_sweep.run(self.work)
        self.assertEqual(report["frame_count"], 19)
        text = Path(report["html"]).read_text(encoding="utf-8")
        self.assertIn("Left profile", text)
        self.assertIn('max="18"', text)
        self.assertNotIn("https://", text)
        embedded = json.loads(text.split("const frames=")[1].split(", step=")[0])
        self.assertEqual(len(embedded), 19)
        for i, entry in enumerate(self.meta["sweep"]):
            self.assertEqual(hashlib.sha256(base64.b64decode(embedded[i])).hexdigest(), entry["sha256"])
        self.assertGreater(read(report["contact"]).shape[0], 1200)
        if report["video"].endswith(".mp4"):
            video = cv2.VideoCapture(report["video"])
            try:
                self.assertTrue(video.isOpened())
                self.assertEqual(video.get(cv2.CAP_PROP_FRAME_COUNT), 144)
                self.assertAlmostEqual(video.get(cv2.CAP_PROP_FPS), 24.)
                for frame, column in [(0, 90), (36, 99), (72, 108), (108, 99)]:
                    video.set(cv2.CAP_PROP_POS_FRAMES, frame)
                    valid, pixels = video.read()
                    self.assertTrue(valid)
                    self.assertAlmostEqual(np.flatnonzero(pixels[45, :, 2] < 75)[0], column, delta=1)
            finally:
                video.release()
        else:
            self.assertTrue(Path(report["video"]).is_file())

    def test_webp_alternative(self):
        try:
            from PIL import Image, features
        except ImportError:
            self.skipTest("Pillow unavailable")
        if not features.check("webp"):
            self.skipTest("WebP unavailable")
        with patch("review_video.encoder", side_effect=ValueError("No local codec")):
            report = studio_sweep.run(self.work)
        with Image.open(report["video"]) as movie:
            self.assertEqual(movie.n_frames, 36)
            self.assertEqual(movie.size, (256, 144))
