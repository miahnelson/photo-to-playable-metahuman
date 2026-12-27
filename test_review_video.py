"""Offline checks for capture indexing, motion evidence and the local FFmpeg encoder."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

import review_video as video
from reference_views import save


class VideoTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.poses = [dict(frame=i, foot_l=[5.,6.,float(i)]) for i in range(6)]
        for i in range(6):
            image = np.full((100,200,3), [12,21,35], dtype=np.uint8)
            image[25:75, 10+25*i:25+25*i] = [200,235,255]
            save(self.folder/f"frame_{i:04}.png", image)
        self.log = self.folder/"poses.json"
        self.log.write_text(json.dumps(self.poses))

    def test_no_motion(self):
        for p in self.poses:
            p["foot_l"][2] = 50.
        self.log.write_text(json.dumps(self.poses))
        with self.assertRaisesRegex(ValueError, "No measurable jog"):
            video.encode(self.folder, None)

    def test_incomplete(self):
        self.poses[2]["frame"] = 7
        self.log.write_text(json.dumps(self.poses))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            video.encode(self.folder, None)

    def test_camera_only_requires_travel_and_separate_filename(self):
        for row in self.poses:
            row.update(yaw=row["frame"] * 5, foot_l=[0, 0, 4])
        self.log.write_text(json.dumps(self.poses))
        with self.assertRaisesRegex(ValueError, "camera travel"):
            video.encode(self.folder, None, orbit=True)
        try:
            encoder = video.encoder()
        except ValueError as exc:
            self.skipTest(str(exc))
        for row in self.poses:
            row["yaw"] *= 3
        self.log.write_text(json.dumps(self.poses))
        path = video.encode(self.folder, encoder, orbit=True)
        self.assertEqual(path.name, "orbit.mp4")
        self.assertTrue(path.is_file())
        self.assertFalse((self.folder/"jog.mp4").exists())

    def test_looped_video(self):
        try:
            encoder = video.encoder()
        except ValueError as exc:
            self.skipTest(str(exc))
        path = video.encode(self.folder, encoder)
        capture = cv2.VideoCapture(str(path))
        try:
            self.assertTrue(capture.isOpened())
            self.assertAlmostEqual(capture.get(cv2.CAP_PROP_FPS), 24.)
            self.assertEqual(capture.get(cv2.CAP_PROP_FRAME_COUNT), len(self.poses)*3)
            for i in range(len(self.poses)*3):
                ok, image = capture.read()
                self.assertTrue(ok)
                self.assertEqual(image.shape, (100,200,3))
                self.assertGreater(image[50, 18+25*(i % len(self.poses)), 1], 190)
        finally:
            capture.release()
