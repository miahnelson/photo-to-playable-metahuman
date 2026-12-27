"""Synthetic controls keep the optimizer tests independent of Unreal and private assets."""
import importlib.util
import unittest

import numpy as np

import body_compare
if importlib.util.find_spec("scipy"):
    import body_refine as fit


@unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
class RefinementTests(unittest.TestCase):
    def setUp(self):
        self.target = {"pinned": ["Chest"], "sections": {"Chest": {}, "Waist": {}}}
        self.limits = {"Height": [170,155,185], "Chest": [94,80,115], "Waist": [70,65,72],
                       "Underbust": [85,70,100], "Inseam": [75,65,88]}

    def test_bounded_search(self):
        def sample(values):
            self.assertFalse(set(values)-{"Waist"})
            waist = values.get("Waist", 70)
            self.assertTrue(66 <= waist <= 72)
            return np.array([[.1, .2], [waist-73, (waist-73)*.6]])
        report = fit.optimize(self.target, self.limits, sample)
        self.assertEqual(report["overrides"], {"Waist": 72.})
        self.assertLess(report["selected"]["rmse_cm"], report["baseline"]["rmse_cm"])

    def test_fixed_and_missing(self):
        self.target["pinned"].append("Waist")
        fixed = fit.optimize(self.target, self.limits, lambda changes: np.ones((2,2)))
        self.assertFalse(fixed["history"])
        with self.assertRaisesRegex(ValueError, "unresolved"):
            fit.optimize(self.target, self.limits, lambda changes: None)
        self.assertIsNone(fit.residuals({"unresolved": ["Hip"]}, ["Hip"]))

    def test_reject_regressions(self):
        base = np.array([[1., 4.], [1., 2.]])
        self.assertFalse(fit.better(None, base, base))
        self.assertFalse(fit.better(np.array([[1.1, 1.], [1., 1.]]), base, base))
        self.assertFalse(fit.better(np.array([[0., 0.], [0., 2.6]]), base, base))
        self.assertTrue(fit.better(base*.9, base, base))

    def test_actual_export_controls_verification(self):
        report = {"initial_sections": {"Hip": {"delta_cm": [1, -3]}}, "overrides": {"Hip": 97}}
        result = {"sections": {"Hip": {"delta_cm": [1.1, -1]}}, "unresolved": []}
        self.assertFalse(body_compare.verify_refinement(report, result))
        result["sections"]["Hip"]["delta_cm"] = [.5, -2]
        self.assertTrue(body_compare.verify_refinement(report, result))
        self.assertLess(result["after"]["rmse_cm"], result["before"]["rmse_cm"])
        result["unresolved"] = ["Waist"]
        with self.assertRaisesRegex(ValueError, "unresolved"):
            body_compare.verify_refinement(report, result)
