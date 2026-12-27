"""Calibrated synthetic outlines and known sections. No UE or private content."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import body_audit as audit
from reference_views import save


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/"panels.png"
        self.front = np.zeros((340, 240, 4), np.uint8)
        self.side = self.front.copy()
        # Scale 0.5 cm/px, floor row 330. Disjoint arms and legs meet at the torso.
        self.front[10:90, 108:132] = 255
        self.front[74:90, 60:180] = 255
        self.front[90:194, 92:148] = 255
        self.front[90:202, 60:76] = self.front[90:202, 164:180] = 255
        self.front[194:330, 92:108] = self.front[194:330, 132:148] = 255
        self.side[10:194, 100:140] = 255
        self.side[194:330, 108:132] = 255
        save(self.path, np.hstack([self.front, self.side, self.front]))
        self.inp = dict(body_sheet=str(self.path), height_cm=160)
        self.target = dict(height_cm=160, estimated={"Inseam": 68}, sections={
            k: dict(row=330-2*z, z_cm=z) for k, z in
            zip(audit.REGIONS, (112, 96, 80, 56, 28))})

    def test_interleaved_rows_and_exclusions(self):
        initial = audit.reference_rows(self.inp, self.target)
        rows = audit.reference_rows(self.inp, self.target, offset_cm=.5)
        self.assertFalse({s["row"] for s in initial} & {s["row"] for s in rows})
        reasons = {reason for s in rows for reason in s["excluded"]}
        self.assertTrue({"fit_row", "feet_or_ankles", "shoulders_head_or_hair",
                         "crotch_transition"} <= reasons)
        for s in rows:
            if not s["excluded"]:
                self.assertTrue(all(abs(s["row"]-section["row"]) > 2
                                    for section in self.target["sections"].values()))
                leg = s["region"] in ("Calf", "Thigh")
                self.assertEqual(s["width_cm"], 8 if leg else 28)
                self.assertEqual(s["depth_cm"], 12 if leg else 20)
                if leg:
                    self.assertIn("profile_overlapping_legs", s["flags"])
        held = next(s["row"] for s in rows if not s["excluded"])
        self.target["fit_rows"] = [held]
        updated = audit.reference_rows(self.inp, self.target, offset_cm=.5)
        self.assertIn("fit_row", next(s for s in updated if s["row"] == held)["excluded"])

    def test_occlusions_and_two_views(self):
        self.front[108, 76:92] = 255  # joined sleeve
        self.side[118:123, 138:158] = 255
        self.side[122:134, 150:158] = 255  # hanging lock connected higher up
        self.front[278, 108:132] = 255  # overlapping legs
        save(self.path, np.hstack([self.front, self.side]))
        self.inp["body_panels"] = 2
        # Shift an anchor away from the test row.
        self.target["sections"]["Chest"] = dict(row=100, z_cm=115)
        rows = {s["row"]: s for s in audit.reference_rows(self.inp, self.target)}
        self.assertIn("front_armpit_or_merged_sleeve", rows[108]["excluded"])
        self.assertIn("ambiguous_profile", rows[130]["excluded"])
        self.assertIn("front_merged_or_missing_legs", rows[278]["excluded"])
        self.assertEqual(rows[150]["views_cm"], {"front": 28., "side": 20.})

    def test_invalid_spacing_missing_split_and_calibration(self):
        for spacing, offset in ((0, 0), (1, -1), (1, 1), (.2, 0)):
            with self.assertRaises(ValueError):
                audit.reference_rows(self.inp, self.target, spacing, offset)
        self.target["estimated"] = {}
        rows = audit.reference_rows(self.inp, self.target)
        self.assertTrue(any("missing_leg_split" in s["excluded"] for s in rows))
        self.assertFalse(any(s["region"] in ("Thigh", "Calf") for s in rows))
        self.target["sections"]["Waist"]["row"] -= 4
        with self.assertRaisesRegex(ValueError, "Calibration"):
            audit.reference_rows(self.inp, self.target)

    def test_signed_peak_and_missing_region(self):
        rows = [dict(row=10, z_cm=5, delta_cm=[1., -3.]), dict(row=12, z_cm=4, delta_cm=[-5., 1.])]
        info = audit.summarize(rows)
        self.assertEqual(info["rmse_cm"], 3.)
        self.assertEqual(info["width"]["mean_cm"], -2.)
        self.assertEqual(info["width"]["peak_cm"], -5.)
        self.assertEqual(info["width"]["peak_z_cm"], 4.)
        self.assertEqual(info["depth"]["peak_row"], 10)
        self.assertIsNone(audit.summarize([])["rmse_cm"])

    @unittest.skipUnless(importlib.util.find_spec("trimesh"), "Install requirements-turnaround.txt")
    def test_report_excludes_missing_mesh_sections(self):
        import trimesh
        # No mesh below the hips. Keep both arms. The central torso is 1 cm
        # wider and 2 cm shallower than the reference, giving unambiguous signs.
        mesh = trimesh.util.concatenate([
            trimesh.creation.box([29, 18, 60]).apply_translation([0, 0, 98]),
            *[trimesh.creation.box([8, 12, 64]).apply_translation([x, 0, 96]) for x in (-26, 26)]])
        inputs = {"config.resolved": {"input": self.inp}, "body_measurements": self.target,
                  "body_surface": dict(asset="<test>", vertices=mesh.vertices.tolist(),
                                       triangles=mesh.faces.ravel().tolist())}
        for stem, data in inputs.items():
            (self.root/f"{stem}.json").write_text(json.dumps(data))
        report = audit.run(self.root)
        self.assertGreater(report["exclusions"]["unresolved_mesh_section"], 0)
        self.assertEqual(report["regions"]["Calf"]["count"], 0)
        # Two hanging hands below the pelvis must never stand in for missing legs.
        self.assertEqual(report["regions"]["Thigh"]["count"], 0)
        self.assertEqual(report["regions"]["Chest"]["width"]["mean_cm"], 1)
        self.assertEqual(report["regions"]["Chest"]["depth"]["mean_cm"], -2)
        self.assertEqual(json.loads((self.root/"body_audit.json").read_text()), report)
        html = (self.root/"body_audit.html").read_text(encoding="utf-8")
        self.assertIn("&lt;test&gt;", html)
        self.assertIn('href="#row-', html)
        self.assertIn("No usable sections", html)
