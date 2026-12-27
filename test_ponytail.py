"""Synthetic scalp and GLB joint fixtures. No licensed assets or DCC installation needed."""
import importlib.util
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from scripts.ue.mhp_common import derive
from scripts.ue import mhp_groom
if importlib.util.find_spec("scipy"):
    import ponytail


class PonytailTests(unittest.TestCase):
    def test_capture_repairs_lost_head_socket_and_preserves_eyes(self):
        actor, body, hair, brow, ue = (Mock() for _ in range(5))
        ue.Vector.side_effect = lambda *v: v
        ue.Rotator.side_effect = lambda **angles: angles
        brow.get_name.return_value = "Eyebrows"
        hair.get_name.return_value = "Hair"
        hair.get_attach_parent.return_value = body
        hair.get_attach_socket_name.side_effect = ["None", "head", "head", "head"]
        hair.get_editor_property.return_value = (1, 1, 1)
        actor.get_components_by_class.return_value = [brow, hair]
        placement = dict(loc=[0, 0, 0], rot=[0, -90, 0], scale=1)
        with patch.dict(sys.modules, unreal=ue):
            for _ in range(2):
                mhp_groom.attach(actor, body, placement, Mock())
        rule = ue.AttachmentRule.KEEP_RELATIVE
        hair.attach_to_component.assert_called_once_with(body, "head", rule, rule, rule, False)
        hair.set_relative_location_and_rotation.assert_called_with(
            (0, 0, 0), dict(roll=0, pitch=-90, yaw=0), False, True)
        brow.attach_to_component.assert_not_called()

    def test_distinct_groom_names(self):
        cfg = dict(name="Actor", paths=dict(work_dir="work"), hair={"abc": "hair.abc"})
        a = derive(cfg)
        self.assertEqual(a["groom_name"], "G_Actor")
        cfg["hair"]["variant"] = "PT_12"
        b = derive(cfg)
        for key in ("groom_name", "groom_path", "groom_nosim_path", "hair_bp"):
            self.assertNotEqual(a[key], b[key])
        self.assertEqual(a["char_path"], b["char_path"])
        cfg["hair"]["variant"] = "../Bad"
        with self.assertRaises(ValueError):
            derive(cfg)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
    def test_joint_transform(self):
        doc = {"nodes":[{"mesh":0,"skin":0,"children":[1]}, {"name":"head","translation":[.01,1.4,-.03]}],
               "meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}],
               "accessors":[{"bufferView":0,"componentType":5126,"type":"VEC3","count":1}],
               "bufferViews":[{"buffer":0,"byteLength":12}]}
        chunk = json.dumps(doc).encode()
        chunk += b" "*(-len(chunk)%4)
        data = struct.pack("<4sIIII", b"glTF",2,40+len(chunk),len(chunk),0x4e4f534a)
        data += chunk + struct.pack("<IIfff",12,0x004e4942,.1,1.6,.2)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"fixture.glb"
            path.write_bytes(data)
            v, center, rotation = ponytail.load_head(path)
        np.testing.assert_allclose(center,[1, -3, 140])
        np.testing.assert_allclose(v,[[10,20,160]])
        np.testing.assert_allclose(rotation,np.eye(3))

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
    def test_head_binding_preserves_rest_pose_in_both_spaces(self):
        origin = np.array([.08, -.48, 141.3])
        basis = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])
        crown = np.array([.03, -4.8, 159.])
        for body_space in (False, True):
            center, attachment = ponytail.placement(origin, basis, body_space)
            np.testing.assert_allclose(center, np.zeros(3) if body_space else origin)
            np.testing.assert_allclose(attachment["rot"], [0, -90, 0])
            inverse = ponytail.Rotation.from_euler(
                "xyz", np.array(attachment["rot"])*[-1, -1, 1], degrees=True).as_matrix()
            local = inverse @ (crown-center) + attachment["loc"]
            np.testing.assert_allclose(origin + basis @ local, crown)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
    def test_repeatable_strands(self):
        points = ponytail.unit(np.random.default_rng(0).normal(size=(8000,3)))*[7.5,9.5,10]+[0,0,150]
        first = ponytail.groom(points,density=.1)
        second = ponytail.groom(points,density=.1)
        self.assertEqual(len(first), 6)
        for (pos,rad),(again,_) in zip(first,second):
            np.testing.assert_array_equal(pos,again)
            self.assertEqual(pos.shape[:2], rad.shape)
            self.assertTrue(np.isfinite(pos).all() and (rad > 0).all())
        self.assertLess(first[1][0][:,-1,1].max(), -7)
        self.assertGreater(first[1][0][:,:,2].max(), 160)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
    def test_sweep_and_full_scalp(self):
        points = ponytail.unit(np.random.default_rng(0).normal(size=(8000,3)))*[7.5,9.5,10]+[0,0,150]
        right = ponytail.groom(points, density=.1, sweep=6.5)
        left = ponytail.groom(points, density=.1, sweep=-6.5)
        tail = right[1][0]
        np.testing.assert_allclose(tail[:,0], left[1][0][:,0])
        np.testing.assert_allclose(left[1][0][:,-1,0] - tail[:,-1,0], 13*(1-np.exp(-6)), atol=1e-5)
        self.assertLess(tail[:,-1,0].mean(), -4.)
        self.assertLess(np.percentile(tail[:,40,0], 5), -8.)
        # No empty patch over 4 degrees in the visible frontal hairline.
        roots = right[0][0][:,0]
        angles = np.arctan2(roots[:,0], roots[:,1])
        bins = np.histogram(angles, np.linspace(-1.3,1.3,41))[0]
        self.assertGreater(bins.min(), 0)
        self.assertLess(np.median(right[-1][1]), .6*np.median(right[0][1]))
