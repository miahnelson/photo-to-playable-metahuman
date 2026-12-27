"""Check skin-only overrides and VT selection without launching Unreal Editor."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.ue import mhp_likeness


def asset(path):
    obj = Mock()
    name = path.rsplit("/", 1)[-1]
    obj.get_name.return_value = name
    obj.get_path_name.return_value = path + "." + name
    return obj


class FaceDetailTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        Path(work.name, "Test").mkdir()
        png = Path(work.name, "face.png")
        png.write_bytes(b"fixture")
        self.cfg = dict(name="Test", paths=dict(work_dir=work.name), play=dict(face_detail=str(png)))
        self.skin = [asset("/Game/M/MI_Face_Skin_Baked_LOD" + suffix) for suffix in ("0_VT", "5to7_VT")]
        self.eye = asset("/Game/M/MI_EyeL_Baked")
        slots = [Mock() for _ in range(3)]
        for slot, mat in zip(slots, (self.skin[0], self.eye, self.skin[1])):
            slot.get_editor_property.return_value = mat
        mesh = Mock()
        mesh.get_editor_property.return_value = slots
        self.face = Mock()
        props = dict(skeletal_mesh_asset=mesh, override_materials=[None, self.eye])
        self.face.get_editor_property.side_effect = props.__getitem__
        self.face.set_editor_property.side_effect = props.__setitem__
        self.face.get_material.side_effect = lambda i: props["override_materials"][i]
        self.ue = Mock()
        self.ue.EditorAssetLibrary.does_asset_exist.return_value = False
        self.ue.EditorAssetLibrary.duplicate_asset.side_effect = lambda src, dst: asset(dst)
        self.mel = self.ue.MaterialEditingLibrary
        self.mel.get_texture_parameter_names.return_value = ["Basecolor Baked VT", "Basecolor Baked"]
        self.ue.Texture2D = Mock
        self.tex = self.ue.load_asset.return_value
        tex_props = dict(srgb=False, virtual_texture_streaming=False)
        self.tex.get_editor_property.side_effect = tex_props.__getitem__
        self.tex.set_editor_property.side_effect = tex_props.__setitem__
        self.mel.get_material_instance_texture_parameter_value.return_value = self.tex

    def test_skin_lods_keep_eye_and_do_not_mutate_source(self):
        with patch.dict(sys.modules, unreal=self.ue):
            info = mhp_likeness.apply(self.cfg, self.face)
        self.assertEqual([row["slot"] for row in info["materials"]], [0, 2])
        self.assertIs(self.face.get_material(1), self.eye)
        self.assertTrue(self.tex.get_editor_property("virtual_texture_streaming"))
        self.assertTrue(self.tex.get_editor_property("srgb"))
        self.assertEqual(self.ue.load_asset.call_count, 1)
        for slot in (0, 2):
            clone = self.face.get_material(slot)
            self.assertNotIn(clone, self.skin)
            self.assertIn("/Play_Face_", clone.get_path_name())
            self.mel.set_material_instance_texture_parameter_value.assert_any_call(
                clone, "Basecolor Baked VT", self.tex)

    def test_missing_vt_parameter_fails_before_import(self):
        self.mel.get_texture_parameter_names.return_value = ["Basecolor Baked"]
        with patch.dict(sys.modules, unreal=self.ue), self.assertRaisesRegex(RuntimeError, "Basecolor Baked VT"):
            mhp_likeness.apply(self.cfg, self.face)
        self.ue.AssetImportTask.assert_not_called()
        self.face.set_editor_property.assert_not_called()


if __name__ == "__main__":
    unittest.main()
