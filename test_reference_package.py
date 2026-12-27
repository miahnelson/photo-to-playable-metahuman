"""Private-free fixtures for generation requests, review gates and fit inputs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import reference_views as views
from reference_package import Package, STYLE, turn_instructions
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

    def test_mannequin_style_and_turn_follow_director(self):
        self.spec.update(gender="male", proportions={"Build":"Narrow shoulders, athletic legs."})
        self.spec["sheets"]["mannequin"] = [["front","left_profile","back"]]
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)
        self.assertNotIn("flat grey mannequin",self.p.request()["prompt"])
        self.accept("body")
        for suited in (False,True):
            if suited:
                self.spec["mannequin_design"]="suited"
                self.path.write_text(json.dumps(self.spec))
                self.p = Package(self.path)
            req = self.p.request()
            plan = turn_instructions(self.spec,req["directions"])
            for prompt in (req["prompt"],plan):
                self.assertIn("seamless flat grey mannequin",prompt)
                self.assertIn("key 40 degrees",prompt)
                self.assertIn("Narrow shoulders, athletic legs.",prompt)
                self.assertIn("male",prompt)
                self.assertNotIn("Clearly visible dark collar",prompt)
            for part in ("10 degrees","19 views","0 degrees front","180 degrees back"):
                self.assertIn(part,plan)
        revision = self.submit("mannequin")
        self.p.inspect("mannequin",revision,"Quarter turn incorrect")
        self.assertIn("seamless flat grey mannequin",self.p.request()["prompt"])
        self.p.refused("mannequin","Output blocked")
        self.assertNotIn("prompt",self.p.request())
        with self.assertRaises(ValueError):
            self.p.review_previous("wrong")
        self.p.review_previous(revision)
        self.assertEqual(self.p.request()["state"],"proportions")
        self.assertNotIn("prompt",self.p.request())

    def test_approval_and_source(self):
        self.assertEqual(self.p.request()["group"], "body")
        with self.assertRaises(ValueError):
            self.p.add("head", self.image, supplied=True)
        rev = self.submit()
        self.assertEqual(self.p.pending(), "head")
        self.p.inspect("body", rev)
        self.assertEqual(Package(self.path).request()["group"], "head")
        with self.assertRaises(ValueError):
            self.p.inspect("body", "obsolete")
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

    def test_production_does_not_copy_the_measurement_uniform(self):
        self.spec["proportions"] = {"Garment":"Opaque training tracksuit","Build":"Broad shoulders"}
        self.spec["production"] = {"mannequin_only":["Garment"],"rest_pose":"Upright with bare hands"}
        self.spec["sheets"] = {k:[["front","left_profile","back"]] for k in ("body","mannequin","fitted_body")}
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)
        self.accept("body")
        self.assertIn("Opaque training tracksuit",self.p.request()["prompt"])
        token = self.accept("mannequin")
        self.p.approve(token,"mannequin")
        req = self.p.request()["prompt"]
        self.assertNotIn("Opaque training tracksuit",req)
        self.assertIn("Broad shoulders",req)
        self.assertIn("Upright with bare hands",req)

    def test_bind_right_profile_within_its_panel(self):
        self.spec["sheets"]["head"] = [["front","three_quarter","right_profile"]]
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)
        self.accept("body")
        self.accept("head")
        inp = {"face_profile":"right","profile_box":[210,10,280,95]}
        self.p.bind(inp)
        self.assertEqual(inp["face_box"],[0,0,100,120])
        with self.assertRaisesRegex(ValueError,"outside approved"):
            self.p.bind({"face_profile":"right","profile_box":[123,10,280,95]})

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
        self.assertEqual(entry["state"], "ready")
        self.assertTrue(entry["views"]["back"]["file"].endswith("_REFERENCE_ONLY.png"))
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

    def test_original_proportions_and_revision_gate(self):
        self.spec["sheets"] = {k:[["front","left_profile","back"]] for k in ("body","mannequin")}
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)
        self.accept()
        first = self.submit("mannequin")
        self.assertEqual(self.p.request()["state"],"inspect")
        with self.assertRaises(ValueError):
            self.p.approve(first,"mannequin")
        self.p.inspect("mannequin",first,"Position of the waist differs")
        second = self.accept("mannequin")
        self.assertEqual(self.p.request()["state"],"proportions")
        with self.assertRaisesRegex(ValueError,"incomplete"):
            self.p.bind({})
        with self.assertRaises(ValueError):
            self.p.approve(first,"mannequin")
        self.p.approve(second,"mannequin",first)
        inp = dict(body_guides={"crown":12},mannequin_guides={"crown":10})
        revision = Package(self.path).bind(inp)
        self.assertEqual(inp["mannequin_source"],first)
        self.assertEqual(inp["body_guides"]["crown"],10)
        self.assertEqual(inp["original_body"]["body_guides"]["crown"],12)
        self.assertNotEqual(inp["original_body"]["body_sheet"],inp["body_sheet"])
        self.p.revise("mannequin","Adjust shoulder width")
        current = self.accept("mannequin")
        self.p.approve(current,"body")
        other = {}
        self.assertNotEqual(self.p.bind(other),revision)
        self.assertEqual(other["body_sheet"],inp["original_body"]["body_sheet"])
        self.p.revise("body","Different turnaround")
        self.accept()
        new = self.accept("mannequin")
        with self.assertRaises(ValueError):
            self.p.approve(new,"mannequin",first)

    def test_standard_sheet_chain(self):
        self.path.write_bytes(Path(__file__).with_name("references.example.json").read_bytes())
        p = Package(self.path)
        self.assertEqual(p.groups[:2],["body","mannequin"])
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
            if group=="mannequin":
                self.assertEqual(p.request()["state"],"proportions")
                p.approve(draft["id"],"mannequin")
            p = Package(self.path)
        self.assertEqual(len(p.groups), 11)
        self.assertEqual(p.request()["state"], "ready")

    def test_directed_proportions_flow_to_wardrobe_and_survive_retries(self):
        self.spec["sheets"] = {k:[["front","left_profile","back"]]
                               for k in ("body","mannequin","fitted_body","clothing")}
        self.spec["proportions"] = {"Shoulders":"Wider by 2 cm","Seat":"More projection, same width"}
        self.path.write_text(json.dumps(self.spec))
        self.p = Package(self.path)
        self.assertNotIn("Wider by 2 cm",self.p.request()["prompt"])
        self.accept("body")
        self.assertIn("Wider by 2 cm",self.p.request()["prompt"])
        self.accept("mannequin")
        self.p.revise("mannequin","More muscular calves")
        m = self.submit("mannequin")
        self.p.inspect("mannequin",m,"Turn the profile")
        self.assertIn("More muscular calves",self.p.request()["prompt"])
        selected = self.accept("mannequin")
        self.p.approve(selected,"mannequin")
        req = self.p.request()
        self.assertEqual(req["group"],"fitted_body")
        self.assertEqual(len(req["references"]),2)
        self.assertIn("More muscular calves",req["prompt"])
        self.accept("fitted_body")
        self.assertEqual(len(self.p.request()["references"]),3)
        self.assertIn("More projection, same width",self.p.request()["prompt"])
        self.accept("clothing")
        self.p.revise("mannequin","Narrower waist")
        m = self.accept("mannequin")
        self.p.approve(m,"body")
        self.assertIsNone(self.p.current("clothing"))
        self.assertEqual(self.p.pending(),"fitted_body")
        self.assertNotIn("More muscular calves",self.p.request()["prompt"])
        self.assertEqual(len(self.p.request()["references"]),1)
        self.spec["proportions"]["Seat"] = "Keep original"
        self.path.write_text(json.dumps(self.spec))
        self.assertEqual(Package(self.path).pending(),"mannequin")
