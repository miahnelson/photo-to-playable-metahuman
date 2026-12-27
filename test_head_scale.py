"""Exercise the UE 5.9 headscale stage and studio graph using synthetic pins and assets."""
import math
import os
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

from scripts.ue import mhp_common as common, mhp_headscale as head, mhp_studio_pose as studio


class Properties:
    def __init__(self, **properties):
        self.props = properties
        self.pins = {}

    def get_editor_property(self, name):
        return self.props[name]

    def set_editor_property(self, name, value):
        self.props[name] = value


def pin(node, name, direction):
    return node.pins.setdefault((name, direction), NS(owner=node, links=[], value=None))


def connect(a, b):
    a.links.append(b)
    b.links.append(a)
    return True


def unlink(p):
    for other in p.links:
        other.links.remove(p)
    p.links.clear()


def write_pin(p, value):
    p.value = value
    return True


class Graph:
    classes = {"LocalToComponent": "LocalToComponentSpace",
               "ComponentToLocal": "ComponentToLocalSpace", "Transform(Modify)Bone": "ModifyBone"}

    def __init__(self):
        self.nodes = []
        root = self.create_node_from_name("Root", None, [])
        self.output = pin(root, "Result", "INPUT")
        self.source = pin(Properties(), "Pose", "OUTPUT")
        connect(self.source, self.output)

    def create_node_from_name(self, name, location, args):
        name = name.split("|")[-1]
        cls = type("AnimGraphNode_"+self.classes.get(name, name), (Properties,), {})
        node = cls(node=Properties(bone_to_modify=Properties()))
        self.nodes.append(node)
        return node

    def list_all_nodes(self):
        return self.nodes

    def list_nodes_with_errors(self):
        return []

    def controls(self):
        return {n.props["node"].props["bone_to_modify"].props["bone_name"]: n
                for n in self.nodes if type(n).__name__ == "AnimGraphNode_ModifyBone"}


class ScaleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(name="Synthetic", paths=dict(work_dir=tmp.name, ue_project=str(self.root/"Demo.uproject")),
                        play=dict(head_scale_pct=90), snapshot={})
        self.paths = common.derive(self.cfg)
        self.library = {}
        self.stage = NS(info={}, L=lambda msg: None, finish=lambda: None)
        self.source = self.paths["abp_nocr"]

        def duplicate(source, dest):
            self.assertEqual(source, self.source)
            self.assertNotIn(dest, self.library)
            bp = NS(get_path_name=lambda:dest+".Object", graph=Graph())
            self.library[dest] = bp
            return bp

        self.pins = NS(list_connected_pins=lambda p: p.links, get_owning_node=lambda p:p.owner,
                       try_create_connection=connect, set_pin_value=write_pin, break_pin_links=unlink)
        assets = NS(does_asset_exist=self.library.__contains__, duplicate_asset=duplicate,
                    save_loaded_asset=lambda bp, **kwargs:True)
        ue = NS(EditorAssetLibrary=assets, BlueprintGraphPinLibrary=self.pins,
                BlueprintEditorLibrary=NS(find_graph=lambda bp, name:bp.graph, compile_blueprint=lambda bp:None),
                BlueprintGraphEditor=NS(get_graph_editor=lambda graph:graph),
                SystemLibrary=NS(quit_editor=lambda:None), log_warning=lambda msg:None,
                load_asset=self.library.get, load_class=lambda _, name:name,
                Vector=lambda *args:args, Vector2D=lambda *args:args, Rotator=lambda **kwargs:kwargs,
                BoneControlSpace=NS(BCS_BONE_SPACE=1, BCS_COMPONENT_SPACE=2),
                BoneModificationMode=NS(BMM_REPLACE=3, BMM_ADDITIVE=4),
                RelativeTransformSpace=NS(RTS_COMPONENT=1), GroomComponent=object)
        api = NS(load=lambda:self.cfg, derive=common.derive, class_path=common.class_path,
                 Stage=lambda *args:self.stage)
        self.modules = {"unreal":ue, "mhp_common":api, "mhp_headscale":head,
                        "mhp_motion_graph":NS(pin=pin, connect=connect)}

    def run_stage(self):
        folder = Path(common.__file__).parent
        with patch.dict(sys.modules, self.modules), patch.object(sys, "path", sys.path.copy()), \
                patch.dict(os.environ, MHP_SCRIPTS=str(folder)):
            runpy.run_path(str(folder/"ue_tp_headscale.py"))

    def test_gameplay_stage_rerunnable(self):
        self.run_stage()
        self.assertTrue(self.stage.ok)
        self.assertFalse(self.stage.info["reused"])
        graph = self.library[self.paths["abp_headscale"]].graph
        self.assertEqual(len(graph.nodes), 4)
        self.run_stage()
        self.assertTrue(self.stage.ok)
        self.assertTrue(self.stage.info["reused"])
        self.assertEqual(len(graph.nodes), 4)
        node = graph.controls()["head"]
        self.assertEqual(node.props["node"].props["scale"], (.9, .9, .9))
        self.assertEqual(pin(node, "Scale", "INPUT").value, "0.9,0.9,0.9")
        self.assertEqual(len(graph.output.links), 1)
        self.assertTrue(all(self.stage.info["connections"]))

    def test_scale_pin_failure_fails_stage(self):
        self.pins.set_pin_value = lambda p, value: False
        self.run_stage()
        self.assertFalse(self.stage.ok)

    def test_legacy_nested_scale_is_bypassed(self):
        self.run_stage()
        graph = self.library[self.paths["abp_headscale"]].graph
        inner = graph.controls()["head"].props["node"].props["bone_to_modify"]
        inner.props["bone_name"] = "hand_l"
        self.run_stage()
        self.assertEqual(self.stage.info["bypassed"], 0)
        # Simulate an earlier version adding a new wrap every time it ran.
        inner.props["bone_name"] = "head"
        self.run_stage()
        self.assertTrue(self.stage.ok)
        self.assertEqual(self.stage.info["bypassed"], 1)
        self.assertEqual(len(graph.source.links), 1)
        self.run_stage()
        self.assertEqual(self.stage.info["bypassed"], 0)

    def test_review_uses_an_isolated_post_process_copy(self):
        self.source = "/Game/Project/ABP_Post"
        asset = self.root/"Content/Project/ABP_Post.uasset"
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b"post process, hands, springs")
        post = NS(get_path_name=lambda:self.source+".ABP_Post_C")
        body = Properties(skeletal_mesh_asset=Properties(post_process_anim_blueprint=post))
        with patch.dict(sys.modules, self.modules):
            first = head.jog_override(self.cfg, self.paths, body)
            again = head.jog_override(self.cfg, self.paths, body)
            self.assertEqual(first["asset"], again["asset"])
            self.assertTrue(again["reused"])
            self.assertTrue(first["asset"].startswith(self.paths["play_pkg"]+"/ABP_JogHead_"))
            self.assertEqual(first["source"], self.source)
            self.assertEqual(first["scale"], .9)
            self.assertEqual(asset.read_bytes(), b"post process, hands, springs")
            asset.write_bytes(b"changed post process")
            changed = head.jog_override(self.cfg, self.paths, body)
            self.assertNotEqual(changed["asset"], first["asset"])

    def test_studio_includes_both_scales_and_camera(self):
        source = self.root/"Content"/(self.paths["abp_nocr"][6:]+".uasset")
        source.parent.mkdir(parents=True)
        source.write_bytes(b"reference template")
        base = studio.plan(self.cfg, self.paths)[2]
        self.assertNotEqual(base, studio.plan(self.cfg, dict(self.paths, head_scale=1.))[2])
        self.cfg["snapshot"]["studio_pose"] = dict(spine_forward_deg=5., hand_down_deg=9.,
                                                   leg_spread_deg=2., foot_turn_in_deg=12.)
        paths = dict(self.paths, body_motion=dict(hand_scale=.82))
        with patch.dict(sys.modules, self.modules):
            name = studio.make(self.cfg, paths, lambda msg:None)
        controls = self.library[name.split(".")[0]].graph.controls()
        for bone, value in (("head", .9), ("hand_l", .82), ("hand_r", .82)):
            self.assertEqual(controls[bone].props["node"].props["scale"], (value,)*3)
        self.assertEqual(controls["hand_l"].props["node"].props["rotation"]["pitch"], -9.)
        self.assertEqual(controls["foot_r"].props["node"].props["rotation"],
                         dict(pitch=2., yaw=-12., roll=0.))
        self.assertEqual([float(x) for x in pin(controls["foot_l"], "Rotation", "INPUT").value.split(",")],
                         [-2., 12., 0.])
        self.assertEqual(head.face_frame(34., .9), (30.6, 1.35))

    def test_video_replaces_gameplay_graph_and_checks_each_jog_frame(self):
        folder = Path(common.__file__).parent
        self.cfg["review_video"] = dict(folder=str(self.root), frames=2, fps=24)
        ue, actor, body, face = (MagicMock() for _ in range(4))
        body.get_name.return_value = "Body"
        body.get_position.return_value = 0.
        # UE 5.9 resets the active animation on a post-process override.
        # A subsequent seek will stay at zero until play_animation runs.
        playing = False

        def override(*args):
            nonlocal playing
            playing = False

        def play(*args):
            nonlocal playing
            playing = True

        def seek(seconds, notify):
            body.get_position.return_value = seconds if playing else 0.

        body.set_override_post_process_anim_bp.side_effect = override
        body.play_animation.side_effect = play
        body.set_position.side_effect = seek
        body.get_socket_location.return_value.z = 0.
        ue.GameplayStatics.get_time_seconds.return_value = 0.
        actor.get_components_by_class.return_value = [body, face]
        ue.get_editor_subsystem.return_value.spawn_actor_from_object.return_value = actor
        review = ue.load_class.return_value
        body.get_post_process_instance.return_value.get_class.return_value = review
        scale = NS(x=.9, y=.9, z=.9)
        for mesh in (body, face):
            mesh.get_bone_index.return_value = 1
            mesh.get_socket_transform.return_value.scale3d = scale
        modules = dict(self.modules, unreal=ue)
        with patch.dict(sys.modules, modules), patch.object(sys, "path", sys.path.copy()), \
                patch.dict(os.environ, MHP_SCRIPTS=str(folder)), \
                patch.object(head, "jog_override", return_value=dict(asset="/Game/Review")):
            video = runpy.run_path(str(folder/"ue_video.py"))
            state = video["st"]
            state.update(anim=object(), cycles=1, duration=1., center=MagicMock(), distance=300.,
                         actor=actor, face=face, cam=MagicMock(), fill=MagicMock(), head_samples=[])
            video["pose"](-1)
            body.play_animation.assert_called_once_with(state["anim"], False)
            body.set_override_post_process_anim_bp.assert_called_once_with(review, True)
            state["check_seam"] = True
            for part in (body, face):
                part.get_socket_location.return_value = NS(x=0., y=0., z=0.)
            for frame in (0, 1):
                state["frame"] = frame
                video["pose"](frame)
                if frame == 1:
                    face.get_socket_transform.return_value.scale3d = NS(x=1., y=1., z=1.)
                state["ticks"] = 11
                video["tick"](.01)
                check = self.stage.info["head_scale"]
                self.assertEqual(check["samples"], frame+1)
                self.assertEqual(check["matched"], frame == 0)
            self.assertFalse(self.stage.ok)
            self.assertEqual(self.stage.info["max_joint_gap_cm"], 0.)
            face.get_socket_location.return_value = NS(x=.3, y=0., z=0.)
            state.update(phase="settle", ticks=11)
            video["tick"](.01)
            self.assertEqual(self.stage.info["max_joint_gap_cm"], .3)
            ue.AutomationLibrary.take_high_res_screenshot.assert_called_once()

    def test_variant_names(self):
        self.assertTrue(self.paths["play_pkg"].endswith("/Play_HS90"))
        self.assertTrue(self.paths["abp_final"].endswith("_NoCR_HS90"))
        self.cfg["play"]["head_scale_pct"] = None
        base = common.derive(self.cfg)
        self.assertEqual(base["abp_final"], self.paths["abp_nocr"])
        self.assertTrue(base["play_pkg"].endswith("/Play"))
        self.assertEqual(head.settings(90), head.settings(90.))
        self.assertNotEqual(head.settings(90)[1], head.settings(90.5)[1])
        for bad in (0, -10, True, "90", math.nan, math.inf):
            with self.assertRaises(ValueError):
                head.settings(bad)

    def test_live_face_and_groom_inherit_head_scale_once(self):
        unit = NS(x=1., y=1., z=1.)
        scale = NS(x=.9, y=.9, z=.9)
        body = NS(get_bone_index=lambda name: 7, get_world_scale=lambda: unit,
                  get_socket_transform=lambda name, mode:NS(scale3d=scale))
        groom = NS(get_attach_parent=lambda: body, get_attach_socket_name=lambda:"head",
                   get_name=lambda:"Hair", get_world_scale=lambda: NS(x=.45, y=.45, z=.45))
        actor = NS(get_components_by_class=lambda cls:[groom])
        with patch.dict(sys.modules, self.modules):
            sample = head.sample(actor, body, body, dict(scale=.5))
        self.assertTrue(head.report([sample], .9)["matched"])
        self.assertFalse(head.report([sample, dict(sample, face=(1.,)*3)], .9)["matched"])
        self.assertFalse(head.report([dict(sample, groom=(.81,)*3)], .9)["matched"])
