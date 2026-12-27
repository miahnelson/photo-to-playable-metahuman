import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

import run


class BodyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = json.loads(Path("config.example.json").read_text())
        self.cfg["input"].update(body_photo="front.png", height_cm=180)
        self.image = np.zeros((660, 320, 4), np.uint8)
        for left, top, right, bottom in [(130,30,190,130),(100,130,220,230),
                                         (110,230,210,290),(95,290,225,350),
                                         (100,350,150,630),(170,350,220,630)]:
            self.image[top:bottom,left:right] = (120,180,210,255)
        cv2.imwrite(str(self.root/"front.png"), self.image)

    def resolve(self):
        path = self.root/"photo.json"
        path.write_text(json.dumps(self.cfg))
        _, paths, resolved = run.resolve_config(path)
        self.assertTrue((Path(paths["work"])/"body_front.png").exists())
        return json.loads(Path(resolved).read_text())["conform"]["body_constraints"]

    def test_front(self):
        self.assertEqual(self.resolve(), {"Chest":97.9,"Waist":83.8,"Hip":106.6,"Height":180})

    def test_side_and_override(self):
        cv2.imwrite(str(self.root/"side.png"), cv2.resize(self.image,(224,660)))
        self.cfg["input"]["body_side"]="side.png"
        self.cfg["conform"]["body_constraints"]={"Waist":80}
        result=self.resolve()
        self.assertEqual(result["Waist"],80)
        self.assertAlmostEqual(result["Chest"],96.9,delta=.3)

    def test_opaque(self):
        cv2.imwrite(str(self.root/"front.png"),self.image[:,:,:3])
        self.assertAlmostEqual(self.resolve()["Waist"],83.8,delta=1)

    def test_rejected(self):
        for key,val in [("height_cm",None),("body_photo","missing.jpg")]:
            with self.subTest(key=key), self.assertRaises(SystemExit):
                old=self.cfg["input"][key]
                self.cfg["input"][key]=val
                try:
                    self.resolve()
                finally:
                    self.cfg["input"][key]=old
        self.cfg["conform"]["body_mesh"]="/Game/Test"
        with self.assertRaises(SystemExit):
            self.resolve()

    def test_project_version_and_existing_character(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        engine = self.root/"Engine"
        editor = engine/"Binaries/Win64/UnrealEditor.exe"
        editor.parent.mkdir(parents=True)
        editor.touch()
        (engine/"Build").mkdir()
        (engine/"Build/Build.version").write_text('{"MajorVersion":5,"MinorVersion":9}')
        project = self.root/"Game.uproject"
        self.cfg["paths"].update(ue_editor=str(editor), blender=str(editor), ue_project=str(project))
        self.cfg["conform"]["from_character"]="/Game/Base"
        self.cfg["input"].update(body_photo=None, obj=None)
        plugins = [{"Name": name, "Enabled":True} for name in
                   ("PythonScriptPlugin","EditorScriptingUtilities","MetaHumanCharacter")]
        with redirect_stdout(StringIO()), patch.object(run, "MIN_FREE_GB", 0):
            for version in ("5.8", "5.9"):
                project.write_text(json.dumps({"EngineAssociation":version,"Plugins":plugins}))
                path = self.root/"cfg.json"
                path.write_text(json.dumps(self.cfg))
                cfg, paths, _ = run.resolve_config(path)
                self.assertEqual(run.check(cfg,paths,["conform"]), version=="5.9")
            cfg["conform"].pop("from_character")
            self.assertFalse(run.check(cfg, paths, ["conform"]))
            mh = Path(paths["mh"])
            mh.mkdir()
            for filename in ("head_ue.txt", "portrait.png", "camera.json"):
                (mh / filename).touch()
            self.assertTrue(run.check(cfg, paths, ["conform"]))
            self.assertFalse(run.check(cfg, paths, ["prep", "conform"]))
