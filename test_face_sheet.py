"""Synthetic face feedback tests, independent of UE, real portraits and detector weights."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
import json
import unittest

import numpy as np

import face_review
import face_sheet
from reference_views import save


def points():
    # A full-rank face-sized grid with dedicated left and right eye corners.
    grid = np.stack(np.meshgrid(np.linspace(-100, 100, 26), np.linspace(-60, 170, 18)), -1)
    landmarks = grid.reshape(-1, 2)
    landmarks[[33, 133, 362, 263]] = [[-70, 0], [-30, 0], [30, 0], [70, 0]]
    landmarks[152] = [0, 170]
    return landmarks+[512, 472]


def detect_residual(reference, rendered, refined):
    image = np.full((1024, 1024, 3), 128, np.uint8)
    passes = [reference, rendered, reference, rendered, reference, refined]
    with patch.dict("sys.modules", mediapipe=MagicMock()), \
            patch.object(face_review, "detect", side_effect=passes):
        return face_sheet.feedback_residual(image, image)


class FaceFeedbackTests(unittest.TestCase):
    def test_camera_alignment_and_detector_average(self):
        ref = points()
        transformed = ref @ np.array([[.8, -.6], [.6, .8]]) * 1.4 + [70, -5]
        np.testing.assert_allclose(detect_residual(ref, transformed, transformed), 0, atol=1e-9)
        render = ref.copy()
        render[[98, 327], 0] += [-4., 4.]
        moved = detect_residual(ref, render, ref)
        np.testing.assert_allclose(moved[[98, 327]], [[2, 0], [-2, 0]])

    def test_large_residual_is_rejected(self):
        ref = points()
        render = ref.copy()
        render[150:240, 1] += 80
        with self.assertRaisesRegex(ValueError, "neutral front view"):
            detect_residual(ref, render, render)

    def test_bounded_symmetric_warp_and_forehead_seam_protection(self):
        neutral = points()
        # A wider rendered face requires the two sides to move inward.
        residual = np.zeros_like(neutral)
        residual[:, 0] = -(neutral[:, 0]-512)*.2
        uv = np.array([[460, 490], [564, 490], [460, 400], [460, 680],
                       [460, 505], [380, 490]])
        front = np.ones(len(uv))
        front[4] = 0.
        delta = face_sheet.feedback_offsets(neutral, residual, uv, front)
        self.assertGreater(delta[0, 0], 0)
        np.testing.assert_allclose(delta[0], delta[1]*[-1, 1])
        np.testing.assert_array_equal(delta[2:], 0)
        self.assertLessEqual(np.linalg.norm(delta, axis=1).max(), 3.5+1e-10)

    def test_prepare_is_opt_in_and_preserves_topology_and_depth(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = np.full((1024, 1024, 3), 120, np.uint8)
            save(root/"ref.png", image)
            cfg = {"face_sheet": str(root/"ref.png")}
            neutral = points()
            residual = np.zeros_like(neutral)
            residual[:, 1] = 2
            mesh = "3 1\n-2 9 1 2 9 1 0 9 -15\n0 1 2\n"
            (root/"camera.json").write_text(json.dumps({"location":[0, 100, 0], "fov":20}))

            def fit():
                save(root/"portrait.png", image)
                (root/"head_ue.txt").write_text(mesh)
                with patch.object(face_sheet, "landmarks", return_value=neutral):
                    face_sheet.prepare(cfg, root)
                header, xyz, triangles = (root/"head_ue.txt").read_text().splitlines()
                self.assertEqual((header, triangles), ("3 1", "0 1 2"))
                return np.fromstring(xyz, sep=" ").reshape(-1, 3)

            with patch.object(face_sheet, "feedback_residual", return_value=residual) as detector:
                before = fit()
                detector.assert_not_called()
                cfg["face_feedback"] = str(root/"ref.png")
                after = fit()
                detector.assert_called_once()
                np.testing.assert_array_equal(after[:, :2], before[:, :2])
                np.testing.assert_array_equal(after[2], before[2])
                self.assertLess(after[0, 2], before[0, 2])
                report = json.loads((root/"face_feedback.json").read_text())
                self.assertEqual(report["affected_vertices"], 2)
                cfg["face_feedback"] = "relative.png"
                with self.assertRaisesRegex(ValueError, "absolute path"):
                    fit()
