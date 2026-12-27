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


def measure_surface(target, data):
    """Measure the same planes for baseline, trial and final reports."""
    import trimesh
    mesh = trimesh.Trimesh(data["vertices"], np.reshape(data["triangles"], (-1, 3)), process=False)
    result = {"asset": data["asset"], "sections": {}, "unresolved": []}
    for key, section in target["sections"].items():
        z = section["z_cm"]
        spans = sections_at(mesh, z, key)
        if spans is None or not np.isfinite(spans).all() or max(spans) > target["height_cm"]*.32:
            result["unresolved"].append(key)
            continue
        ref = np.array([section["width_cm"], section["depth_cm"]])
        delta = spans-ref
        result["sections"][key] = dict(z_cm=round(z, 2), reference_cm=ref.round(2).tolist(),
                                       mesh_cm=spans.round(2).tolist(), delta_cm=delta.round(2).tolist())
    return result


def verify_refinement(report, result):
    from body_refine import better, metrics, residuals
    baseline = report["initial_sections"]
    base = residuals({"sections": baseline, "unresolved": []}, baseline)
    actual = residuals(result, baseline)
    if base is None or actual is None:
        raise ValueError("Final mesh has unresolved sections")
    result["before"] = metrics(base)
    result["after"] = metrics(actual)
    result["initial_sections"] = baseline
    # A replay can move slightly. Do not claim a win from a trial mesh.
    return bool(better(actual, base, base) or (not report["overrides"] and
                np.allclose(actual, base, atol=.01)))


def compare(work, refined=False):
    work = Path(work)
    target = json.loads((work/"body_measurements.json").read_text(encoding="utf-8"))
    data = json.loads((work/"body_surface.json").read_text(encoding="utf-8"))
    result = measure_surface(target, data)
    for key, section in result["sections"].items():
        width, depth = section["delta_cm"]
        print(f"{key:6} mesh minus reference (cm)  width {width:+.2f}  depth {depth:+.2f}")
    if not result["sections"]:
        raise ValueError("No comparable body sections. Check the body asset, pose and scale.")
    if result["unresolved"]:
        print("Unresolved sections:", result["unresolved"])
    if refined:
        report = json.loads((work/"body_refinement.json").read_text(encoding="utf-8"))
        result["verified"] = verify_refinement(report, result)
        print("Exported mesh RMSE (cm)", result["before"], "->", result["after"])
    from body_overlay import overlays
    result["overlays"] = overlays(work, target, data)
    if result["overlays"]:
        from body_audit import run
        result["audit"] = run(work)["used"]
        print("Independent sections", result["audit"])
    from body_quality import assess, fingerprint
    result["quality"] = assess(target, result)
    result["fit_revision"] = fingerprint(result, target, work)
    (work/"body_comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    write_report(work, result, target)
    if result.get("verified") is False:
        raise ValueError("Final mesh failed the fit checks. Review body_comparison.html before proceeding.")
    return result


def write_report(work, result, target):
    from html import escape
    from body_overlay import overlay_html
    silhouettes = overlay_html(result.get("overlays", {}))
    if result.get("audit", {}).get("count"):
        independent = result["audit"]
        silhouettes += (f'<p><a style="color:#87ecd6" href="body_audit.html">Independent measurements</a>'
                        f' · {independent["count"]} sections · RMSE {independent["rmse_cm"]:.2f} cm</p>')
    q = result["quality"]
    status = "Measured spans within tolerance" if q["passed"] else "Director review needed"
    exceptions = " · ".join(q["failures"])
    omitted = " · Omitted regions " + ", ".join(q["omitted"]) if q["omitted"] else ""
    quality = (f'<h2>{status}</h2><p>Revision {result["fit_revision"]} · '
               f'RMSE {q["rmse_cm"]:.2f} cm · {escape(exceptions)}{escape(omitted)}</p>'
               '<p>Limits are 0.75 cm per span, 0.50 cm at the waist and 5% relative error. '
               'These checks cover the sampled planes used for fitting. Inspect the remaining outline separately.</p>')
    rows = []
    summary = ""
    labels = ["Sheet", "Mesh", "Δ"]
    if "before" in result:
        labels = ["Sheet", "Before", "After", "Δ"]
        title = "Verified final export" if result["verified"] else "Final export failed fit checks"
        summary = f"<h2>{title}</h2><p>Root mean square error in cm, before → after<br>" + " · ".join(
            f"{label} <b>{result['before'][k]:.2f} → {result['after'][k]:.2f}</b>"
            for label, k in (("Combined", "rmse_cm"), ("Width", "width_rmse_cm"), ("Depth", "depth_rmse_cm"))) + "</p>"
    header = "".join(f"<th>{item}</th>" for item in labels*2)
    for key, data in result["sections"].items():
        reference, mesh, delta = (data[k] for k in ("reference_cm", "mesh_cm", "delta_cm"))
        cells = ""
        for i in range(2):
            cells += f"<td>{reference[i]:.2f}</td>"
            if summary:
                cells += f"<td>{result['initial_sections'][key]['mesh_cm'][i]:.2f}</td>"
            test = q["checks"][key][("width", "depth")[i]]
            color = "#87ecd6" if test["passed"] else "#ffb069"
            cells += (f'<td>{mesh[i]:.2f}</td><td><b style="color:{color}">{delta[i]:+.2f}</b>'
                      f'<br><small>{test["error_percent"]:.1f}%</small></td>')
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
{summary}
{quality}
{silhouettes}
<p>All distances in cm. Yellow lines mark sampled spans. Blue lines mark the scale for a height of {target['height_cm']} cm.</p>
<article><table><thead><tr><th>Region</th><th>Height above floor</th><th colspan="{len(labels)}">Width</th><th colspan="{len(labels)}">Depth</th></tr>
<tr><th></th><th></th>{header}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></article>
<p>Positive differences mean the mesh is wider or deeper than the estimated outline.
Negative differences mean narrower or shallower. Leg values average both limbs.
The image shows the clothed silhouette. Pose, projection and guide placement affect this comparison.
Unresolved regions: {escape(missing)}.</p></html>"""
    (work/"body_comparison.html").write_text(html, encoding="utf-8")
