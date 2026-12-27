"""UE-side evaluation of body proposals. The optimizer runs in the calling Python environment."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

import unreal
from mhp_surface import export_surface


def refine(sub, ch, pkg, work, log):
    original = list(sub.get_body_constraints(ch))
    limits = {str(c.name): [c.target_measurement, c.min_measurement, c.max_measurement] for c in original}
    params = unreal.MetaHumanGeometryExportParams()
    params.project_path = pkg
    params.body_skeletal_mesh = True
    params.head_skeletal_mesh = False
    params.overwrite_existing_assets = True

    def apply(changes):
        controls = list(sub.get_body_constraints(ch))
        for c, initial in zip(controls, original):
            key = str(c.name)
            c.set_editor_property("is_active", key in changes or initial.is_active)
            c.set_editor_property("target_measurement", changes.get(key, initial.target_measurement))
        sub.set_body_constraints(ch, controls)
        # LOD0 MeshDescription still holds the previous DNA until the state is
        # committed in memory. Do not save the character package during probing.
        sub.commit_body_state(ch)

    script = Path(__file__).resolve().parents[2] / "body_refine.py"
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env["OPENBLAS_NUM_THREADS"] = "1"
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        cmd = [os.environ["MHP_HOST_PYTHON"], str(script), work, scratch]
        with open(Path(work)/"logs"/"refine.log", "w", encoding="utf-8") as err, subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                env=env, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            print(json.dumps(limits), file=proc.stdin, flush=True)
            for i in range(20):
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError("Fit worker stopped. See logs/refine.log")
                msg = json.loads(line)
                if "finish" in msg:
                    if proc.wait(timeout=15):
                        raise RuntimeError("Fit worker failed")
                    if not msg["finish"] and i > 1:
                        apply({})
                    report = json.loads((Path(scratch)/"refinement.json").read_text(encoding="utf-8"))
                    log(f"Body fit {report['baseline']} -> {report['selected']}, changes {msg['finish']}")
                    return report
                log(f"Measuring body {i}: {msg['try']}")
                if i:
                    apply(msg["try"])
                unreal.MetaHumanCharacterExportBlueprintLibrary.export_geometry(ch, params)
                export_surface(pkg + "/" + ch.get_name() + "_Body", scratch)
                print("ready", file=proc.stdin, flush=True)
            raise RuntimeError("Too many fit requests")


def sculpt(sub, ch, pkg, work, log):
    """Apply bounded section corrections in UE's combined template order."""
    params = unreal.MetaHumanGeometryExportParams()
    params.project_path = pkg
    params.body_skeletal_mesh = True
    params.head_skeletal_mesh = True
    params.overwrite_existing_assets = True
    unreal.MetaHumanCharacterExportBlueprintLibrary.export_geometry(ch, params)
    path = pkg + "/" + ch.get_name()
    body = unreal.load_asset(path + "_Body")
    head = unreal.load_asset(path + "_Head")
    result, vertices = sub.get_mesh_for_body_conforming_from_template(ch, body, head, False)
    if result != unreal.ImportErrorCode.SUCCESS or not vertices:
        raise RuntimeError(f"Cannot obtain combined template: {result}")
    log(f"Surface fit: {len(vertices)} combined template vertices")
    script = Path(__file__).resolve().parents[2] / "body_sculpt.py"
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env["OPENBLAS_NUM_THREADS"] = "1"
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        folder = Path(scratch)
        export_surface(path + "_Body", scratch)
        (folder/"template.json").write_text(json.dumps([[v.x, v.y, v.z] for v in vertices]), encoding="utf-8")
        cmd = [os.environ["MHP_HOST_PYTHON"], str(script), work, scratch]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode:
            raise RuntimeError(f"Surface fit worker failed: {proc.stderr[-1400:]}")
        report = json.loads((folder/"sculpt.json").read_text(encoding="utf-8"))
        log(f"Surface fit prediction: {report}")
        if report.get("strength"):
            points = json.loads((folder/"corrected.json").read_text(encoding="utf-8"))
            corrected = [unreal.Vector3f(*v) for v in points]
            if len(corrected) != len(vertices) or not sub.set_body_mesh(ch, corrected, True):
                raise RuntimeError("UE rejected the corrected body template")
        return report
