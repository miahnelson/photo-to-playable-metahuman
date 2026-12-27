"""Export source LOD0 topology and apply bind-space offsets on a separate copy."""
import hashlib
from itertools import product
import json
import math
from pathlib import Path


def export_surface(path, work):
    """Export LOD0 topology in UE centimeters for external geometric verification."""
    import unreal
    mesh = unreal.load_asset(path)
    if not mesh:
        raise ValueError(f"Body mesh missing: {path}")
    vertices, indices = unreal.MetaHumanCharacterEditorSubsystem.get_mesh_data_for_conforming(mesh)
    if not vertices or not indices:
        raise ValueError("Empty LOD0 mesh")
    with open(work + "/body_surface.json", "w", encoding="utf-8") as output:
        json.dump(dict(asset=path, vertices=[[v.x, v.y, v.z] for v in vertices], triangles=list(indices)), output)
    return len(vertices)


def _point(row):
    if (not isinstance(row, (tuple, list)) or len(row) != 3 or
            any(type(v) not in (float, int) or not math.isfinite(v) for v in row)):
        raise ValueError("Expected a finite XYZ triple in centimeters")
    return tuple(row)


def _cell(p):
    return tuple(math.floor(v*100) for v in p)


def transfer(positions, data):
    """Reconcile UV-split GLB vertices against unsplit mesh description vertices."""
    points, offsets = data.get("vertices"), data.get("delta")
    if not points or not offsets or len(points) != len(offsets):
        raise ValueError("surface_delta needs equally sized, nonempty vertices and delta arrays")
    seams = {}
    for p, d in zip(points, offsets):
        seams.setdefault(_point(p), []).append(_point(d))
    cells = {}
    for p, vectors in seams.items():
        delta = tuple(sum(values)/len(vectors) for values in zip(*vectors))
        cells.setdefault(_cell(p), []).append((p, delta))
    used = set()
    result = []
    distance = peak = moved = 0
    for raw in positions:
        v = _point(raw)
        x, y, z = _cell(v)
        nearby = (entry for i, j, k in product((-1, 0, 1), repeat=3)
                  for entry in cells.get((x+i, y+j, z+k), ()))
        match = min(nearby, key=lambda pair: math.dist(v, pair[0]), default=None)
        if match is None or math.dist(v, match[0]) >= .01:
            raise ValueError(f"No displacement within .01 cm at LOD0 vertex {len(result)} {v}")
        p, delta = match
        used.add(p)
        distance = max(distance, math.dist(v, p))
        length = math.hypot(*delta)
        peak = max(peak, length)
        moved += int(length > .0001)
        result.append(tuple(a+b for a, b in zip(v, delta)))
    if len(used) != len(seams):
        raise ValueError(f"Wrong LOD0 body, {len(seams)-len(used)} unmatched GLB positions")
    return result, dict(vertices=len(result), seam_duplicates=len(points)-len(seams), moved=moved,
                        max_displacement_cm=round(peak, 6), max_match_error_cm=round(distance, 7))


def _read(asset):
    import unreal
    dynamic = unreal.DynamicMesh()
    result = unreal.GeometryScript_AssetUtils.copy_mesh_from_skeletal_mesh(
        asset, dynamic, unreal.GeometryScriptCopyMeshFromAssetOptions(), unreal.GeometryScriptMeshReadLOD())
    if "FAILURE" in str(result).upper():
        raise RuntimeError("Cannot read LOD0 skeletal mesh")
    _, vectors, gaps = unreal.GeometryScript_MeshQueries.get_all_vertex_positions(dynamic, False)
    if gaps:
        raise RuntimeError("Expected contiguous LOD0 vertex IDs")
    rows = unreal.GeometryScript_List.convert_vector_list_to_array(vectors)
    return dynamic, [(v.x, v.y, v.z) for v in rows]


def _check_skin(rig, mesh):
    import unreal
    before, after = unreal.SkinWeightModifier(), unreal.SkinWeightModifier()
    if not before.set_skeletal_mesh(rig) or not after.set_skeletal_mesh(mesh):
        raise RuntimeError("Cannot read the original and adjusted LOD0 skin weights")
    names = list(before.get_all_bone_names())
    if names != list(after.get_all_bone_names()) or before.get_num_vertices() != after.get_num_vertices():
        raise RuntimeError("Corrected LOD0 changed the vertex count or skeleton")
    peak = 0.
    for i in range(before.get_num_vertices()):
        a, b = dict(before.get_vertex_weights(i).items()), dict(after.get_vertex_weights(i).items())
        if not a or not b:
            raise RuntimeError(f"Unweighted LOD0 vertex {i}")
        peak = max(peak, max(abs(a.get(k, 0.)-b.get(k, 0.)) for k in a.keys() | b.keys()))
    if peak > .0002:
        raise RuntimeError(f"Skin weights changed after surface adjustment by {peak:.6f}")
    return dict(bones=len(names), weighted_vertices=before.get_num_vertices(), max_weight_error=peak)


def apply(paths, rig, mesh, log, write=False):
    """Write a fresh copy or check a previously saved one against the original rig."""
    import unreal
    name = mesh.get_path_name().split(".")[0]
    if (not name.startswith(paths["play_pkg"]+"/SKM_") or rig == mesh or
            name == paths["body_mesh"] or not paths.get("measuring_suit") or
            not (paths.get("body_motion") or {}).get("force_lod0")):
        raise ValueError("Surface correction requires a dedicated, forced-LOD0 suit copy")
    raw = Path(paths["surface_delta"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != paths["surface_hash"]:
        raise ValueError("Surface correction changed after path resolution")
    dynamic, source = _read(rig)
    expected, info = transfer(source, json.loads(raw))
    log(f"LOD0 surface correction {name} {info}")
    if write:
        vectors = unreal.GeometryScript_List.convert_array_to_vector_list([unreal.Vector(*p) for p in expected])
        unreal.GeometryScript_MeshEdits.set_all_mesh_vertex_positions(dynamic, vectors)
        opts = unreal.GeometryScriptCopyMeshToAssetOptions()
        opts.enable_recompute_normals = True
        opts.enable_recompute_tangents = True
        opts.use_original_vertex_order = True
        result = unreal.GeometryScript_AssetUtils.copy_mesh_to_skeletal_mesh(
            dynamic, mesh, opts, unreal.GeometryScriptMeshWriteLOD())
        if "FAILURE" in str(result).upper():
            raise RuntimeError("Geometry Script rejected the LOD0 write")
    actual, points = _read(mesh)
    if len(expected) != len(points) or dynamic.get_triangle_count() != actual.get_triangle_count():
        raise RuntimeError("Surface adjustment changed LOD0 topology")
    error = max(math.dist(a, b) for a, b in zip(expected, points))
    if not math.isfinite(error) or error > .001:
        raise RuntimeError(f"Adjusted LOD0 positions differ by {error} cm")
    info.update(_check_skin(rig, mesh), max_position_error_cm=round(error, 7), asset=name)
    log(f"Verified LOD0 surface and weights {info}")
    return info
