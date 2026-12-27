"""Smoothly correct remaining section errors on the character's own UE template."""
import json
from pathlib import Path
import sys

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
import trimesh

from body_compare import measure_surface, sections_at
from body_refine import metrics, residuals, better


def torso_mask(v, f, z, height):
    # Separate the arms below the armpits by connectivity. Blend over the
    # shoulder junction to avoid moving hands or shearing the upper arms.
    below = v[:, 2] < z + .005*height
    edges = trimesh.geometry.faces_to_edges(f)
    graph = csr_matrix((np.ones(len(edges)), edges.T), shape=(len(v), len(v)))
    graph = graph.maximum(graph.T)
    _, labels = connected_components(graph[below][:, below], directed=False)
    counts = np.bincount(labels)
    i = counts.argmax()
    central = np.flatnonzero(below)[labels == i]
    if np.ptp(v[central, 0]) > height*.45 or (counts > len(v)*.025).sum() < 3:
        raise ValueError("Cannot separate the arms. Check the chest guide and A-pose.")
    mask = np.zeros(len(v))
    mask[central] = 1.
    mask[~below] = .5
    degree = np.maximum(1, graph.sum(axis=1).A1)
    for _ in range(45):
        mask[~below] = ((graph @ mask)/degree)[~below]
    for _ in range(3):
        mask = .5*(mask+(graph @ mask)/degree)
    return mask


def add_contours(nodes, rows, target, mesh):
    """Measure interleaved rows. Smooth gains over nearby planes to suppress pixel noise."""
    anchors = np.array(nodes)
    h = target["height_cm"]
    used = []
    for row in rows:
        z, key = row["z_cm"], row["region"]
        if (row["excluded"] or key not in target["sections"] or key in target["pinned"]
                or z < .105*h or z > anchors[-1, 0]+.018*h
                or np.min(abs(anchors[:, 0]-z)) < .009*h):
            continue
        spans = sections_at(mesh, z, key)
        if spans is None or not np.all(np.isfinite(spans)) or min(spans) < 2:
            continue
        size = np.array([row["width_cm"], row["depth_cm"]])
        gains = size/spans-1
        if np.max(abs(gains)) > .38:
            continue
        # Compute limb axes from the actual section, keeping the rig's stance.
        loops = mesh.section(plane_normal=[0,0,1], plane_origin=[0,0,z]).discrete
        loops = sorted((p for p in loops if len(p) >= 4 and np.ptp(p[:,0]) > 2),
                       key=lambda p: abs(p[:,0].min()+p[:,0].max()))
        leg = key in ("Thigh", "Calf")
        pts = np.concatenate(loops[:2 if leg else 1])
        center = (pts.min(0)+pts.max(0))/2
        offset = abs((loops[0][:,0].min()+loops[0][:,0].max())/2-center[0]) if leg else 0
        used.append(row["row"])
        nodes.append([z, *np.clip(gains, -.27, .22), *center[:2], offset])
    nodes.sort()
    if used:
        field = np.array(nodes)
        dz = field[:,0,None]-field[:,0]
        kernel = np.exp(-.5*(dz/(.008*h))**2)
        for i, node in enumerate(nodes):
            if node[0] not in anchors[:,0]:
                node[1:3] = np.average(field[:,1:3], axis=0, weights=kernel[i])
    return used


def propose(target, surface, strength=.88, rows=()):
    v = np.asarray(surface["vertices"], dtype=float)
    f = np.asarray(surface["triangles"], dtype=int).reshape(-1, 3)
    mesh = trimesh.Trimesh(v, f, process=False)
    base = measure_surface(target, surface)
    keys = list(target["sections"])
    before = residuals(base, keys)
    if before is None or not {"Chest", "Waist", "Hip"}.issubset(keys):
        raise ValueError("Surface fit needs complete torso measurements")
    h = target["height_cm"]
    chest = target["sections"]["Chest"]["z_cm"]
    weights = torso_mask(v, f, chest, h)
    nodes = []
    for key in keys:
        sample = base["sections"][key]
        z = target["sections"][key]["z_cm"]
        loops = [p for p in mesh.section(plane_origin=[0,0,z], plane_normal=[0,0,1]).discrete
                 if np.ptp(p[:,0]) > 2]
        loops.sort(key=lambda p: abs(p[:,0].min()+p[:,0].max()))
        leg = key in ("Thigh", "Calf")
        both = leg or (key == "Hip" and len(loops) > 1 and abs(loops[0][:,0].mean()) > 2)
        points = np.concatenate(loops[:2 if both else 1])
        center = (points.min(0)+points.max(0))/2
        offset = np.mean([abs((a[:,0].min()+a[:,0].max())/2-center[0]) for a in loops[:2]]) if leg else 0
        gain = np.clip(-np.array(sample["delta_cm"])/sample["mesh_cm"], -.22, .2)
        if key in target["pinned"]:
            gain[:] = 0
        nodes.append([z, *gain, *center[:2], offset])
    nodes.sort()
    if min(np.diff(np.array(nodes)[:,0])) < .025*h:
        raise ValueError("Measurement planes too close for a smooth correction")
    used = add_contours(nodes, rows, target, mesh)
    # Zero end slopes. Leave the feet, neck seam and head in place.
    for edge, direction, distance in ((0,-1,.04 if used else .11), (-1,1,.052)):
        a = nodes[edge]
        for extra in (0., .01):
            nodes.append([a[0]+direction*h*(distance+extra), 0., 0., *a[3:]])
        nodes.sort()
    field = np.array(nodes)
    z = np.clip(v[:,2], field[0,0], field[-1,0])
    sx, sy, cx, cy, leg = PchipInterpolator(field[:,0], field[:,1:], axis=0)(z).T
    dx = v[:,0]-cx
    dx -= leg*np.tanh(dx/(.006*h))
    shift = np.c_[sx*dx, sy*(v[:,1]-cy), np.zeros(len(v))]*weights[:, None]
    # A slice interpolates its endpoints. Freeze all triangles crossing a pin,
    # even when no vertex lies exactly on its plane.
    for key in set(target["pinned"]).intersection(keys):
        plane = target["sections"][key]["z_cm"]
        rows = v[f, 2]
        shift[f[(rows.min(axis=1) <= plane) & (rows.max(axis=1) >= plane)]] = 0.
    limit = 3.25 if used else 2.
    shift *= np.minimum(1., limit/np.maximum(1e-8, np.linalg.norm(shift, axis=1)))[:,None]
    orig = trimesh.triangles.cross(v[f])
    for amount in (strength, .65*strength, .35*strength):
        delta = shift*amount
        updated = v+delta
        normals = trimesh.triangles.cross(updated[f])
        ratios = np.sum(normals*orig, axis=1)/np.maximum(1e-20, np.sum(orig**2, axis=1))
        if np.any((ratios < .15) & (np.linalg.norm(orig, axis=1) > 1e-6)):
            continue
        result = measure_surface(target, dict(surface, vertices=updated))
        errors = residuals(result, keys)
        if better(errors, before, before):
            return delta, dict(before=metrics(before), predicted=metrics(errors), strength=amount, fit_rows=used,
                               max_displacement_cm=round(float(np.linalg.norm(delta, axis=1).max()), 4))
    return np.zeros_like(v), dict(before=metrics(before), reason="No safe improvement")


def to_template(surface, combined, delta):
    # UE returns combined head and body in DNA order. Avoid assuming render
    # indices match it. Only coincident exported body vertices may move.
    vertices = np.asarray(surface["vertices"])
    template = np.array(combined, dtype=float)
    distance, indices = cKDTree(vertices).query(template)
    matched = distance < .01
    if len(np.unique(indices[matched])) < .98*len(vertices):
        raise ValueError("Combined UE template differs from the measured body")
    template[matched] += delta[indices[matched]]
    return template.tolist()


def main(work, folder):
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    surface = read(folder/"body_surface.json")
    target = read(work/"body_measurements.json")
    from body_audit import reference_rows
    inp = read(work/"config.resolved.json")["input"]
    rows = reference_rows(inp, target, spacing_cm=2., offset_cm=0.)
    delta, report = propose(target, surface, strength=1., rows=rows)
    if report.get("strength"):
        vertices = to_template(surface, read(folder/"template.json"), delta)
        (folder/"corrected.json").write_text(json.dumps(vertices, allow_nan=False), encoding="utf-8")
    (folder/"sculpt.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
