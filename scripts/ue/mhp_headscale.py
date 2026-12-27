"""Shared head sizing for gameplay and reference-pose animation graphs."""
import hashlib
import math
from pathlib import Path


def settings(pct):
    """Return the uniform multiplier and a collision-free numeric asset suffix."""
    if pct is None:
        return 1., ""
    if type(pct) not in (float, int) or not math.isfinite(pct) or pct <= 0:
        raise ValueError("play.head_scale_pct must be a positive percentage or null")
    value = float(pct)
    label = str(int(value)) if value.is_integer() else str(value).replace(".", "p").replace("-", "m")
    return value / 100., "_HS" + label


def face_frame(height, scale):
    """Preserve framing of an eye-centered close-up. Body framing stays fixed."""
    return height*scale, 1.5*scale


def configure_scale(node, pin, scale):
    """Set both the serialized node property and its exposed pin default in UE."""
    import unreal
    data = node.get_editor_property("node")
    data.set_editor_property("scale_mode", unreal.BoneModificationMode.BMM_REPLACE)
    data.set_editor_property("scale_space", unreal.BoneControlSpace.BCS_BONE_SPACE)
    data.set_editor_property("scale", unreal.Vector(scale, scale, scale))
    node.set_editor_property("node", data)
    value = ",".join([str(scale)]*3)
    if not unreal.BlueprintGraphPinLibrary.set_pin_value(pin(node, "Scale", "INPUT"), value):
        raise RuntimeError(f"Could not assign the Scale pin to {value}")


def insert(editor, pin, scale):
    """Use one terminal transform chain even when rerunning the headscale stage."""
    import unreal
    pins = unreal.BlueprintGraphPinLibrary
    root, = [n for n in editor.list_all_nodes() if type(n).__name__ == "AnimGraphNode_Root"]
    result = pin(root, "Result", "INPUT")

    def upstream(target):
        source, = pins.list_connected_pins(target)
        return pins.get_owning_node(source), source

    def create(name, x):
        obj = editor.create_node_from_name("Animation|"+name, unreal.Vector2D(x, 600), [])
        if not obj:
            raise RuntimeError(f"Cannot create {name} for head scale")
        return obj

    def previous(target):
        # Recognize the exact Local -> Component -> head -> Local chain
        # produced by this stage, including legacy repeated insertions.
        last, _ = upstream(target)
        if type(last).__name__ != "AnimGraphNode_ComponentToLocalSpace":
            return None
        node, _ = upstream(pin(last, "ComponentPose", "INPUT"))
        if type(node).__name__ != "AnimGraphNode_ModifyBone":
            return None
        data = node.get_editor_property("node")
        bone = data.get_editor_property("bone_to_modify").get_editor_property("bone_name")
        if str(bone) != "head" or data.get_editor_property("scale_mode") != unreal.BoneModificationMode.BMM_REPLACE:
            return None
        first, _ = upstream(pin(node, "ComponentPose", "INPUT"))
        if type(first).__name__ != "AnimGraphNode_LocalToComponentSpace":
            return None
        return first, node, last

    chain = previous(result)
    reused = chain is not None
    if chain:
        first, node, last = chain
    else:
        first = create("ConvertSpaces|LocalToComponent", 300)
        node = create("SkeletalControls|Transform(Modify)Bone", 600)
        last = create("ConvertSpaces|ComponentToLocal", 900)
    data = node.get_editor_property("node")
    bone = data.get_editor_property("bone_to_modify")
    bone.set_editor_property("bone_name", "head")
    data.set_editor_property("bone_to_modify", bone)
    node.set_editor_property("node", data)
    configure_scale(node, pin, scale)
    if not reused:
        _, source = upstream(result)
        pins.break_pin_links(result)
        links = [(source, pin(first, "LocalPose", "INPUT")),
                 (pin(first, "ComponentPose", "OUTPUT"), pin(node, "ComponentPose", "INPUT")),
                 (pin(node, "Pose", "OUTPUT"), pin(last, "ComponentPose", "INPUT")),
                 (pin(last, "Pose", "OUTPUT"), result)]
        for src, dst in links:
            if not pins.try_create_connection(src, dst):
                raise RuntimeError("Failed to connect head scale graph")
    entry = pin(first, "LocalPose", "INPUT")
    bypassed = 0
    while True:
        old = previous(entry)
        if not old:
            break
        old_entry = pin(old[0], "LocalPose", "INPUT")
        _, source = upstream(old_entry)
        pins.break_pin_links(entry)
        pins.break_pin_links(old_entry)
        if not pins.try_create_connection(source, entry):
            raise RuntimeError("Failed to bypass an earlier head scale chain")
        bypassed += 1
    connections = [len(pins.list_connected_pins(p)) == 1 for p in
                   (entry, pin(node, "ComponentPose", "INPUT"), pin(last, "ComponentPose", "INPUT"), result)]
    if not all(connections):
        raise RuntimeError("Incomplete head scale node chain")
    return dict(scale=scale, reused=reused, bypassed=bypassed, connections=connections)


def build(source, dest, scale):
    """Copy and compile a graph. Never edit the supplied gameplay or corrective graph."""
    import unreal
    from mhp_motion_graph import pin
    if not dest or dest == source:
        raise ValueError("Head scaling requires its own AnimBP")
    assets = unreal.EditorAssetLibrary
    bel = unreal.BlueprintEditorLibrary
    bp = unreal.load_asset(dest) if assets.does_asset_exist(dest) else assets.duplicate_asset(source, dest)
    if not bp or bp.get_path_name().split(".")[0] != dest:
        raise RuntimeError(f"Cannot load the head scale copy {dest}")
    graph = unreal.BlueprintGraphEditor.get_graph_editor(bel.find_graph(bp, "AnimGraph"))
    info = insert(graph, pin, scale)
    bel.compile_blueprint(bp)
    errors = graph.list_nodes_with_errors()
    if errors:
        raise RuntimeError(f"Head scale graph errors: {[bel.get_node_title(n) for n in errors]}")
    if not assets.save_loaded_asset(bp, only_if_is_dirty=False):
        raise RuntimeError(f"Cannot save {dest}")
    return dict(info, asset=dest, source=source, errors=0)


def jog_override(cfg, paths, body):
    """Single-node jog playback skips the gameplay graph. Scale its private post-process copy."""
    mesh = body.get_editor_property("skeletal_mesh_asset")
    post = mesh.get_editor_property("post_process_anim_blueprint")
    if not post:
        raise RuntimeError("Jog review needs the existing body post-process AnimBP")
    source = post.get_path_name().split(".")[0]
    if not source.startswith("/Game/"):
        raise ValueError("Expected a project body post-process AnimBP")
    path = Path(cfg["paths"]["ue_project"]).parent/"Content"/(source[len("/Game/"):]+".uasset")
    digest = hashlib.sha256(path.read_bytes()+str(paths["head_scale"]).encode()).hexdigest()[:12]
    return build(source, paths["play_pkg"]+"/ABP_JogHead_"+digest, paths["head_scale"])


def sample(actor, body, face, placement=None):
    """Read the physical bone scale on both skeletal meshes and the groom socket."""
    import unreal

    def values(vector):
        return (vector.x, vector.y, vector.z)

    def head(component):
        if not component or component.get_bone_index("head") < 0:
            raise RuntimeError("Missing MetaHuman head joint")
        return values(component.get_socket_transform("head", unreal.RelativeTransformSpace.RTS_COMPONENT).scale3d)

    result = dict(body=head(body), face=head(face))
    if placement is not None:
        groom = next((c for c in actor.get_components_by_class(unreal.GroomComponent)
                      if c.get_name().startswith("Hair")), None)
        if not groom or groom.get_attach_parent() != body or str(groom.get_attach_socket_name()) != "head":
            raise RuntimeError("The fitted groom is not attached to Body:head")
        # Separate the authored socket scale from the multiplier inherited
        # from the head. Hair is already positioned relative to the socket.
        inherited = values(groom.get_world_scale())
        parent = values(body.get_world_scale())
        result["groom"] = tuple(g/(b*placement["scale"]) for g, b in zip(inherited, parent))
    return result


def report(samples, requested):
    if not samples:
        raise ValueError("No live head scale samples")
    info = dict(samples=len(samples), requested=requested, matched=True)
    for part in samples[0]:
        values = [v for sample in samples for v in sample[part]]
        if len(values) != 3*len(samples) or not all(map(math.isfinite, values)):
            raise ValueError(f"Invalid head scale samples for {part}")
        error = max(abs(v-requested) for v in values)
        info[part] = dict(minimum=round(min(values), 6), maximum=round(max(values), 6),
                          max_error=round(error, 6))
        info["matched"] &= error <= .005
    return info
