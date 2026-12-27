"""Pictures of the finished playable character, so a human can judge likeness.
Loads <level> (made by the playable stage), spawns the playable Blueprint at the PlayerStart, runs the editor in simulate mode and takes high-res screenshots with a
CineCamera: face front, face 3/4, face side, body front, body 3/4, torso front, torso side -> <work>/shots/<view>.png (1280x720).
ok = every picture file exists and is not tiny. It cannot tell if the picture is good: look at it. The level is NOT saved.
Run through run.py (env MHP_CONFIG, MHP_SCRIPTS)."""
import unreal, os, sys, math, time, traceback, json
sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C
import mhp_headscale
import mhp_sweep

cfg = C.load(); P = C.derive(cfg)
S = C.Stage("snapshot", P, unreal.log_warning)
L = S.L
SHOT = P["work"] + "/shots"; os.makedirs(SHOT, exist_ok=True)
les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
# (name, what to frame, yaw around the character in degrees (0 = from the front, +X), frame height in cm)
VIEWS = [("face_front", "face", 0, 34), ("face_q", "face", 40, 34), ("face_side", "face", 90, 34), ("body_front", "body", 0, 0), ("body_q", "body", 40, 0),
         ("torso_front", "torso", 0, 70), ("torso_side", "torso", 90, 70)]
sc = cfg.get("snapshot", {})
studio = sc.get("studio", False)
sweep = sc.get("sweep_step_deg")
profile = cfg.get("input", {}).get("body_profile", "left") if studio else "right"
if sc.get("turnaround") or studio:
    VIEWS.extend([("body_side", "body", 90, 0), ("body_back", "body", 180, 0)])
st = {"phase": "start", "ticks": 0, "i": 0, "sub": 0, "t0": time.time(), "files": []}


def find(w, label):
    for a in unreal.GameplayStatics.get_all_actors_of_class(w, unreal.Actor):
        if a.get_actor_label() == label: return a


def comp(a, prefix):
    for c in a.get_components_by_class(unreal.SkeletalMeshComponent):
        if c.get_name().startswith(prefix): return c


def finish():
    try: unreal.unregister_slate_post_tick_callback(st["h"])
    except Exception: pass
    ok = len(st["files"]) == len(VIEWS) and all(os.path.isfile(f) and os.path.getsize(f) > 20000 for f in st["files"])
    if ok:
        # A later ordinary capture must never inherit a studio framing estimate.
        capture = dict(studio=bool(studio), profile=profile, views=[v[0] for v in VIEWS],
                       bounds=st.get("bounds", {}), pose=S.info.get("pose", "animated"))
        if studio:
            capture["height_cm"] = cfg.get("input", {}).get("height_cm")
            for key in ("pose_angles", "pose_landmarks", "wrist_span_cm", "head_scale", "face_frame_cm"):
                if key in S.info:
                    capture[key] = S.info[key]
            if sweep is not None:
                import hashlib
                capture["sweep_step_deg"] = sweep
                for prefix in (("", "clay_") if inspect_suit else ("",)):
                    entries = capture[prefix+"sweep"] = []
                    for angle, name in mhp_sweep.frames(sweep):
                        view = prefix+name
                        with open(os.path.join(SHOT, view+".png"), "rb") as image:
                            digest = hashlib.sha256(image.read()).hexdigest()
                        entries.append(dict(angle_deg=angle, view=view, sha256=digest))
                S.info["sweep_step_deg"] = sweep
                S.info["sweep_frames"] = len(capture["sweep"])
        with open(os.path.join(SHOT, "capture.json"), "w", encoding="utf-8") as f:
            json.dump(capture, f, indent=2)
    S.ok = ok; S.info["shots"] = [os.path.basename(f) for f in st["files"]]
    if not ok: L(f"missing or tiny pictures: have {len(st['files'])} of {len(VIEWS)}")
    L("END"); S.finish()
    try: les.editor_request_end_play()
    except Exception: pass
    unreal.SystemLibrary.quit_editor()


try:
    inspect_suit = mhp_sweep.inspect_suit(cfg)
    if sweep is not None:
        if not studio:
            raise ValueError("snapshot.sweep_step_deg requires snapshot.studio")
        mhp_sweep.frames(sweep)
    L(f"load level {les.load_level(P['level'])}")
    w = ues.get_editor_world(); eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    ps = next((a for a in unreal.GameplayStatics.get_all_actors_of_class(w, unreal.PlayerStart)), None)
    loc = ps.get_actor_location() if ps else unreal.Vector(0, 0, 100)
    char = eas.spawn_actor_from_object(unreal.load_asset(P["playable_bp"]), loc, unreal.Rotator(0, 0, 0)); char.set_actor_label("SNAP_Char")
    cam = eas.spawn_actor_from_class(unreal.CineCameraActor, unreal.Vector(300, 0, 150)); cam.set_actor_label("SNAP_Cam")
    fill = eas.spawn_actor_from_class(unreal.PointLight, unreal.Vector(300, 0, 150)); fill.set_actor_label("SNAP_Fill")
    if studio:
        if (inspect_suit or sweep is not None or sc.get("studio_pose") is not None or
                P["abp_headscale"] or (P.get("body_motion") or {}).get("hand_scale", 1.) != 1.):
            import mhp_studio_pose
            st["studio_class"] = mhp_studio_pose.make(cfg, P, L)
        by_name = {v[0]: v for v in VIEWS}
        selection = sc.get("studio_views", ["face_front", "face_q", "face_side",
                                             "body_front", "body_side", "body_back"])
        if not selection or len(set(selection)) != len(selection) or set(selection)-set(by_name):
            raise ValueError(f"Choose distinct studio_views from {list(by_name)}")
        VIEWS = [by_name[k] for k in selection]
        if sweep is not None:
            VIEWS = mhp_sweep.views(VIEWS, sweep)
        if inspect_suit:
            VIEWS.extend(mhp_sweep.inspections())
            VIEWS.extend(mhp_sweep.clay_views(sweep))
            VIEWS.extend([("clay_detail_%03d"%a,"mannequin",a,0) for a in mhp_sweep.ANGLES])
        wall = eas.spawn_actor_from_class(unreal.StaticMeshActor, loc + unreal.Vector(-400, 0, 0))
        wall.set_actor_label("SNAP_Backdrop")
        wall.set_actor_enable_collision(False)
        component = wall.static_mesh_component
        component.set_mobility(unreal.ComponentMobility.MOVABLE)
        component.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/Cube"))
        component.set_material(0, unreal.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
        component.set_cast_shadow(False)
        wall.set_actor_scale3d(unreal.Vector(.1, 25, 25))
        floor = find(w, "TP_Floor")
        if floor:
            floor.set_actor_hidden_in_game(True)
        st["bounds"] = {}
    for a in unreal.GameplayStatics.get_all_actors_of_class(w, unreal.DirectionalLight):  # the level's sun shines from behind the character (which faces +X): turn it to the camera side
        if studio:
            light = a.get_component_by_class(unreal.DirectionalLightComponent)
            light.set_mobility(unreal.ComponentMobility.MOVABLE)
            light.set_cast_shadows(False)
        a.set_actor_rotation(unreal.Rotator(roll=0, pitch=float(sc.get("sun_pitch", -35)), yaw=float(sc.get("sun_yaw", 205))), False); L(f"sun {a.get_actor_label()} turned")
    try:  # a fill light that follows the camera; intensity 0 = off
        flc = fill.get_component_by_class(unreal.PointLightComponent)
        flc.set_mobility(unreal.ComponentMobility.MOVABLE)
        if studio:
            flc.set_cast_shadows(False)
        flc.set_editor_property("intensity", float(sc.get("fill_intensity", 0.0))); flc.set_editor_property("attenuation_radius", 1500.0)
    except Exception as e: L(f"fill light: {e}")
    try:  # CineCamera defaults blur anything near (depth of field) and expose for a bright sky: turn the blur off and pull the exposure down
        cc = cam.get_cine_camera_component()
        fs = cc.get_editor_property("focus_settings"); fs.set_editor_property("focus_method", unreal.CameraFocusMethod.DISABLE); cc.set_editor_property("focus_settings", fs)
        cc.set_editor_property("current_aperture", 16.0)
        pp = cc.get_editor_property("post_process_settings")
        pp.set_editor_property("override_auto_exposure_bias", True); pp.set_editor_property("auto_exposure_bias", float(sc.get("exposure_bias", 0.0)))
        cc.set_editor_property("post_process_settings", pp); cc.set_editor_property("post_process_blend_weight", 1.0)
        L("camera: depth of field off, exposure bias %s" % sc.get("exposure_bias", 0.0))
    except Exception as e: L(f"camera settings: {e}")
    st["h"] = None
except Exception:
    S.ok = False; L("EXC " + traceback.format_exc()); L("END"); S.finish(); unreal.SystemLibrary.quit_editor(); raise SystemExit


def ensure_studio_pose(body, retry):
    desired = st["studio_class"].get_path_name()
    ai = body.get_anim_instance()
    actual = ai.get_class().get_path_name() if ai else None
    if actual == desired:
        return True
    L(f"Studio pose current {actual}, requested {desired}, mode {body.get_animation_mode()}")
    if not retry:
        raise RuntimeError("Studio pose was replaced during capture")
    body.set_anim_instance_class(st["studio_class"])
    return False


def studio_setup(gw):
    ch = find(gw, "SNAP_Char")
    body = comp(ch, "Body")
    # Only affect this temporary simulation. An empty single-node animation
    # evaluates the skeleton's rest pose without the playable idle or foot IK.
    try:
        body.set_editor_property("disable_post_process_blueprint", True)
    except Exception as exc:
        L(f"Post-process override unavailable: {exc}")
    if "studio_class" in st:
        ensure_studio_pose(body, True)
        S.info.update(pose="calibrated_a_pose" if sc.get("studio_pose") else "reference",
                      pose_angles=sc.get("studio_pose", {}))
    else:
        body.override_animation_data(None, False, False, 0., 1.)
        body.set_animation(None)
        S.info["pose"] = "reference"
    wall = find(gw, "SNAP_Backdrop")
    material = wall.static_mesh_component.create_dynamic_material_instance(0)
    st["backdrop"] = material
    material.set_vector_parameter_value("Color", unreal.LinearColor(.25, .23, .24, 1.))
    S.info["studio"] = True
    L("Studio capture using neutral body, camera-relative light and backdrop")


def aim(gw, view):
    name, what, yaw, fh = view
    ch = find(gw, "SNAP_Char"); cam = find(gw, "SNAP_Cam"); fl = find(gw, "SNAP_Fill")
    body, face = comp(ch, "Body"), comp(ch, "Face")
    if name.startswith("clay_") and "clay" not in st:
        for groom in ch.get_components_by_class(unreal.GroomComponent):
            groom.set_visibility(False, True)
            groom.set_hidden_in_game(True, True)
        clay = body.create_dynamic_material_instance(0, unreal.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
        clay.set_vector_parameter_value("Color", unreal.LinearColor(.23,.23,.23,1.))
        for mesh in (face,body):
            for index in range(mesh.get_num_materials()):
                mesh.set_material(index, clay)
        st["clay"] = clay
    if P["custom_hair"]:
        import mhp_groom
        mhp_groom.attach(ch, body, cfg["play"]["hair_attach"], L)
    if P["abp_headscale"] and st["phase"] == "shoot":
        placement = cfg["play"]["hair_attach"] if P["custom_hair"] else None
        sample = mhp_headscale.sample(ch, body, face, placement)
        st.setdefault("head_samples", []).append(sample)
        check = mhp_headscale.report(st["head_samples"], P["head_scale"])
        S.info["head_scale"] = check
        if len(st["head_samples"]) == 1 or not check["matched"]:
            L(f"Live snapshot head scale {check}")
        if not check["matched"]:
            raise RuntimeError("The captured body, face or groom does not retain the requested head scale")
    cc = cam.get_cine_camera_component()
    if studio or sc.get("focal_length_mm"):
        cc.set_editor_property("current_focal_length", float(sc.get("focal_length_mm", 90.)))
    sensor_h = cc.get_editor_property("filmback").get_editor_property("sensor_height"); f = cc.get_editor_property("current_focal_length")
    vfov = 2 * math.atan(sensor_h / (2 * f))
    if what == "mannequin":
        height = float(cfg["input"]["height_cm"])
        tgt = body.get_socket_location("root") + unreal.Vector(0., 0., .74*height)
        fh = .70*height
    elif what in mhp_sweep.INSPECTION:
        ensure_studio_pose(body, False)
        if "inspection_mats" not in st:
            st["inspection_mats"] = [body.create_dynamic_material_instance(i) for i in range(body.get_num_materials())]
            st["backdrop"].set_vector_parameter_value("Color", unreal.LinearColor(.085, .089, .095, 1.))
        value = 0. if what == "navy" else 1.
        for material in st["inspection_mats"]:
            material.set_scalar_parameter_value("InspectionGray", value)
            if abs(material.get_scalar_parameter_value("InspectionGray")-value) > .01:
                raise ValueError("Rebuild the measuring suit with --from playable for inspection")
        height = float(cfg["input"]["height_cm"])
        tgt = body.get_socket_location("root") + unreal.Vector(0., 0., .74*height)
        fh = .70*height
    elif what == "face":
        fh, offset = mhp_headscale.face_frame(fh, P["head_scale"])
        tgt = (face.get_socket_location("FACIAL_L_Eye") + face.get_socket_location("FACIAL_R_Eye")) * 0.5
        tgt.z -= offset
        if P["abp_headscale"]:
            S.info["face_frame_cm"] = dict(height=fh, below_eyes=offset)
    elif what == "torso":
        tgt = body.get_socket_location("spine_04")
    elif studio and cfg.get("input", {}).get("height_cm"):
        # A stationary root and one scale for all body views. Store the
        # theoretical floor and crown in pixels, independent of the hair.
        height = float(cfg["input"]["height_cm"])
        tgt = body.get_socket_location("root") + unreal.Vector(0, 0, .5*height)
        fh = height*1.19
        st["bounds"][name] = [640., 360.-360.*height/fh, 360.+360.*height/fh]
    else:
        org, ext, rad = unreal.SystemLibrary.get_component_bounds(body); tgt = org; fh = 2 * ext.z * 1.15
    dist = (fh / 2) / math.tan(vfov / 2)
    if studio:
        yaw = ch.get_actor_rotation().yaw + (-yaw if profile == "left" else yaw)
        for light in unreal.GameplayStatics.get_all_actors_of_class(gw, unreal.DirectionalLight):
            pitch, azimuth = float(sc.get("sun_pitch", -25.)), float(sc.get("sun_yaw", 200.))
            if what == "side_light" or name.startswith("clay_"):
                pitch, azimuth = -28., 222.
            rot = unreal.Rotator(roll=0., pitch=pitch, yaw=yaw+azimuth)
            light.set_actor_rotation(rot, False)
    a = math.radians(yaw)
    if studio:
        wall = find(gw, "SNAP_Backdrop")
        wall.set_actor_location_and_rotation(tgt-unreal.Vector(400*math.cos(a), 400*math.sin(a), 0),
                                             unreal.Rotator(roll=0., pitch=0., yaw=yaw), False, False)
        if what == "body":
            if "studio_class" in st and st["phase"] == "shoot":
                ensure_studio_pose(body, False)
                S.info["pose_landmarks"] = mhp_studio_pose.metrics(body)
                L(f"Body pose landmarks {S.info['pose_landmarks']}")
            hands = [body.get_socket_location(k) for k in ("hand_l", "hand_r")]
            d = hands[0]-hands[1]
            S.info["wrist_span_cm"] = round(math.sqrt(d.x*d.x+d.y*d.y+d.z*d.z), 2)
            L(f"{name} yaw {yaw} target {tgt}, wrist span {S.info['wrist_span_cm']}")
    cpos = tgt + unreal.Vector(dist * math.cos(a), dist * math.sin(a), 0)
    cam.set_actor_location_and_rotation(cpos, unreal.MathLibrary.find_look_at_rotation(cpos, tgt), False, False)
    fl.set_actor_location(cpos + unreal.Vector(0, 0, 40), False, False)
    return name


def tick(dt):
    try:
        watchdog = 420 + (len(VIEWS)*8 if sweep is not None else 0)
        if time.time() - st["t0"] > watchdog:
            L(f"watchdog: {watchdog} s"); finish(); return
        if st["phase"] == "start":
            les.editor_play_simulate(); st["phase"] = "waitpie"; return
        gw = ues.get_game_world()
        if gw is None: return
        st["ticks"] += 1
        if st["phase"] == "waitpie":
            if st["ticks"] < 90: return
            for cmd in ("r.TextureStreaming 0", "r.ForceLOD 0"): unreal.SystemLibrary.execute_console_command(gw, cmd)
            if studio:
                studio_setup(gw)
            st["phase"] = "warm"; st["ticks"] = 0; st["tw"] = time.time(); aim(gw, VIEWS[0]); return
        if st["phase"] == "warm":
            if st["ticks"] < (90 if studio else 500) or time.time() - st["tw"] < (6 if studio else 25): return
            if "studio_class" in st:
                body = comp(find(gw, "SNAP_Char"), "Body")
                if not ensure_studio_pose(body, not st.get("retried")):
                    st.update(ticks=0, tw=time.time(), retried=True)
                    return
                L(f"Studio pose after warmup {mhp_studio_pose.metrics(body)}")
            st["phase"] = "shoot"; st["ticks"] = 0; st["sub"] = 0; return
        if st["i"] >= len(VIEWS):
            finish(); return
        v = VIEWS[st["i"]]
        if st["sub"] == 0:
            aim(gw, v); st["sub"] = 1; st["ticks"] = 0; return
        if st["sub"] == 1 and st["ticks"] >= (24 if studio else 150):  # first shot after moving the camera shows the old view: take a throw-away one
            st["task"] = unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, os.path.join(SHOT, "_prime.png"), find(gw, "SNAP_Cam")); st["sub"] = 2; st["ticks"] = 0; return
        if st["sub"] == 2 and st["ticks"] >= (24 if studio else 150):
            if studio and not st["task"].is_task_done(): return
            out = os.path.join(SHOT, v[0] + ".png")
            if os.path.isfile(out): os.remove(out)
            st["task"] = unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, out, find(gw, "SNAP_Cam")); st["sub"] = 3; st["ticks"] = 0; return
        if st["sub"] == 3 and st["ticks"] >= (8 if studio else 200):
            out = os.path.join(SHOT, v[0] + ".png")
            if studio and (not st["task"].is_task_done() or not os.path.isfile(out)): return
            L(f"shot {v[0]} exists {os.path.isfile(out)}")
            if os.path.isfile(out): st["files"].append(out)
            st["i"] += 1; st["sub"] = 0; st["ticks"] = 0
    except Exception:
        S.ok = False; L("EXC tick " + traceback.format_exc()); finish()


st["h"] = unreal.register_slate_post_tick_callback(tick)
