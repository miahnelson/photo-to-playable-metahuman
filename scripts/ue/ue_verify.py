"""UE 5.9 numeric play check. Plays <level> in the editor (PIE), lets the pawn settle, then runs it forward (+X) for a few seconds
and samples foot_l / foot_r / pelvis relative to the pawn every tick.
ok = the pawn travelled (> 500 cm), the locomotion AnimBP got a ground speed (mean > 100) and both feet step (height range > 25 cm; a character whose feet are pinned by the
Manny foot-IK Control Rig shows 6-10 cm, a working one 40-50 cm in the lab runs). The hair measurement (bounds centre of the Hair groom relative to the head bone) is only reported.
Run through run.py (env MHP_CONFIG, MHP_SCRIPTS). The editor quits itself at the end; a wall-clock watchdog ends a stuck run."""
import unreal, os, sys, time, traceback, math
sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C
import mhp_headscale
import mhp_motion as motion

cfg = C.load(); P = C.derive(cfg)
S = C.Stage("verify", P, unreal.log_warning)
L = S.L
les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
st = {"phase": "start", "rows": [], "idle": [], "hair": [], "t_wall": time.time()}
SETTLE, IDLE, RUN, SKIP = 4.0, 1.0, 5.0, 2.0  # game seconds
expected = motion.bones(P["body_motion"]) if P.get("body_motion") else {}
hand_scale = (P.get("body_motion") or {}).get("hand_scale")


def motion_sample(body):
    """Parent-space displacements exclude whole-body travel and rigid skeletal rotation."""
    result = {}
    for bone in expected:
        transform = body.get_socket_transform(bone, unreal.RelativeTransformSpace.RTS_PARENT_BONE_SPACE)
        v = transform.translation
        result[bone] = (v.x, v.y, v.z)
    return result


def body_of(pawn):
    for c in pawn.get_components_by_class(unreal.SkeletalMeshComponent):
        if c.get_name().startswith("Body"): return c


def rel(b, pawn, sock):
    p = b.get_socket_location(sock); q = pawn.get_actor_location(); return (p.x - q.x, p.y - q.y, p.z - q.z)


def finish(ok_msg=None):
    try: unreal.unregister_slate_post_tick_callback(st["h"])
    except Exception: pass
    if ok_msg: L(ok_msg)
    L("END"); S.finish()
    try: les.editor_request_end_play()
    except Exception: pass
    unreal.SystemLibrary.quit_editor()


def tick(dt):
    try:
        if time.time() - st["t_wall"] > 240:
            S.ok = False; finish("watchdog: no result after 240 s wall clock"); return
        gw = ues.get_game_world()
        if st["phase"] == "start":
            les.editor_request_begin_play(); st["phase"] = "wait"; return
        if gw is None: return
        gt = unreal.GameplayStatics.get_time_seconds(gw)
        pawn = unreal.GameplayStatics.get_player_pawn(gw, 0)
        if pawn is None: return
        b = body_of(pawn)
        if st["phase"] == "wait":
            ai = b.get_anim_instance(); L(f"pawn {pawn.get_class().get_name()} anim instance {ai.get_class().get_path_name() if ai else None}")
            bones = [str(b.get_bone_name(i)) for i in range(b.get_num_bones())]
            L(f"Body skeleton ({len(bones)} bones): {', '.join(bones)}")
            S.info["body_skeleton"] = motion.skeleton_summary(bones)
            if P["abp_headscale"]:
                st["face"] = next((c for c in pawn.get_components_by_class(unreal.SkeletalMeshComponent)
                                   if c.get_name().startswith("Face")), None)
                st["head_samples"] = []
            if P.get("surface_delta"):
                active = b.get_editor_property("skeletal_mesh_asset").get_path_name().split(".")[0]
                if active != S.info["surface_delta"]["asset"]:
                    raise RuntimeError("Pawn is using a different mesh from the verified LOD0 surface")
            if expected:
                missing = set(expected).difference(bones)
                if missing:
                    raise RuntimeError(f"Body motion bones missing: {sorted(missing)}")
                post = b.get_post_process_instance()
                if not post or post.get_class().get_path_name() != C.class_path(st["copies"]["ABP"]):
                    raise RuntimeError("Unexpected motion AnimBP. Run the playable stage with the same settings first.")
                st.update(springs=[], control=[])
            st["phase"] = "settle"; st["g0"] = gt; return
        if st["phase"] == "settle":
            if gt - st["g0"] > SETTLE: st["phase"] = "idle"; st["g0"] = gt
            return
        ai = b.get_anim_instance()
        try: gs = float(ai.get_editor_property("GroundSpeed"))
        except Exception: gs = -1.0
        row = (gt - st["g0"], rel(b, pawn, "foot_l"), rel(b, pawn, "foot_r"), rel(b, pawn, "pelvis"), math.hypot(pawn.get_velocity().x, pawn.get_velocity().y), gs)
        if st["phase"] == "idle":
            st["idle"].append(row)
            if gt - st["g0"] > IDLE: st["phase"] = "run"; st["g0"] = gt; st["p0"] = pawn.get_actor_location()
            return
        if st["phase"] == "run":
            pawn.add_movement_input(unreal.Vector(1, 0, 0), 1.0)
            if gt - st["g0"] > SKIP:  # skip the acceleration + blend
                st["rows"].append(row)
                if P["abp_headscale"]:
                    if not ai or ai.get_class().get_path_name() != C.class_path(P["abp_headscale"]):
                        raise RuntimeError("The gameplay character is not using the head scale AnimBP")
                    placement = cfg["play"]["hair_attach"] if P["custom_hair"] else None
                    st["head_samples"].append(mhp_headscale.sample(pawn, b, st["face"], placement))
                if hand_scale is not None:
                    sample = {}
                    for hand in ("hand_l", "hand_r"):
                        vector = b.get_socket_transform(hand, unreal.RelativeTransformSpace.RTS_PARENT_BONE_SPACE).scale3d
                        sample[hand] = (vector.x, vector.y, vector.z)
                    st.setdefault("hand_scales", []).append(sample)
                try:  # hair measurement is info only: a failure here must not fail the check
                    for c in pawn.get_components_by_class(unreal.GroomComponent):
                        if c.get_name().startswith("Hair"):
                            org, ext, rad = unreal.SystemLibrary.get_component_bounds(c); hp = b.get_socket_location("head")
                            if "hair_attach" not in st:
                                par = c.get_attach_parent()
                                st["hair_attach"] = f"{par.get_name() if par else None}:{c.get_attach_socket_name()}"
                            pl = pawn.get_actor_location()
                            st["hair"].append((org.x - hp.x, org.y - hp.y, org.z - hp.z, rad, hp.x - pl.x, hp.y - pl.y, hp.z - pl.z))
                            break
                except Exception as e:
                    st["hair_err"] = str(e)[:120]
            if gt - st["g0"] > RUN:
                p1 = pawn.get_actor_location(); p0 = st["p0"]
                st["moved"] = math.hypot(p1.x - p0.x, p1.y - p0.y); st["phase"] = "end"
                if P["abp_headscale"]:
                    check = mhp_headscale.report(st["head_samples"], P["head_scale"])
                    S.info["head_scale"] = check
                    L(f"Live gameplay head scale {check}")
                    if not check["matched"]:
                        raise RuntimeError("The running body, face or groom does not retain the requested head scale")
                if expected:
                    S.info["run_body_lod"] = b.get_predicted_lod_level()
                    if hand_scale is not None:
                        S.info["hand_scale"] = motion.hand_scale_report(st["hand_scales"], hand_scale)
                        L(f"Live wrist scale {S.info['hand_scale']}")
                    # The stock body removes several corrective helpers at lower LODs.
                    # Force only the transient test pawn to the detail level whose weights we checked.
                    for sync in pawn.get_components_by_class(unreal.LODSyncComponent):
                        sync.set_editor_property("min_lod", 0)
                        sync.set_editor_property("forced_lod", 0)
                    b.set_forced_lod(1)
                    # Hold an identical pose for A/B testing. Authored locomotion and pose
                    # correctives otherwise mask small translations of the target bones.
                    idle = unreal.load_asset(P["anim_pkg"] + "/MM_Idle_MH")
                    if not idle:
                        raise RuntimeError("Missing retargeted idle for body motion test")
                    b.play_animation(idle, False)
                    b.set_position(0., False)
                    b.stop()
                    pos = b.get_editor_property("relative_location")
                    st.update(phase="springs", g0=gt, origin=unreal.Vector(pos.x, pos.y, pos.z))
            return
        if st["phase"] in ("springs", "control"):
            elapsed = gt - st["g0"]
            b.set_relative_location(st["origin"] + unreal.Vector(0, 0, 3*math.sin(6*math.pi*elapsed)), False, False)
            if elapsed > 1.0:
                post = b.get_post_process_instance()
                desired = st["copies"]["ABP"] if st["phase"] == "springs" else st["source_post"]
                if not post or post.get_class().get_path_name() != C.class_path(desired):
                    raise RuntimeError(f"Incorrect post-process instance for {st['phase']}")
                st[st["phase"]].append(motion_sample(b))
            if elapsed > 3.0:
                b.set_relative_location(st["origin"], False, False)
                if st["phase"] == "springs":
                    original = unreal.load_class(None, C.class_path(st["source_post"]))
                    if not original:
                        raise RuntimeError("Missing control AnimBP")
                    b.set_override_post_process_anim_bp(original, True)
                    st.update(phase="control", g0=gt)
                    return
                S.info["body_motion"] = motion.compare(st["springs"], st["control"], expected)
                S.info["probe_body_lod"] = b.get_predicted_lod_level()
                L(f"Parent-space RMS, cm: {S.info['body_motion']}")
                st["phase"] = "end"
            return
        if st["phase"] == "end":
            r = st["rows"]
            if not r: S.ok = False; finish("no samples"); return

            def rng(i, j): v = [x[i][j] for x in r]; return max(v) - min(v)
            zl, zr = rng(1, 2), rng(2, 2)
            gsm = sum(x[5] for x in r) / len(r); spd = sum(x[4] for x in r) / len(r)
            L(f"RUN n={len(r)} speed mean {spd:.0f} groundspeed mean {gsm:.0f} moved {st['moved']:.0f} cm")
            L(f"foot_l.z range {zl:.1f}  foot_r.z range {zr:.1f}   (idle: {len(st['idle'])} samples)")
            S.info.update(moved_cm=round(st["moved"]), speed_mean=round(spd), groundspeed_mean=round(gsm), foot_l_z_range=round(zl, 1), foot_r_z_range=round(zr, 1))
            h = st["hair"]
            if h:
                def sd(k): m = sum(x[k] for x in h) / len(h); return (sum((x[k] - m) ** 2 for x in h) / len(h)) ** 0.5
                S.info.update(hair_bounds_offset_std_cm=[round(sd(0), 1), round(sd(1), 1), round(sd(2), 1)], head_bone_offset_std_cm=[round(sd(4), 1), round(sd(5), 1), round(sd(6), 1)], hair_bounds_radius_cm=round(h[0][3], 1), hair_attach=st.get("hair_attach"))
                L(f"hair bounds centre relative to head bone: std x/y/z {sd(0):.1f}/{sd(1):.1f}/{sd(2):.1f} cm; head bone relative to pawn: std {sd(4):.1f}/{sd(5):.1f}/{sd(6):.1f} cm (a hair rigid to the capsule would show the second number; info only), radius {h[0][3]:.1f}")
            else:
                L("no Hair groom component found on the pawn")
            S.ok = st["moved"] > 500 and gsm > 100 and zl > 25 and zr > 25
            if P.get("surface_delta") and S.info.get("run_body_lod") != 0:
                raise RuntimeError("Surface-corrected character did not run at LOD0")
            if hand_scale is not None and not S.info["hand_scale"]["matched"]:
                raise RuntimeError("Live wrist scale did not match the configured hand scale")
            if not S.ok: L("play check failed: moved > 500, groundspeed mean > 100 and both foot z ranges > 25 are required")
            if expected and not S.info["body_motion"]["detected"]:
                S.ok = False
                L("Spring effect inconclusive. Inspect helper weights, corrective pose drivers and LODs.")
            finish()
    except Exception:
        S.ok = False; L("EXC " + traceback.format_exc()); finish()


try:
    if expected:
        import mhp_motion_graph
        st["source_post"], st["copies"] = mhp_motion_graph.plan(cfg, P)
    if P.get("surface_delta"):
        import mhp_suit, mhp_surface
        rig = unreal.load_asset(mhp_suit.paths_for(cfg, P)[0])
        body = unreal.load_asset(st["copies"]["SKM"])
        S.info["surface_delta"] = mhp_surface.apply(P, rig, body, L)
    L(f"load {les.load_level(P['level'])}")
    st["h"] = unreal.register_slate_post_tick_callback(tick)
except Exception:
    S.ok = False; L("EXC " + traceback.format_exc()); L("END"); S.finish(); unreal.SystemLibrary.quit_editor()
