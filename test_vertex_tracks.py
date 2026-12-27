import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from reference_package import digest
import vertex_tracks as tracks


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.points = np.array([[10., 5., 0.], [-6., -2., 100.]])
        self.angles = np.arange(0, 181, 10)
        a = np.deg2rad(self.angles)[:, None]
        x, y, z = self.points.T
        u = 256 + 5*(x*np.cos(a)+y*np.sin(a))
        v = np.broadcast_to(500-5*(z-50), u.shape)
        self.xy = np.stack((u, v), axis=2)
        self.visible = np.ones(u.shape, bool)
        self.visible[10:, 1] = False

    def test_fixed_orthographic_camera(self):
        def validate():
            return tracks.validate_projection(self.points, self.xy, self.visible, self.angles,
                                              np.array([512, 1000]), .2)
        self.assertLess(validate(), 1e-8)
        self.xy[9, 1, 0] += .25
        with self.assertRaisesRegex(ValueError, "drift"):
            validate()
        self.visible[0] = False
        with self.assertRaisesRegex(ValueError, "visibility"):
            validate()

    def test_packed_viewer_and_changed_mesh(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            np.savez(root/"mesh.npz", vertices=self.points)
            key = digest(root/"mesh.npz")
            np.savez(root/"vertex_tracks.npz", xy_px=self.xy, visible=self.visible, mesh_sha256=key,
                     frame_size_px=[512, 1000], cm_per_pixel=.2, angles_deg=self.angles)
            for name, prefix in [("turn", "frame"), ("wire_turn", "wire")]:
                items = []
                for angle in range(0, 181, 10):
                    file = root/f"{prefix}_{angle:03d}.png"
                    file.write_bytes(file.name.encode())
                    items.append(dict(angle_deg=angle, view=file.name, sha256=digest(file)))
                (root/(name+".json")).write_text(json.dumps(dict(mesh_sha256=key, sweep=items)))
            def frame(path):
                scale = 2 if path.name.startswith("wire") else 1
                return np.full((1000*scale, 512*scale, 4), 255, np.uint8)
            with patch.object(tracks, "read", side_effect=frame):
                result = tracks.run(root)
                self.assertEqual(result["views"], 19)
                self.assertEqual(result["visible_in_turn"], 2)
                self.assertNotIn("__DATA__", (root/result["viewer"]).read_text(encoding="utf-8"))
                (root/"wire_030.png").write_bytes(b"modified")
                with self.assertRaisesRegex(ValueError, "Frame changed"):
                    tracks.run(root)
            np.savez(root/"mesh.npz", vertices=self.points+1)
            with self.assertRaisesRegex(ValueError, "stale"):
                tracks.run(root)
