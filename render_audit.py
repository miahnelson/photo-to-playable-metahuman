"""Compare the visible body in a studio capture with its calibrated source views."""
import argparse
from html import escape
import json
from pathlib import Path

import cv2
import numpy as np

from body_overlay import paint, review_mask, sheet_center
from body_sheet import bands, calibration, foreground, load_panels
from reference_views import read, save


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def studio(work, names):
    """Never derive an evaluation scale from the foreground being scored."""
    capture = load(work/"shots"/"capture.json")
    if not capture.get("studio") or capture.get("pose") not in ("reference", "calibrated_a_pose"):
        raise ValueError("Use a stationary studio capture with a recorded pose")
    if capture.get("profile") not in ("left", "right"):
        raise ValueError("Missing studio profile direction")
    for name in names:
        key = "body_"+name
        if key not in capture.get("views", ()) or key not in capture.get("bounds", {}):
            raise ValueError(f"Retake all body views together with projected bounds. Missing {key}")
    result = work/"result_snapshot.json"
    if result.is_file():
        stage = load(result)
        info = stage.get("info", {})
        if not stage.get("ok") or info.get("pose") != capture["pose"]:
            raise ValueError("Incomplete snapshot or mismatched pose. Retake studio views")
        for key in ("pose_angles", "pose_landmarks", "wrist_span_cm"):
            if key in info:
                if key in capture and info[key] != capture[key]:
                    raise ValueError("Mismatched studio metadata. Retake studio views")
                capture[key] = info[key]
    return capture


def region_rows(crown, floor, cm, target, guides=None):
    """Horizontal bands. Separate measurements of arms behind the torso are impossible."""
    height = floor-crown
    guides = guides or {}
    sections = target.get("sections", {})
    if any(abs((floor-s["row"])*cm-s["z_cm"]) > .01 for s in sections.values()):
        raise ValueError("Measurements and sheet calibration differ")

    def level(key, fraction):
        fallback = guides.get(key.lower()+"_row", floor-height*fraction)
        return sections.get(key, {}).get("row", fallback)

    chest, waist, hip = level("Chest", .73), level("Waist", .65), level("Hip", .52)
    inseam = target.get("estimated", {}).get("Inseam")
    crotch = floor-inseam/cm if inseam else guides.get("crotch", floor-.47*height)
    rows = dict(Chest=floor-.82*height, Waist=(chest+waist)/2, Hip=(waist+hip)/2,
                Thigh=crotch, Calf=(level("Thigh", .41)+level("Calf", .19))/2,
                Foot=floor-.08*height)
    rows = {k:round(v) for k, v in rows.items()}
    if not np.all(np.diff(list(rows.values())) > 0):
        raise ValueError("Check the order of standing body sections")
    return rows, round(waist)


def studio_mask(image, bounds, gray=False):
    """Sample the adjacent backdrop instead of the dark corners of the wide UE frame."""
    x, top, base = bounds
    h, w = image.shape[:2]
    if not (0 <= top < base <= h and 0 <= x < w):
        raise ValueError("Invalid projected bounds for this shot")
    half = round(.45*(base-top))
    left, right = max(0, round(x)-half), min(w, round(x)+half)
    mask = np.zeros((h,w), bool)
    # UE screenshots can carry unused all-zero alpha. Keep the original pixel
    # coordinates even though the outer backdrop is excluded from segmentation.
    crop = image[:,left:right,:3]
    from body_sheet import mannequin_mask
    detected = mannequin_mask(crop) if gray else foreground(crop)
    rows = np.flatnonzero(detected.any(axis=1))
    if not gray and len(rows) and rows[-1]+1-rows[0] < .85*(base-top):
        # A light collar can separate the head from the grey suit in a
        # threshold mask. Keep the scale check and try seeded segmentation.
        detected = mannequin_mask(crop)
    mask[:,left:right] = detected
    return mask


def align(sheet, shot, bounds, crown, floor, waist, mirror):
    """One fixed camera scale and floor, one horizontal translation at the waist."""
    x, top, base = bounds
    h, w = shot.shape
    if not (0 <= top < base <= h and 0 <= x < w):
        raise ValueError("Invalid projected bounds for this shot")
    ys, xs = np.nonzero(shot)
    if not len(ys) or not (.85 < (ys.max()+1-ys.min())/(base-top) < 1.2
                           and xs.min() < x < xs.max()):
        raise ValueError("No complete centered studio figure at the recorded scale")
    if mirror:
        shot, x = shot[:, ::-1], w-x
    scale = (floor-crown)/(base-top)
    src = sheet_center(sheet, waist)
    dst = sheet_center(shot, round(base-(floor-waist)/scale))
    shift = (x-dst)*scale
    # Coordinates in the metadata refer to pixel edges, OpenCV uses centers.
    tx, ty = src-dst*scale, floor-base*scale
    matrix = np.array([[scale, 0, tx+(scale-1)/2], [0, scale, ty+(scale-1)/2]])
    left, right = (w-1-xs.max(), w-1-xs.min()) if mirror else (xs.min(), xs.max())
    if tx+left*scale < 0 or tx+(right+1)*scale > sheet.shape[1] or ty+(ys.max()+1)*scale > len(sheet):
        raise ValueError("Projection exceeds the sheet panel. Provide more margin for comparison")
    aligned = cv2.warpAffine(shot.astype(np.uint8), matrix, sheet.shape[::-1], flags=cv2.INTER_NEAREST)
    frame = dict(bounds=bounds, mirrored=mirror, scale=scale, shift_x_px=round(shift, 3),
                 matrix=matrix.tolist())
    return aligned.astype(bool), frame


def bust_profile(sheet, shot, shoulder, waist, floor, cm, direction):
    """Compare only the leading edge of the aligned torso, from shoulder to waist."""
    if not 0 <= shoulder < waist-5 < floor <= len(sheet):
        raise ValueError("Check shoulder and waist rows")
    rows = np.arange(shoulder+1, waist+1)

    def trace(mask):
        # Work left-facing so higher coordinates always mean farther forward
        # after negating the front edge. Ignore detached hair or other objects.
        if direction == "right":
            mask = mask[:, ::-1]
        center = sheet_center(mask, waist)
        edges = []
        for row in rows:
            spans = bands(mask[row])
            trunk = next((l for l,r in spans if l <= center < r), None)
            if trunk is None:
                return None
            edges.append(-trunk)
        window = np.lib.stride_tricks.sliding_window_view(np.pad(edges, 2, mode="edge"), 5)
        return np.median(window, axis=1)

    ref, ue = trace(sheet), trace(shot)
    if ref is None or ue is None:
        return {"warning": "No continuous torso at the waist center. Inspect the side view."}

    def length(pixels):
        return round(float(pixels*cm), 3)

    def peak(edge):
        # A rounded silhouette commonly spans several equally forward pixels.
        # Locate the midpoint of the longest such plateau, not its first row.
        spans = np.flatnonzero(np.diff(edge == edge.max(), prepend=False, append=False)).reshape(-1, 2)
        left, right = max(spans, key=lambda pair: pair[1]-pair[0])
        row = float(rows[0]+(left+right-1)/2)
        return dict(peak_row=row, peak_z_cm=length(floor-row), above_waist_cm=length(waist-row),
                    forward_of_waist_cm=length(edge.max()-edge[-1]),
                    plateau_rows=[int(rows[left]), int(rows[right-1])])

    a, b = peak(ref), peak(ue)
    difference = (ue-ref)[:-1]
    index = int(np.argmax(abs(difference)))
    data = dict(reference=a, render=b, shoulder_row=shoulder, waist_row=waist,
                waist_z_cm=length(floor-waist), peak_delta_z_cm=length(a["peak_row"]-b["peak_row"]),
                peak_forward_delta_cm=length(ue.max()-ref.max()),
                projection_delta_cm=length((ue.max()-ue[-1])-(ref.max()-ref[-1])),
                max_abs_error_cm=length(abs(difference[index])),
                signed_at_max_cm=length(difference[index]), max_error_z_cm=length(floor-rows[index]),
                max_error_row=int(rows[index]), mean_abs_error_cm=length(abs(difference).mean()),
                rows=[dict(row=int(y), z_cm=length(floor-y), reference_cm=length(u-ref[-1]),
                           render_cm=length(v-ref[-1]), delta_cm=length(v-u))
                      for y,u,v in zip(rows, ref, ue)])
    if min(a["forward_of_waist_cm"], b["forward_of_waist_cm"]) < cm or any(
            p["plateau_rows"][0] == rows[0] for p in (a,b)):
        data["warning"] = "Flat or boundary peak. Check pose and the side contour visually."
    return data


def upper_pair(name, panel, photo, mask, frame, crown, floor, waist):
    """Use the silhouette transform directly on the original colors at a common display scale."""
    h = floor-crown
    top, bottom = crown-.05*h, max(waist+.07*h, floor-.54*h)
    scale = 590/(bottom-top)
    width = round((.50 if name == "front" else .33)*h*scale)
    left = sheet_center(mask, waist)-width/(2*scale)
    crop = np.array([[scale, 0, (.5-left)*scale-.5], [0, scale, (.5-top)*scale-.5]])
    transform = np.vstack((frame["matrix"], [0,0,1]))
    if frame["mirrored"]:
        photo = photo[:, ::-1]
    pair = np.full((646, 2*width+4, 3), (31,26,22), np.uint8)
    label = "FRONT" if name == "front" else "PROFILE"
    ue = label+"   /   UE"+("   (MIRRORED)" if frame["mirrored"] else "")
    for x, image, matrix, title, color in (
            (0, panel, crop, label+"   /   ORIGINAL", (194,223,138)),
            (width+4, photo, crop@transform, ue, (109,188,248))):
        pair[48:638, x:x+width] = cv2.warpAffine(image[:,:,:3], matrix, (width,590),
                                                 borderMode=cv2.BORDER_REPLICATE)
        cv2.putText(pair, title, (x+12,31), cv2.FONT_HERSHEY_SIMPLEX, .59, color, 1, cv2.LINE_AA)
    return pair


def edge_offsets(sheet, shot, cm):
    """Bidirectional nearest visible boundary distances, positive where UE extends out."""
    kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    edges = [mask & ~cv2.erode(mask.astype(np.uint8), kernel).astype(bool) for mask in (sheet, shot)]
    offsets, rows = [], []
    for points, other, inside, sign in ((edges[0], edges[1], shot, 1),
                                        (edges[1], edges[0], sheet, -1)):
        if not other.any():
            raise ValueError("No body outline below the head")
        field = cv2.distanceTransform((~other).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        offsets.append(field[points]*cm*np.where(inside[points], sign, -sign))
        rows.append(np.nonzero(points)[0])
    return np.concatenate(rows), np.concatenate(offsets)


def score(sheet, shot, cm, regions):
    """Compute edges once across the body, without creating cut edges at region boundaries."""
    top = regions["Chest"]
    rows, offsets = edge_offsets(sheet[top:], shot[top:], cm)
    rows += top
    intersection, union = sheet & shot, sheet | shot

    def summary(start, end):
        values = offsets[(rows >= start) & (rows < end)]
        count = int(union[start:end].sum())
        return dict(row_start=start, row_end=end, union_px=count,
                    iou=round(int(intersection[start:end].sum())/count, 5) if count else None,
                    edge_mae_cm=round(float(abs(values).mean()), 3) if values.size else None,
                    edge_p95_cm=round(float(np.percentile(abs(values), 95)), 3) if values.size else None,
                    edge_bias_cm=round(float(values.mean()), 3) if values.size else None)

    full = summary(top, len(sheet))
    if "Foot" in regions:
        full["above_feet"] = summary(top, regions["Foot"])
    ends = list(regions.values())[1:] + [len(sheet)]
    full["regions"] = {k:summary(regions[k], end) for k, end in zip(regions, ends)}
    return full


def strip(panel, sheet, shot, top):
    image = paint(panel[top:], sheet[top:], shot[top:])
    cols = np.nonzero((sheet[top:] | shot[top:]).any(axis=0))[0]
    pad = max(8, len(panel)//20)
    return image[:, max(0, cols[0]-pad):cols[-1]+pad+1]


def profile_html(data):
    note = f'<p>{escape(data["warning"])}</p>' if data.get("warning") else ""
    if "reference" not in data:
        return note
    rows = []
    for key, title in (("reference", "Original"), ("render", "Capture")):
        item = data[key]
        rows.append(f"""<tr><th scope="row">{title}</th><td>{item['peak_z_cm']:.2f}</td>
<td>{item['above_waist_cm']:.2f}</td><td>{item['forward_of_waist_cm']:.2f}</td></tr>""")
    return f"""<table><caption>Front edge of chest in profile (cm)</caption>
<thead><tr><th>View</th><th>Peak above floor</th><th>Peak above waist</th>
<th>Forward of waist</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Peak height change {data['peak_delta_z_cm']:+.2f} cm. Projection change relative to waist
{data['projection_delta_cm']:+.2f} cm. Largest forward edge difference
{data['signed_at_max_cm']:+.2f} cm at {data['max_error_z_cm']:.2f} cm above the floor.
Positive means higher or farther forward in the capture. Clothing and pose affect this contour.</p>{note}"""


def html(report):
    def row(title, record):
        cells = [f"<th scope='row'>{escape(title)}</th>"]
        for metric in ("iou", "edge_mae_cm", "edge_p95_cm", "edge_bias_cm"):
            value = record[metric]
            cells.append("<td>" + ("—" if value is None else
                         f"{value:.1%}" if metric == "iou" else f"{value:.2f}") + "</td>")
        return "<tr>"+"".join(cells)+"</tr>"

    tables = []
    for name, data in report["views"].items():
        label = name.title() + (" (mirrored)" if data["mirrored"] else "")
        body = row("Whole body", data) + row("Above feet", data["above_feet"])
        body += "".join(row(k,v) for k,v in data["regions"].items())
        if "warning" in data:
            label += " · " + escape(data["warning"])
        tables.append(f"""<table><caption>{label}</caption><thead><tr><th>Band</th><th>IoU</th>
<th>Mean absolute edge (cm)</th><th>95th percentile (cm)</th><th>Bias (cm)</th>
</tr></thead><tbody>{body}</tbody></table>""")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Studio silhouette review</title>
<style>body{{max-width:62rem;margin:2rem auto;font:1rem/1.5 system-ui;background:#171c23;color:#edf4fa}}
table{{border-collapse:collapse;width:100%;margin:2rem 0}}td,th{{padding:.3rem;text-align:right;border-bottom:1px solid #555}}
caption,th:first-child{{text-align:left}}caption{{font-size:1.35rem}}a{{color:#88ddff}}</style>
<h1>Studio silhouette review</h1><p>Pose <b>{escape(report['pose'])}</b> ·
<a href="render_audit.json">Calibration and measurements</a></p>
<a href="upper_body_comparison.png"><img src="upper_body_comparison.png" style="max-width:100%"
alt="Matched front and profile crops of original and captured head and torso"></a>
{profile_html(report["bust_profile"])}
<p><b style="color:#26dbe5">Cyan reference</b> · <b style="color:#ffa33d">Orange capture</b> · White overlap.
The projected scale and floor stay fixed. Each view is centered once at the waist.</p>
<img src="render_audit.png" style="max-width:100%" alt="Body outlines in table order">
<p>IoU measures intersection divided by union. Edge distances are projected estimates.
Positive bias means the captured outline tends to extend farther out. Bands include any visible
arms, clothing and hair below the head cutoff. Pose, perspective and segmentation affect these scores.</p>
{''.join(tables)}</html>"""


def run(work):
    work = Path(work)
    cfg = load(work/"config.resolved.json")
    inp = cfg["input"]
    if not inp.get("body_sheet"):
        raise ValueError("Use a calibrated turnaround work directory")
    if inp.get("reference_package"):
        from reference_package import Package
        if Package(inp["reference_package"]).bind({}) != cfg.get("reference_revision"):
            raise ValueError("The approved package changed. Check the reference work directory")
    panels = load_panels(inp)
    capture = studio(work, panels)
    if capture.get("height_cm", inp["height_cm"]) != inp["height_cm"]:
        raise ValueError("Studio camera height and reference height differ")
    masks = {k:foreground(v) for k,v in panels.items()}
    crown, floor, cm = calibration(inp, masks)
    measurements = work/"body_measurements.json"
    target = load(measurements) if measurements.is_file() else {}
    regions, waist = region_rows(crown, floor, cm, target, inp.get("body_guides"))
    report = {k:v for k,v in capture.items() if k in ("pose", "profile", "pose_angles",
                                                    "pose_landmarks", "wrist_span_cm")}
    report.update(height_cm=inp["height_cm"], cm_per_pixel=cm, crown=crown, floor=floor,
                  waist_row=waist, views={})
    # Reserve room for a below-ground projection. Clipping an attached prop or
    # displaced groom would spuriously improve the reported foot outline.
    shots, photos = {}, {}
    pad = 0
    for name, panel in panels.items():
        key = "body_"+name
        bounds = capture["bounds"][key]
        photos[name] = read(work/"shots"/(key+".png"))
        shot = shots[name] = studio_mask(photos[name], bounds,cfg.get("play",{}).get("suit_color")=="gray")
        _, top, base = bounds
        last = np.flatnonzero(shot.any(axis=1))[-1]+1
        bottom = floor+(last-base)*(floor-crown)/(base-top)
        pad = max(pad, int(np.ceil(bottom))+1-len(panel))
    images, pairs = [], []
    for name, panel in panels.items():
        key = "body_"+name
        mirror = name == "side" and capture["profile"] != inp.get("body_profile", "left")
        sheet = review_mask(panel, masks[name], crown, floor)
        shadow_px = int((masks[name] & ~sheet).sum())
        if pad:
            sheet = np.pad(sheet, ((0,pad),(0,0)))
            panel = np.pad(panel, ((0,pad),(0,0),(0,0)), mode="edge")
        aligned, frame = align(sheet, shots[name], capture["bounds"][key], crown, floor, waist, mirror)
        frame["shadow_pixels_removed"] = shadow_px
        last = int(np.flatnonzero(aligned.any(axis=1))[-1])+1
        frame["below_floor_cm"] = round((last-floor)*cm, 2)
        if last-floor > .025*(floor-crown):
            frame["warning"] = f"Check foreground extending {frame['below_floor_cm']} cm below the ground"
        report["views"][name] = dict(**frame, **score(sheet, aligned, cm, regions))
        images.append(strip(panel, sheet, aligned, regions["Chest"]))
        if name in ("front", "side"):
            pairs.append(upper_pair(name, panel, photos[name], sheet, frame, crown, floor, waist))
        if name == "side":
            guides = (inp.get("body_guides") or {}).get("shoulders")
            shoulder = round(float(np.mean(np.asarray(guides)[:, 1]))) if guides else regions["Chest"]
            report["bust_profile"] = bust_profile(sheet, aligned, shoulder, waist, floor, cm,
                                                    inp.get("body_profile", "left"))
    save(work/"upper_body_comparison.png", np.hstack([pairs[0], np.full((646,18,3),(31,26,22),np.uint8),pairs[1]]))
    save(work/"render_audit.png", np.hstack(images))
    (work/"render_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (work/"render_audit.html").write_text(html(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    try:
        for view, result in run(args.work)["views"].items():
            print(f"{view:6} IoU {result['iou']:.1%}   Mean edge {result['edge_mae_cm']:.2f} cm"
                  f"   95th {result['edge_p95_cm']:.2f} cm")
            if "warning" in result:
                print(result["warning"])
        print(args.work/"render_audit.html")
    except (ValueError, OSError, KeyError, TypeError, ImportError, cv2.error) as exc:
        parser.error(str(exc))
