"""Motion settings, isolation and displacement diagnostics without the editor."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.ue import mhp_common, mhp_motion as motion


class BodyMotionTests(unittest.TestCase):
    def test_opt_in(self):
        cfg = {"name": "Studio", "paths": {"work_dir": "work"}}
        base = mhp_common.derive(cfg)
        cfg["play"] = {"body_motion": {"enabled": False}}
        self.assertEqual(mhp_common.derive(cfg)["playable_bp"], base["playable_bp"])
        cfg["play"]["body_motion"] = {"enabled": True}
        active = mhp_common.derive(cfg)
        for key in ("playable_bp", "gamemode_bp", "level"):
            self.assertIn("/PlayMotion/", active[key])
            self.assertNotEqual(active[key], base[key])
        for key in ("abp_final", "body_mesh", "source_bp"):
            self.assertEqual(active[key], base[key])
        self.assertEqual(len(motion.bones(active["body_motion"])), 4)

    def test_settings(self):
        enabled = dict(enabled=True)
        values = motion.bones(motion.options(dict(enabled, chest_cm=0, thigh_cm=.75)))
        self.assertEqual(values, {"thigh_bck_l": .75, "thigh_bck_r": .75})
        self.assertTrue(motion.options(dict(enabled, force_lod0=True))["force_lod0"])
        self.assertNotIn("force_lod0", motion.options(enabled))
        for bad in (True, {}, {"enabled": "true"}, dict(enabled, chest_cm=-1),
                    dict(enabled, chest_cm=0, thigh_cm=0), dict(enabled, stiffness=math.nan),
                    dict(enabled, thigh_cm=2), dict(enabled, damping=True), dict(enabled, damp=35),
                    dict(enabled, force_lod0=1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                motion.options(bad)

    def test_asset_identity(self):
        with TemporaryDirectory() as tmp:
            cfg = {"paths": {"ue_project": str(Path(tmp)/"Demo.uproject")}}
            content = Path(tmp)/"Content"
            content.mkdir()
            paths = {"body_mesh": "/Game/Body", "play_pkg": "/Game/Motion",
                     "body_motion": motion.options({"enabled": True})}
            (content/"Body.uasset").write_bytes(b"source mesh")
            (content/"PP.uasset").write_bytes(b"source anim")
            one = motion.motion_assets(cfg, paths, "/Game/PP")
            self.assertEqual(one, motion.motion_assets(cfg, paths, "/Game/PP"))
            paths["body_motion"]["stiffness"] += 1
            two = motion.motion_assets(cfg, paths, "/Game/PP")
            self.assertNotEqual(one, two)
            (content/"Body.uasset").write_bytes(b"rebuilt mesh")
            self.assertNotEqual(two, motion.motion_assets(cfg, paths, "/Game/PP"))

    def test_parent_space_metrics(self):
        active = [{"test": (1, 2, 3 + .5*(-1)**i)} for i in range(20)]
        control = [{"test": (4, 5, 6)}]*20
        expected = {"test": .6}
        result = motion.compare(active, control, expected)
        self.assertTrue(result["detected"])
        self.assertAlmostEqual(result["bones"]["test"]["change_cm"], .5)
        self.assertFalse(motion.compare(active, active, expected)["detected"])
        self.assertFalse(motion.compare(active, control, {"test": .2})["detected"])
        with self.assertRaises(ValueError):
            motion.compare(active, [], expected)
        with self.assertRaises(ValueError):
            motion.compare(active, [{"test": (0, 1, math.inf)}]*20, expected)

    def test_skeleton_summary(self):
        names = ["head", "hand_l", "bigtoe_02_r", "thumb_03_l", "unused"]
        report = motion.skeleton_summary(names)
        self.assertEqual(report["bone_count"], len(names))
        self.assertEqual(set(report["checked"]), set(names[:-1]))
        self.assertIn("hand_r", report["missing"])

    def test_wrist_scale_report(self):
        self.assertEqual(motion.options(dict(enabled=True, hand_scale=.82))["hand_scale"], .82)
        for value in (.71, 1.19, True, math.nan):
            with self.assertRaises(ValueError):
                motion.options(dict(enabled=True, hand_scale=value))
        both = dict(hand_l=(.82, .82, .82), hand_r=(.82, .82, .82))
        self.assertTrue(motion.hand_scale_report([both]*20, .82)["matched"])
        wrong = dict(both, hand_r=(.82, 1., .82))
        self.assertFalse(motion.hand_scale_report([both, wrong], .82)["matched"])
        with self.assertRaises(ValueError):
            motion.hand_scale_report([dict(both, hand_l=(math.nan, .82, .82))], .82)
