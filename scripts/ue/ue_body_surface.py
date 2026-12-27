"""Export the unclothed LOD0 reference surface for measurements, without editing the asset."""
import os
import sys
import traceback
import unreal

sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C

cfg = C.load()
P = C.derive(cfg)
S = C.Stage("body_surface", P, unreal.log_warning)
try:
    path = P["rig_pkg"] + "/" + P["char_name"] + "_Body"
    from mhp_surface import export_surface
    folder = os.path.join(P["work"], "rig_check")
    os.makedirs(folder, exist_ok=True)
    count = export_surface(path, folder)
    S.info.update(asset=path, vertices=count)
    S.ok = True
except Exception:
    S.L(traceback.format_exc())
S.finish()
unreal.SystemLibrary.quit_editor()
