"""Original-pixel silhouette checks with synthetic panels and UE-style geometry."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import body_overlay as overlay
from reference_views import read, save


class OverlayTests(unittest.TestCase):
    def test_review_floor_shadow_does_not_change_measurement_mask(self):
        panel = np.full((540, 240, 3), 140, np.uint8)
        panel[20:300, 55:185] = 20
        panel[300:520, 55:95] = panel[300:520, 145:185] = 20
        panel[505:519, 95:145] = 105  # neutral contact shadow between dark shoes
        panel[514:519, 95:100] = [120, 90, 90]  # colored toe
        panel[514:519, 141:145] = 170  # bright toe
        raw = overlay.foreground(panel)
        before = raw.copy()
        cleaned = overlay.review_mask(panel, raw, 20, 520)
        self.assertTrue(before[515, 120])
        self.assertFalse(cleaned[515, 120])
        self.assertTrue(cleaned[515, 70] and cleaned[515, 98] and cleaned[515, 143])
        np.testing.assert_array_equal(raw, before)
        np.testing.assert_array_equal(cleaned[:510], raw[:510])
        np.testing.assert_array_equal(cleaned[520:], raw[520:])
        rgba = np.dstack([panel, (raw*255).astype(np.uint8)])
        np.testing.assert_array_equal(overlay.review_mask(rgba, raw, 20, 520), raw)

    def test_projection_preserves_sign_scale_and_floor(self):
        # +Y is the front of the foot. A left-facing profile puts the toe at x=10.
        vertices = np.array([[0., 0., 0.], [0., 15., 0.], [0., 0., 10.]])
        triangles = np.array([[0, 1, 2], [2, 1, 0]])
        left, clipped = overlay.raster((60, 80), vertices, triangles, 1, -1, 40, 50, .5)
        right, _ = overlay.raster((60, 80), vertices, triangles, 1, 1, 40, 50, .5)
        self.assertFalse(clipped)
        self.assertTrue(left[45, 27] and right[45, 53])
        self.assertFalse(right[45, 27] or left[45, 53] or left[54].any())
        y, x = np.nonzero(left)
        np.testing.assert_allclose([x.min(), x.max(), y.min(), y.max()], [10, 40, 30, 50], atol=1)
        _, clipped = overlay.raster((60, 80), vertices, triangles, 1, -1, 20, 50, .5)
        self.assertTrue(clipped)

    def test_central_band_ignores_hands(self):
        mask = np.zeros((12, 160), bool)
        mask[:, 8:22] = mask[:, 60:100] = mask[:, 121:131] = True
        mask[6, 60:100] = False
        self.assertEqual(overlay.sheet_center(mask, 6), 80)

    def test_no_sheet_and_unsupported_profile(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(overlay.overlays(root, {}, {}), {})
            self.assertEqual(overlay.overlay_html({}), "")
            save(root/"empty.png", np.zeros((300, 100, 3), np.uint8))
            with self.assertRaisesRegex(ValueError, "body_profile"):
                overlay.load_panels(dict(body_sheet=root/"empty.png", body_profile="up"))

    @unittest.skipUnless(importlib.util.find_spec("trimesh"), "Install requirements-turnaround.txt")
    def test_body_sheet_overlay_with_uneven_views(self):
        import trimesh
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet = np.zeros((340, 560, 4), np.uint8)
            for center, half in ((90, 24), (275, 16), (471, 24)):
                sheet[20:320, center-half:center+half] = [80, 120, 160, 255]
            save(root/"body.png", sheet)
            inp = dict(body_sheet=str(root/"body.png"), body_profile="right", height_cm=150,
                       body_boxes=[[0,0,200,340], [200,0,360,340], [360,0,560,340]])
            config = root/"config.resolved.json"
            config.write_text(json.dumps({"input": inp}))
            target = dict(sections={"Waist": dict(row=120, z_cm=100.)})
            torso = trimesh.creation.box([24., 16., 130.]).apply_translation([0., 3., 65.])
            arm = trimesh.creation.box([4., 6., 30.]).apply_translation([25., 18., 100.])
            mesh = trimesh.util.concatenate([arm, torso])
            data = dict(vertices=mesh.vertices.tolist(), triangles=mesh.faces.ravel().tolist())
            output = overlay.overlays(root, target, data)
            self.assertEqual(output["cm_per_pixel"], .5)
            self.assertEqual(output["floor_row"], 320)
            self.assertEqual(list(output["views"]), ["front", "side", "back"])
            self.assertEqual(output["views"]["side"]["origin_x_px"], 69.)
            self.assertFalse(any(v["clipped"] for v in output["views"].values()))
            self.assertIn("Right profile", overlay.overlay_html(output))
            self.assertEqual(read(root/"body_overlay.png").shape[0], 340)
            front = read(root/"body_overlay_front.png")
            back = read(root/"body_overlay_back.png")
            # The detached +X arm appears on the viewer's left from the front.
            np.testing.assert_array_equal(front[40, 90], sheet[40, 90, :3])
            self.assertGreater(front[120, 40, 2], front[120, 140, 2])
            self.assertGreater(back[120, 161, 2], back[120, 61, 2])
            inp.update(body_panels=2, body_boxes=inp["body_boxes"][:2])
            config.write_text(json.dumps({"input": inp}))
            two = overlay.overlays(root, target, data)
            self.assertNotIn("back", two["views"])
            self.assertNotIn("back.png", overlay.overlay_html(two))
            target["sections"]["Waist"]["row"] = 125
            with self.assertRaisesRegex(ValueError, "calibration"):
                overlay.overlays(root, target, data)
