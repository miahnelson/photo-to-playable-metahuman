"""Synthetic seam and correspondence checks for the copied LOD0 body."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.ue.mhp_common import derive
from scripts.ue.mhp_surface import export_surface, transfer


class SurfaceDeltaTests(unittest.TestCase):
    def test_original_conform_surface_export(self):
        vertices = [SimpleNamespace(x=i, y=i+1, z=i*2) for i in range(3)]
        engine = SimpleNamespace(load_asset=lambda path: object(),
                                 MetaHumanCharacterEditorSubsystem=SimpleNamespace(
                                     get_mesh_data_for_conforming=lambda mesh: (vertices, [0, 1, 2])))
        with TemporaryDirectory() as folder, patch.dict("sys.modules", unreal=engine):
            self.assertEqual(export_surface("/Game/Body", folder), 3)
            data = json.loads((Path(folder)/"body_surface.json").read_text())
            self.assertEqual(data["asset"], "/Game/Body")
            self.assertEqual(data["triangles"], [0, 1, 2])
            self.assertEqual(data["vertices"][-1], [2, 3, 4])

    def test_seams_reordering_and_cell_boundaries(self):
        source = [[-1, 0, .009], [3, 4, 5], [-1, 0, .009]]
        data = dict(vertices=source, delta=[[0, 1, 0], [0, 0, 0], [0, 3, 0]])
        result, info = transfer([[3, 4, 5], [-1, 0, .011]], data)
        self.assertEqual(result, [(3, 4, 5), (-1, 2, .011)])
        self.assertEqual(info, dict(vertices=2, seam_duplicates=1, moved=1,
                                    max_displacement_cm=2., max_match_error_cm=.002))

    def test_missing_points_wrong_body_and_bad_offsets(self):
        zero = [0, 0, 0]
        for points, offsets in (([zero], []), ([zero, [0, 0, 2]], [zero, zero]),
                                ([[.01, 0, 0]], [zero]), ([zero], [[1, 2, float("inf")]]),
                                ([zero], [[float("nan"), 0, 0]]), ([zero], [[0, 0]])):
            with self.assertRaises(ValueError):
                transfer([zero], dict(vertices=points, delta=offsets))

    def test_content_fingerprints_and_required_lod(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"d.json"
            cfg = dict(name="Test", paths=dict(work_dir=folder),
                       play=dict(measuring_suit=True, body_motion=dict(enabled=True, force_lod0=True)))
            base = derive(cfg)
            cfg["play"]["surface_delta"] = str(path)
            with self.assertRaisesRegex(ValueError, "existing"):
                derive(cfg)
            path.write_text('{"vertices":[[0,0,0]],"delta":[[0,0,0]]}')
            first = derive(cfg)
            self.assertNotEqual(base["play_pkg"], first["play_pkg"])
            self.assertEqual(base["body_mesh"], first["body_mesh"])
            self.assertEqual(base["rig_pkg"], first["rig_pkg"])
            path.write_text('{"vertices":[[0,0,0]],"delta":[[1,0,0]]}')
            self.assertNotEqual(first["playable_bp"], derive(cfg)["playable_bp"])
            cfg["play"]["body_motion"]["force_lod0"] = False
            with self.assertRaisesRegex(ValueError, "force_lod0"):
                derive(cfg)
            cfg["play"]["body_motion"]["force_lod0"] = True
            cfg["play"]["measuring_suit"] = False
            with self.assertRaisesRegex(ValueError, "measuring_suit"):
                derive(cfg)
