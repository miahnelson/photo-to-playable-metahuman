"""Synthetic pinhole camera, flat faces and procedural landmarks. No character assets."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import trimesh

import face_detail as detail


CAMERA = dict(res=200, fov=90, location=[0, 10, 0], rotation=dict(pitch=0, yaw=-90, roll=0))


def reference():
    portrait = np.full((200, 200, 3), [125, 150, 200], np.uint8)
    portrait[68:74, 66:90] = [24, 25, 28]
    portrait[90:93, 78:82] = [255, 255, 255]
    portrait[127:135, 88:112] = [65, 70, 155]
    lm = np.full((468, 2), [100., 120.])
    for group, center, radius in (
            ([33, 160, 159, 158, 133, 153, 145, 144], [80, 90], [10, 4]),
            ([362, 385, 386, 387, 263, 373, 374, 380], [120, 90], [10, 4]),
            ([61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91], [100, 131], [15, 7]),
            ([70, 63, 105, 66, 107, 55, 65, 52, 53, 46], [78, 71], [13, 3]),
            ([300, 293, 334, 296, 336, 285, 295, 282, 283, 276], [122, 71], [13, 3])):
        angles = np.arange(len(group))*2*np.pi/len(group)
        lm[group] = center + radius*np.c_[-np.cos(angles), np.sin(angles)]
    return portrait, lm


class DetailTests(unittest.TestCase):
    def test_glb_uses_skin_only_and_png_row_order(self):
        scene = trimesh.Scene()
        for name, x in (("Head", 0), ("Eyes", -.03), ("Eyes", .03)):
            shape = trimesh.creation.box([.01, .01, .01])
            shape.apply_translation([x, 1.47, .08])
            mat = trimesh.visual.material.PBRMaterial(name="M_GrayTexture_" + name)
            shape.visual = trimesh.visual.TextureVisuals(uv=np.tile([.3, .8], (len(shape.vertices), 1)),
                                                        material=mat)
            scene.add_geometry(shape)
        with TemporaryDirectory() as folder:
            path = Path(folder)/"test.glb"
            scene.export(path)
            v, _, _, uv, eyes = detail.geometry(path)
        self.assertEqual(len(v), 8)
        np.testing.assert_allclose(uv[0], [.3, .2], atol=1e-6)
        np.testing.assert_allclose(eyes, [[-3, 8, 147], [3, 8, 147]], atol=1e-4)

    def test_camera_and_registration(self):
        points = np.array([[-2., 0, 1], [2., 0, 1]])
        eyes = detail.project(points, CAMERA)
        np.testing.assert_allclose(eyes, [[80, 90], [120, 90]])
        target = np.array([[82., 88.], [125., 92.]])
        np.testing.assert_allclose(detail.register(eyes, eyes, target), target)
        with self.assertRaisesRegex(ValueError, "alignment"):
            detail.register(eyes, eyes, target[::-1])
        with self.assertRaisesRegex(ValueError, "Eye span"):
            detail.register(eyes, eyes, 2*target)

    def test_transfer_protects_eyes_lips_alpha_and_occluded_layer(self):
        plane = np.array([[-10, 0, 10], [10, 0, 10], [10, 0, -10], [-10, 0, -10]])
        vertices = np.vstack((plane, plane-[0, 1, 0]))
        normal = np.tile([0, 1, 0], (8, 1))
        faces = np.array([[0, 1, 2], [2, 3, 0], [4, 5, 6], [6, 7, 4]])
        uv = np.array([[0, 0], [.5, 0], [.5, 1], [0, 1]])
        eyes = np.array([[-2., 0, 1], [2., 0, 1]])
        mesh = (vertices, normal, faces, np.vstack((uv, uv+[.5, 0])), eyes)
        original = np.full((200, 400, 4), [103, 143, 192, 129], np.uint8)
        result, _, info = detail.bake(original, mesh, CAMERA, *reference())
        self.assertLess(int(result[71, 80, 2]), 160)
        self.assertGreater(info["changed_pixels"], 1000)
        for r, c in ((90, 80), (90, 120), (130, 100), (152, 20)):
            np.testing.assert_array_equal(result[r, c], original[r, c])
        np.testing.assert_array_equal(result[:, 200:], original[:, 200:])
        np.testing.assert_array_equal(result[:, :, 3], original[:, :, 3])

    def test_flat_lighting_gradient_is_filtered(self):
        portrait, lm = reference()
        portrait[:] = np.arange(40, 240, dtype=np.uint8)[None, :, None]
        _, layers = detail.fields(portrait, lm)
        self.assertLess(float(np.abs(layers[92:134, 60:130, 1]).max()), .5)


if __name__ == "__main__":
    unittest.main()
