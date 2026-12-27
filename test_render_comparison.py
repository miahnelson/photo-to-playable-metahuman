"""Synthetic studio metadata and legacy segmentation tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import cv2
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

    def test_annotated_concept_uses_manual_calibration_and_keeps_print_within_crop(self):
        panel = np.full((400,220,3), 15, np.uint8)
        panel[32:368,55:135] = (80,110,150)
        panel[55:58,:60] = 235  # printed mark touching the panel border and subject
        path = self.work/"dark.png"
        save(path, np.hstack([panel]*3))
        inp = dict(body_sheet=str(path), height_cm=165)
        with self.assertRaises(ValueError):
            boards.reference_tiles(inp)
        inp["body_guides"] = {"crown":32, "floor":368}
        front = boards.reference_tiles(inp)["front"]
        np.testing.assert_array_equal(front[350,boards.WIDTH//2], [80,110,150])
        np.testing.assert_array_equal(front[94,0], boards.BACKGROUND)
        self.assertTrue((front[90:100,:,:] > 210).any())
        ys,xs = np.nonzero(front[:,:,2] == 150)
        self.assertAlmostEqual(np.median(xs), boards.WIDTH/2, delta=3)
        self.assertAlmostEqual(ys.min(), 45, delta=2)
        self.assertAlmostEqual(ys.max(), 710, delta=3)
        inp["body_guides"]["floor"] = 500
        with self.assertRaisesRegex(ValueError, "floor"):
            boards.reference_tiles(inp)

    def test_three_way_board_preserves_original_and_mirrors_only_profile(self):
        marked = self.panel.copy()
        marked[130:220,280:305] = (20,45,245)
        names = ("front","side","back")
        original = self.work/"reference.png"
        save(original,np.hstack([marked,marked[:,::-1],marked]))
        form = self.work/"form.png"
        save(form,np.hstack([marked]*3))
        keys = ["body_"+k for k in names]
        bounds = {k:[320.,32.,368.] for k in keys}
        for key in keys:
            save(self.shots/(key+".png"), marked)
        capture = dict(views=keys,bounds=bounds,profile="left")
        (self.shots/"capture.json").write_text(json.dumps(capture))
        inp = dict(height_cm=170, body_sheet=str(form), body_profile="left", mannequin_source="form",
                   original_body=dict(body_sheet=str(original), body_profile="right",
                                      body_guides=dict(crown=32, floor=368)))
        (self.work/"config.resolved.json").write_text(json.dumps({"input":inp}))
        with patch.object(cv2,"putText",wraps=cv2.putText) as labels:
            boards.render(self.work)
        titles = [call.args[1] for call in labels.call_args_list if call.args[1].startswith("PROFILE")]
        self.assertEqual(len(titles),3)
        self.assertNotIn("MIRRORED",titles[0])
        self.assertIn("MIRRORED",titles[1])
        self.assertIn("MIRRORED",titles[2])
        grid = read(self.work/"original_mannequin_render_comparison.png")
        self.assertEqual(grid.shape, (2394,1392,3))
        for row in range(3):
            y = 47+794*row
            for col in range(3):
                x = 12+(boards.WIDTH+12)*col
                marker = grid[y:y+740,x:x+boards.WIDTH,2] > 230
                self.assertTrue(marker.any())
                self.assertEqual(np.median(np.nonzero(marker)[1])>boards.WIDTH/2, row==1)
        pair = read(self.work/"original_render_comparison.png")
        start = 16+(2*boards.WIDTH+28)+boards.WIDTH+4
        expected = boards.tile(marked,320,32,368,mirror=True)
        np.testing.assert_array_equal(pair[81:821,start:start+boards.WIDTH],expected)
        boards.render(self.work,keep_side=True)
        pair = read(self.work/"original_render_comparison.png")
        np.testing.assert_array_equal(pair[81:821,start:start+boards.WIDTH],expected[:,::-1])

    def test_five_view_angles_use_exact_camera_and_design_revision(self):
        package = Mock(root=self.work)
        cameras = ("front","040","side","135","140","back")
        keys = ["clay_body_"+k for k in cameras]
        for index,key in enumerate(keys):
            image = self.panel.copy()
            image[80:300,300:340] = (100+index,40,65)
            save(self.shots/(key+".png"),image)
        bounds = {key:[320.,32.,368.] for key in keys}
        output = self.work/"five.png"
        for front, rear, angle in (
                ("40_degrees_facing_image_left","135_degrees_rear_three_quarter",135),
                ("front_three_quarter_40_degrees_facing_image_left",
                 "rear_three_quarter_140_degrees_facing_image_left",140)):
            names = ("front",front,"90_degree_profile_facing_image_left",rear,"back")
            views = {}
            for i,name in enumerate(names):
                image = self.panel.copy()
                image[80:300,300:340] = (70+i,40,65)
                rgba = np.dstack((image, (image[:,:,2] != 120).astype(np.uint8)*255))
                save(self.work/(name+".png"),rgba)
                views[name] = {"file":name+".png","reference_only":i in (1,3)}
            package.current.return_value = dict(views=views,dir=".",supplied=False)
            capture = dict(profile="left",views=list(keys),bounds=bounds)
            self.assertTrue(boards.mannequin_board(package,self.shots,capture,output))
            image = read(output)
            col = 8+3*(boards.WIDTH+8)+boards.WIDTH//2
            self.assertEqual(int(image[400,col,0]),73)
            self.assertEqual(int(image[1210,col,0]),103 if angle==135 else 104)
            capture["views"].remove(f"clay_body_{angle}")
            self.assertFalse(boards.mannequin_board(package,self.shots,capture,output))
