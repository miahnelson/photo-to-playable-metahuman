"""Isolated UE 5.9 Animation Blueprint for posed studio snapshots."""
import hashlib
import json
import math
from pathlib import Path


RANGES = {"leg_spread_deg": (-4., 12.), "arms_down_deg": (-15., 15.),
          "elbow_back_deg": (-15., 45.), "arms_back_deg": (-10., 15.),
          "hand_down_deg": (-25., 25.), "spine_forward_deg": (-15., 15.),
          "spine_02_forward_deg": (-10., 10.), "spine_03_forward_deg": (-10., 10.),
          "spine_04_forward_deg": (-10., 10.),
          "foot_turn_in_deg": (0., 40.), "calf_back_deg": (0., 14.), "knee_in_deg": (-6., 6.)}


def _ankle(spread, knee, back, yaw):
    """Undo the thigh and calf rotation around the moved ankle, then turn the foot."""
    pitch, roll = -spread-knee, -back
    if back and knee:
        # The inverse of Pitch(knee) Roll(back) Pitch(spread) needs all
        # three Euler angles when the calf moves about both axes. Extract
        # them from the transposed UE rotation matrix in component space.
        s, k, b = map(math.radians, (spread, knee, back))
        cs, ck, cb = math.cos(s), math.cos(k), math.cos(b)
        ss, sk, sb = math.sin(s), math.sin(k), math.sin(b)
        pitch = math.degrees(math.asin(-ss*ck-cs*cb*sk))
        roll = math.degrees(math.atan2(-cs*sb, cs*cb*ck-ss*sk))
        yaw += math.degrees(math.atan2(sb*sk, cs*ck-ss*cb*sk))
    return (pitch, roll, yaw) if yaw else (pitch, roll or 0.)


def rotations(options):
    """Return component-space (pitch, roll) with an optional third yaw in degrees."""
    if not isinstance(options, dict) or not options or set(options) - set(RANGES):
        raise ValueError(f"snapshot.studio_pose expects one or more of {sorted(RANGES)}")
    for key, value in options.items():
        low, high = RANGES[key]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"snapshot.studio_pose.{key} must be in [{low}, {high}] degrees")
    offsets = {}
    # In UE component space, positive roll turns +Z towards +Y. A hanging
    # arm points down, so the same roll moves its distal end backwards.
    lean = 0.
    for i in range(1, 5):
        joint = f"spine_{i:02d}"
        angle = options.get(("spine" if i == 1 else joint)+"_forward_deg", 0.)
        if angle:
            offsets[joint] = (0., angle)
            lean += angle
    back = options.get("arms_back_deg", 0.)
    if lean:
        offsets["neck_01"] = (0., -lean)
    for side, sign in (("l", 1), ("r", -1)):
        spread = sign*options.get("leg_spread_deg", 0.)
        knee = -sign*options.get("knee_in_deg", 0.)
        calf = options.get("calf_back_deg", 0.)
        # Character left is +X. Positive yaw turns a forward (+Y) toe towards -X.
        yaw = sign*options.get("foot_turn_in_deg", 0.)
        arm = sign*options.get("arms_down_deg", 0.)
        elbow = options.get("elbow_back_deg", 0.)
        hand = sign*options.get("hand_down_deg", 0.)
        if spread:
            offsets[f"thigh_{side}"] = (spread, 0.)
        if knee or calf:
            offsets[f"calf_{side}"] = (knee, calf)
        if spread or knee or calf or yaw:
            offsets[f"foot_{side}"] = _ankle(spread, knee, calf, yaw)
        if arm or back != lean:
            offsets[f"upperarm_{side}"] = (-arm, back-lean)
        if elbow:
            offsets[f"lowerarm_{side}"] = (0., elbow)
        if hand:
            offsets[f"hand_{side}"] = (-hand, 0.)
    return offsets


def plan(cfg, paths):
    """The studio graph starts at the reference pose, so replay any scale controls."""
    angles = cfg["snapshot"].get("studio_pose")
    offsets = rotations(angles) if angles is not None else {}
    scales = {}
    hand = (paths.get("body_motion") or {}).get("hand_scale", 1.)
    if hand != 1.:
        for bone in ("hand_l", "hand_r"):
            scales[bone] = hand
    head = paths.get("head_scale", 1.)
    if head != 1.:
        scales["head"] = head
    for bone in scales:
        offsets.setdefault(bone, (0., 0.))
    base = paths["abp_nocr"]
    file = Path(cfg["paths"]["ue_project"]).parent/"Content"/(base[len("/Game/"):]+".uasset")
    # Keep pre-existing unscaled studio paths stable.
    spec = [offsets, hand] if head == 1. else [offsets, hand, head]
    digest = hashlib.sha256(file.read_bytes() + json.dumps(spec).encode()).hexdigest()[:12]
    dest = paths["anim_pkg"] + "/Studio/ABP_Studio_" + digest
    return offsets, scales, dest


def make(cfg, paths, log):
    import unreal
    import mhp_common as common
    import mhp_headscale
    from mhp_motion_graph import connect, pin

    offsets, scales, dest = plan(cfg, paths)
    base = paths["abp_nocr"]
    assets = unreal.EditorAssetLibrary
    bel = unreal.BlueprintEditorLibrary
    pins = unreal.BlueprintGraphPinLibrary
    if not assets.does_asset_exist(dest):
        bp = assets.duplicate_asset(base, dest)
        editor = unreal.BlueprintGraphEditor.get_graph_editor(bel.find_graph(bp, "AnimGraph"))
        root, = [n for n in editor.list_all_nodes() if type(n).__name__ == "AnimGraphNode_Root"]
        res = pin(root, "Result", "INPUT")

        def create(name, x):
            node = editor.create_node_from_name("Animation|"+name, unreal.Vector2D(x, 1350), [])
            if not node:
                raise RuntimeError(f"Cannot insert studio control {name}")
            return node

        ref = create("Poses|LocalSpaceRefPose", 0)
        l2c = create("ConvertSpaces|LocalToComponent", 280)
        connect(pin(ref, "Pose", "OUTPUT"), pin(l2c, "LocalPose", "INPUT"))
        prev = pin(l2c, "ComponentPose", "OUTPUT")
        for index, (bone, angles) in enumerate(offsets.items()):
            pitch, roll = angles[:2]
            yaw = angles[2] if len(angles) == 3 else 0.
            node = create("SkeletalControls|Transform(Modify)Bone", 560+index*320)
            data = node.get_editor_property("node")
            target = data.get_editor_property("bone_to_modify")
            target.set_editor_property("bone_name", bone)
            data.set_editor_property("bone_to_modify", target)
            data.set_editor_property("rotation_space", unreal.BoneControlSpace.BCS_COMPONENT_SPACE)
            data.set_editor_property("rotation_mode", unreal.BoneModificationMode.BMM_ADDITIVE)
            data.set_editor_property("rotation", unreal.Rotator(pitch=pitch, yaw=yaw, roll=roll))
            node.set_editor_property("node", data)
            if bone in scales:
                mhp_headscale.configure_scale(node, pin, scales[bone])
            if not pins.set_pin_value(pin(node, "Rotation", "INPUT"), f"{pitch},{yaw},{roll}"):
                raise RuntimeError(f"Cannot set the studio rotation pin for {bone}")
            connect(prev, pin(node, "ComponentPose", "INPUT"))
            prev = pin(node, "Pose", "OUTPUT")
        c2l = create("ConvertSpaces|ComponentToLocal", 560+len(offsets)*320)
        connect(prev, pin(c2l, "ComponentPose", "INPUT"))
        pins.break_pin_links(res)
        connect(pin(c2l, "Pose", "OUTPUT"), res)
        bel.compile_blueprint(bp)
        if editor.list_nodes_with_errors() or not assets.save_loaded_asset(bp):
            raise RuntimeError("Studio animation blueprint failed compilation or save")
    result = unreal.load_class(None, common.class_path(dest))
    if not result:
        raise RuntimeError(f"Missing studio class {dest}")
    log(f"Snapshot-only pose {dest} rotations {offsets} scales {scales}")
    return result


def metrics(body):
    import unreal

    def pos(name):
        p = body.get_socket_transform(name, unreal.RelativeTransformSpace.RTS_COMPONENT).translation
        return p.x, p.y, p.z

    result = landmarks(pos)
    for name in ("hand_l", "hand_r", "head"):
        transform = body.get_socket_transform(name, unreal.RelativeTransformSpace.RTS_COMPONENT)
        scale = transform.scale3d
        result[name+"_scale"] = [round(v, 6) for v in (scale.x, scale.y, scale.z)]
    return result


def landmarks(position):
    """Compare spans using the same coordinate system in UE and in the GLB."""
    spine = position("spine_01")

    def span(name):
        return round(abs(float(position(name+"_l")[0] - position(name+"_r")[0])), 2)

    def ahead(name):
        return round(float(sum(position("hand_"+s)[1] - position(name+"_"+s)[1] for s in ("l", "r"))/2), 2)

    def turn(side, sign):
        foot, ball = position("foot_"+side), position("ball_"+side)
        return round(math.degrees(math.atan2(sign*(ball[0]-foot[0]), ball[1]-foot[1])), 2)

    return {
        "spine_01_yz_cm": [round(float(spine[1]), 2), round(float(spine[2]), 2)],
        "wrist_ahead_of_shoulder_cm": ahead("upperarm"),
        "ankle_span_cm": span("foot"),
        "knee_span_cm": span("calf"),
        "ankle_ahead_of_knee_cm": round(sum(float(position("foot_"+s)[1]-position("calf_"+s)[1])
                                           for s in ("l", "r"))/2, 2),
        "foot_outward_deg": {"l": turn("l", 1), "r": turn("r", -1)},
        "elbow_span_cm": span("lowerarm"),
        "wrist_span_cm": span("hand"),
        "wrist_ahead_of_elbow_cm": ahead("lowerarm"),
    }
