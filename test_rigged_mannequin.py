"""Synthetic binding checks and an optional Blender import and deformation test.

blender -b --factory-startup --python-exit-code 1 -P test_rigged_mannequin.py -- FIT_FOLDER
"""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np


def check_blender(folder):
    """Run only inside a new background Blender session. Never save a scene."""
    import bpy
    from mathutils import Quaternion
    from mathutils.kdtree import KDTree
    if not bpy.app.background:
        raise RuntimeError("Run this check in background mode")
    with np.load(folder/"mesh.npz", allow_pickle=False) as data:
        points, triangles = data["vertices"], data["faces"]
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str((folder/"rigged_mannequin.glb").resolve()))
    objects = set(bpy.data.objects)-before
    armature, = [o for o in objects if o.type == 'ARMATURE']
    # Blender's glTF importer can create an extra bone display mesh.
    mesh, = [o for o in objects if o.type == 'MESH' and o.find_armature() == armature]
    if len(mesh.data.polygons) != len(triangles):
        raise ValueError("Missing skin or incorrect triangle count")

    def surface():
        bpy.context.view_layer.update()
        obj = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return np.array([obj.matrix_world @ v.co for v in obj.data.vertices])*100

    rest = surface()
    if rest.shape != points.shape:
        raise ValueError("Blender changed the vertex count")
    tree = KDTree(len(rest))
    for i, xyz in enumerate(rest):
        tree.insert(xyz, i)
    tree.balance()
    error = max(tree.find(xyz)[2] for xyz in points)
    if error > .005:
        raise ValueError(f"Rest surface changed by {error} cm")
    elbow = armature.pose.bones["lowerarm_l"]
    elbow.rotation_mode = 'QUATERNION'
    elbow.rotation_quaternion = Quaternion((0.,0.,1.), np.radians(32.))
    displacement = np.linalg.norm(surface()-rest, axis=1)
    moved = int(np.count_nonzero(displacement>.1))
    if moved < 30 or moved > len(rest)//2 or displacement.max()<3.:
        raise ValueError("Elbow flex failed or affected the whole mesh")
    print("MANNEQUIN TEST",json.dumps(dict(joints=len(armature.data.bones), vertices=len(rest),
            triangles=len(triangles), max_error_cm=float(error), moved=moved,
            max_displacement_cm=float(displacement.max()))))


class BindingTests(unittest.TestCase):
    def setUp(self):
        from body_skin import Skin
        from test_body_skin import write_fixture
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        path = self.folder/"likeness/body.glb"
        path.parent.mkdir()
        write_fixture(path)
        self.body = Skin(path)
        self.pose = dict(leg_spread_deg=4., foot_turn_in_deg=11.)
        (self.folder/"pose.json").write_text(json.dumps(dict(self.pose,side_offset_cm=1.5)))
        self.delta = np.ones_like(self.body.vertices)*.25
        self.surface = self.folder/"surface_delta.json"
        self.surface.write_text(json.dumps(dict(vertices=self.body.vertices.tolist(),delta=self.delta.tolist())))
        posed = self.body.with_delta(self.delta).pose(self.pose)
        self.xyz = posed*[-1.,-1.,1.] - [0.,1.5,0.]
        np.savez(self.folder/"mesh.npz", vertices=self.xyz, faces=np.array([[0,1,2]]))

    def test_rebound_geometry_weights_and_real_joint_pivots(self):
        from body_skin import Skin
        from rigged_mannequin import export
        result = export(self.folder, self.folder)
        rebound = Skin(result["output"])
        self.assertEqual(len(rebound._bones), 5)
        np.testing.assert_array_equal(rebound.triangles, [[0,2,1]])
        # Skin expresses glTF depth as +Y. Blender's forward direction is -Y.
        np.testing.assert_allclose(rebound.vertices, self.xyz*[1.,-1.,1.], atol=.00001)
        pivot = self.body.pivot("foot_l", self.pose)*[-1.,1.,1.]+[0.,1.5,0.]
        np.testing.assert_allclose(rebound.pivot("foot_l"), pivot, atol=.00001)
        np.testing.assert_allclose(rebound.influence("foot_l"), [1.,1.,2/3], atol=1e-6)
        np.testing.assert_allclose(rebound.influence("root"), 1., atol=1e-6)

    def test_head_cap_combines_facial_weights(self):
        from rigged_mannequin import transfer
        def source(points, bones, parents, indices, weights):
            return SimpleNamespace(vertices=points, _bones=bones, _parents=parents,
                                   _nodes=list(bones), _groups=[(np.array(indices),np.array(weights))],
                                   pose=lambda *args:points, pivot=lambda *args:np.zeros(3))
        body = source(np.array([[0.,0.,0.]]), {"neck_01":0,"head":1}, {1:0},
                      [[0,0,0,0]], [[1.,0.,0.,0.]])
        face = source(np.array([[0.,0.,1.],[0.,0.,10.]]),
                      {"neck_01":0,"head":1,"jaw":2,"lip":3}, {1:0,2:1,3:2},
                      [[0,1,2,3],[0,1,2,3]], [[.8,.1,.1,0.],[0.,.2,.6,.2]])
        sample = np.array([[0.,0.,0.],[0.,0.,1.],[0.,0.,11.]])
        with patch("rigged_mannequin.Skin", return_value=face):
            ids, weights, stats = transfer(sample, body, {}, 1., "test.glb")
        self.assertEqual(stats["cap_vertices"], 1)
        self.assertEqual(stats["collar_vertices"], 1)
        np.testing.assert_array_equal(ids[-1], [1,0,0,0])
        np.testing.assert_allclose(weights[-1], [1.,0.,0.,0.])
        np.testing.assert_allclose(weights[1], [.8,.2,0.,0.])

    def test_stale_delta_rejected(self):
        from rigged_mannequin import export
        self.surface.write_text(json.dumps(dict(vertices=self.xyz.tolist(), delta=self.delta.tolist())))
        with self.assertRaisesRegex(ValueError, "do not match"):
            export(self.folder, self.folder)
        self.assertFalse((self.folder/"rigged_mannequin.glb").exists())

    def test_smoothing_keeps_original_weld_ids_and_edited_positions(self):
        from body_skin import Skin
        from rigged_mannequin import export
        fitted = self.xyz + [2., -.5, .4]
        np.savez(self.folder/"mesh.npz", vertices=fitted, bind_vertices=self.xyz, faces=np.array([[0,1,2]]))
        result = export(self.folder, self.folder)
        self.assertEqual(result["mapping"], "stored")
        rebound = Skin(result["output"])
        np.testing.assert_allclose(rebound.vertices, fitted*[1.,-1.,1.], atol=.00001)
        np.testing.assert_allclose(rebound.influence("foot_l"), [1.,1.,2/3], atol=1e-6)

    def test_wrong_pose_rejected(self):
        from rigged_mannequin import export
        (self.folder/"pose.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "disagree"):
            export(self.folder, self.folder)


if __name__ == "__main__":
    if "--" in sys.argv:
        check_blender(Path(sys.argv[sys.argv.index("--")+1]))
    else:
        unittest.main()
