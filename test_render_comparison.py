"""Synthetic studio metadata and legacy segmentation tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import render_comparison as boards
from reference_views import read, save


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.shots = self.work/"shots"
        self.shots.mkdir()
        self.panel = np.full((400, 640, 3), 120, np.uint8)
        self.panel[32:368, 270:370] = (25, 40, 65)
        for name in ("front", "side", "back"):
            save(self.shots/f"body_{name}.png", self.panel)
        sheet = self.work/"sheet.png"
        save(sheet, np.hstack([self.panel]*3))
        cfg = dict(input=dict(body_sheet=str(sheet), height_cm=170))
        (self.work/"config.resolved.json").write_text(json.dumps(cfg))

    def test_legacy_detection_and_rejection(self):
        np.testing.assert_allclose(boards.detect_bounds(self.panel), [320, 32, 368], atol=3.)
        with self.assertRaisesRegex(ValueError, "Cannot identify"):
            boards.detect_bounds(np.zeros_like(self.panel))
        out = boards.render(self.work)
        info = json.loads(out.with_suffix(".json").read_text())
        self.assertEqual(info["source"]["front"], "estimated")
        self.assertTrue(info["mirrored"])
        self.assertEqual(read(out).shape[1], 12+3*(2*boards.WIDTH+28))

    def test_projected_bounds_and_manual_override(self):
        keys = ["body_front", "body_side", "body_back"]
        captured = dict(profile="left", views=keys, pose="reference",
                        bounds={k:[320., 32., 368.] for k in keys})
        (self.shots/"capture.json").write_text(json.dumps(captured))
        out = boards.render(self.work, bounds={"back":[319, 30, 369]})
        info = json.loads(out.with_suffix(".json").read_text())
        self.assertEqual(info["pose"], "reference")
        self.assertEqual(info["source"], dict(front="projected", side="projected", back="manual"))
        self.assertEqual(info["bounds"]["back"], [319, 30, 369])
        self.assertFalse(info["mirrored"])

    def test_reject_mixed_session(self):
        (self.shots/"capture.json").write_text(json.dumps({"views":["body_front"]}))
        with self.assertRaisesRegex(ValueError, "latest session"):
            boards.render(self.work)

    def test_uniform_scale_and_mirror(self):
        self.panel[150:300, 300:310] = 210
        first = boards.tile(self.panel, 320, 32, 368)
        flipped = boards.tile(self.panel, 320, 32, 368, mirror=True)
        np.testing.assert_array_equal(first[:, ::-1], flipped)
        with self.assertRaises(ValueError):
            boards.tile(self.panel, 320, 90, 90)
