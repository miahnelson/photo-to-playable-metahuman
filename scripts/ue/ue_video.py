"""Capture an in-place jog on the assembled character. The editor level stays unsaved."""
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

import unreal

sys.path.insert(0, os.environ["MHP_SCRIPTS"])
import mhp_common as C
import mhp_headscale


cfg = C.load()
P = C.derive(cfg)
S = C.Stage("video", P, unreal.log_warning)
sc = cfg.get("snapshot", {})
video = cfg["review_video"]
out = Path(video["folder"])
count = video["frames"]
les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
st = dict(phase="start", frame=-1, ticks=0, start=time.monotonic(), poses=[])


def setup():
    if not les.load_level(P["level"]):
        raise RuntimeError("Run the playable stage first. Missing " + P["level"])
    world = ues.get_editor_world()
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    starts = unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)
    origin = starts[0].get_actor_location() if starts else unreal.Vector(0, 0, 100)
    bp = unreal.load_asset(P["playable_bp"])
    char = actors.spawn_actor_from_object(bp, origin, unreal.Rotator(0, 0, 0))
    char.set_actor_label("ReviewJogger")
    if P["abp_headscale"]:
        # Compile the review-only graph before starting simulation. It begins
        # with the actual playable mesh's correctives, wrist sizing and springs.
        body = next(c for c in char.get_components_by_class(unreal.SkeletalMeshComponent)
                    if c.get_name().startswith("Body"))
        info = mhp_headscale.jog_override(cfg, P, body)
        st["review_post"] = unreal.load_class(None, C.class_path(info["asset"]))
        if not st["review_post"]:
            raise RuntimeError("Cannot load the head-scaled jog review graph")
        S.info["head_post_process"] = info
        S.L(f"Jog review head graph {info}")
    cam = actors.spawn_actor_from_class(unreal.CineCameraActor, unreal.Vector(300, 0, 150))
    cam.set_actor_label("ReviewCamera")
    fill = actors.spawn_actor_from_class(unreal.PointLight, unreal.Vector(300, 0, 150))
    fill.set_actor_label("ReviewFill")
    for sun in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.DirectionalLight):
        rot = unreal.Rotator(roll=0, pitch=float(sc.get("sun_pitch", -35)), yaw=float(sc.get("sun_yaw", 205)))
        sun.set_actor_rotation(rot, False)
    light = fill.get_component_by_class(unreal.PointLightComponent)
    light.set_mobility(unreal.ComponentMobility.MOVABLE)
    light.set_editor_property("intensity", float(sc.get("fill_intensity", 6.)))
    light.set_editor_property("attenuation_radius", 1500.)
    cc = cam.get_cine_camera_component()
    cc.set_editor_property("current_focal_length", float(sc.get("focal_length_mm", 60)))
    focus = cc.get_editor_property("focus_settings")
    focus.set_editor_property("focus_method", unreal.CameraFocusMethod.DISABLE)
    cc.set_editor_property("focus_settings", focus)
    cc.set_editor_property("current_aperture", 16.)
    pp = cc.get_editor_property("post_process_settings")
    pp.set_editor_property("override_auto_exposure_bias", True)
    pp.set_editor_property("auto_exposure_bias", float(sc.get("exposure_bias", 0.)))
    cc.set_editor_property("post_process_settings", pp)
    cc.set_editor_property("post_process_blend_weight", 1.)


def prepare(world):
    for cmd in ("r.TextureStreaming 0", "r.ForceLOD 0", "r.MotionBlurQuality 0"):
        unreal.SystemLibrary.execute_console_command(world, cmd)
    by_label = {a.get_actor_label(): a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor)}
    st["cam"], st["fill"] = by_label["ReviewCamera"], by_label["ReviewFill"]
    st["actor"] = by_label["ReviewJogger"]
    meshes = st["actor"].get_components_by_class(unreal.SkeletalMeshComponent)
    st["body"] = body = next(mesh for mesh in meshes if mesh.get_name().startswith("Body"))
    # High-res screenshots can pause the simulation in SIE. A native
    # leader shares the freshly sought transform buffer even between ticks.
    # This is the temporary, neutral-expression jog actor only.
    st["face"] = next(mesh for mesh in meshes if mesh.get_name().startswith("Face"))
    st["face"].set_leader_pose_component(body, True, False)
    st["check_seam"] = True
    if "review_post" in st:
        st["head_samples"] = []
    # Lock the center while standing. Tracking animated bounds would shift the floor on each step.
    center, ext, _ = unreal.SystemLibrary.get_component_bounds(body)
    cc = st["cam"].get_cine_camera_component()
    sensor = cc.get_editor_property("filmback").get_editor_property("sensor_height")
    st["distance"] = 2*ext.z*1.22*cc.get_editor_property("current_focal_length")/sensor
    st["center"] = center
    path = P["anim_pkg"] + "/MF_Unarmed_Jog_Fwd_MH"
    st["anim"] = unreal.load_asset(path)
    duration = st["anim"].get_play_length()
    cycles = max(1, round(count/(video["fps"]*duration)))
    st.update(cycles=cycles, duration=duration)
    S.info.update(animation=path, duration=duration, cycles=cycles, folder=out.as_posix(), frames=count)
    S.L(f"Jog length {duration:.3f}s, {cycles} cycles over {count} frames. Camera distance {st['distance']:.1f} cm")


def pose(i):
    phase = max(0, i)/count
    seconds = (phase*st["cycles"] % 1.)*st["duration"]
    body = next(mesh for mesh in st["actor"].get_components_by_class(unreal.SkeletalMeshComponent)
                if mesh.get_name().startswith("Body"))
    st["body"] = body
    if i < 0:
        # UE 5.9 reinitializes the active animation instance when this
        # override is set. Bind the single-node jog only after that reset.
        if "review_post" in st:
            body.set_override_post_process_anim_bp(st["review_post"], True)
        body.play_animation(st["anim"], False)
        body.stop()
    # SetPosition seeks the existing single-node proxy. OverrideAnimationData
    # also runs TickAnimation(0) and RefreshBoneTransforms immediately in UE 5.9.
    # Pair the calls because reusing the same animation mode skips initialization.
    body.set_position(seconds, False)
    body.override_animation_data(st["anim"], False, False, seconds, 1.)
    if "review_post" in st and abs(body.get_position()-seconds) > .001:
        raise RuntimeError(f"Jog seek failed at frame {i}: wanted {seconds:.4f}s, got {body.get_position():.4f}s")
    if P["custom_hair"]:
        import mhp_groom
        mhp_groom.attach(st["actor"], body, cfg["play"]["hair_attach"], S.L)
    if i < 4:
        now = unreal.GameplayStatics.get_time_seconds(ues.get_game_world())
        S.L(f"Frame {i} game {now:.3f}, seek {body.get_position():.3f}, "
            f"immediate foot Z {body.get_socket_location('foot_l').z:.2f}")
    # Return to the initial view with zero angular speed at either end.
    yaw = 45*(1-math.cos(phase*2*math.pi))
    angle = math.radians(yaw)
    target, distance = st["center"], st["distance"]
    pos = target + unreal.Vector(distance*math.cos(angle), distance*math.sin(angle), 0)
    st["cam"].set_actor_location_and_rotation(pos, unreal.MathLibrary.find_look_at_rotation(pos, target), False, False)
    st["fill"].set_actor_location(pos + unreal.Vector(0, 0, 40), False, False)
    st["file"] = out/("_prime.png" if i < 0 else f"frame_{i:04}.png")
    st.update(phase="settle", ticks=0, seconds=seconds, yaw=yaw)


def finish(ok):
    if st.get("handle") is not None:
        unreal.unregister_slate_post_tick_callback(st["handle"])
    S.ok = ok
    S.info["captured"] = len(st["poses"])
    S.finish()
    try:
        les.editor_request_end_play()
    finally:
        unreal.SystemLibrary.quit_editor()


def tick(dt):
    try:
        elapsed = time.monotonic()-st["start"]
        if elapsed > 900:
            raise TimeoutError("Capture exceeded 900 seconds")
        if st["phase"] == "start":
            les.editor_play_simulate()
            st["phase"] = "warm"
            return
        world = ues.get_game_world()
        if world is None:
            return
        st["ticks"] += 1
        if st["phase"] == "warm":
            if st["ticks"] < 90 or elapsed < 5:
                return
            prepare(world)
            pose(-1)
        elif st["phase"] == "settle":
            if st["ticks"] < (90 if st["frame"] < 0 else 12):
                return
            if st.get("check_seam"):
                for bone in ("head","neck_01","spine_04"):
                    a,b = [st[k].get_socket_location(bone) for k in ("body","face")]
                    error = math.dist((a.x,a.y,a.z),(b.x,b.y,b.z))
                    S.info["max_joint_gap_cm"] = max(error,S.info.get("max_joint_gap_cm",0.))
                    if error>.1:
                        raise RuntimeError(f"Frame {st['frame']} disconnected {bone}, gap {error:.3f} cm")
            if st["frame"] >= 0 and "review_post" in st:
                post = st["body"].get_post_process_instance()
                if not post or post.get_class().get_path_name() != st["review_post"].get_path_name():
                    raise RuntimeError("Jog review lost the head scale post-process graph")
                placement = cfg["play"]["hair_attach"] if P["custom_hair"] else None
                sample = mhp_headscale.sample(st["actor"], st["body"], st["face"], placement)
                st["head_samples"].append(sample)
                check = mhp_headscale.report(st["head_samples"], P["head_scale"])
                S.info["head_scale"] = check
                if not check["matched"]:
                    raise RuntimeError(f"Jog review head scale mismatch {check}")
            st["task"] = unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, st["file"].as_posix(), st["cam"])
            st.update(phase="capture", ticks=0, deadline=time.monotonic()+45)
        elif st["phase"] == "capture":
            path = st["file"]
            if time.monotonic() > st["deadline"]:
                raise TimeoutError(f"Screenshot did not complete: {path}")
            if st["ticks"] < 3 or not path.is_file() or not st["task"].is_task_done():
                return
            if path.stat().st_size < 20000:
                raise RuntimeError(f"Missing detail in {path.name}")
            if st["frame"] >= 0:
                foot = st["body"].get_socket_location("foot_l")
                st["poses"].append(dict(frame=st["frame"], seconds=st["seconds"], yaw=st["yaw"],
                                        foot_l=[foot.x, foot.y, foot.z]))
                if st["frame"] % 8 == 0:
                    S.L(f"{path.name} captured at {elapsed:.1f}s, seek {st['seconds']:.2f} "
                        f"evaluated {st['body'].get_position():.3f}, foot Z {foot.z:.2f}")
            st["frame"] += 1
            if st["frame"] == count:
                (out/"poses.json").write_text(json.dumps(st["poses"], indent=1), encoding="utf-8")
                heights = [p["foot_l"][2] for p in st["poses"]]
                S.info["foot_travel_z_cm"] = max(heights)-min(heights)
                if S.info["foot_travel_z_cm"] < 3:
                    raise RuntimeError("Left foot stayed still during the jog")
                finish(True)
                return
            pose(st["frame"])
    except Exception:
        S.L(traceback.format_exc())
        finish(False)


try:
    setup()
    st["handle"] = unreal.register_slate_post_tick_callback(tick)
except Exception:
    S.L(traceback.format_exc())
    finish(False)
