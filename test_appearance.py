"""Synthetic image crops and file names only. No Epic assets or Unreal runtime."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import appearance as a
from reference_package import Package
from reference_views import save


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        engine = self.root/"Engine"
        (engine/"Build").mkdir(parents=True)
        (engine/"Build"/"Build.version").write_text('{"MajorVersion": 5, "MinorVersion": 9}')
        self.editor = engine/"Binaries"/"Win64"/"UnrealEditor.exe"
        optional = engine/"Plugins"/"MetaHuman"/"MetaHumanCharacter"/"Content"/"Optional"
        self.hair = optional/"Grooms"/"Bindings"/"Hair"
        self.hair.mkdir(parents=True)
        (self.hair/"WI_Hair_S_LowPonytail.uasset").write_bytes(b"fixture")
        (self.hair/"WI_Hair_L_Straight.uasset").write_bytes(b"fixture")
        (self.hair/"WI_Hair_Fake.uasset").touch()
        (optional/"Clothing").mkdir()
        (optional/"Clothing"/"WI_DefaultGarment.uasset").write_bytes(b"fixture")
        self.image = self.root/"head.png"
        self.pixels = np.full((32, 48, 4), [30, 40, 55, 255], dtype=np.uint8)
        save(self.image, self.pixels)
        self.config = self.root/"hero.json"
        self.cfg = dict(name="Hero", paths=dict(work_dir="work", ue_editor=str(self.editor)),
                        input={"face_sheet": self.image.name}, look=dict(blush=.2))
        self.config.write_text(json.dumps(self.cfg))
        self.plan = dict(query={"hair": "long high ponytail", "outfits": "flight suit"},
                         select={"hair": "WI_Hair_S_LowPonytail"},
                         samples={"Hair": {"source": "face_sheet", "box": [0, 0, 15, 15], "target": "hair"}})

    def test_inventory_and_partial_matches(self):
        items = a.inventory(self.editor)
        self.assertEqual(len(items["hair"]), 2)
        self.assertEqual(items["outfits"], ["WI_DefaultGarment"])
        _, report, _, new = a.propose(self.config, self.plan)
        self.assertEqual(report["search"]["hair"]["matches"],
                         [dict(item="WI_Hair_S_LowPonytail", missing=["high", "long"])])
        self.assertEqual(report["search"]["outfits"]["matches"], [])
        self.assertNotIn("outfits", new)
        self.assertEqual(new["grooms"]["eyebrows"], a.DEFAULTS["eyebrows"])
        with self.assertRaisesRegex(ValueError, "Missing stock item"):
            a.propose(self.config, dict(select={"eyebrows": "WI_Hair_L_Straight"}))

    def test_samples_and_shader(self):
        sample = a.swatch(self.image, [0,0,15,15])[0]
        self.assertEqual(sample["hex"], "#37281E")
        self.assertEqual(sample["srgb"], [55,40,30])
        self.assertEqual(sample["linear_rgb"], [.0382,.02122,.01298])
        self.assertEqual(a.hair_params([55,55,55])["hairMelanin"], .8)
        self.assertEqual(a.hair_params([240,240,240])["WhiteAmount"], 1.)
        for box in ((1,2,3), [0,0,10,33], [0,0,4,4], [3,3,2,2], [0,0,11.0,19]):
            with self.assertRaises(ValueError):
                a.swatch(self.image, box)
        self.pixels[:, :10, 3] = 0
        save(self.image, self.pixels)
        with self.assertRaisesRegex(ValueError, "opaque"):
            a.propose(self.config, self.plan)
        self.pixels[:, :10] = [255,255,255,255]
        save(self.image, self.pixels)
        _, report, _, new = a.propose(self.config, self.plan)
        self.assertNotIn("hair_params", new["look"])
        self.assertTrue(any("mixed colors" in w for w in report["warnings"]))

    def test_export_fresh_revision_only(self):
        old = self.config.read_bytes()
        page = a.process(self.config, self.plan)
        self.assertEqual(a.process(self.config, self.plan), page)
        revision = page.parent.name
        output = self.root/"candidate.json"
        a.process(self.config, self.plan, revision, output)
        updated = a.load(output)
        self.assertEqual(updated["input"], self.cfg["input"])
        self.assertEqual(updated["look"]["blush"], .2)
        self.assertEqual(updated["look"]["hair_params"], a.hair_params([55,40,30]))
        with self.assertRaises(FileExistsError):
            a.process(self.config, self.plan, revision, self.config)
        self.assertEqual(old, self.config.read_bytes())
        with self.assertRaisesRegex(ValueError, "next to"):
            a.process(self.config, self.plan, revision, self.root/"work"/"other.json")
        page.write_text("altered")
        with self.assertRaisesRegex(ValueError, "altered"):
            a.process(self.config, self.plan, revision, output)
        self.pixels[:, :, 1] = 46
        save(self.image, self.pixels)
        with self.assertRaisesRegex(ValueError, "Inputs changed"):
            a.process(self.config, self.plan, revision, output)

    def test_direct_export_saves_review_and_supports_optional_pin(self):
        plan = self.root/"plan.json"
        plan.write_text(json.dumps(self.plan))
        command = ["appearance.py", str(self.config), "export", str(plan)]
        output = self.root/"direct.json"
        with patch.object(sys, "argv", command + [str(output)]), patch("builtins.print"):
            a.main()
        folder, report, _, expected = a.propose(self.config, self.plan)
        self.assertEqual(a.load(output), expected)
        self.assertEqual(a.load(folder/"review.json"), report)
        self.assertTrue((folder/"index.html").is_file())
        another = self.root/"pinned.json"
        with patch.object(sys, "argv", command + [report["revision"], str(another)]), patch("builtins.print"):
            a.main()
        self.assertEqual(a.load(another), expected)
        with self.assertRaises(FileExistsError):
            a.process(self.config, self.plan, output=self.config)
        self.assertEqual(a.load(self.config), self.cfg)

    def test_managed_views(self):
        spec = self.root/"brief.json"
        spec.write_text(json.dumps(dict(name="Hero",sheets={"body":[["front","back"]]})))
        p = Package(spec)
        event = p.add("body", self.image, supplied=True, boxes=[[0,0,24,32],[24,0,48,32]], unreliable=["back"])
        self.config.write_text(json.dumps(dict(self.cfg, input={"reference_package":spec.name})))
        self.assertIsNone(p.pending())
        sample = self.plan["samples"]["Hair"]
        sample["source"] = "body:back"
        with self.assertRaisesRegex(ValueError, "unreliable"):
            a.propose(self.config, self.plan)
        sample["source"] = "body:front"
        _, report, _, _ = a.propose(self.config, self.plan)
        self.assertEqual(report["samples"]["Hair"]["opaque"], 225)
        p.revise("body", "Change fixture")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            a.propose(self.config, self.plan)

    def test_protect_custom_inputs(self):
        for option in (dict(hair={"abc": "strands.abc"}), dict(conform={"from_character": "/Game/Custom"})):
            self.config.write_text(json.dumps(dict(self.cfg, **option)))
            with self.assertRaises(ValueError):
                a.propose(self.config, self.plan)

    def test_outfit_replacement_is_explicit(self):
        self.cfg["outfits"] = ["/Game/Outfits/WI_Jacket.WI_Jacket"]
        self.config.write_text(json.dumps(self.cfg))
        _, report, _, new = a.propose(self.config, {"query": {"outfits": "garment"}})
        self.assertEqual(report["search"]["outfits"]["current"], self.cfg["outfits"])
        self.assertEqual(new["outfits"], self.cfg["outfits"])
        _, report, _, new = a.propose(self.config, {"select": {"outfits": "WI_DefaultGarment"}})
        self.assertEqual(new["outfits"], ["WI_DefaultGarment"])
        self.assertIn("replaces", report["warnings"][-1])
