"""Apply an opt-in UV0 face albedo to a playable variant, preserving the assembly."""

from pathlib import Path
import shutil
import tempfile

if __package__:
    from . import mhp_common as C
else:
    import mhp_common as C


def _texture(ue, paths, png, virtual):
    lib = ue.EditorAssetLibrary
    name = "T_FaceDetail" + ("_VT" if virtual else "")
    target = paths["play_pkg"] + "/" + name
    # Interchange can ignore destination_name. Give it a stable, private basename.
    if not lib.does_asset_exist(target):
        with tempfile.TemporaryDirectory(dir=paths["work"]) as folder:
            tmp = Path(folder) / (name + ".png")
            shutil.copyfile(png, tmp)
            task = ue.AssetImportTask()
            task.filename = str(tmp)
            task.destination_path = paths["play_pkg"]
            task.automated = task.save = True
            ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = ue.load_asset(target)
    if not texture or not isinstance(texture, ue.Texture2D):
        raise RuntimeError(f"Could not import face detail texture {target}")
    for prop, value in (("srgb", True), ("virtual_texture_streaming", virtual)):
        if texture.get_editor_property(prop) != value:
            texture.set_editor_property(prop, value)
            if texture.get_editor_property(prop) != value:
                raise RuntimeError(f"Face detail requires {prop}={value} on {target}")
    if not lib.save_loaded_asset(texture, only_if_is_dirty=False):
        raise RuntimeError(f"Cannot save face detail texture {target}")
    return texture


def apply(cfg, face):
    """Duplicate only baked skin instances and set overrides on the copied BP."""
    import unreal
    paths = C.derive(cfg)
    lib, mel = unreal.EditorAssetLibrary, unreal.MaterialEditingLibrary
    mesh = face.get_editor_property("skeletal_mesh_asset")
    if not mesh:
        raise RuntimeError("Missing assembled face mesh")
    slots = list(mesh.get_editor_property("materials"))
    overrides = list(face.get_editor_property("override_materials"))
    overrides.extend([None] * (len(slots) - len(overrides)))
    skin = []
    for i, slot in enumerate(slots):
        src = slot.get_editor_property("material_interface")
        if not src or not src.get_name().startswith("MI_Face_Skin_Baked_LOD"):
            continue
        virtual = src.get_name().endswith("_VT")
        param = "Basecolor Baked VT" if virtual else "Basecolor Baked"
        if param not in map(str, mel.get_texture_parameter_names(src)):
            raise RuntimeError(f"Missing {param} on {src.get_path_name()}")
        skin.append((i, src, virtual, param))
    if not any(src.get_name() in ("MI_Face_Skin_Baked_LOD0", "MI_Face_Skin_Baked_LOD0_VT")
               for _, src, _, _ in skin):
        raise RuntimeError("Face detail requires a baked MetaHuman LOD0 skin material")

    textures, materials = {}, []
    for i, src, virtual, param in skin:
        if virtual not in textures:
            textures[virtual] = _texture(unreal, paths, cfg["play"]["face_detail"], virtual)
        texture = textures[virtual]
        target = paths["play_pkg"] + "/" + src.get_name() + "_Detail"
        source = src.get_path_name().split(".")[0]
        mat = unreal.load_asset(target) if lib.does_asset_exist(target) else lib.duplicate_asset(source, target)
        if not mat or mat.get_path_name().split(".")[0] != target or mat == src:
            raise RuntimeError(f"Failed to duplicate face material {source}")
        if (not mel.set_material_instance_texture_parameter_value(mat, param, texture)
                or mel.get_material_instance_texture_parameter_value(mat, param) != texture
                or not lib.save_loaded_asset(mat, only_if_is_dirty=False)):
            raise RuntimeError(f"Cannot apply {param} to {target}")
        overrides[i] = mat
        materials.append(dict(slot=i, material=target, parameter=param, texture=texture.get_path_name()))
    face.set_editor_property("override_materials", overrides)
    for i, *_ in skin:
        if face.get_material(i) != overrides[i]:
            raise RuntimeError(f"Face detail override failed for slot {i}")
    return dict(materials=materials)
