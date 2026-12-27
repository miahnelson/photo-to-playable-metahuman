"""Synthetic low bun checks. No Unreal, Blender or proprietary meshes required."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import ponytail


class BunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directions = ponytail.unit(np.random.default_rng(3).normal(size=(9000, 3)))
        cls.head = directions*[7.5, 9.5, 10]+[0., 0., 150.]

    def test_single_low_knot_with_tapered_tips(self):
        layers = ponytail.groom(self.head, preset="bun", density=.12)
        self.assertEqual(len(layers), 9)
        # All wraps begin and end under the same knot behind the ears.
        wraps = np.concatenate([p for p, _ in layers[3:6]])
        for points in (wraps[:, 0], wraps[:, -1]):
            self.assertLess(np.max(np.abs(points[:, 0])), 1.6)
            self.assertLess(points[:, 1].max(), -7.)
            self.assertLess(points[:, 2].mean(), 150.)
        self.assertLess(wraps[:, :, 1].min(), -12.)
        self.assertGreater(np.ptp(wraps[:, :, 0]), 8.)
        self.assertLess(np.ptp(wraps[:, :, 0]), 14.)
        # The long temple wisps reach both sides of the jaw and end near
        # the shoulders. None of the layers form a long tail down the back.
        fringe = layers[-2][0]
        self.assertLess(fringe[:, -1, 0].min(), -4.)
        self.assertGreater(fringe[:, -1, 0].max(), 4.)
        self.assertLess(fringe[:, -1, 2].min(), 137.)
        for position, radius in layers:
            self.assertTrue(np.isfinite(position).all())
            self.assertTrue((position[:, :, 2] > 126.).all())
            self.assertEqual(position.shape[:2], radius.shape)
            self.assertTrue((radius > 0).all())
            self.assertTrue((radius[:, -1] < radius[:, 0]).all())

    def test_seed_and_density(self):
        first = ponytail.groom(self.head, preset="bun", seed=7, density=.1)
        again = ponytail.groom(self.head, preset="bun", seed=7, density=.1)
        denser = ponytail.groom(self.head, preset="bun", seed=7, density=.2)
        for (p, r), (q, s), (v, _) in zip(first, again, denser):
            np.testing.assert_array_equal(p, q)
            np.testing.assert_array_equal(r, s)
            self.assertGreater(len(v), len(p))
        with self.assertRaisesRegex(ValueError, "preset"):
            ponytail.groom(self.head, preset="unknown")

    def test_crown_has_no_raised_loop_ridge(self):
        layers = ponytail.groom(self.head, preset="bun", density=.2)
        scalp, locks, wisps = (positions[:, :, 2].max() for positions, _ in layers[:3])
        # The crown needs hair volume but no detached row of tall bristles.
        self.assertGreater(scalp, self.head[:, 2].max())
        self.assertLess(locks - scalp, .65)
        self.assertLess(max(locks, wisps) - self.head[:, 2].max(), 1.3)

    def test_match_config_selects_bun(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            work = root/"work"/"Fixture"
            work.mkdir(parents=True)
            source, target = root/"source.json", root/"export.json"
            cfg = dict(name="Fixture", paths=dict(work_dir="work", blender="blender"),
                       hair=dict(preset="bun"), play=dict(measuring_suit=True))
            source.write_text(json.dumps(cfg), encoding="utf-8")

            def fake_blender(command, check):
                self.assertTrue(check)
                with np.load(command[-2]) as data:
                    self.assertEqual(len(data["positions"]), data["counts"].sum())
                    Path(command[-1]).write_bytes(data["positions"].tobytes())

            with patch.object(ponytail, "load_head", return_value=(self.head, np.zeros(3), np.eye(3))), \
                    patch.object(ponytail, "preview"), patch.object(ponytail.subprocess, "run", fake_blender):
                abc = ponytail.generate(source, target, glb=root/"rig.glb", density=.1)
            result = json.loads(target.read_text(encoding="utf-8"))
            self.assertTrue(abc.is_file())
            self.assertEqual(abc.name, "bun.abc")
            self.assertEqual(result["hair"]["preset"], "bun")
            self.assertEqual(root/result["hair"]["abc"], abc)
            self.assertEqual(result["play"]["hair_attach"]["loc"], [0., 0., 0.])
            self.assertTrue(result["play"]["measuring_suit"])
            self.assertEqual(json.loads(source.read_text(encoding="utf-8")), cfg)
            with self.assertRaisesRegex(ValueError, "unused"):
                ponytail.generate(source, target)


if __name__ == "__main__":
    unittest.main()
