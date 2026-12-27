"""Settings and PIE statistics for optional MetaHuman secondary motion. No UE imports."""
import hashlib
import json
import math
from pathlib import Path


DEFAULTS = {"chest_cm": .8, "thigh_cm": .5, "stiffness": 650., "damping": 38.}
RANGES = {"chest_cm": (0., 2.), "thigh_cm": (0., 1.5), "stiffness": (100., 1800.),
          "damping": (10., 75.)}


def options(settings):
    if not isinstance(settings, dict) or type(settings.get("enabled")) is not bool:
        raise ValueError("play.body_motion requires an object with enabled set to true or false")
    unknown = set(settings) - {"enabled", "force_lod0", "hand_scale", *DEFAULTS}
    if unknown:
        raise ValueError(f"Unknown play.body_motion setting: {sorted(unknown)}")
    result = {}
    if "hand_scale" in settings:
        scale = settings["hand_scale"]
        if type(scale) not in (int,float) or not .72 <= scale <= 1.18:
            raise ValueError("play.body_motion.hand_scale must be between 0.72 and 1.18")
        result["hand_scale"] = float(scale)
    if type(settings.get("force_lod0", False)) is not bool:
        raise ValueError("play.body_motion.force_lod0 must be true or false")
    if settings.get("force_lod0"):
        result["force_lod0"] = True
    for key, (low, high) in RANGES.items():
        value = settings.get(key, DEFAULTS[key])
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"play.body_motion.{key} must be in [{low}, {high}]")
        result[key] = float(value)
    if not settings["enabled"]:
        return None
    if not result["chest_cm"] and not result["thigh_cm"]:
        raise ValueError("Enable at least one region or disable play.body_motion")
    return result


def bones(settings):
    return {f"{bone}_{side}": settings[key]
            for key, bone in (("chest_cm", "clavicle_pec"), ("thigh_cm", "thigh_bck"))
            if settings[key] for side in ("l", "r")}


def skeleton_summary(names):
    """Record stock UE body landmarks separately from the optional helper bones."""
    axial = ["root", "pelvis", "spine_01", "spine_03", "spine_05", "neck_01", "head"]
    limb = ["clavicle", "upperarm", "lowerarm", "hand", "thumb_03", "index_03", "middle_03",
            "ring_03", "pinky_03", "thigh", "calf", "foot", "ball", "bigtoe_02", "littletoe_02"]
    key_bones = axial + [f"{name}_{side}" for side in ("l", "r") for name in limb]
    present = set(names)
    return dict(bone_count=len(names), checked=[n for n in key_bones if n in present],
                missing=[n for n in key_bones if n not in present])


def hand_scale_report(samples, target):
    """Check all three local scale components on both wrists throughout the run."""
    if not samples:
        raise ValueError("Missing live wrist scale samples")
    result = dict(samples=len(samples), requested=target, matched=True)
    for bone in ("hand_l", "hand_r"):
        rows = [sample[bone] for sample in samples]
        values = [v for row in rows for v in row]
        if any(len(row) != 3 for row in rows) or not all(map(math.isfinite, values)):
            raise ValueError(f"Invalid live scale at {bone}")
        error = max(abs(v-target) for v in values)
        result[bone] = dict(minimum=round(min(values), 6), maximum=round(max(values), 6),
                            max_error=round(error, 6))
        result["matched"] &= error <= .005
    return result


def motion_assets(cfg, paths, post):
    """New sources or settings get their own copies. Never stack spring nodes."""
    content = Path(cfg["paths"]["ue_project"]).parent / "Content"
    digest = hashlib.sha256(b"post-process-v2\0" + json.dumps(paths["body_motion"], sort_keys=True).encode())
    for src in (paths["body_mesh"], post):
        if not src.startswith("/Game/"):
            raise ValueError("Expected a body mesh and post-process AnimBP in the UE project")
        with (content / (src[len("/Game/"):] + ".uasset")).open("rb") as source:
            for block in iter(lambda: source.read(1024**2), b""):
                digest.update(block)
    key = digest.hexdigest()[:12]
    return {kind: f"{paths['play_pkg']}/{kind}_Motion_{key}" for kind in ("ABP", "SKM")}


def compare(on, off, expected):
    """Compare parent-local translation under the same excitation with and without springs."""
    if min(len(on), len(off)) < 8:
        raise ValueError("Too few motion samples. Verify the playable character at a higher frame rate.")

    def scatter(rows, bone):
        points = [row[bone] for row in rows]
        if any(not math.isfinite(x) for point in points for x in point):
            raise ValueError(f"Nonfinite sample for {bone}")
        means = [sum(xs)/len(points) for xs in zip(*points)]
        return math.sqrt(sum(math.dist(point, means)**2 for point in points)/len(points))

    stats = {}
    for bone, limit in expected.items():
        a, b = scatter(on, bone), scatter(off, bone)
        stats[bone] = dict(limit_cm=limit, spring_rms_cm=round(a, 4), control_rms_cm=round(b, 4),
                           change_cm=round(a-b, 4), detected=(a-b >= .01 and b <= .01 and a <= limit+.02))
    return dict(spring_samples=len(on), control_samples=len(off), bones=stats,
                detected=all(item["detected"] for item in stats.values()))
