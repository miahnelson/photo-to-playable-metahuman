"""Build a separate AnimBP using UE 5.9's Spring Controller skeletal controls."""
import unreal
import mhp_motion as motion
import mhp_common as common

bel = unreal.BlueprintEditorLibrary
pins = unreal.BlueprintGraphPinLibrary
assets = unreal.EditorAssetLibrary


def pin(node, name, direction):
    for p in bel.list_all_pins(node):
        if str(pins.get_pin_name(p)) == name and direction in str(pins.get_pin_direction(p)).upper():
            return p
    raise RuntimeError(f"Missing {direction} {name} pin on {bel.get_node_title(node)}")


def connect(a, b):
    if not pins.try_create_connection(a, b):
        raise RuntimeError("Failed to connect the secondary motion chain")


def configure(node, bone, limit, settings):
    data = node.get_editor_property("node")
    ref = data.get_editor_property("spring_bone")
    ref.set_editor_property("bone_name", bone)
    data.set_editor_property("spring_bone", ref)
    values = dict(spring_stiffness=settings["stiffness"], spring_damping=settings["damping"],
                  max_displacement=limit, limit_displacement=True, error_reset_thresh=32.,
                  translate_x=False, translate_y=False, translate_z=True,
                  rotate_x=False, rotate_y=False, rotate_z=False)
    for name, value in values.items():
        data.set_editor_property(name, value)
    node.set_editor_property("node", data)
    # An exposed input pin overrides the serialized struct at runtime.
    for p in bel.list_all_pins(node):
        if str(pins.get_pin_name(p)) == "MaxDisplacement":
            pins.set_pin_value(p, str(limit))


def insert(graph, settings):
    root, = [n for n in graph.list_all_nodes() if type(n).__name__ == "AnimGraphNode_Root"]
    res, = [p for p in bel.list_all_pins(root)
            if "INPUT" in str(pins.get_pin_direction(p)).upper() and pins.list_connected_pins(p)]
    src, = pins.list_connected_pins(res)

    def create(name, x):
        node = graph.create_node_from_name(name, unreal.Vector2D(x, 1150), [])
        if node is None:
            raise RuntimeError(f"Cannot create {name}")
        return node

    l2c = create("Animation|ConvertSpaces|LocalToComponent", 300)
    prev = pin(l2c, "ComponentPose", "OUTPUT")
    for i, (bone, limit) in enumerate(motion.bones(settings).items()):
        spring = create("Animation|SkeletalControls|Springcontroller", 600 + i*320)
        configure(spring, bone, limit, settings)
        connect(prev, pin(spring, "ComponentPose", "INPUT"))
        prev = pin(spring, "Pose", "OUTPUT")
    x = 600+320*len(motion.bones(settings))
    scale = settings.get("hand_scale", 1.)
    if scale != 1.:
        for bone in ("hand_l", "hand_r"):
            node = create("Animation|SkeletalControls|Transform(Modify)Bone", x)
            data = node.get_editor_property("node")
            joint = data.get_editor_property("bone_to_modify")
            joint.set_editor_property("bone_name", bone)
            data.set_editor_property("bone_to_modify", joint)
            data.set_editor_property("scale_mode", unreal.BoneModificationMode.BMM_REPLACE)
            data.set_editor_property("scale_space", unreal.BoneControlSpace.BCS_BONE_SPACE)
            data.set_editor_property("scale", unreal.Vector(scale,scale,scale))
            node.set_editor_property("node", data)
            if not pins.set_pin_value(pin(node,"Scale","INPUT"), f"{scale},{scale},{scale}"):
                raise RuntimeError("Cannot set hand scale")
            connect(prev,pin(node,"ComponentPose","INPUT"))
            prev = pin(node,"Pose","OUTPUT")
            x += 320
    c2l = create("Animation|ConvertSpaces|ComponentToLocal", x)
    connect(prev, pin(c2l, "ComponentPose", "INPUT"))
    pins.break_pin_links(res)
    connect(src, pin(l2c, "LocalPose", "INPUT"))
    connect(pin(c2l, "Pose", "OUTPUT"), res)


def plan(cfg, paths):
    if paths.get("measuring_suit"):
        import mhp_suit
        paths = dict(paths, body_mesh=mhp_suit.paths_for(cfg, paths)[1]["SKM"])
    source = unreal.load_asset(paths["body_mesh"])
    post = source.get_editor_property("post_process_anim_blueprint")
    if not post:
        raise ValueError("Secondary motion requires a MetaHuman body post-process AnimBP")
    src = post.get_path_name().split(".")[0]
    return src, motion.motion_assets(cfg, paths, src)


def check_weights(mesh, settings):
    """Read existing helper weights. Never assign weights to a masked region."""
    reader = unreal.SkinWeightModifier()
    if not reader.set_skeletal_mesh(mesh):
        raise RuntimeError("Cannot read LOD0 skin weights")
    counts = {bone: 0 for bone in motion.bones(settings)}
    for i in range(reader.get_num_vertices()):
        for name, value in reader.get_vertex_weights(i).items():
            bone = str(name)
            if bone in counts and value > 0:
                counts[bone] += 1
    return counts


def build(cfg, paths, log):
    settings = paths["body_motion"]
    src, copies = plan(cfg, paths)
    log(f"Body post-process {src}, secondary motion {copies}")
    dest = copies["ABP"]
    exists = assets.does_asset_exist(dest)
    abp = unreal.load_asset(dest) if exists else assets.duplicate_asset(src, dest)
    if not abp:
        raise RuntimeError("Cannot access the copied motion AnimBP")
    graph = unreal.BlueprintGraphEditor.get_graph_editor(bel.find_graph(abp, "AnimGraph"))
    if not exists:
        insert(graph, settings)
    saved = {}
    for n in graph.list_all_nodes():
        if type(n).__name__ == "AnimGraphNode_SpringBone":
            data = n.get_editor_property("node")
            bone = str(data.get_editor_property("spring_bone").get_editor_property("bone_name"))
            if not data.get_editor_property("limit_displacement"):
                raise RuntimeError(f"Unbounded spring on {bone}")
            saved[bone] = data.get_editor_property("max_displacement")
    if saved != motion.bones(settings):
        raise RuntimeError(f"Unexpected spring settings in {dest}: {saved}")
    bel.compile_blueprint(abp)
    if graph.list_nodes_with_errors():
        raise RuntimeError("Spring Controller AnimBP compile failed. Check the MetaHuman body skeleton.")
    if not exists and not assets.save_loaded_asset(abp):
        raise RuntimeError(f"Cannot save {dest}")
    log(f"Motion AnimBP {dest} limits (cm) {saved}")
    target = copies["SKM"]
    if assets.does_asset_exist(target):
        mesh = unreal.load_asset(target)
    else:
        base = paths["body_mesh"]
        if paths.get("measuring_suit"):
            import mhp_suit
            base = mhp_suit.paths_for(cfg, paths)[1]["SKM"]
        mesh = assets.duplicate_asset(base, target)
        cls = unreal.load_class(None, common.class_path(dest))
        if not mesh or not cls:
            raise RuntimeError("Cannot attach motion AnimBP to the copied body")
        mesh.set_editor_property("post_process_anim_blueprint", cls)
        if not assets.save_loaded_asset(mesh):
            raise RuntimeError(f"Cannot save {target}")
    if mesh.get_path_name().split(".")[0] != target or target == paths["body_mesh"]:
        raise RuntimeError("Refusing to edit an original body")
    counts = check_weights(mesh, settings)
    log(f"Weighted LOD0 vertices per helper: {counts}")
    if not all(counts.values()):
        raise RuntimeError(f"Unweighted helper on LOD0: {counts}. Enable play.measuring_suit to restore covered geometry or set the affected region to 0 cm.")
    return mesh, dict(assets=copies, weighted_vertices=counts, settings=settings)
