import unittest

from scripts.ue.mhp_studio_pose import rotations


class StudioPoseTests(unittest.TestCase):
    def test_mirrored_angles(self):
        controls = rotations(dict(leg_spread_deg=2.5, arms_down_deg=3., elbow_back_deg=18.))
        self.assertEqual(len(controls), 8)
        for side, sign in (("l", 1), ("r", -1)):
            self.assertEqual(controls[f"thigh_{side}"], (sign*2.5, 0.))
            self.assertEqual(controls[f"foot_{side}"], (-sign*2.5, 0.))
            self.assertEqual(controls[f"upperarm_{side}"], (-sign*3., 0.))
            self.assertEqual(controls[f"lowerarm_{side}"], (0., 18.))

    def test_partial_pose(self):
        self.assertEqual(rotations(dict(elbow_back_deg=0)), {})
        self.assertEqual(set(rotations(dict(arms_down_deg=-2))), {"upperarm_l", "upperarm_r"})

    def test_counterrotation_and_parent_order(self):
        controls = rotations(dict(spine_forward_deg=11.5, arms_back_deg=4., elbow_back_deg=18.))
        self.assertEqual(list(controls)[:2], ["spine_01", "neck_01"])
        self.assertEqual(controls["spine_01"][1]+controls["neck_01"][1], 0.)
        for side in ("l", "r"):
            self.assertEqual(controls["upperarm_"+side][1]+controls["spine_01"][1], 4.)
            self.assertLess(list(controls).index("upperarm_"+side), list(controls).index("lowerarm_"+side))

    def test_invalid_angles(self):
        for bad in (None, {}, dict(typo=4), dict(leg_spread_deg=-9), dict(arms_down_deg=True),
                    dict(arms_down_deg=float("nan")), dict(elbow_back_deg=55),
                    dict(foot_turn_in_deg=-1), dict(foot_turn_in_deg=41), dict(calf_back_deg=15),
                    dict(knee_in_deg=-7), dict(knee_in_deg=7)):
            with self.assertRaises(ValueError):
                rotations(bad)

    def test_turn_in_and_knee_order(self):
        controls = rotations(dict(leg_spread_deg=3., knee_in_deg=2., calf_back_deg=4., foot_turn_in_deg=10.))
        for side in ("l", "r"):
            order = [list(controls).index(n+"_"+side) for n in ("thigh", "calf", "foot")]
            self.assertEqual(order, sorted(order))
        self.assertEqual(controls["calf_l"], (-2., 4.))
        self.assertEqual(controls["calf_r"], (2., 4.))
        self.assertEqual(rotations(dict(foot_turn_in_deg=40.))["foot_l"], (0., 0., 40.))
        self.assertEqual(rotations(dict(foot_turn_in_deg=40.))["foot_r"], (0., 0., -40.))

    def test_segmented_spine_and_wrist(self):
        controls = rotations(dict(spine_forward_deg=5., spine_03_forward_deg=-8.,
                                  spine_02_forward_deg=3., spine_04_forward_deg=6.,
                                  hand_down_deg=10., arms_back_deg=-10., elbow_back_deg=8.))
        self.assertEqual(list(controls)[:5], ["spine_01", "spine_02", "spine_03", "spine_04", "neck_01"])
        self.assertEqual(controls["neck_01"], (0., -6.))
        for side, sign in (("l", 1), ("r", -1)):
            self.assertEqual(controls["upperarm_"+side], (0., -16.))
            self.assertEqual(controls["hand_"+side], (-10.*sign, 0.))
            self.assertLess(list(controls).index("lowerarm_"+side), list(controls).index("hand_"+side))

    def test_balanced_segmented_spine(self):
        self.assertEqual(rotations(dict(spine_forward_deg=8., spine_03_forward_deg=-8.)),
                         {"spine_01": (0., 8.), "spine_03": (0., -8.)})
