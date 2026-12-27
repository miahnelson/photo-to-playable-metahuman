"""Persist derived studio and playable settings for the exact sheet and rig."""
import hashlib
import json
from pathlib import Path


def enabled(cfg):
    return bool((cfg.get("conform") or {}).get("match_silhouette") or (cfg.get("snapshot") or {}).get("fit_pose"))


def signature(cfg, paths):
    inp = cfg["input"]
    data = {"input":inp, "revision":cfg.get("reference_revision"), "profile":cfg["conform"].get("match_silhouette"),
            "preset":cfg.get("hair",{}).get("preset"),
            "pins":cfg["conform"].get("body_constraints"), "suit":cfg.get("play",{}).get("measuring_suit")}
    if cfg.get("play",{}).get("suit_color")=="gray":
        data["suit_color"] = "gray"
    if cfg.get("play",{}).get("skin_gain_rgb") is not None:
        data["skin_gain_rgb"] = cfg["play"]["skin_gain_rgb"]
    h = hashlib.sha256(json.dumps(data,sort_keys=True).encode())
    for name in ("body_sheet","face_sheet","face_feedback"):
        if inp.get(name):
            h.update(Path(inp[name]).read_bytes())
    root = Path(cfg["paths"]["ue_project"]).parent / "Content"
    for suffix in ("_Head","_Body"):
        asset = root / paths["rig_pkg"].removeprefix("/Game/") / (paths["char_name"] + suffix + ".uasset")
        if asset.exists():
            st = asset.stat()
            h.update(str((asset,st.st_size,st.st_mtime_ns)).encode())
    return h.hexdigest()


def apply(cfg, settings):
    cfg.setdefault("snapshot",{}).update(studio=True, turnaround=True, studio_pose=settings["studio_pose"])
    cfg.setdefault("play",{}).update(settings["play"])
    if "hair" in settings:
        cfg["hair"] = settings["hair"]
        cfg["play"]["hair_attach"] = settings["attach"]
    if "hand_scale" in settings:
        cfg["play"].setdefault("body_motion",{}).update(enabled=True,force_lod0=True,hand_scale=settings["hand_scale"])


def restore(cfg, paths):
    path = Path(paths["work"])/"match_record.json"
    if not enabled(cfg) or not path.exists():
        return False
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["signature"] != signature(cfg,paths):
        return False
    if any(not Path(p).is_file() or hashlib.sha256(Path(p).read_bytes()).hexdigest()!=digest
           for p,digest in record["files"].items()):
        return False
    apply(cfg, record["settings"])
    return True


def solve(cfg, paths):
    import silhouette_fit
    work = Path(paths["work"])
    full = cfg["conform"].get("match_silhouette",False)
    report = silhouette_fit.run(work,hands=full)
    settings = {"studio_pose":report["studio_pose"],"play":{}}
    if full:
        import silhouette_surface
        if not cfg.get("play",{}).get("measuring_suit"):
            raise ValueError("Full silhouette correction needs play.measuring_suit")
        settings["hand_scale"] = report["hand_scale"]
        settings["studio_pose"] = silhouette_surface.run(work)["studio_pose"]
        settings["play"]["surface_delta"] = (work/"surface_delta.json").as_posix()
        if cfg["input"].get("face_sheet"):
            import face_detail
            settings["play"]["face_detail"] = face_detail.run(
                work,.80,suit=cfg["play"].get("suit_color","navy"),
                skin_gain_rgb=cfg["play"].get("skin_gain_rgb"))
    files = list(settings["play"].values())
    if cfg.get("hair",{}).get("preset") in ("ponytail","bun"):
        import tempfile
        from ponytail import generate
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            source = Path(tmp)/"source.json"
            output = Path(tmp)/"output.json"
            source.write_text(json.dumps(cfg),encoding="utf-8")
            abc = generate(source,output,glb=work/"likeness"/"face.glb")
            fitted = json.loads(output.read_text(encoding="utf-8"))
        settings["hair"] = dict(fitted["hair"],abc=abc.as_posix())
        settings["attach"] = fitted["play"]["hair_attach"]
        files.append(abc.as_posix())
    record = dict(signature=signature(cfg,paths),settings=settings,
                  files={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files})
    apply(cfg, settings)
    (work/"match_record.json").write_text(json.dumps(record,indent=2,allow_nan=False),encoding="utf-8")
