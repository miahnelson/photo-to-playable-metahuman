"""Check UE silhouette spans away from the rows used to fit a turnaround."""
import argparse
from collections import Counter
from html import escape
import json
from pathlib import Path

import numpy as np

from body_compare import sections_at
from body_sheet import bands, calibration, foreground, load_panels


REGIONS = ("Chest", "Waist", "Hip", "Thigh", "Calf")


def lateral(mask, row, mid, leg, upper, cm, height, flags):
    """Use central spans only. Separate hands and sleeves remain outside the sample."""
    spans = bands(mask[row])
    if not spans:
        return None, "missing_outline"
    if leg:
        left = [p for p in spans if p[1] <= mid]
        right = [p for p in spans if p[0] >= mid]
        if not left or not right or len(left)+len(right) != len(spans):
            return None, "merged_or_missing_legs"
        if len(spans) > 2:
            flags.add("separate_hands_ignored")
        a, b = [(r-l)*cm for l, r in (left[-1], right[0])]
        if abs(a-b) > max(1.5, .15*max(a, b)):
            return None, "asymmetric_or_obscured_legs"
        size = (a+b)/2
        if not .025*height < size < .14*height:
            return None, "implausible_leg"
    else:
        central = [p for p in spans if p[0] <= mid < p[1]]
        if not central:
            return None, "missing_torso"
        l, r = central[0]
        if upper and (not any(end < l for _, end in spans)
                      or not any(start > r for start, _ in spans)):
            return None, "armpit_or_merged_sleeve"
        if len(spans) > 1:
            flags.add("separate_arms_ignored")
        size = (r-l)*cm
        if not .09*height < size < .30*height:
            return None, "implausible_torso"
    return size, None


def reference_rows(inp, target, spacing_cm=1., offset_cm=0.):
    """Sample calibrated source rows. Give the audit a different offset from any fitting pass."""
    if not (np.isfinite(spacing_cm) and np.isfinite(offset_cm) and 0 <= offset_cm < spacing_cm):
        raise ValueError("Use positive spacing and an offset in [0, spacing)")
    masks = {k: foreground(panel) for k, panel in load_panels(inp).items()}
    _, floor, cm = calibration(inp, masks)
    if spacing_cm < cm:
        raise ValueError("Spacing is smaller than one source pixel")
    height = target["height_cm"]
    sections = target["sections"]
    if not {"Chest", "Waist", "Hip"}.issubset(sections):
        raise ValueError("Missing calibrated chest, waist or hip")
    if any(abs((floor-s["row"])*cm-s["z_cm"]) > .01 for s in sections.values()):
        raise ValueError("Calibration differs from the fitted sheet")
    chest, waist, hip = [sections[name]["z_cm"] for name in REGIONS[:3]]
    hip_row = sections["Hip"]["row"]
    lateral_names = [k for k in masks if k != "side"]
    centers = {k: np.median(np.flatnonzero(masks[k][hip_row]))+.5 for k in lateral_names}
    if not np.isfinite(list(centers.values())).all():
        raise ValueError("Cannot center the torso at the hip row")
    inseam = target.get("estimated", {}).get("Inseam")
    if not inseam and (inp.get("body_guides") or {}).get("crotch") is not None:
        inseam = (floor-inp["body_guides"]["crotch"])*cm
    knee = np.mean([sections[k]["z_cm"] for k in ("Thigh", "Calf")]) if (
        "Thigh" in sections and "Calf" in sections) else .6*(inseam or hip)
    used = set(target.get("fit_rows", []))
    rows = []
    for level in np.arange(offset_cm or spacing_cm, height, spacing_cm):
        row = int(round(floor-level/cm))
        z = (floor-row)*cm
        item = dict(row=row, z_cm=z, region=None, width_cm=None, depth_cm=None,
                    views_cm={}, flags=[], excluded=[])
        rows.append(item)
        excluded, flags = item["excluded"], set()
        if row in used or any(abs(row-s["row"]) <= 2 for s in sections.values()):
            excluded.append("fit_row")
        if z < .09*height:
            excluded.append("feet_or_ankles")
        elif z > chest+.035*height:
            excluded.append("shoulders_head_or_hair")
        elif not inseam and z < hip:
            excluded.append("missing_leg_split")
        elif inseam and abs(z-inseam) < .012*height:
            excluded.append("crotch_transition")
        if excluded:
            continue
        leg = bool(inseam and z < inseam)
        if leg:
            item["region"] = "Thigh" if z >= knee else "Calf"
            flags.add("profile_overlapping_legs")
        else:
            item["region"] = "Chest" if z >= (chest+waist)/2 else (
                "Waist" if z >= (waist+hip)/2 else "Hip")
            flags.add("profile_arm_possible")
        if inseam and inseam-.05*height <= z <= inseam+.06*height:
            flags.add("profile_hand_possible")
        views = item["views_cm"]
        for name in lateral_names:
            width, issue = lateral(masks[name], row, centers[name], leg, z >= (chest+waist)/2,
                                   cm, height, flags)
            if issue:
                excluded.append(f"{name}_{issue}")
            else:
                views[name] = width
        if len(views) == len(lateral_names):
            width = float(np.mean(list(views.values())))
            if abs(views["front"]-views.get("back", views["front"])) > max(1.5, .08*width):
                excluded.append("front_back_disagreement")
            else:
                item["width_cm"] = width
        profile = bands(masks["side"][row])
        if len(profile) != 1:
            excluded.append("ambiguous_profile" if profile else "missing_profile")
        else:
            l, r = profile[0]
            depth = (r-l)*cm
            if .03*height < depth < (.16 if leg else .28)*height:
                item["depth_cm"] = views["side"] = depth
            else:
                excluded.append("implausible_depth")
        item["flags"] = sorted(flags)
    return rows


def summarize(rows):
    """Signed errors are mesh minus sheet. Keep the sign of each largest mismatch."""
    if not rows:
        return {"count": 0, "rmse_cm": None}
    errors = np.asarray([r["delta_cm"] for r in rows])
    info = dict(count=len(rows), rmse_cm=round(float(np.sqrt(np.mean(errors**2))), 3))
    for i, axis in enumerate(("width", "depth")):
        values = errors[:, i]
        peak = int(np.argmax(abs(values)))
        info[axis] = dict(mean_cm=round(float(values.mean()), 3),
                          rmse_cm=round(float(np.sqrt(np.mean(values**2))), 3),
                          peak_cm=float(values[peak]), peak_z_cm=round(rows[peak]["z_cm"], 2),
                          peak_row=rows[peak]["row"])
    return info


def leg_spans(mesh, z, height):
    """Require one closed leg on each side. Two low-hanging hands can mimic two legs."""
    plane = mesh.section(plane_normal=[0, 0, 1], plane_origin=[0, 0, z])
    if plane is None:
        return None
    legs = {}
    for loop in plane.discrete:
        lo, hi = loop[:, 0].min(), loop[:, 0].max()
        if hi-lo <= 2 or abs((lo+hi)/2) > .14*height:
            continue
        side = lo > 0
        if lo <= 0 <= hi or side in legs or not np.allclose(loop[0], loop[-1]):
            return None
        legs[side] = np.ptp(loop[:, :2], axis=0)
    if len(legs) == 2:
        return (legs[False]+legs[True])/2
    return None


def audit(inp, target, data, spacing_cm=1., offset_cm=.5):
    import trimesh
    rows = reference_rows(inp, target, spacing_cm, offset_cm)
    mesh = trimesh.Trimesh(data["vertices"], np.reshape(data["triangles"], (-1, 3)), process=False)
    valid = []
    for sample in rows:
        if sample["excluded"]:
            continue
        name = sample["region"]
        leg = name in ("Thigh", "Calf")
        measured = (leg_spans(mesh, sample["z_cm"], target["height_cm"]) if leg
                    else sections_at(mesh, sample["z_cm"], name))
        if measured is None or not np.isfinite(measured).all() or (
                max(measured) > target["height_cm"]*(.17 if leg else .32)):
            sample["excluded"].append("unresolved_mesh_section")
            continue
        ref = np.array([sample["width_cm"], sample["depth_cm"]])
        sample["mesh_cm"] = measured.round(3).tolist()
        sample["delta_cm"] = (measured-ref).round(3).tolist()
        valid.append(sample)
    return dict(asset=data.get("asset", ""), spacing_cm=spacing_cm, offset_cm=offset_cm,
                total=len(rows), used=summarize(valid), regions={
                    name: summarize([s for s in valid if s["region"] == name]) for name in REGIONS},
                exclusions=dict(Counter(reason for s in rows for reason in s["excluded"])),
                warnings=dict(Counter(flag for s in valid for flag in s["flags"])), rows=rows)


def chart(report):
    valid = [row for row in report["rows"] if not row["excluded"]]
    if not valid:
        return ""
    bound = max(1, int(np.ceil(max(abs(x) for r in valid for x in r["delta_cm"]))))
    bottom = min(r["z_cm"] for r in valid)
    top = max(bottom+1, max(r["z_cm"] for r in valid))
    svg = ['<svg viewBox="0 0 900 280" role="img" aria-label="Signed differences in cm '
           'by height. The table below gives the values for each row.">']
    for v in np.linspace(-bound, bound, 5):
        y = 124-100*v/bound
        color = "#c4ced5" if v == 0 else "#394a56"
        svg.append(f'<path d="M65 {y}H870" stroke="{color}"/>'
                   f'<text x="55" y="{y+5}" text-anchor="end">{v:+.1f}</text>')
    for x in np.linspace(65, 870, 7):
        height = bottom+(x-65)*(top-bottom)/805
        svg.append(f'<text x="{x}" y="248" text-anchor="middle">{height:.1f}</text>')
    svg.append('<text x="467" y="274" text-anchor="middle">Height above floor (cm)</text>')
    for axis, color in enumerate(("#6ce7d0", "#ffba79")):
        for r in valid:
            x = 65+805*(r["z_cm"]-bottom)/(top-bottom)
            y = 124-100*r["delta_cm"][axis]/bound
            if axis == 0:
                svg.append(f'<circle cx="{x}" cy="{y}" r="3" fill="{color}"/>')
            else:
                svg.append(f'<rect x="{x-3}" y="{y-3}" width="6" height="6" '
                           f'stroke="{color}" stroke-width="1.7" fill="none"/>')
    return "".join(svg)+"</svg>"


def html_report(report):
    stats = report["used"]
    summary = []
    for name, group in [("All", stats), *report["regions"].items()]:
        row = f'<tr><th scope="row">{name}</th><td>{group["count"]}</td>'
        if group["count"]:
            row += f'<td>{group["rmse_cm"]:.2f}</td>'
            for key in ("width", "depth"):
                info = group[key]
                row += (f'<td>{info["mean_cm"]:+.2f}</td><td><a href="#row-{info["peak_row"]}">'
                        f'{info["peak_cm"]:+.2f} at {info["peak_z_cm"]:.1f}</a></td>')
        else:
            row += '<td colspan="5">No usable sections</td>'
        summary.append(row+"</tr>")
    samples = []
    for s in reversed(report["rows"]):
        row = f'<tr id="row-{s["row"]}"><th scope="row">{s["row"]}</th><td>{s["z_cm"]:.2f}</td>'
        if s["excluded"]:
            issues = ", ".join(x.replace("_", " ") for x in s["excluded"])
            row += f'<td colspan="8" class="excluded">Skipped · {escape(issues)}</td>'
        else:
            row += f'<td>{s["region"]}</td>'
            for i, key in enumerate(("width_cm", "depth_cm")):
                row += (f'<td>{s[key]:.2f}</td><td>{s["mesh_cm"][i]:.2f}</td>'
                        f'<td>{s["delta_cm"][i]:+.2f}</td>')
            warnings = ", ".join(x.replace("_", " ") for x in s["flags"])
            row += f'<td>{escape(warnings)}</td>'
        samples.append(row+"</tr>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Body holdout audit</title>
<style>
body{{background:#162029;color:#e7eff4;font:16px/1.5 system-ui;margin:3rem auto;padding:0 4vw;max-width:1050px}}
svg{{display:block;width:100%;min-width:610px;fill:#d0dce4}}a,b{{color:#6ce7d0}}strong{{color:#ffba79}}
section{{overflow-x:auto}}table{{font-variant-numeric:tabular-nums;border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #394a56;padding:8px;text-align:right}}th:first-child,td:last-child{{text-align:left}}
tr:target{{background:#4e4750}}.excluded{{color:#acbeca}}small{{overflow-wrap:anywhere}}
</style><h1>Body holdout audit</h1><small>{escape(report['asset'])}</small>
<p>Measured {stats['count']} of {report['total']} sampled heights, every {report['spacing_cm']:g} cm
with an offset of {report['offset_cm']:g} cm. Positive values mean a wider or deeper mesh.
All values are in centimeters. Select any peak to inspect its source row.</p>
<section><table><thead><tr><th>Region</th><th>Rows</th><th>Combined RMSE</th>
<th>Mean width error</th><th>Peak at height</th><th>Mean depth error</th><th>Peak at height</th>
</tr></thead><tbody>{''.join(summary)}</tbody></table></section>
<p>RMSE is the root mean square of the signed width and depth errors across usable rows.
The leg widths average both legs. The side view can include both legs, arms or hands.
Near the knee or pelvis, differences in joint height and pose can dominate.</p>
<p><b>● Width error</b> &nbsp; <strong>□ Depth error</strong></p>
<section>{chart(report)}</section>
<h2>Samples and exclusions</h2><p>Rows are in the original front panel. The five fitted
section bands and any additional recorded fitting rows are excluded. Neighboring samples
share the same source sheet. They check interpolation between sections.</p>
<section><table><thead><tr><th>Row</th><th>Height</th><th>Region</th><th>Sheet width</th>
<th>Mesh width</th><th>Width error</th><th>Sheet depth</th><th>Mesh depth</th><th>Depth error</th>
<th>Visibility notes</th></tr></thead><tbody>{''.join(samples)}</tbody></table></section></html>"""


def run(work, spacing_cm=1., offset_cm=.5):
    work = Path(work)

    def load(file):
        return json.loads((work/file).read_text(encoding="utf-8"))
    cfg = load("config.resolved.json")
    inp = cfg["input"]
    if not inp.get("body_sheet"):
        raise ValueError("The audit requires a calibrated body sheet and an exported body mesh.")
    if inp.get("reference_package"):
        from reference_package import Package
        revision = Package(inp["reference_package"]).bind({})
        if revision != cfg.get("reference_revision"):
            raise ValueError("The approved package changed since the fit. Rerun conform.")
    target = load("body_measurements.json")
    if (work/"body_refinement.json").exists():
        fit = load("body_refinement.json").get("surface_fit") or {}
        target["fit_rows"] = sorted(set(target.get("fit_rows", [])) | set(fit.get("fit_rows", [])))
    report = audit(inp, target, load("body_surface.json"), spacing_cm, offset_cm)
    (work/"body_audit.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    (work/"body_audit.html").write_text(html_report(report), encoding="utf-8")
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path, help="Character work directory after a sheet fit")
    cli.add_argument("--spacing-cm", type=float, default=1.)
    cli.add_argument("--offset-cm", type=float, default=.5)
    args = cli.parse_args()
    try:
        report = run(args.work, args.spacing_cm, args.offset_cm)
    except (OSError, ImportError, KeyError, ValueError, TypeError) as exc:
        cli.error(str(exc))
    for name, info in [("All", report["used"]), *report["regions"].items()]:
        if info["count"]:
            print(f"{name:6} {info['count']:3} rows, RMSE {info['rmse_cm']:.2f} cm, peaks",
                  *[f"{key} {info[key]['peak_cm']:+.2f} at {info[key]['peak_z_cm']:.2f} cm"
                    for key in ("width", "depth")])
        else:
            print(f"{name:6} no usable rows")
    print(args.work/"body_audit.html")
    if not report["used"]["count"]:
        cli.error("No usable audit rows. Review the exclusions.")


if __name__ == "__main__":
    main()
