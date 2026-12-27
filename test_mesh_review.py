import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import mesh_review as review


class FiveViewTests(unittest.TestCase):
    def test_optimize_horizontal_only_without_changing_nominal(self):
        ref = np.zeros((100,120),bool)
        ref[10:90,40:60] = True
        actual = np.roll(ref,8,axis=1)
        self.assertEqual(review.best_horizontal_shift(ref,actual),-8)
        # A displaced band forces the initial torso centering off target.
        actual[37:49] = np.roll(actual[37:49],5,axis=1)
        args = ref,actual,(10,90),(10,90),160
        original = review.compare(*args)[0]
        aligned = review.compare(*args,register=True)[0]
        self.assertGreater(aligned["iou"],original["iou"])
        self.assertLess(aligned["iou"],1)
        self.assertEqual(aligned["shift_cm"],10)
        self.assertEqual(review.compare(*args)[0],original)

    def test_all_angles_and_rear_facing_ambiguity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = np.zeros((1000,512,4),np.uint8)
            frame[50:950,175:325] = 255
            for angle in range(0,181,10):
                actual = frame.copy()
                if angle != 50:
                    actual[50:950,175:185 if angle==130 else 205] = 0
                review.save(root/f"frame_{angle:03d}.png",actual)
            paths = {140:(frame,frame[:,:,3]>0)}
            report = dict(render_rows=(50,950),reference_rows=(50,950),height_cm=160,
                          views=[dict(angle_deg=140,frame="frame_140.png",iou=.8,
                                      approximate_reference=True,render_center_px=250)])
            data = review.register_obliques(root,report,paths)["views"][0]
            self.assertEqual(len(data["trials"]),19)
            self.assertEqual(data["closest_deg"],50)
            self.assertFalse(data["facing_preserved"])
            self.assertEqual(data["same_facing"]["angle_deg"],130)
            self.assertEqual(data["registered_iou"],1)
            self.assertEqual(data["nominal_iou"],.8)
            self.assertTrue((root/"mesh_obliques.png").is_file())
            (root/"turn.json").write_text('{"sweep":[{"angle_deg":0,"sha256":"stale"}]}')
            self.assertFalse(review.register_obliques(root,report,paths)["available"])

    def test_translation_removed_width_preserved(self):
        ref = np.zeros((100,120),bool)
        ref[10:90,40:60] = True
        actual = np.roll(ref,20,axis=1)
        def measure():
            return review.compare(ref,actual,(10,90),(10,90),160)[0]
        self.assertEqual(measure()["iou"],1)
        self.assertEqual(measure()["mean_edge_cm"],0)
        actual[10:90,50:90] = True
        self.assertAlmostEqual(measure()["iou"],.5)
        self.assertGreater(measure()["mean_edge_cm"],0)
        actual[10,0] = True
        with self.assertRaisesRegex(ValueError,"clipped"):
            review.limits(actual)

    def test_changed_package_refused(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(review,"Package") as package:
            root = Path(tmp)
            cfg = dict(input=dict(reference_package="unused"),reference_revision="old")
            (root/"config.resolved.json").write_text(json.dumps(cfg))
            package.return_value.bind.return_value = "new"
            with self.assertRaisesRegex(ValueError,"changed"):
                review.source_views(root)

    def test_wire_compares_native_alpha_before_presentation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = dict(angle_deg=0,source_center_px=250,render_center_px=250,
                        approximate_reference=False)
            frame = np.zeros((1000,512,4),np.uint8)
            frame[50:950,175:325] = [100,110,120,255]
            double = np.repeat(np.repeat(frame,2,axis=0),2,axis=1)
            review.save(root/"wire_000.png",double)
            board = np.zeros((3255,534,3),np.uint8)
            args = board,0,root,view,frame,(50,950),frame,(50,950)
            review.add_wire_column(*args)
            self.assertEqual(view["wire_shaded_iou"],1)
            self.assertEqual(view["wire_frame"],"wire_000.png")
            np.testing.assert_equal(board[1600,270],board[2660,270])
            review.save(root/"wire_000.png",np.roll(double,70,axis=1))
            with self.assertRaisesRegex(ValueError,"does not match"):
                review.add_wire_column(*args)

    def test_wire_uses_input_mesh_and_selected_angles(self):
        with tempfile.TemporaryDirectory() as tmp, patch("mesh_review.subprocess.run") as call:
            root = Path(tmp)
            config = dict(paths=dict(blender="example-blender"))
            (root/"config.resolved.json").write_text(json.dumps(config))
            np.savez(root/"mesh.npz",faces=np.array([[0,1,2],[0,2,3]]))
            result = review.render_wire(root,root,[0,40,90,135,180])
            self.assertEqual(result["triangle_count"],2)
            command = call.call_args.args[0]
            self.assertEqual(command[0],"example-blender")
            self.assertEqual(command[command.index("--")+1:],
                             [str(root/"mesh.npz"),str(root),"0","40","90","135","180","--wire"])

    def test_board_and_consistent_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp = dict(height_cm=160,mannequin_source="demo",mannequin_guides=dict(crown=50,floor=950))
            paths = {}
            frame = np.zeros((1000,512,4),np.uint8)
            frame[50:950,175:325] = [100,110,120,255]
            for angle in (0,40,90,140,180):
                ref = root/f"ref_{angle}.png"
                paths[angle] = ref,str(angle)
                review.save(ref,frame)
                review.save(root/f"frame_{angle:03d}.png",frame)
            with patch.object(review,"source_views",return_value=(inp,paths)):
                views = review.run(root,root)["views"]
                self.assertEqual([v["angle_deg"] for v in views if v["approximate_reference"]],[40,140])
                self.assertEqual([v["iou"] for v in views],[1]*5)
                for name in ("mesh_review.png","mesh_contours.png","mesh_review.json"):
                    self.assertTrue((root/name).is_file())
                frame[:60] = 0
                review.save(root/"frame_040.png",frame)
                with self.assertRaisesRegex(ValueError,"Camera"):
                    review.run(root,root)
