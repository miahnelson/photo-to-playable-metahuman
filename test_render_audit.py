"""Known-scale synthetic studio captures, independent of UE and private references."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import render_audit as audit
from reference_views import read, save


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.shots = self.work/"shots"
        self.shots.mkdir()
        self.panel = np.full((400, 640, 3), 120, np.uint8)
        self.panel[32:105, 300:340] = 10
        self.panel[90:205, 270:370] = 10
        self.panel[205:368, 270:304] = 10
        self.panel[205:368, 336:370] = 10
        self.panel[350:368, 250:270] = 10
        keys = ["body_front", "body_side", "body_back"]
        self.capture = dict(studio=True, pose="calibrated_a_pose", profile="right", views=keys,
                            bounds={k:[320., 32., 368.] for k in keys})
        (self.shots/"capture.json").write_text(json.dumps(self.capture))
        self.stage = dict(ok=True, info=dict(pose="calibrated_a_pose", pose_angles={"arms_down_deg":3}))
        (self.work/"result_snapshot.json").write_text(json.dumps(self.stage))
        for key in keys:
            view = self.panel[:, ::-1] if key == "body_side" else self.panel
            save(self.shots/(key+".png"), np.roll(view, 18, axis=1))
        self.sheet = self.work/"sheet.png"
        save(self.sheet, np.hstack([self.panel]*3))
        cfg = dict(input=dict(body_sheet=str(self.sheet), height_cm=168))
        (self.work/"config.resolved.json").write_text(json.dumps(cfg))

    def test_gray_suit_has_no_holes_in_low_contrast_regions(self):
        image = self.panel.copy()
        image[110:180,290:345] = 117
        result = audit.studio_mask(image,[320,32,368],gray=True)
        self.assertTrue(result[125:175,300:330].all())
        self.assertFalse(result[305,320])

    def test_translation_profile_mirror_head_exclusion_and_metadata(self):
        front = read(self.shots/"body_front.png")
        front[37:74, 278:368] = 10
        save(self.shots/"body_front.png", front)
        result = audit.run(self.work)
        self.assertEqual(result["pose_angles"], {"arms_down_deg":3})
        data = result["views"]
        self.assertEqual(data["front"]["shift_x_px"], -18.)
        self.assertEqual(data["side"]["shift_x_px"], 18.)
        self.assertTrue(data["side"]["mirrored"])
        for v in data.values():
            self.assertEqual(v["iou"], 1.)
            self.assertEqual(v["edge_mae_cm"], 0.)
            self.assertEqual(v["edge_p95_cm"], 0.)
        self.assertEqual(json.loads((self.work/"render_audit.json").read_text()), result)
        self.assertIn("mirrored", (self.work/"render_audit.html").read_text(encoding="utf-8"))
        self.assertLess(len(read(self.work/"render_audit.png")), len(self.panel))
        board = read(self.work/"upper_body_comparison.png")
        self.assertEqual(len(board), 646)
        self.assertGreater(board.shape[1], 2*len(board))
        self.assertIn("warning", result["bust_profile"])

    def test_profile_height_sign_and_hair_exclusion(self):
        src = np.zeros((300, 200), bool)
        src[50:200, 70:130] = True
        ue = src.copy()
        src[100:105, 60:70] = True
        ue[110:115, 64:70] = True
        # A much wider back edge and separate hair have no effect on the front.
        ue[50:120, 130:160] = True
        ue[50:120, 170:190] = True
        src[60:160, 10:15] = True
        data = audit.bust_profile(src, ue, 70, 160, 270, .5, "left")
        reflected = audit.bust_profile(src[:, ::-1], ue[:, ::-1], 70, 160, 270, .5, "right")
        self.assertEqual(data, reflected)
        self.assertEqual(data["reference"]["peak_z_cm"], 84.)
        self.assertEqual(data["reference"]["above_waist_cm"], 29.)
        self.assertEqual(data["reference"]["forward_of_waist_cm"], 5.)
        self.assertEqual(data["render"]["plateau_rows"], [110,114])
        self.assertEqual(data["peak_delta_z_cm"], -5.)
        self.assertEqual(data["projection_delta_cm"], -2.)
        self.assertEqual(data["signed_at_max_cm"], -5.)
        self.assertEqual(data["max_error_row"], 100)
        self.assertEqual(len(data["rows"]), 90)
        self.assertIn("Peak above floor", audit.profile_html(data))
        ue[112] = False
        gap = audit.bust_profile(src, ue, 70, 160, 270, .5, "left")
        self.assertIn("warning", gap)
        self.assertNotIn("reference", gap)
        self.assertIn("Inspect", audit.profile_html(gap))

    def test_known_camera_scale_only(self):
        doubled = np.repeat(np.repeat(read(self.sheet), 2, axis=1), 2, axis=0)
        save(self.sheet, doubled)
        data = audit.run(self.work)["views"]["front"]
        self.assertEqual(data["scale"], 2.)
        self.assertEqual(data["iou"], 1.)
        # Moving both feet higher must remain visible in the error.
        image = read(self.shots/"body_front.png")
        image[353:, :] = 120
        save(self.shots/"body_front.png", image)
        data = audit.run(self.work)["views"]["front"]
        self.assertEqual(data["scale"], 2.)
        self.assertLess(data["regions"]["Foot"]["iou"], .6)
        self.assertEqual(data["regions"]["Chest"]["iou"], 1.)

    def test_vignette_and_unused_alpha(self):
        vignette = np.rint(32*((np.arange(640)-320)/320.)**2).astype(np.uint8)
        darkened = self.panel.copy()
        darkened[:, :, :] = (120-vignette)[None,:,None]
        darkened[self.panel == 10] = 10
        shot = np.dstack((darkened, np.zeros(self.panel.shape[:2], np.uint8)))
        result = audit.studio_mask(shot, [320, 32, 368])
        np.testing.assert_array_equal(result, audit.foreground(self.panel))

    def test_ground_overflow_is_scored_and_flagged(self):
        # No extra room beneath the feet on the source sheet.
        save(self.sheet, read(self.sheet)[:373])
        front = read(self.shots/"body_front.png")
        front[365:390, 290:382] = 10
        save(self.shots/"body_front.png", front)
        data = audit.run(self.work)["views"]
        self.assertEqual(data["front"]["below_floor_cm"], 11.)
        self.assertIn("warning", data["front"])
        self.assertNotIn("warning", data["side"])
        self.assertEqual(data["front"]["above_feet"]["iou"], 1.)
        foot_area = 27*68 + 18*20
        extra = 22*92 + 3*32
        self.assertAlmostEqual(data["front"]["regions"]["Foot"]["iou"],
                               foot_area/(foot_area+extra), places=5)
        self.assertGreater(data["front"]["row_end"], 390)

    def test_bias_and_symmetric_edges_have_calibrated_units(self):
        narrow = np.zeros((120, 120), bool)
        wide = np.zeros_like(narrow)
        narrow[:, 40:80] = True
        wide[:, 36:84] = True
        for ref, render, sign in ((narrow, wide, 1), (wide, narrow, -1)):
            data = audit.score(ref, render, .5, {"Chest": 0, "Waist": 40})
            self.assertAlmostEqual(data["iou"], 40/48, places=5)
            self.assertEqual(data["edge_bias_cm"], sign*2.)
            self.assertEqual(data["regions"]["Waist"]["edge_mae_cm"], 2.)
            self.assertEqual(data["edge_p95_cm"], 2.)

    def test_no_scale_estimation_or_mixed_sessions(self):
        self.capture["bounds"].pop("body_front")
        (self.shots/"capture.json").write_text(json.dumps(self.capture))
        with self.assertRaisesRegex(ValueError, "bounds"):
            audit.run(self.work)
        self.capture["bounds"]["body_front"] = [320, 32, 368]
        self.capture["views"].pop()
        (self.shots/"capture.json").write_text(json.dumps(self.capture))
        with self.assertRaisesRegex(ValueError, "body_back"):
            audit.run(self.work)

    def test_incomplete_snapshot_and_mismatched_pose(self):
        for stage in ({"ok":False}, {"ok":True, "info":{"pose":"reference"}}):
            (self.work/"result_snapshot.json").write_text(json.dumps(stage))
            with self.assertRaisesRegex(ValueError, "snapshot"):
                audit.run(self.work)

    def test_changed_height_or_pose_metadata(self):
        for change in ({"height_cm": 175}, {"pose_angles":{"arms_down_deg": 7}}):
            (self.shots/"capture.json").write_text(json.dumps({**self.capture, **change}))
            with self.assertRaisesRegex(ValueError, "height|metadata"):
                audit.run(self.work)

    def test_guides_without_fitted_measurements(self):
        regions, waist = audit.region_rows(32, 368, .5, {}, {"waist_row":157, "crotch":209})
        self.assertEqual(regions["Thigh"], 209)
        self.assertEqual(waist, 157)

    def test_invalid_calibration_or_clipping(self):
        with self.assertRaisesRegex(ValueError, "calibration"):
            audit.region_rows(32, 368, .5, dict(sections={"Waist":dict(row=110, z_cm=220)}))
        mask = self.panel[:, :, 0] < 50
        with self.assertRaisesRegex(ValueError, "bounds"):
            audit.align(mask, mask, [320, 30, 500], 32, 368, 160, False)
        with self.assertRaisesRegex(ValueError, "margin"):
            audit.align(mask, np.roll(mask, 25, axis=0), [320, 32, 368], 32, 388, 160, False)
