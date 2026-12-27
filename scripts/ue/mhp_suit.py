"""Bake a fitted, opaque measuring suit into a local MetaHuman body copy."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


NAVY_BGR = (76, 46, 39)


def skin_gain(value):
    """Return linear-light RGB multipliers, shared by Unreal and the texture baker."""
    if value is None:
        return (1., 1., 1.)
    if (not isinstance(value, (list, tuple)) or len(value) != 3 or
            any(type(x) not in (int, float) or not 0 < x <= 8 for x in value)):
        raise ValueError("play.skin_gain_rgb requires three numbers greater than zero and at most 8")
    return tuple(float(x) for x in value)


def hand_color(ue, mat, skin_sample, gain):
    """Apply gain only to the skin input before mixing in the opaque suit."""
    if gain == (1., 1., 1.):
        return skin_sample
    mel = ue.MaterialEditingLibrary
    multiplier = mel.create_material_expression(mat, ue.MaterialExpressionConstant3Vector, -745, -395)
    multiplier.set_editor_property("constant", ue.LinearColor(*gain, 1.))
    product = mel.create_material_expression(mat, ue.MaterialExpressionMultiply, -445, -160)
    if not (mel.connect_material_expressions(skin_sample, "", product, "A") and
            mel.connect_material_expressions(multiplier, "", product, "B")):
        raise RuntimeError("Cannot connect the exposed hand color adjustment")
    return product


def bake(raw, target, size=2048):
    """Rasterize rest-space coordinates into UV0. Runs outside the UE Python environment."""
    import cv2
    import numpy as np

    data = np.fromfile(raw, dtype="<f4").reshape(-1, 3, 6)
    if not len(data) or not np.isfinite(data).all():
        raise ValueError("Missing or nonfinite suit geometry")
    coords = data[:, :, :2]
    # Exported vertical tile offsets and small UV overshoots are valid on UE's
    # repeating sampler. Wrap whole triangles to avoid smearing at chart edges.
    tile = np.floor(coords.mean(axis=1, keepdims=True))
    print("UV0 limits", coords.min(axis=(0,1)), coords.max(axis=(0,1)), flush=True)
    uv = (coords - tile)*size - .5
    ids = np.full((size, size), -1, np.int32)
    for i, tri in enumerate(np.rint(uv*16).astype(np.int32)):
        cv2.fillConvexPoly(ids, tri, i, shift=4)
    rows, cols = np.nonzero(ids >= 0)
    height = np.ptp(data[:, :, 4])
    if height < 60:
        raise ValueError("Expected a complete adult-scale body in centimeters")
    base = data[:, :, 4].min()
    # Place small registration studs on the nearest front and rear surface.
    # Positions are design details, independent of the body fit measurements.
    shell = data[:, :, 2:5].reshape(-1, 3).copy()
    shell[:, 0] = abs(shell[:, 0])
    shell[:, 2] -= base
    shell /= height
    studs = []
    for tx, tz in ((.088, .08), (.083, .36), (.078, .645), (.117, .968),
                   (.177, .84), (.246, .755)):
        dist = (shell[:, 0]-tx)**2 + (shell[:, 2]-tz)**2
        nearby = shell[dist < .022**2]
        if not len(nearby):
            continue
        for facing in (1, -1):
            score = ((nearby[:, 0]-tx)**2 + (nearby[:, 2]-tz)**2) - .004*facing*nearby[:, 1]
            studs.append(nearby[score.argmin()])
    # BGRA. Alpha selects the suit, so out-of-chart UVs are always opaque navy.
    result = np.full((size, size, 4), [*NAVY_BGR, 255], np.uint8)
    # Smooth the change in direction over the waist. Continue the shoulder
    # line into the collar, using the same .58 slope as the head UV chart.
    levels = np.linspace(0., 1., 1001)
    line = np.interp(levels, [0., .35, .55, .67, .8, .895, 1.],
                     [.102, .088, .096, .09, .055, .09, .046])
    line = cv2.GaussianBlur(line[:, None], (1, 121), 18.)[:, 0]
    blend = np.clip((levels-.875)/.065, 0., 1.)
    line += blend*blend*(3-2*blend)*(.0304+.58*(1.024-levels)-line)
    hands = 0
    for start in range(0, len(rows), 100000):
        r, c = rows[start:start+100000], cols[start:start+100000]
        k = ids[r, c]
        a, b, d = uv[k].transpose(1, 0, 2)
        p = np.column_stack((c, r)) - a
        ab, ad = b-a, d-a

        def cross(x, y):
            return x[:, 0]*y[:, 1] - x[:, 1]*y[:, 0]

        divisor = cross(ab, ad)
        divisor[abs(divisor) < 1e-6] = 1.
        u, v = cross(p, ad)/divisor, cross(ab, p)/divisor
        w = np.maximum(np.column_stack((1-u-v, u, v)), 0.)
        w /= w.sum(axis=1)[:, None]
        x, y, z, hand = np.einsum("ni,nij->nj", w, data[k, :, 2:]).T
        x, z = abs(x)/height, (z-base)/height
        # A cuff blends from wrist to exposed hand only on the outer arm.
        cuff = (x > .15) & (z > .32) & (z < .85)
        skin = cuff & (hand > .46)
        hands += skin.sum()
        seam = np.interp(z, levels, line)
        trim = (abs(x-seam) < .0018) & (z > .035)
        zipper = (x < .002) & (z > .69) & (y > -height*.035)
        edge = (cuff & (hand > .15)) | (z > .985) | (abs(z-.055) < .005)
        weave = (1.5*np.sin(c*2.6)*np.cos(r*2.6)+2.*np.cos(55*x+3*z))[:, None]
        rgb = np.clip(NAVY_BGR + weave, 0, 255).astype(np.uint8)
        rgb[edge] = [61, 37, 31]
        rgb[trim] = [155, 118, 80]
        rgb[zipper] = [30, 19, 16]
        for sx, sy, sz in studs:
            radius = ((x-sx)**2 + (z-sz)**2 + (y/height-sy)**2) / .007**2
            mask = radius < 1
            rgb[mask] = np.clip(240 - 96*radius[mask, None] + [7, 3, 0], 0, 255)
        result[r, c, :3] = rgb
        result[r, c, 3] = np.where(skin, 0, 255)
    if hands < 10 or hands > len(rows)*.28:
        raise ValueError("Cannot isolate the hands in UV0")
    # Pad UV islands so mip filtering samples their own boundary colors.
    valid = (ids >= 0).astype(np.uint8)
    for _ in range(6):
        grown = cv2.dilate(valid, None)
        border = grown > valid
        result[border] = cv2.dilate(result*valid[:, :, None], None)[border]
        valid = grown
    Path(target).write_bytes(cv2.imencode(".png", result)[1].tobytes())


def paths_for(cfg, paths):
    source = paths["rig_pkg"] + "/" + paths["char_name"] + "_Body"
    content = Path(cfg["paths"]["ue_project"]).parent/"Content"
    digest = hashlib.sha256(b"navy-v4-inspection")
    gain = skin_gain(cfg.get("play", {}).get("skin_gain_rgb"))
    if gain != (1., 1., 1.):
        digest.update(repr(gain).encode("ascii"))
    for asset in (source, paths["body_mesh"]):
        item = content/(asset[len("/Game/"):]+".uasset")
        digest.update(str((item.stat().st_size, item.stat().st_mtime_ns)).encode())
    suffix = digest.hexdigest()[:10]
    return source, {k: f"{paths['play_pkg']}/{k}_Suit_{suffix}" for k in ("M", "T", "SKM")}


def export_uv(mesh, raw):
    import struct
    import unreal
    reader = unreal.SkinWeightModifier()
    if not reader.set_skeletal_mesh(mesh):
        raise RuntimeError("Cannot read rig weights")
    positions, _ = unreal.MetaHumanCharacterEditorSubsystem.get_mesh_data_for_conforming(mesh)
    if len(positions) != reader.get_num_vertices():
        raise RuntimeError("Unaligned body skin and LOD0 geometry")

    def key(v):
        return (round(v.x, 3), round(v.y, 3), round(v.z, 3))

    hand = {}
    for i, pos in enumerate(positions):
        hand[key(pos)] = sum(w for name, w in reader.get_vertex_weights(i).items()
                             if str(name).startswith(("hand_", "wrist_", "index_", "middle_", "ring_", "pinky_", "thumb_")))
    mesh_copy = unreal.DynamicMesh()
    unreal.GeometryScript_AssetUtils.copy_mesh_from_skeletal_mesh(
        mesh, mesh_copy, unreal.GeometryScriptCopyMeshFromAssetOptions(), unreal.GeometryScriptMeshReadLOD())
    query = unreal.GeometryScript_MeshQueries
    triangle_uvs = getattr(query, "get_triangle_uvs", None) or query.get_triangle_u_vs
    with raw.open("wb") as out:
        for i in range(mesh_copy.get_triangle_count()):
            ok, *tri = query.get_triangle_positions(mesh_copy, i)
            a, b, c, valid = triangle_uvs(mesh_copy, 0, i)
            if not ok or not valid:
                raise RuntimeError(f"Missing triangle or UV0 at {i}")
            for pos, uv in zip(tri, (a, b, c)):
                out.write(struct.pack("<6f", uv.x, uv.y, pos.x, pos.y, pos.z, hand.get(key(pos), 0.)))


def material(cfg, paths, mesh, outputs, log):
    import unreal
    lib = unreal.EditorAssetLibrary
    mel = unreal.MaterialEditingLibrary
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    if lib.does_asset_exist(outputs["M"]):
        return unreal.load_asset(outputs["M"])
    tex_path = paths["body_mesh"].rsplit("/", 1)[0] + "/Baked/T_Body_BC_VT"
    skin = unreal.load_asset(tex_path)
    if not skin:
        raise RuntimeError(f"Missing assembled body color for the hands: {tex_path}")
    with tempfile.TemporaryDirectory(dir=paths["work"]) as folder:
        raw = Path(folder)/"suit.bin"
        png = Path(folder)/(outputs["T"].split("/")[-1]+".png")
        export_uv(mesh, raw)
        env = os.environ.copy()
        env.pop("PYTHONHOME", None)
        result = subprocess.run([os.environ["MHP_HOST_PYTHON"], __file__, str(raw), str(png)],
                                capture_output=True, timeout=80, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace")[-1200:])
        log(result.stdout.decode(errors="replace").strip())
        task = unreal.AssetImportTask()
        task.filename = str(png)
        task.destination_path = paths["play_pkg"]
        task.automated = task.replace_existing = task.save = True
        tools.import_asset_tasks([task])
        fabric = unreal.load_asset(outputs["T"])
        if not fabric:
            raise RuntimeError("Cannot import fabric texture")
    mat = tools.create_asset(outputs["M"].split("/")[-1], paths["play_pkg"], unreal.Material, unreal.MaterialFactoryNew())
    mel.set_material_usage(mat, unreal.MaterialUsage.MATUSAGE_SKELETAL_MESH)
    mix = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -260, 0)
    for tex, channel, row in ((skin, "A", -150), (fabric, "B", 180)):
        node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -630, row)
        node.set_editor_property("texture", tex)
        mode = "SAMPLERTYPE_"
        if tex.get_editor_property("virtual_texture_streaming"):
            mode += "VIRTUAL_"
        if not tex.get_editor_property("srgb"):
            mode += "LINEAR_"
        node.set_editor_property("sampler_type", getattr(unreal.MaterialSamplerType, mode + "COLOR"))
        color = node
        if channel == "A":
            gain = skin_gain(cfg["play"].get("skin_gain_rgb"))
            color = hand_color(unreal, mat, node, gain)
            log(f"Hand skin linear RGB gain {gain}")
        if channel == "B":
            # A runtime-only parameter replaces the fabric with middle gray.
            # Use the original texture alpha for the hands in either mode.
            gray = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -430, 180)
            gray.set_editor_property("const_b", .18)
            knob = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -680, 450)
            knob.set_editor_property("parameter_name", "InspectionGray")
            knob.set_editor_property("default_value", 1. if cfg["play"].get("suit_color")=="gray" else 0.)
            if not (mel.connect_material_expressions(node, "", gray, "A") and
                    mel.connect_material_expressions(knob, "", gray, "Alpha")):
                raise RuntimeError("Cannot connect inspection color")
            color = gray
        if not mel.connect_material_expressions(color, "", mix, channel):
            raise RuntimeError("Cannot connect fabric color")
    if not mel.connect_material_expressions(node, "A", mix, "Alpha"):
        raise RuntimeError("Cannot connect cuff mask")
    if not mel.connect_material_property(mix, "", unreal.MaterialProperty.MP_BASE_COLOR):
        raise RuntimeError("Cannot connect suit output")
    # The fabric alpha doubles as the cuff mask for surface finish. Preserve
    # the highlights on the hands while softening those on the navy textile.
    for prop, hand, suit, y in ((unreal.MaterialProperty.MP_ROUGHNESS, .58, .84, 340),
                                (unreal.MaterialProperty.MP_SPECULAR, .35, .20, 550)):
        finish = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -260, y)
        finish.set_editor_property("const_a", hand)
        finish.set_editor_property("const_b", suit)
        if not (mel.connect_material_expressions(node, "A", finish, "Alpha") and
                mel.connect_material_property(finish, "", prop)):
            raise RuntimeError(f"Cannot connect suit finish {prop}")
    errors = mel.recompile_material(mat)
    if errors or not lib.save_loaded_asset(mat):
        raise RuntimeError(f"Suit material compile failed: {errors}")
    log(f"Compiled opaque suit {outputs['M']}")
    return mat


def build(cfg, paths, log):
    import unreal
    lib = unreal.EditorAssetLibrary
    source, outputs = paths_for(cfg, paths)
    rig, assembled = unreal.load_asset(source), unreal.load_asset(paths["body_mesh"])
    if not rig or not assembled:
        raise RuntimeError("Suit needs both the full rig and assembled body")
    reader = unreal.SkinWeightModifier()
    counts, names = [], []
    for mesh in (rig, assembled):
        if not reader.set_skeletal_mesh(mesh):
            raise RuntimeError("Cannot inspect body skeleton")
        counts.append(reader.get_num_vertices())
        names.append(list(reader.get_all_bone_names()))
    log(f"Full rig and assembled body LOD0 vertices {counts}, bone counts {list(map(len, names))}")
    if set(names[0]) != set(names[1]) or counts[0] < counts[1]:
        raise RuntimeError("Full body and assembled skeleton differ. Retaining original outfit.")
    mat = material(cfg, paths, rig, outputs, log)
    if not mat:
        raise RuntimeError("Suit material missing")
    target = outputs["SKM"]
    existing = lib.does_asset_exist(target)
    mesh = unreal.load_asset(target) if existing else lib.duplicate_asset(source, target)
    if not mesh or mesh.get_path_name().split(".")[0] != target:
        raise RuntimeError("Cannot create suit body copy")
    report = dict(assets=outputs, full_vertices=counts[0], assembled_vertices=counts[1])
    if cfg["play"].get("skin_gain_rgb") is not None:
        report["skin_gain_rgb"] = list(skin_gain(cfg["play"]["skin_gain_rgb"]))
    if paths.get("surface_delta"):
        import mhp_surface
        report["surface_delta"] = mhp_surface.apply(paths, rig, mesh, log, write=not existing)
    for attr in ("skeleton", "post_process_anim_blueprint", "physics_asset"):
        value = assembled.get_editor_property(attr)
        if value and value != mesh.get_editor_property(attr):
            if attr == "skeleton":
                mesh.skeleton = value  # VisibleAnywhere in the editor, with a Blueprint setter.
            else:
                mesh.set_editor_property(attr, value)
    slots = list(mesh.get_editor_property("materials"))
    if not slots:
        raise RuntimeError("Missing suit material slots")
    for slot in slots:
        slot.set_editor_property("material_interface", mat)
    mesh.set_editor_property("materials", slots)
    if not lib.save_loaded_asset(mesh, only_if_is_dirty=False):
        raise RuntimeError("Cannot save suited body")
    return mesh, mat, report


if __name__ == "__main__":
    bake(Path(sys.argv[1]), Path(sys.argv[2]))
