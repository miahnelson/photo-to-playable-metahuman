"""Private-free fixtures for generation requests, review gates and fit inputs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import reference_views as views
from reference_package import Package, STYLE
import run


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = self.root/"concept.png"
        self.board = np.zeros((120, 300, 4), np.uint8)
        for x in (30, 130, 230):
            self.board[10:110, x:x+40] = [44, 55, 66, 255]
        views.save(self.image, self.board)
        self.spec = json.loads(Path(__file__).with_name("references.example.json").read_text())
        self.spec["sheets"] = {k: [["front", "left_profile", "back"]] for k in ("head", "body")}
        self.path = self.root/"draft.json"
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)

    def submit(self, group="body", **options):
        return self.p.add(group, self.image, request=self.p.request()["request"], **options)["id"]

    def accept(self, group="body", **options):
        rev = self.submit(group, **options)
        self.p.inspect(group, rev)
        self.p.approve(group, rev, "Synthetic test approval")
        return rev

    def test_gutters_and_measured_crops(self):
        board = np.vstack([self.board]*2)
        boxes = views.split(board, [["a","b","c"], ["d","e","f"]])
        self.assertEqual(boxes[4], [100, 120, 200, 240])
        flat = np.full((40, 80, 3), 115, np.uint8)
        flat[6:30, 10:70] = 0
        with self.assertRaisesRegex(ValueError, "boxes"):
            views.split(flat, [["a", "b"]])
        boxes = [[0,0,40,40], [40,0,80,40]]
        self.assertEqual(views.split(flat, [["a", "b"]], boxes), boxes)
        boxes[-1][-1] = 41
        with self.assertRaisesRegex(ValueError, "outside"):
            views.split(flat, [["a", "b"]], boxes)

    def test_approval_and_source(self):
        self.assertEqual(self.p.request()["group"], "body")
        with self.assertRaises(ValueError):
            self.p.add("head", self.image, supplied=True)
        rev = self.submit()
        with self.assertRaises(ValueError):
            self.p.approve("body", rev, "Premature")
        self.p.inspect("body", rev)
        self.assertEqual(Package(self.path).request()["state"], "review")
        with self.assertRaises(ValueError):
            self.p.approve("body", "obsolete", "Approved")
        self.p.approve("body", rev, "Approved")
        req = self.p.request()
        self.assertEqual(Path(req["reference"]), self.p.root/"body"/"v0001"/"sheet.png")
        self.assertIn(STYLE, req["prompt"])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.p.bind({})
        self.accept("head")
        inp = {}
        first = self.p.bind(inp)
        self.assertEqual(inp["body_panels"], 3)
        self.assertEqual(inp["face_box"], [0,0,100,120])
        with self.assertRaisesRegex(ValueError, "outside approved"):
            self.p.bind({"profile_box":[202,5,210,50]})
        self.p.revise("body", "Change to a relaxed pose")
        self.assertIn("relaxed pose", self.p.request()["prompt"])
        self.accept()
        self.assertEqual(self.p.pending(), "head")
        self.accept("head")
        self.assertNotEqual(self.p.bind({}), first)

    def test_one_retry_and_reference_only(self):
        req = self.p.request()["request"]
        rev = self.submit()
        self.p.inspect("body", rev, "Back is a duplicate profile")
        retry = self.p.request()
        self.assertIn("duplicate profile", retry["prompt"])
        self.assertNotEqual(req, retry["request"])
        with self.assertRaises(ValueError):
            self.p.add("body", self.image, request=req)
        rev = self.submit(unreliable=["back"])
        entry = self.p.inspect("body", rev, "Back is still rotated")
        self.assertEqual(entry["state"], "review")
        self.assertTrue(entry["views"]["back"]["file"].endswith("_REFERENCE_ONLY.png"))
        self.p.approve("body", rev, "Accept without back")
        self.accept("head")
        inp = {}
        self.p.bind(inp)
        self.assertEqual(inp["body_panels"], 2)

    def test_reject_missing_and_refused(self):
        for state in ("retry", "blocked"):
            self.p.reject("body", self.p.request()["request"], "No back")
            self.assertEqual(self.p.request()["state"], state)
        self.assertNotIn("prompt", self.p.request())
        self.p.revise("body", "Director requested another design")
        self.p.refused("body", "Filter refusal")
        self.assertNotIn("prompt", self.p.request())
        with self.assertRaises(ValueError):
            self.p.revise("body", "repeat")

    def test_supplied_and_file_integrity(self):
        self.spec.pop("concept")
        self.path.write_text(json.dumps(self.spec))
        p = Package(self.path)
        self.assertEqual(p.request()["state"], "supply")
        rev = p.add("body", self.image, supplied=True)
        folder = p.root/rev["dir"]
        self.assertTrue((folder/"contact.png").exists())
        crop = folder/"morgan_body_01_front.png"
        np.testing.assert_array_equal(views.read(crop), self.board[:, :100])
        p.inspect("body", rev["id"])
        p.approve("body", rev["id"], "Approved")
        crop.write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "Changed review"):
            p.request()

    def test_unreliable_front_and_changed_concept(self):
        self.accept(unreliable=["front"])
        self.accept("head")
        with self.assertRaisesRegex(ValueError, "reliable"):
            self.p.bind({})
        views.save(self.image, np.rot90(self.board))
        self.assertEqual(self.p.pending(), "body")

    def test_downstream_stale(self):
        state = {"conform": {"ok": True, "reference_revision": "old"}}
        run.check_reference_revision("old", state, ["rig"])
        run.check_reference_revision("new", state, ["conform", "rig"])
        with self.assertRaises(SystemExit):
            run.check_reference_revision("new", state, ["rig"])
        with self.assertRaises(SystemExit):
            run.check_reference_revision(None, state, ["build"])
        run.check_reference_revision(None, {}, ["build"])
        with self.assertRaises(SystemExit):
            run.check_reference_revision(None, {"conform": {"ok": False, "refine_body": True}}, ["rig"])

    def test_seven_sheet_chain(self):
        self.path.write_bytes(Path(__file__).with_name("references.example.json").read_bytes())
        p = Package(self.path)
        for i, group in enumerate(p.groups):
            request = p.request()
            self.assertEqual(group, request["group"])
            self.assertEqual(request["prompt"].count(STYLE), 1)
            self.assertEqual(Path(request["reference"]), self.image if not i else body)
            rows = p.layout[group]
            board = np.full((100*len(rows), 500, 3), 120, np.uint8)
            for y, row in enumerate(rows):
                for x in range(len(row)):
                    board[y*100+10:y*100+90, x*100+10:x*100+90] = 220
            path = self.root/f"{group}.png"
            views.save(path, board)
            draft = p.add(group, path, request=request["request"])
            if i == 0:
                body = p.root/draft["dir"]/"sheet.png"
            self.assertEqual(list(draft["views"]), p.names(group))
            p.inspect(group, draft["id"])
            p.approve(group, draft["id"], "Fixture approval")
            p = Package(self.path)
        self.assertEqual(len(p.groups), 7)
        self.assertEqual(p.request()["state"], "approved")
