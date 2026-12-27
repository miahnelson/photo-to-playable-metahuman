"""Compare unclothed Unreal geometry to calibrated silhouette spans, in centimeters."""
import json
from pathlib import Path

import numpy as np


def sections_at(mesh, z, key):
    plane = mesh.section(plane_normal=[0, 0, 1], plane_origin=[0, 0, z])
    if plane is None:
        return None
    loops = [p for p in plane.discrete if len(p) >= 4 and np.ptp(p[:, 0]) > 2]
    loops.sort(key=lambda p: abs(p[:, 0].min()+p[:, 0].max()))
    if not loops:
        return None
    if key in ("Thigh", "Calf"):
        if len(loops) < 2 or loops[0][:, 0].mean()*loops[1][:, 0].mean() >= 0:
            return None
        return np.mean([np.ptp(p[:, :2], axis=0) for p in loops[:2]], axis=0)
    if key == "Hip" and len(loops) >= 2 and all(abs(p[:, 0].mean()) > 2 for p in loops[:2]):
        # A high inseam can leave two separate leg contours at the hip plane.
        return np.ptp(np.vstack(loops[:2])[:, :2], axis=0)
    center = loops[0]
    if center[:, 0].min() > 0 or center[:, 0].max() < 0:
        return None
    return np.ptp(center[:, :2], axis=0)


def compare(work):
    import trimesh
    work = Path(work)
    target = json.loads((work/"body_measurements.json").read_text(encoding="utf-8"))
    data = json.loads((work/"body_surface.json").read_text(encoding="utf-8"))
    mesh = trimesh.Trimesh(data["vertices"], np.reshape(data["triangles"], (-1, 3)), process=False)
    result = {"asset": data["asset"], "sections": {}, "unresolved": []}
    for key, section in target["sections"].items():
        z = section["z_cm"]
        spans = sections_at(mesh, z, key)
        if spans is None or max(spans) > target["height_cm"]*.32:
            result["unresolved"].append(key)
            continue
        ref = np.array([section["width_cm"], section["depth_cm"]])
        delta = spans-ref
        result["sections"][key] = dict(z_cm=round(z, 2), reference_cm=ref.round(2).tolist(),
                                       mesh_cm=spans.round(2).tolist(), delta_cm=delta.round(2).tolist())
        print(f"{key:6} mesh minus reference (cm)  width {delta[0]:+.2f}  depth {delta[1]:+.2f}")
    if not result["sections"]:
        raise ValueError("No comparable body sections. Check the body asset, pose and scale.")
    if result["unresolved"]:
        print("Unresolved sections:", result["unresolved"])
    (work/"body_comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    write_report(work, result, target)
    return result


def write_report(work, result, target):
    from html import escape
    rows = []
    for key, data in result["sections"].items():
        reference, mesh, delta = (data[k] for k in ("reference_cm", "mesh_cm", "delta_cm"))
        cells = "".join(f"<td>{reference[i]:.1f}</td><td>{mesh[i]:.1f}</td>"
                        f"<td><b>{delta[i]:+.1f}</b></td>" for i in range(2))
        rows.append(f"<tr><th>{escape(key)}</th><td>{data['z_cm']:.1f}</td>{cells}</tr>")
    panels = "".join(f'<figure><figcaption>{name.title()}</figcaption>'
                     f'<a href="body_{name}.png"><img src="body_{name}.png" alt="{name} guide"></a></figure>'
                     for name in next(iter(target["sections"].values()))["views_cm"])
    missing = ", ".join(result["unresolved"]) or "None"
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Body fit comparison</title>
<style>
body{{margin:4vh auto;padding:0 3vw;max-width:950px;background:#151c24;color:#e8f0f4;font:16px/1.5 system-ui}}
h1{{margin-bottom:0}}p,figcaption{{color:#b6c5d3}}b{{color:#87ecd6}}
section{{display:flex;gap:12px}}figure{{flex:1;min-width:0;margin:0}}
img{{width:100%;max-height:39vh;object-fit:contain;background:#242e39}}
article{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:9px;border-bottom:1px solid #465266}}th:first-child{{text-align:left}}
</style><h1>Body fit comparison</h1><p>{escape(result['asset'])}</p>
<section>{panels}</section>
<p>All distances in cm. Yellow lines mark sampled spans. Blue lines mark the scale for a height of {target['height_cm']} cm.</p>
<article><table><thead><tr><th>Region</th><th>Height above floor</th><th colspan="3">Width</th><th colspan="3">Depth</th></tr>
<tr><th></th><th></th><th>Sheet</th><th>Mesh</th><th>Δ</th><th>Sheet</th><th>Mesh</th><th>Δ</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></article>
<p>Positive differences mean the mesh is wider or deeper than the estimated outline.
Negative differences mean narrower or shallower. Leg values average both limbs.
The image shows the clothed silhouette. Pose, projection and guide placement affect this comparison.
Unresolved regions: {escape(missing)}.</p></html>"""
    (work/"body_comparison.html").write_text(html, encoding="utf-8")
