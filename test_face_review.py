"""Synthetic measurements and artifact checks. No personal images or Unreal required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

import face_review as face
from reference_package import Package
from reference_views import save


def points():
    p = np.full((468, 2), [200., 200.])
    p[[33, 133, 362, 263], 0] = [130., 170., 230., 270.]
    p[[145, 374, 159, 386], 1] = [208, 208, 192, 192]
    p[[52, 282, 105, 334], 1] = 170
    p[[98, 327, 61, 291, 172, 397], 0] = [175, 225, 160, 240, 115, 285]
    p[[1, 2, 0, 13, 14, 17, 152], 1] = [260, 268, 285, 300, 300, 315, 360]
    return p


class FaceReviewTests(unittest.TestCase):
    def test_uniform_scale_roll_translation(self):
        p = points()
        q = p @ np.array([[.8, -.6], [.6, .8]]) * 1.7 + [125, -10]
        np.testing.assert_allclose(face.normalized(p), face.normalized(q), atol=1e-10)
        self.assertEqual(face.errors(p, q)["landmark_rmse"], 0)

    def test_projected_dimensions_and_sign(self):
        p = points()
        q = p.copy()
        q[[145, 374], 1] -= 4
        q[[52, 282, 105, 334], 1] -= 3
        q[[98, 327], 0] += [-2., 2.]
        q[152, 1] -= 2
        q[17, 1] += 3
        features = face.errors(p, q)["measurements"]
        self.assertEqual(features["eye_opening"]["percent_change"], -25)
        self.assertEqual(features["brow_height"]["percent_change"], 10)
        self.assertEqual(features["nose_width"]["percent_change"], 8)
        self.assertEqual(features["eye_to_chin"]["difference"], -2)
        self.assertEqual(features["lip_height"]["difference"], 3)
        self.assertEqual(features["jaw_width"]["reference"], 170)
        self.assertEqual(features["mouth_width"]["difference"], 0)
        self.assertIsNone(features["inner_brow_height"]["percent_change"])

    def test_invalid_points_and_multi_face_rejected(self):
        with self.assertRaises(ValueError):
            face.frame(np.zeros((467, 2)))
        with self.assertRaises(ValueError):
            face.frame(np.zeros((468, 2)))
        model = MagicMock()
        model.process.return_value.multi_face_landmarks = [object(), object()]
        with self.assertRaisesRegex(ValueError, "single"):
            face.detect(model, np.zeros((400, 400, 3), np.uint8))

    def test_color_preserved_and_passes_flagged(self):
        image = np.full((400, 400, 3), (15, 80, 140), np.uint8)
        p = points()
        q = p.copy()
        q[[145, 374], 1] -= 4
        with patch.dict("sys.modules", mediapipe=MagicMock()), \
                patch.object(face, "detect", side_effect=[p, p, p, p, p, q]):
            board, report = face.review(image, 255-image)
        self.assertIn("eye_opening", report["check_visually"])
        self.assertNotIn("mouth_width", report["check_visually"])
        np.testing.assert_array_equal(board[330, 258], image[200, 200])
        np.testing.assert_array_equal(board[330, 782], 255-image[200, 200])
        json.dumps(report, allow_nan=False)

    def test_approved_front_and_revision_check(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root/"review.json"
            spec = json.loads(Path(__file__).with_name("references.example.json").read_text())
            spec["sheets"] = {"body": [["front", "left_profile"]], "head": [["front"]]}
            brief.write_text(json.dumps(spec))
            package = Package(brief)
            panel = np.full((100,100,3), 45, np.uint8)
            panel[10:90, 25:75] = 195
            for group, data in [("body", np.hstack([panel, panel])), ("head", panel)]:
                image = root/f"{group}.png"
                save(image, data)
                item = package.add(group, image, supplied=True)
                package.inspect(group, item["id"])
            cfg = {"name": "Example", "paths": {"work_dir":"work"},
                   "input": {"reference_package":brief.name}}
            config = root/"project.json"
            config.write_text(json.dumps(cfg))
            work, image = face.inputs(config)
            self.assertEqual(work, root/"work"/"Example")
            np.testing.assert_array_equal(image, panel)
            cfg["reference_revision"] = "obsolete"
            config.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(ValueError, "differs"):
                face.inputs(config)
