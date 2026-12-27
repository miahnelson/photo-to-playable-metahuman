"""Synthetic UV charts for the optional measuring suit. No engine or licensed inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from scripts.ue import mhp_common, mhp_suit


class SuitTests(unittest.TestCase):
    def test_destinations(self):
        cfg = {"name": "Test", "paths": {"work_dir": "work"}, "play": {"measuring_suit": True}}
        paths = mhp_common.derive(cfg)
        self.assertIn("/PlaySuit/", paths["level"])
        cfg["play"]["body_motion"] = {"enabled": True}
        self.assertIn("/PlaySuitMotion/", mhp_common.derive(cfg)["level"])
        cfg["play"]["measuring_suit"] = "false"
        with self.assertRaises(ValueError):
            mhp_common.derive(cfg)

    def test_opaque_torso_and_cuffs(self):
        with TemporaryDirectory() as directory:
            raw = Path(directory)/"charts.bin"
            tex = Path(directory)/"charts.png"
            # Two torso triangles plus a separate hand and a deliberately misplaced
            # central triangle. The outer-arm gate rejects the latter's bogus weights.
            charts = np.array([
                [[0, 0, -15, 7, 120, 0], [.7, 0, 15, 7, 120, 0], [0, 1, -15, 7, 0, 0]],
                [[.7, 0, 15, 7, 120, 0], [.7, 1, 15, 7, 0, 0], [0, 1, -15, 7, 0, 0]],
                [[.8, .1, 33, 7, 78, 1], [.9, .1, 35, 7, 79, 1], [.8, .3, 33, 7, 76, 1]],
                [[.8, .7, 10, 7, 78, 1], [.9, .7, 12, 7, 79, 1], [.8, .9, 10, 7, 76, 1]]
            ], dtype="<f4")
            charts.tofile(raw)
            mhp_suit.bake(raw, tex, size=256)
            result = cv2.imdecode(np.fromfile(tex, np.uint8), cv2.IMREAD_UNCHANGED)
            self.assertEqual(result.shape, (256, 256, 4))
            self.assertEqual(result[35, 210, 3], 0)
            self.assertTrue((result[:, :179, 3] == 255).all())
            self.assertEqual(result[190, 210, 3], 255)
            self.assertTrue((result[:, :179, 0] > 120).any())  # blue seam
            charts[:, :, 0] += 1  # UE rig exports occupy the second UV tile.
            charts.tofile(raw)
            mhp_suit.bake(raw, tex, size=256)
            shifted = cv2.imdecode(np.fromfile(tex, np.uint8), cv2.IMREAD_UNCHANGED)
            np.testing.assert_array_equal(result[:, :, 3], shifted[:, :, 3])
            charts[:, :, 5] = 0
            charts.tofile(raw)
            with self.assertRaisesRegex(ValueError, "hands"):
                mhp_suit.bake(raw, tex, size=256)

    def test_face_revision_preserves_suit_and_previous_blueprint(self):
        with TemporaryDirectory() as folder:
            face = Path(folder)/"face.png"
            cfg = {"name": "Test", "paths": {"work_dir": "work"},
                   "play": {"measuring_suit": True, "face_detail": str(face)}}
            with self.assertRaises(ValueError):
                mhp_common.derive(cfg)
            face.write_bytes(cv2.imencode(".png", np.zeros((2, 2, 3), np.uint8))[1].tobytes())
            earlier = mhp_common.derive(cfg)["playable_bp"]
            face.write_bytes(cv2.imencode(".png", np.ones((2, 2, 3), np.uint8))[1].tobytes())
            self.assertIn("/PlaySuit_Face_", earlier)
            self.assertNotEqual(earlier, mhp_common.derive(cfg)["playable_bp"])
