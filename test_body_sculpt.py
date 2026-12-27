"""Geometry regression tests independent of Unreal, playback and private inputs."""
import importlib.util
import unittest

import numpy as np

AVAILABLE = all(importlib.util.find_spec(k) for k in ("scipy", "trimesh", "networkx"))
if AVAILABLE:
    from trimesh.voxel.ops import multibox

    import body_sculpt as sculpt
    from body_compare import measure_surface


def fixture(fused=False):
    """One connected surface, two distinct legs and arms linked at the shoulders."""
    grid = np.mgrid[-28:29:4, -8:9:4, 0:137:4].reshape(3, -1).T
    x, y, z = grid.T
    trunk = (abs(x) <= 12) & (z >= 68) & (z < 128)
    neck = (abs(x) <= 4) & (abs(y) <= 4) & (z >= 128)
    legs = (abs(x) >= 8) & (abs(x) <= 12) & (abs(y) <= 4) & (z < 68)
    arms = (abs(x) >= 24) & (abs(y) <= 4) & (z >= 64) & (z < 128)
    shoulders = (abs(y) <= 4) & (z >= (104 if fused else 120)) & (z < 128)
    body = multibox(grid[trunk | neck | legs | arms | shoulders], pitch=4,
                    remove_internal_faces=True)
    # Offset the center to catch accidental scaling about world zero.
    body.apply_translation([1, 3, 2])
    sections = {key: dict(z_cm=z, width_cm=w, depth_cm=d) for key, z, w, d in (
        ("Chest", 112, 30, 22), ("Waist", 96, 25, 18), ("Hip", 80, 31, 22),
        ("Thigh", 56, 9, 13), ("Calf", 28, 7, 11))}
    return (dict(height_cm=160, sections=sections, pinned=[]),
            dict(asset="test", vertices=body.vertices.tolist(), triangles=body.faces.ravel().tolist()))


@unittest.skipUnless(AVAILABLE, "Install requirements-turnaround.txt")
class SculptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.target, cls.surface = fixture()
        cls.v = np.asarray(cls.surface["vertices"])
        cls.f = np.asarray(cls.surface["triangles"]).reshape(-1, 3)
        cls.delta, cls.report = sculpt.propose(cls.target, cls.surface)

    def test_separate_arms_or_reject(self):
        weights = sculpt.torso_mask(self.v, self.f, 112, 160)
        x, _, z = self.v.T
        waist = np.isclose(z, 96)
        np.testing.assert_allclose(weights[waist & (abs(x-1) > 20)], 0)
        np.testing.assert_allclose(weights[waist & (abs(x-1) < 20)], 1)
        _, fused = fixture(fused=True)
        with self.assertRaisesRegex(ValueError, "separate the arms"):
            sculpt.torso_mask(np.asarray(fused["vertices"]),
                              np.asarray(fused["triangles"]).reshape(-1, 3), 112, 160)

    def test_keep_neck_feet_hands_and_height(self):
        x, _, z = self.v.T
        fixed = (z >= 124) | (z <= 8) | ((abs(x-1) > 20) & (z <= 100))
        np.testing.assert_array_equal(self.delta[fixed], 0)
        np.testing.assert_array_equal(self.delta[:, 2], 0)
        distances = np.linalg.norm(self.delta, axis=1)
        self.assertGreater(distances.max(), 0)
        self.assertLessEqual(distances.max(), 2.)
        np.testing.assert_array_equal(self.surface["vertices"], self.v)

    def test_correct_each_leg_around_its_own_center(self):
        x, _, z = self.v.T
        corrected = self.v + self.delta
        for row, center, wider in ((56, -9, True), (56, 11, True), (28, -9, False),
                                   (28, 11, False), (96, 1, False), (80, 1, True)):
            with self.subTest(row=row, center=center):
                radius = 5 if row < 68 else 15
                band = np.isclose(z, row) & (abs(x-center) <= radius)
                xy = corrected[band, :2]
                midpoint = (xy.min(axis=0) + xy.max(axis=0))/2
                np.testing.assert_allclose(midpoint, [center, 3], atol=.001)
                self.assertEqual(np.ptp(xy[:, 0]) > np.ptp(x[band]), wider)
        measured = measure_surface(self.target, dict(self.surface, vertices=corrected))
        self.assertFalse(measured["unresolved"])
        for section in measured["sections"].values():
            self.assertLess(max(map(abs, section["delta_cm"])), .5)
        for key in ("rmse_cm", "width_rmse_cm", "depth_rmse_cm"):
            self.assertLess(self.report["predicted"][key], self.report["before"][key])

    def test_pins_and_no_op(self):
        target = dict(self.target, pinned=["Waist", "Thigh"])
        delta, _ = sculpt.propose(target, self.surface)
        for z in (96, 56):
            np.testing.assert_array_equal(delta[np.isclose(self.v[:, 2], z)], 0)
        self.assertTrue(np.any(delta))
        target["pinned"] = list(target["sections"])
        delta, report = sculpt.propose(target, self.surface)
        np.testing.assert_array_equal(delta, 0)
        self.assertNotIn("strength", report)

    def test_dense_rows_exclude_pins_and_unreliable_pixels(self):
        rows = [dict(row=n,region="Waist",z_cm=z,width_cm=w,depth_cm=20,excluded=n==3)
                for n,(z,w) in enumerate([(90,27),(96,28),(99,80),(101,27)])]
        _, report = sculpt.propose(self.target,self.surface,rows=rows)
        self.assertEqual(report["fit_rows"],[0])
        _, report = sculpt.propose(dict(self.target,pinned=["Waist"]),self.surface,rows=rows)
        self.assertEqual(report["fit_rows"],[])

    def test_pinned_plane_between_vertex_rows(self):
        target, surface = fixture()
        target["sections"]["Waist"]["z_cm"] = 94.
        target["pinned"] = ["Waist", "Height"]
        self.assertFalse(np.any(np.isclose(self.v[:, 2], 94.)))
        delta, _ = sculpt.propose(target, surface)
        self.assertTrue(np.any(delta))
        # Every triangle crossing z=94 has endpoints on rows 92 and 96.
        for z in (92, 96):
            np.testing.assert_array_equal(delta[np.isclose(self.v[:, 2], z)], 0)
        before = measure_surface(target, surface)["sections"]
        after = measure_surface(target, dict(surface, vertices=self.v+delta))["sections"]
        self.assertEqual(before["Waist"]["mesh_cm"], after["Waist"]["mesh_cm"])
        self.assertNotEqual(before["Hip"]["mesh_cm"], after["Hip"]["mesh_cm"])

    def test_unsafe_planes(self):
        target, surface = fixture()
        target["sections"]["Waist"]["z_cm"] = 111.
        with self.assertRaisesRegex(ValueError, "too close"):
            sculpt.propose(target, surface)
        target["sections"].pop("Waist")
        with self.assertRaisesRegex(ValueError, "complete torso"):
            sculpt.propose(target, surface)

    def test_reordered_template_preserves_head_and_seam(self):
        extra = np.array([[1., 3., 150.], [4., -1., 155.], self.v[self.v[:, 2].argmax()]])
        original = np.vstack([self.v, extra])
        expected = np.vstack([self.v+self.delta, extra])
        order = np.random.default_rng(123).permutation(len(original))
        output = sculpt.to_template(self.surface, original[order], self.delta)
        np.testing.assert_allclose(output, expected[order])
        # Repeated points cannot replace coverage of the actual body.
        incomplete = np.repeat(self.v[:len(self.v)//2], 2, axis=0)
        with self.assertRaisesRegex(ValueError, "template differs"):
            sculpt.to_template(self.surface, incomplete, self.delta)
