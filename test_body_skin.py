"""Minimal, procedural GLB fixtures. All positions in the test assertions are UE cm."""
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

from body_skin import Skin, _rotation
from scripts.ue.mhp_studio_pose import rotations


def write_fixture(path, weight_type=5121, bad_index=False, hands=False):
    # Deliberately shuffle joint indices and include a non-joint intermediate node.
    nodes = [{"mesh": 0, "skin": 0, "children": [1]},
             {"name": "root", "children": [2]}, {"name": "thigh_l", "children": [3]},
             {"children": [4]}, {"name": "foot_l"}, {"name": "thigh_r", "children": [6]},
             {"name": "foot_r"}]
    nodes[1]["children"].append(5)
    if hands:
        for node in nodes:
            if "name" in node:
                node["name"] = node["name"].replace("thigh_", "lowerarm_").replace("foot_", "hand_")
    joints = [1, 4, 2, 6, 5]
    binary, views, accessors = bytearray(), [], []

    def add(array, kind, component, offset=0):
        while len(binary) % 4:
            binary.append(0)
        view = dict(buffer=0, byteOffset=len(binary), byteLength=array.nbytes)
        if offset:
            view["byteStride"] = array.strides[0]
        a = dict(type=kind, componentType=component, count=len(array),
                 bufferView=len(views), byteOffset=offset)
        if kind == "VEC4" and array.dtype.itemsize < 4 and component == weight_type:
            a["normalized"] = True
        binary.extend(array.tobytes())
        views.append(view)
        accessors.append(a)
        return len(accessors)-1

    ibm = np.tile(np.eye(4, dtype="<f4"), (5, 1, 1))
    ibm[1:, 3, :3] = np.array([[-10, -5, -2], [-10, -85, -2],
                                [10, -5, -2], [10, -85, -2]])/100
    inverse = add(ibm, "MAT4", 5126)
    # Padding at the start of each vertex exercises accessor offset and stride.
    v = np.array([[99, .1, .05, .02], [99, .1, .05, .12], [99, .1, .45, .02]], dtype="<f4")
    position = add(v, "VEC3", 5126, 4)
    dtype = {5121: "u1", 5123: "<u2", 5126: "<f4"}[weight_type]
    k = 1. if weight_type == 5126 else np.iinfo(dtype).max
    attrs = dict(POSITION=position)
    for i, (indices, weights) in enumerate([([1, 1, 2], [k, k, k/3]), ([0, 0, 1], [0, 0, 2*k/3])]):
        ids, w = np.zeros((3, 4), "<u2" if weight_type != 5123 else "u1"), np.zeros((3, 4), dtype)
        ids[:, 0], w[:, 0] = indices, weights
        attrs[f"JOINTS_{i}"] = add(ids, "VEC4", 5123 if weight_type != 5123 else 5121)
        attrs[f"WEIGHTS_{i}"] = add(w, "VEC4", weight_type)
    idx = add(np.array([0, 1, 3 if bad_index else 2], "<u2"), "SCALAR", 5123)
    prim = dict(attributes=attrs, indices=idx)
    data = dict(asset={"version": "2.0"}, nodes=nodes, meshes=[dict(primitives=[prim, prim])],
                skins=[dict(joints=joints, inverseBindMatrices=inverse)],
                buffers=[dict(byteLength=len(binary))], bufferViews=views, accessors=accessors)
    payload = json.dumps(data).encode()
    payload += b" " * (-len(payload) % 4)
    binary.extend(b"\0" * (-len(binary) % 4))
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(payload)+len(binary), len(payload), b"JSON")
                     + payload + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


class SkinTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"fixture.glb"

    def test_axes_weights_and_shared_vertices(self):
        for dtype in (5121, 5123, 5126):
            with self.subTest(dtype=dtype):
                write_fixture(self.path, dtype)
                skin = Skin(self.path)
                self.assertEqual(skin.vertices.shape, (3, 3))
                np.testing.assert_allclose(skin.vertices[1], [10, 12, 5], atol=1e-5)
                np.testing.assert_allclose(skin.pivot("thigh_l"), [10, 2, 85], atol=1e-5)
                np.testing.assert_array_equal(skin.triangles, [[0, 2, 1], [0, 2, 1]])
                np.testing.assert_allclose(skin.influence("thigh_l"), [1, 1, 1])
                np.testing.assert_allclose(skin.influence("foot_l"), [1, 1, 2/3])
                np.testing.assert_array_equal(skin.influence("thigh_r"), [0, 0, 0])
                np.testing.assert_array_equal(skin.pose({}), skin.vertices)

    def test_counterrotation_uses_moved_pivot_and_mixed_weights(self):
        write_fixture(self.path)
        skin = Skin(self.path)
        posed = skin.pose({"leg_spread_deg": 10.})
        r = math.radians(10.)
        foot_change = np.array([80*math.sin(r), 0, 80*(1-math.cos(r))])
        np.testing.assert_allclose(skin.pivot("foot_l", {"leg_spread_deg": 10.})-skin.pivot("foot_l"),
                                   foot_change, atol=1e-5)
        # Foot vertices translate together while maintaining orientation.
        np.testing.assert_allclose(posed[:2]-skin.vertices[:2], [foot_change]*2, atol=1e-5)
        # The half-way point gets a third of thigh motion and two thirds of foot motion.
        np.testing.assert_allclose(posed[2]-skin.vertices[2], foot_change*5/6, atol=1e-5)

    def test_corrupt_file_and_indices(self):
        self.path.write_bytes(b"glTF")
        with self.assertRaisesRegex(ValueError, "Truncated"):
            Skin(self.path)
        write_fixture(self.path, bad_index=True)
        with self.assertRaisesRegex(ValueError, "indices"):
            Skin(self.path)

    def test_turn_in_uses_the_translated_ankle(self):
        write_fixture(self.path)
        skin = Skin(self.path)
        pose = dict(leg_spread_deg=4.)
        previous = skin.pose(pose)
        np.testing.assert_array_equal(previous, skin.pose(dict(pose, foot_turn_in_deg=0.,
                                                               knee_in_deg=0., calf_back_deg=0.)))
        turned = skin.pose(dict(pose, foot_turn_in_deg=30.))
        np.testing.assert_allclose(turned[0], previous[0], atol=1e-5)
        np.testing.assert_allclose(turned[1]-turned[0], [-5., 5.*math.sqrt(3), 0.], atol=1e-5)

    def test_combined_knee_and_ankle_keep_feet_level(self):
        for spread in (-4., 0., 12.):
            for knee in (-6., 0., 6.):
                for back in (0., 14.):
                    for turn in (0., 29.):
                        controls = rotations(dict(leg_spread_deg=spread, foot_turn_in_deg=turn,
                                                  calf_back_deg=back, knee_in_deg=knee))
                        for side, sign in (("l", 1), ("r", -1)):
                            thigh, calf, foot = [_rotation(*controls.get(n+"_"+side, (0., 0.)))
                                                 for n in ("thigh", "calf", "foot")]
                            shin = np.array((0., 0., -40.))
                            if back:
                                self.assertLess((calf @ shin)[1], 0.)
                            if knee:
                                self.assertLess((calf @ shin)[0]*knee*sign, 0.)
                            expected = _rotation(0., 0., sign*turn)
                            np.testing.assert_allclose(foot @ calf @ thigh, expected, atol=1e-12)

    def test_hand_scale_and_independent_bind_surface(self):
        write_fixture(self.path, hands=True)
        skin = Skin(self.path)
        scaled = skin.pose({}, hand_scale=.75)
        np.testing.assert_allclose(scaled[1], [10, 9.5, 5], atol=1e-5)
        np.testing.assert_allclose(scaled[2], [10, 2, 45-40*.25*2/3], atol=1e-5)
        np.testing.assert_allclose(skin.pivot("hand_l", {}, .75), [10, 2, 5], atol=1e-5)
        changed = skin.with_delta(np.ones_like(skin.vertices))
        np.testing.assert_allclose(changed.pose({}, .75)[1], scaled[1]+.75, atol=1e-5)
        np.testing.assert_allclose(skin.pose({}, .75), scaled, atol=1e-5)
        with self.assertRaises(ValueError):
            skin.with_delta([1, 2, 3])
