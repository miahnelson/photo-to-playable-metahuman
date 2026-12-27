"""Synthetic UV charts for the optional measuring suit. No engine or licensed inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import cv2
import numpy as np

from scripts.ue import mhp_common, mhp_suit


class SuitTests(unittest.TestCase):
    def test_linear_skin_gain_validation(self):
        self.assertEqual(mhp_suit.skin_gain(None), (1., 1., 1.))
        self.assertEqual(mhp_suit.skin_gain([2, .65, 1]), (2., .65, 1.))
        for value in ([], "1,1,1", [1, 1], [1, 2, True], [1, 2, None], [0, 1, 1],
                      [1, -1, 1], [1, float("inf"), 1], [1, float("nan"), 1], [1, 9, 1]):
            with self.assertRaisesRegex(ValueError, "skin_gain_rgb"):
                mhp_suit.skin_gain(value)

    def test_hand_color_injects_only_linear_multiply(self):
        ue, mat, sample, correction, product = (Mock() for _ in range(5))
        edit = ue.MaterialEditingLibrary
        self.assertIs(mhp_suit.hand_color(ue, mat, sample, (1., 1., 1.)), sample)
        edit.create_material_expression.assert_not_called()
        edit.create_material_expression.side_effect = [correction, product]
        out = mhp_suit.hand_color(ue, mat, sample, (2.8, 3.4, 3.7))
        self.assertIs(out, product)
        ue.LinearColor.assert_called_once_with(2.8, 3.4, 3.7, 1.)
        correction.set_editor_property.assert_called_once_with("constant", ue.LinearColor.return_value)
        edit.connect_material_expressions.assert_any_call(sample, "", product, "A")
        edit.connect_material_expressions.assert_any_call(correction, "", product, "B")
        self.assertEqual(edit.connect_material_expressions.call_count, 2)
        sample.set_editor_property.assert_not_called()

    def test_gain_changes_cached_material_without_replacing_existing_assets(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cfg = dict(paths=dict(ue_project=str(root/"Demo.uproject")), play={})
            paths = dict(rig_pkg="/Game/Rig", char_name="Hero",
                         body_mesh="/Game/Body/Mesh", play_pkg="/Game/Play")
            for asset in ("Rig/Hero_Body", "Body/Mesh"):
                path = root/"Content"/(asset+".uasset")
                path.parent.mkdir(parents=True)
                path.write_bytes(b"fixture")
            rig, ordinary = mhp_suit.paths_for(cfg, paths)
            cfg["play"]["skin_gain_rgb"] = [1, 1, 1]
            self.assertEqual((rig, ordinary), mhp_suit.paths_for(cfg, paths))
            cfg["play"]["skin_gain_rgb"] = [2.8, 3.4, 3.7]
            same_rig, corrected = mhp_suit.paths_for(cfg, paths)
            self.assertEqual(rig, same_rig)
            self.assertNotEqual(ordinary["M"], corrected["M"])
            self.assertNotEqual(ordinary["SKM"], corrected["SKM"])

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

    def test_gray_material_uses_independent_playable(self):
        cfg = dict(name="Fixture",paths=dict(work_dir="work"),play=dict(measuring_suit=True))
        baseline = mhp_common.derive(cfg)["play_pkg"]
        cfg["play"]["suit_color"]="gray"
        self.assertEqual(mhp_common.derive(cfg)["play_pkg"],baseline+"_Gray")
        cfg["play"]["measuring_suit"]=False
        with self.assertRaisesRegex(ValueError,"suit_color"):
            mhp_common.derive(cfg)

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
