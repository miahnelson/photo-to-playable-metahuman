"""Measure visible 2D grid strokes. No generated line becomes a rig constraint."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.signal import find_peaks

from body_sheet import bands, foreground, read_image


def monotone(a, b, tolerance):
    """Minimum-cost ordered pairs with skips. Suppress locally ambiguous matches."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if tolerance <= 0 or np.any(np.diff(a) < 0) or np.any(np.diff(b) < 0):
        raise ValueError("Expected ordered rows and a positive tolerance")
    m, n = len(a), len(b)
    distance = abs(a[:, None]-b[None, :])/tolerance
    cost = np.zeros((m+1, n+1))
    choice = np.zeros_like(cost, dtype=np.int8)
    gap = .58
    cost[:, 0], cost[0, :] = gap*np.arange(m+1), gap*np.arange(n+1)
    for i in range(1, m+1):
        for j in range(1, n+1):
            d = distance[i-1, j-1]
            options = [cost[i-1, j-1]+(d if d <= 1 else np.inf),
                       cost[i-1, j]+gap, cost[i, j-1]+gap]
            choice[i, j] = np.argmin(options)
            cost[i, j] = min(options)
    i, j = m, n
    accepted, ambiguous = [], []
    while i and j:
        step = choice[i, j]
        i -= int(step != 2)
        j -= int(step != 1)
        if step:
            continue
        margin = distance[i, j]+.22
        competing = (np.count_nonzero(distance[i, :] < margin) > 1 or
                     np.count_nonzero(distance[:, j] < margin) > 1)
        (ambiguous if competing else accepted).append((i, j))
    return accepted[::-1], ambiguous[::-1]


def peaks(signal, scale):
    """Find dark horizontal strokes with subpixel parabolic peak localization."""
    indices, info = find_peaks(signal, height=9, prominence=12, distance=max(2, round(.005*scale)))
    if not len(indices):
        return np.empty(0), np.empty(0)
    left, mid, right = (signal[indices+i] for i in (-1, 0, 1))
    offset = (right-left)/np.maximum(2*(2*mid-left-right), .001)
    return indices+np.clip(offset, -.5, .5), info["prominences"]


def trace(gray, box, scale):
    """Follow sparse horizontal strokes in both directions from the strip center."""
    x0, y0, x1, y1 = box
    sigma = max(.9, .0026*scale)
    crop = gray[y0:y1, x0:x1].astype(np.float32)
    if min(crop.shape) < 15:
        raise ValueError("Torso strip too small for grid sampling")
    high = cv2.GaussianBlur(crop, (1, 0), sigmaX=0, sigmaY=sigma)-crop
    half_width = min(crop.shape[1]//6, max(1, round(.0026*scale)))
    half_steps = min(7, (crop.shape[1]-1-2*half_width)//4)
    xs = np.rint(np.linspace(half_width, crop.shape[1]-half_width-1, 2*half_steps+1)).astype(int)

    def sample(x, radius):
        profile = np.median(high[:, x-radius:x+radius+1], axis=1)
        rows, strengths = peaks(profile, scale)
        return rows+y0, strengths

    rows, strength = sample(xs[half_steps], min(2*half_width, xs[half_steps]))
    tracks = [[(int(xs[half_steps]+x0), float(y), float(s))] for y, s in zip(rows, strength)]
    ambiguous = 0
    for direction in (-1, 1):
        paths = [[track[0]] for track in tracks]
        gap = np.zeros(len(paths), dtype=int)
        for step in range(1, half_steps+1):
            column = xs[half_steps+step*direction]
            x = int(column+x0)
            candidates, scores = sample(column, half_width)
            active = np.flatnonzero(gap <= 1)
            expected = []
            for k in active:
                path = paths[k]
                px, py, _ = path[-1]
                slope = 0. if len(path) < 2 else (py-path[-2][1])/(px-path[-2][0])
                expected.append(py+np.clip(slope, -.55, .55)*(x-px))
            # Keep the original vertical ordering even if a slope prediction
            # would cross another trace after a gap. Such ties are ambiguous.
            pairs, conflicts = monotone(np.maximum.accumulate(expected), candidates,
                                        max(2., .003*scale+.32*(xs[1]-xs[0])))
            ambiguous += len(conflicts)
            gap[active] += 1
            for i, j in pairs:
                paths[active[i]].append((x, float(candidates[j]), float(scores[j])))
                gap[active[i]] = 0
        for track, path in zip(tracks, paths):
            track.extend(path[1:])

    curves = []
    for points in tracks:
        support = len(points)/len(xs)
        if support < .72:
            continue
        cx, cy, prom = np.array(sorted(points)).T
        line = PchipInterpolator(cx, cy, extrapolate=False)
        grid = np.arange(cx[0], cx[-1]+1)
        interpolated = line(grid)
        if np.max(np.abs(np.diff(interpolated))) > 1.1:
            continue
        level = float(np.median(prom))
        confidence = support*min(1., level/35.)
        if confidence < .55:
            continue
        curves.append(dict(center_y_px=round(points[0][1], 2), support=round(support, 3),
                           median_prominence=round(level, 2), confidence=round(confidence, 3),
                           knots_px=np.column_stack((cx, cy)).round(2).tolist(),
                           first_x_px=int(cx[0]), y_px_at_each_x=interpolated.round(2).tolist()))
    return dict(roi_px=box, seed_peaks=len(tracks), ambiguous_extensions=ambiguous,
                rejected=len(tracks)-len(curves), curves=curves)


def panel(image, rectangle, name, inp):
    l, t, r, b = rectangle
    if not (0 <= l < r <= image.shape[1] and 0 <= t < b <= image.shape[0]):
        raise ValueError("Panel outside wireframe sheet")
    mask = foreground(image[t:b, l:r])
    rows = np.nonzero(mask)[0]
    crown, floor = int(rows.min()), int(rows.max()+1)
    scale = floor-crown
    guides = inp.get("body_guides", {})
    if (abs(crown-guides.get("crown", crown)) > .025*scale or
            abs(floor-guides.get("floor", floor)) > .025*scale):
        raise ValueError(f"{name} scale differs from the fitted sheet")
    waist = int(guides.get("waist_row", crown+.34*scale))
    if not crown+.24*scale < waist < crown+.42*scale:
        raise ValueError("Waist guide outside torso")
    options = bands(mask[waist])
    if not options:
        raise ValueError(f"Missing {name} waist")
    left, right = max(options, key=lambda p: p[1]-p[0])
    width = right-left
    center, half = .50, .37
    if name == "side":
        # The arm covers much of the profile. Sample the anterior strip only.
        center = .30 if inp.get("body_profile", "left") == "left" else .70
        half = .13
    box = [l+round(left+width*(center-half)), t+crown+round(.205*scale),
           l+round(left+width*(center+half)), t+crown+round(.465*scale)]
    gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2GRAY)
    result = trace(gray, box, scale)
    result.update(crown_px=t+crown, floor_exclusive_px=t+floor)
    for i, curve in enumerate(result["curves"]):
        h = (t+floor-curve["center_y_px"])/scale
        curve.update(id=i, height_fraction=round(h, 6), estimated_z_cm=round(h*inp["height_cm"], 3))
    return result


def compare(front, other, height_cm, tolerance=.006):
    """Report height agreement only. There is no shared vertex identity."""
    a = np.array([1-c["height_fraction"] for c in front])
    b = np.array([1-c["height_fraction"] for c in other])
    pairs, ambiguous = monotone(a, b, tolerance)
    candidates = []
    for i, j in pairs:
        delta = a[i]-b[j]
        score = min(front[i]["confidence"], other[j]["confidence"])*(1-abs(delta)/tolerance)
        if score >= .35:
            candidates.append(dict(front=i, other=j, delta_fraction=round(float(delta), 6),
                                   delta_cm=round(float(delta*height_cm), 3), confidence=round(float(score), 3)))
    if len(candidates) < 3:
        candidates = []
    return dict(candidates=candidates, tolerance_fraction=tolerance, ambiguous_pairs=[list(p) for p in ambiguous],
                unmatched_front=len(a)-len(candidates), unmatched_other=len(b)-len(candidates))


def analyze(image, inp):
    height = inp["height_cm"]
    if type(height) not in (float, int) or not 0 < height < 300:
        raise ValueError("Invalid calibrated height")
    boxes = inp.get("body_boxes")
    if not boxes or len(boxes) != 3:
        raise ValueError("Use calibrated front, profile and back body_boxes")
    if inp.get("body_profile", "left") not in ("left", "right"):
        raise ValueError("body_profile must be left or right")
    if any(len(box) != 4 or any(type(x) is not int for x in box) for box in boxes):
        raise ValueError("Expected integer rectangles for body_boxes")
    if len({(t, b) for _, t, _, b in boxes}) != 1:
        raise ValueError("Panel crops must share the same vertical bounds")
    ordered = sorted(boxes)
    if any(a[2] > b[0] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("Overlapping panels cannot establish independent views")
    views = {name: panel(image, box, name, inp) for name, box in zip(("front", "side", "back"), boxes)}
    matches = {name: compare(views["front"]["curves"], views[name]["curves"], height)
               for name in ("side", "back")}
    return dict(mode="diagnostic_2d_only", topology_verified=False, use_for_rig=False,
                status="candidates_only" if matches["back"]["candidates"] else "insufficient_evidence",
                method="Vertical high pass, ordered peaks with skips, PCHIP inside visible control points",
                confidence="Heuristic from supported samples, peak prominence and height agreement",
                coordinates="Original pixels. Heights above each panel floor. Deltas are other minus front.",
                limitations=["Repeated lines can agree at the wrong index.",
                             "Profile can contain arm occlusion. Torso strips sample different visible surfaces.",
                             "No vertex correspondence, depth, circumference or body topology follows from these strokes."],
                height_cm=height, views=views, matches=matches)


def run(image_path, work):
    cfg = json.loads((work/"config.resolved.json").read_text(encoding="utf-8-sig"))
    image = read_image(image_path)
    if read_image(cfg["input"]["body_sheet"]).shape[:2] != image.shape[:2]:
        raise ValueError("Wireframe and fitted reference must have matching dimensions")
    report = analyze(image, cfg["input"])
    report["image"] = image_path.name
    output = work/"fitted_mesh"/"wireframe_curves.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    return report, output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    result, output = run(args.image, args.work)
    print(result["status"], {key: len(view["curves"]) for key, view in result["views"].items()})
    print("Height candidates", {key: len(row["candidates"]) for key, row in result["matches"].items()})
    print(output)
