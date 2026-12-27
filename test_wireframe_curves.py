"""Synthetic grids only. No generated references or engine installation needed."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from wireframe_curves import analyze, monotone, run, trace


def sheet(contrast=100):
    panel = np.full((640, 200, 3), 30, dtype=np.uint8)
    panel[30:610, 48:152] = 180
    panel[170:283:14, 48:152] -= contrast
    config = dict(body_boxes=[[x, 0, x+200, 640] for x in (0, 200, 400)],
                  height_cm=145, body_guides=dict(crown=30, floor=610, waist_row=228))
    return np.hstack([panel]*3), config


class WireframeTests(unittest.TestCase):
    def test_skip_missing_and_reject_ties(self):
        pairs, ties = monotone([10, 20, 30, 40], [10.2, 30.2, 40.1], 2)
        self.assertEqual(pairs, [(0, 0), (2, 1), (3, 2)])
        self.assertFalse(ties)
        pairs, ties = monotone([10, 20, 30], [10, 19, 21, 30], 2)
        self.assertEqual(pairs, [(0, 0), (2, 3)])
        self.assertEqual(len(ties), 1)
        self.assertEqual(ties[0][0], 1)

    def test_curves_bridge_one_gap_and_stop_at_endpoints(self):
        gray = np.full((180, 120), 195, dtype=np.uint8)
        x = np.arange(120)
        for base in range(30, 111, 20):
            gray[base+np.rint(.003*(x-60)**2).astype(int), x] = 55
        gray[:, 36:41] = 195
        curves = trace(gray, [20, 10, 100, 150], 780)["curves"]
        self.assertEqual(len(curves), 5)
        for curve in curves:
            y, start = curve["y_px_at_each_x"], curve["first_x_px"]
            self.assertEqual(curve["knots_px"][0][0], start)
            self.assertEqual(curve["knots_px"][-1][0], start+len(y)-1)
            for x, ordinate in curve["knots_px"]:
                self.assertAlmostEqual(y[int(x)-start], ordinate, places=1)
                self.assertFalse(36 <= x < 41)
            self.assertAlmostEqual(y[38-start], curve["center_y_px"]+1.45, delta=.75)

    def test_no_evidence_with_weak_lines(self):
        report = analyze(*sheet(contrast=6))
        self.assertEqual(report["status"], "insufficient_evidence")
        self.assertFalse(report["matches"]["back"]["candidates"])
        self.assertFalse(report["views"]["front"]["curves"])

    def test_long_occlusions_break_tracks(self):
        gray = np.full((180, 120), 195, dtype=np.uint8)
        gray[30:120:20, :] = 55
        gray[:, 36:53] = 195
        result = trace(gray, [20, 10, 100, 150], 780)
        self.assertEqual(result["seed_peaks"], 5)
        self.assertEqual(result["rejected"], 5)

    def test_repeated_panel_is_rejected(self):
        image, config = sheet()
        config["body_boxes"][2] = config["body_boxes"][0]
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            analyze(image, config)

    def test_scale_mismatch(self):
        image, config = sheet()
        config["body_guides"]["crown"] = 60
        with self.assertRaisesRegex(ValueError, "scale"):
            analyze(image, config)

    def test_export_calibrated_estimates_only(self):
        image, config = sheet()
        with TemporaryDirectory() as root:
            work = Path(root)
            path = work/"sheet.png"
            cv2.imencode(".png", image)[1].tofile(path)
            config["body_sheet"] = str(path)
            config_path = work/"config.resolved.json"
            original = json.dumps(dict(input=config))
            config_path.write_text(original, encoding="utf-8")
            report, output = run(path, work)
            self.assertEqual(report, json.loads(output.read_text(encoding="utf-8")))
            self.assertEqual(config_path.read_text(encoding="utf-8"), original)
            self.assertFalse(report["topology_verified"])
            self.assertFalse(report["use_for_rig"])
            self.assertEqual(report["views"]["front"]["curves"][0]["estimated_z_cm"], 110)
            self.assertEqual(len(report["matches"]["back"]["candidates"]), 9)
            self.assertEqual(len(report["matches"]["side"]["candidates"]), 9)


if __name__ == "____main__":
    unittest.main()
