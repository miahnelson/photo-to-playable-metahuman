"""Synthetic, redistribution-safe turnaround and geometric verification tests."""
import json
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import body_sheet
import body_photo
import body_compare


class SheetTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.panel = np.zeros((540, 300, 4), np.uint8)
        for x, y, w, h in [(125, 20, 50, 85), (95, 95, 110, 95), (110, 190, 80, 60),
                           (94, 248, 112, 50), (95, 295, 46, 225), (159, 295, 46, 225)]:
            self.panel[y:y+h, x:x+w] = [30, 44, 62, 255]
        profile = self.panel.copy()
        profile[:, :, :] = 0
        profile[20:520, 118:182] = [30, 44, 62, 255]
        self.path = self.root/"test.png"
        cv2.imwrite(str(self.path), np.hstack([self.panel, profile, self.panel]))
        self.inp = dict(body_sheet=str(self.path), height_cm=160,
                        body_guides=dict(shoulders=[[95, 98], [205, 98]], hip_row=270))

    def test_dimensions_and_overrides(self):
        cfg = {"input": self.inp, "conform": {"body_constraints": {"Waist": 72}}}
        body_photo.fit(cfg, self.root)
        report = json.loads((self.root/"body_measurements.json").read_text())
        self.assertEqual(report["effective"]["Waist"], 72)
        self.assertAlmostEqual(report["sections"]["Chest"]["width_cm"], 35.2)
        self.assertAlmostEqual(report["sections"]["Hip"]["depth_cm"], 20.48)
        self.assertAlmostEqual(report["effective"]["Inseam"], 71.0)
        self.assertIn("Calf", report["estimated"])
        self.assertTrue((self.root/"body_back.png").exists())

    def test_gray_mannequin_shadow_and_deterministic_mask(self):
        img = np.full((512,260,3),77,np.uint8)
        cv2.ellipse(img,(130,255),(48,222),0,0,360,(153,153,153),-1)
        img[180:260,105:153] = 77
        mask = body_sheet.mannequin_mask(img)
        self.assertTrue(mask[200,125])
        self.assertFalse(mask[200,25])
        np.testing.assert_array_equal(body_sheet.mannequin_mask(img),mask)
        with self.assertRaises(ValueError):
            body_sheet.mannequin_mask(np.full_like(img,130))

    def test_preapproval_board_and_shape_binding(self):
        from mannequin_review import analyze
        from reference_package import Package
        spec = self.root/"form.json"
        layout = {k:[["front","left_profile","back"]] for k in ("body","mannequin")}
        spec.write_text(json.dumps(dict(name="Demo",sheets=layout,description="Demo.",art_style="clay",
                                        rest_pose="A-pose",limits="Solid opaque figure.")))
        p = Package(spec)
        p.add("body",self.path,supplied=True)
        form = p.add("mannequin",self.path,supplied=True)
        p.inspect("mannequin",form["id"])
        board = analyze(p,160,self.inp["body_guides"])
        self.assertTrue(board.is_file())
        result = json.loads(board.with_suffix(".json").read_text())
        self.assertAlmostEqual(result["sections"]["Hip"]["width"]["change_cm"],0)
        self.assertEqual(p.pending(),"mannequin")
        p.approve(form["id"],"mannequin")
        inputs = dict(height_cm=160,mannequin_guides=self.inp["body_guides"])
        p.bind(inputs)
        sections,_,_ = body_sheet.measure(inputs)
        self.assertAlmostEqual(sections["Hip"]["depth_cm"],20.48)

    def test_approved_package_to_preview(self):
        from reference_package import Package
        from run import resolve_config
        spec = self.root/"brief.json"
        spec.write_text(json.dumps(dict(name="Test", sheets={"body": [["front", "left_profile", "back"]]})))
        p = Package(spec)
        entry = p.add("body", self.path, supplied=True)
        config = self.root/"config.json"
        inp = dict(self.inp, reference_package=spec.name)
        inp.pop("body_sheet")
        paths = dict(ue_project="project", ue_editor="editor", blender="blender", work_dir="work")
        config.write_text(json.dumps(dict(input=inp, paths=paths, name="Test")))
        self.assertIsNone(p.pending())
        cfg, paths, _ = resolve_config(config, refine=True)
        self.assertEqual(cfg["reference_revision"], p.bind({}))
        report = json.loads((Path(paths["work"])/"body_measurements.json").read_text())
        self.assertAlmostEqual(report["sections"]["Chest"]["width_cm"], 35.2)
        self.assertAlmostEqual(report["sections"]["Hip"]["depth_cm"], 20.48)

    def test_merged_arms_and_pose(self):
        image = cv2.imread(str(self.path), cv2.IMREAD_UNCHANGED)
        image[90:175, 52:248] = [20, 40, 80, 255]
        cv2.imwrite(str(self.path), image)
        self.inp.pop("body_guides")
        pts = np.zeros((33, 2))
        pts[11:13] = [[95,98], [205,98]]
        pts[23:25, 1] = 270
        with patch.object(body_sheet, "pose_points", return_value=pts):
            sections, _, _ = body_sheet.measure(self.inp)
        self.assertAlmostEqual(sections["Chest"]["width_cm"], 35.2)

    def test_missing_panel_and_invalid_guides(self):
        self.inp["body_guides"]["floor"] = 15
        with self.assertRaises(ValueError):
            body_sheet.measure(self.inp)
        cv2.imwrite(str(self.path), np.zeros((600, 900, 3), np.uint8))
        with self.assertRaisesRegex(ValueError, "foreground"):
            body_sheet.measure(self.inp)

    @unittest.skipUnless(importlib.util.find_spec("trimesh"), "Install requirements-turnaround.txt")
    def test_mesh_section_excludes_arms(self):
        import trimesh
        torso = trimesh.creation.box([30, 20, 50])
        arm = trimesh.creation.box([8, 8, 50])
        arm.apply_translation([25, 0, 0])
        mesh = trimesh.util.concatenate([arm, torso])
        np.testing.assert_allclose(body_compare.sections_at(mesh, 1, "Chest"), [30,20])
        self.assertIsNone(body_compare.sections_at(mesh, 60, "Chest"))
        surface = dict(asset="test", vertices=mesh.vertices.tolist(), triangles=mesh.faces.tolist())
        target = dict(height_cm=170, sections={"Chest": dict(z_cm=1, width_cm=29, depth_cm=22,
                                                            views_cm={"front": 29, "side": 22})})
        (self.root/"body_surface.json").write_text(json.dumps(surface))
        (self.root/"body_measurements.json").write_text(json.dumps(target))
        result = body_compare.compare(self.root)
        self.assertEqual(result["sections"]["Chest"]["delta_cm"], [1, -2])
        self.assertTrue((self.root/"body_comparison.html").is_file())

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "Install requirements-turnaround.txt")
    def test_neutral_warp_preserves_topology(self):
        import face_sheet
        cv2.imwrite(str(self.root/"portrait.png"), self.panel)
        (self.root/"camera.json").write_text('{"location":[0,95,145],"fov":20}')
        (self.root/"head_ue.txt").write_text("3 1\n-1 5 145 1 5 145 0 5 144\n0 1 2\n")
        pts = np.random.default_rng(0).uniform(300, 700, (468, 2))
        with patch.object(face_sheet, "landmarks", return_value=pts):
            face_sheet.prepare(dict(face_sheet=str(self.path)), self.root)
        header, v, tri = (self.root/"head_ue.txt").read_text().splitlines()
        self.assertEqual((header,tri), ("3 1","0 1 2"))
        np.testing.assert_allclose(np.fromstring(v, sep=" "), [-1,5,145,1,5,145,0,5,144])
