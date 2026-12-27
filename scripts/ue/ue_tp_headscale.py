"""Build a UE 5.9 gameplay AnimBP with one terminal head scale control."""
import os
import sys
import traceback
import unreal

sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C
import mhp_headscale

cfg = C.load()
P = C.derive(cfg)
S = C.Stage("tp_headscale", P, unreal.log_warning)
try:
    S.info.update(mhp_headscale.build(P["abp_nocr"], P["abp_headscale"], P["head_scale"]))
    S.L(f"Gameplay head scale {S.info}")
    S.ok = True
except Exception:
    S.ok = False
    S.L("EXC " + traceback.format_exc())
S.L("END")
S.finish()
unreal.SystemLibrary.quit_editor()
