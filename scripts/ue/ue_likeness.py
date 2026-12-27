"""Export the character's own rigged head with UVs and baked skin for local analysis."""
import os
from pathlib import Path
import sys
import traceback
import unreal

sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C

P = C.derive(C.load())
S = C.Stage("likeness", P, unreal.log_warning)
folder = Path(P["work"])/"likeness"
folder.mkdir(exist_ok=True)


def export(obj, name, glb=False):
    if not obj:
        raise ValueError("Missing assembled asset for " + name)
    t = unreal.AssetExportTask()
    t.object = obj
    t.filename = (folder/name).as_posix()
    t.prompt = False
    t.automated = True
    t.replace_identical = True
    if glb:
        t.exporter = unreal.GLTFSkeletalMeshExporter()
        opts = unreal.GLTFExportOptions()
        opts.default_level_of_detail = 0
        opts.bake_material_inputs = unreal.GLTFMaterialBakeMode.DISABLED
        opts.export_morph_targets = False
        opts.export_animation_sequences = False
        t.options = opts
    if not unreal.Exporter.run_asset_export_task(t):
        raise RuntimeError(f"Cannot export {name}")
    S.info[name] = obj.get_path_name()


try:
    root = f"{P['build_root']}/{P['char_name']}/Face"
    head = unreal.load_asset(f"{P['rig_pkg']}/{P['char_name']}_Head")
    export(head, "face.glb", True)
    export(unreal.load_asset(f"{P['rig_pkg']}/{P['char_name']}_Body"), "body.glb", True)
    for name in ("T_Head_BC_VT", "T_Head_BC"):
        path = f"{root}/Baked/{name}"
        if unreal.EditorAssetLibrary.does_asset_exist(path):
            export(unreal.load_asset(path), "skin.png")
            break
    face = unreal.load_asset(f"{root}/SKM_{P['char_name']}_FaceMesh")
    if face:
        for i,m in enumerate(face.materials):
            if m.material_interface:
                S.L(f"Slot {i}: {m.material_interface.get_path_name()}")
                if "skin" in m.material_interface.get_name().lower() and hasattr(unreal.MaterialEditingLibrary, "get_texture_parameter_names"):
                    params = unreal.MaterialEditingLibrary.get_texture_parameter_names(m.material_interface)
                    S.L(f"Skin textures {list(map(str,params))}")
    if "skin.png" not in S.info:
        raise ValueError(f"No assembled base color found at {root}")
    S.ok = True
except Exception:
    S.L(traceback.format_exc())
S.finish()
unreal.SystemLibrary.quit_editor()
