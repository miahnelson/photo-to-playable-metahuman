"""Measure a shared-scale front/profile/back A-pose sheet in original pixel coordinates."""
from pathlib import Path

import cv2
import numpy as np


def read_image(path):
    data = np.fromfile(path, np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
    if image is None or image.dtype != np.uint8 or image.ndim != 3:
        raise ValueError("Expected an 8-bit color reference sheet")
    return image


def foreground(image):
    """Compare to the background sampled on both vertical borders of each panel."""
    rgb = image[:, :, :3]
    if image.shape[2] == 4 and image[:, :, 3].min() < 128:
        mask = image[:, :, 3] >= 128
    else:
        bg = np.median(np.hstack([rgb[:, :5], rgb[:, -5:]]), axis=1)
        mask = np.linalg.norm(rgb - bg[:, None, :], axis=2) > 36
    mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n < 2:
        raise ValueError("No foreground in panel. Use transparency or a plain contrasting backdrop.")
    k = 1 + stats[1:, 4].argmax()
    x, y, w, h, _ = stats[k]
    if h < 200 or w >= h or min(x, y, mask.shape[1]-x-w, len(mask)-y-h) <= 0:
        raise ValueError("Each panel needs one complete upright figure with clear borders.")
    return labels == k


def pose_points(image):
    import mediapipe as mp
    h, w = image.shape[:2]
    with mp.solutions.pose.Pose(static_image_mode=True, model_complexity=1) as detector:
        result = detector.process(cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2RGB))
    if not result.pose_landmarks:
        raise ValueError("Front pose not detected. Provide body_guides.shoulders and hip_row.")
    pts = result.pose_landmarks.landmark
    if min(pts[i].visibility for i in (11, 12, 23, 24)) < .55:
        raise ValueError("Shoulders or hips are occluded. Provide body_guides.shoulders and hip_row.")
    return np.array([(p.x*w, p.y*h) for p in pts])


def bands(row):
    edges = np.flatnonzero(np.diff(row, prepend=False, append=False))
    return [(int(l), int(r)) for l, r in edges.reshape(-1, 2) if r-l >= 3]


def mannequin_mask(image):
    """Extract a matte figure even where a shaded surface matches the backdrop."""
    if image.shape[2] == 4 and image[:, :, 3].min() < 128:
        return foreground(image)
    rgb = np.ascontiguousarray(image[:, :, :3])
    bg = np.median(np.hstack([rgb[:, :6], rgb[:, -6:]]), axis=1)
    difference = np.max(abs(rgb-bg[:,None,:]),axis=2)
    seeds = np.where(difference > 8, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
    seeds[difference > 31] = cv2.GC_FGD
    seeds[:, :4] = seeds[:, -4:] = seeds[:4] = seeds[-4:] = cv2.GC_BGD
    if not (seeds == cv2.GC_FGD).any():
        raise ValueError("Mannequin needs stronger contrast against its backdrop")
    cv2.setRNGSeed(23)
    cv2.grabCut(rgb,seeds,None,None,None,3,cv2.GC_INIT_WITH_MASK)
    contours,_ = cv2.findContours(seeds & 1, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise ValueError("Mannequin silhouette missing")
    mask = np.zeros_like(seeds)
    cv2.drawContours(mask,[max(contours,key=cv2.contourArea)],-1,1,-1)
    # A contact shadow can close the gap at the soles. Preserve a long
    # central opening between the legs, but fill shading holes elsewhere.
    x,y,w,h = cv2.boundingRect(mask)
    count,labels,stats,_ = cv2.connectedComponentsWithStats(mask & (1-(seeds & 1)))
    for k in range(1,count):
        l,t,width,height,_ = stats[k]
        mid = l + width/2
        if (.4*h < t-y < .68*h and t+height > y+.93*h and
                abs(mid-x-w/2) < .06*h and width < .19*h):
            mask[labels==k] = 0
            # Carry the stable gap just above the shadow down to the ground.
            edge = t+height-1
            cols = np.flatnonzero(labels[max(t,edge-round(.02*h))]==k)
            if len(cols):
                mask[edge-round(.01*h):,cols[0]:cols[-1]+1] = 0
    mask = cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
    return cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8)).astype(bool)


def load_panels(inp):
    """Read source pixels once, preserving the approved rectangles and view order."""
    image = read_image(inp["body_sheet"])
    if inp.get("body_profile", "left") not in ("left", "right"):
        raise ValueError("body_profile must be left or right, the direction the profile faces")
    count = inp.get("body_panels", 3)
    if not isinstance(count, int) or count not in (2, 3):
        raise ValueError("body_panels must be 2 or 3")
    names = ("front", "side", "back")[:count]
    if inp.get("body_boxes"):
        from reference_views import split
        boxes = split(image, [names], inp["body_boxes"])
        panels = {name: image[t:b, l:r] for name, (l, t, r, b) in zip(names, boxes)}
        if len({(b[1], b[3]) for b in boxes}) != 1:
            raise ValueError("Use common top and bottom rows for body panels")
    else:
        panels = dict(zip(names, np.array_split(image, count, axis=1)))
    if inp.get("mannequin_source"):
        return {name: np.dstack((p[:,:,:3],mannequin_mask(p).astype(np.uint8)*255))
                for name,p in panels.items()}
    return panels


def front_face_box(inp):
    """Estimate an original-pixel head crop from a level, upright front panel."""
    front = load_panels(inp)["front"]
    mask = foreground(front)
    rows = np.nonzero(mask)[0]
    y = int(rows.min())
    h = int(rows.max())+1-y
    end = y+round(.235*h)
    x = int(np.median(np.nonzero(mask[y:end])[1]))
    r = round(.118*h)
    return [max(0, x-r), max(0, y-round(.02*h)), min(front.shape[1], x+r), end]


def calibration(inp, masks):
    """Return common crown, floor (exclusive) and centimeters per source pixel."""
    g = inp.get("body_guides") or {}
    if not isinstance(g, dict):
        raise ValueError("body_guides must be an object")
    y, _ = np.nonzero(masks["front"])
    crown, floor = int(g.get("crown", y.min())), int(g.get("floor", y.max()+1))
    h = floor-crown
    if h < 200 or crown < 0 or floor > len(masks["front"]):
        raise ValueError("Invalid crown or floor row")
    for name, mask in masks.items():
        rows = np.nonzero(mask)[0]
        if abs(rows.max()+1-floor) > .05*h or abs(rows.min()-crown) > .1*h:
            raise ValueError(f"{name} view scale or ground differs. Align panels first.")
    return crown, floor, inp["height_cm"]/h


def mannequin_guides(masks, crown, floor):
    """Estimate the A-pose guide rows without relying on a face or skin detector."""
    mask = masks["front"]
    h = floor-crown
    shoulder = crown+round(.18*h)
    mid = np.median(np.nonzero(mask[crown:crown+round(.1*h)])[1])
    run = next(((a,b) for a,b in bands(mask[shoulder]) if a < mid < b),None)
    if not run:
        raise ValueError("Cannot locate mannequin shoulders. Supply input.mannequin_guides")
    a,b = run
    # Approximate the centers of the shoulder joints from the outer outline.
    inset = .06*(b-a)
    joints = [[round(a+inset),shoulder],[round(b-inset),shoulder]]
    chest = None
    for r in range(crown+round(.24*h), crown+round(.315*h)):
        if all(len(bands(m[r])) == 3 for k,m in masks.items() if k != "side"):
            chest = r+2
            break
    if chest is None:
        raise ValueError("Mannequin arms overlap the chest. Use an A-pose with clear gaps")
    spans = []
    for r in range(max(chest+4,crown+round(.30*h)),crown+round(.4*h)):
        for l,rgt in bands(mask[r]):
            if l < mid < rgt:
                spans.append((rgt-l,r))
    if not spans:
        raise ValueError("Mannequin waist is missing from the mask")
    waist = int(np.median([r for size,r in spans if size <= min(spans)[0]+1]))
    return dict(crown=crown,floor=floor,shoulders=joints,chest_row=chest,
                waist_row=waist,hip_row=crown+round(.475*h))


def measure(inp):
    panels = load_panels(inp)
    names, count = tuple(panels), len(panels)
    masks = {k: foreground(p) for k, p in panels.items()}
    views = {k: p[:, :, :3].copy() for k, p in panels.items()}
    crown, floor, cm = calibration(inp, masks)
    h = floor-crown
    g = inp.get("body_guides") or {}
    if inp.get("mannequin_source") and not {"hip_row","shoulders"} <= g.keys():
        g = {**mannequin_guides(masks,crown,floor), **g}
        inp["body_guides"] = g
    if "shoulders" in g and "hip_row" in g:
        points = None
    else:
        points = pose_points(panels["front"])
    shoulders = np.asarray(g["shoulders"] if "shoulders" in g else points[[11, 12]], float)
    if shoulders.shape != (2, 2) or not np.isfinite(shoulders).all():
        raise ValueError("shoulders requires two [x,y] marker centers in the front panel")
    shoulder = shoulders[:, 1].mean()
    shoulder_width = abs(shoulders[0, 0]-shoulders[1, 0])
    hip = int(g["hip_row"] if "hip_row" in g else points[[23, 24], 1].mean())
    if not (.12*h < shoulder_width < .36*h and crown < shoulder < hip < floor-3
            and shoulders[:, 0].min() >= 0 and shoulders[:, 0].max() < masks["front"].shape[1]):
        raise ValueError("Check shoulder and hip guides or front pose")
    # Find the first persistent central gap between the legs.
    m = masks["front"]
    if not m[hip].any():
        raise ValueError("No body at hip_row")
    cx = int(np.median(np.flatnonzero(m[hip])))
    gap = next((r for r in range(hip, min(floor-5, hip+int(.16*h)))
                if not m[r:r+5, cx].any() and m[r, cx-int(.04*h)] and m[r, cx+int(.04*h)]), None)
    inseam = g.get("crotch", gap)
    estimated = {"Across Shoulder": round(float(shoulder_width*cm), 1)}
    if inseam is not None:
        if not isinstance(inseam, int) or not hip <= inseam < floor-5:
            raise ValueError("Invalid crotch row")
        estimated["Inseam"] = round((floor-inseam)*cm, 1)
        cv2.drawMarker(views["front"], (cx, int(inseam)), (0, 225, 255))
    cv2.line(views["front"], *[tuple(map(int, p)) for p in shoulders], (0, 225, 255), 2)
    for view in views.values():
        for r in (crown, floor-1):
            cv2.line(view, (0, r), (view.shape[1]-1, r), (255, 190, 50), 1)

    if any(not mask[hip].any() for mask in masks.values()):
        raise ValueError("No body at hip_row in one or more panels")

    def span(name, r, leg=False):
        runs = bands(masks[name][r])
        mid = np.median(np.flatnonzero(masks[name][hip]))
        runs = sorted(runs, key=lambda ab: abs((ab[0]+ab[1])/2-mid))
        if not runs:
            return None
        if leg and name != "side":
            if len(runs) < 2:
                return None
            return runs[:2]
        return runs[:1]

    chest = int(g.get("chest_row", shoulder+.23*(hip-shoulder)))
    waist = int(g.get("waist_row", shoulder+.5*(hip-shoulder)))
    if not shoulder < chest < waist < hip:
        raise ValueError("Expected rows ordered shoulder, chest, waist, hip")
    # If chest and sleeves merge, search down to the first isolated torso band.
    separate_arms = inp.get("mannequin_source") and any(
        len(bands(masks["front"][r]))>=3 for r in range(chest,hip))
    for candidate in range(chest, min(waist, chest+int(.08*h))):
        if separate_arms and not all(
                len(bands(masks[k][j]))==3 for k in names if k!="side"
                for j in range(candidate-2,candidate+3)):
            continue
        runs = span("front", candidate)
        if runs and runs[0][1]-runs[0][0] <= 1.12*shoulder_width:
            chest = candidate
            break
    else:
        if separate_arms:
            raise ValueError("Cannot isolate mannequin chest from both arms. Check chest_row and the A-pose.")
    levels = {"Chest": chest, "Waist": waist, "Hip": hip}
    if inseam is not None:
        levels.update(Thigh=int(inseam+.17*(floor-inseam)), Calf=int(inseam+.60*(floor-inseam)))
    sections = {}
    for key, r in levels.items():
        leg = key in ("Thigh", "Calf")
        widths = {}
        for name in names:
            samples = []
            for j in range(r-2, r+3):
                pairs = span(name, j, leg)
                if not pairs:
                    continue
                size = np.mean([b-a for a, b in pairs])
                if name != "side" and ((key == "Chest" and size > shoulder_width*1.12) or size > .31*h):
                    continue
                samples.append((float(size), j, pairs))
            if not samples:
                break
            size, j, pairs = sorted(samples)[len(samples)//2]
            widths[name] = size*cm
            for a, b in pairs:
                cv2.line(views[name], (a, j), (b-1, j), (0, 220, 255), 2)
        if len(widths) != count:
            if leg:
                continue
            raise ValueError(f"Cannot isolate {key}. Check the preview pose and measurement rows.")
        width = (widths["front"]+widths.get("back", widths["front"]))/2
        depth = widths["side"]
        if not (.03 if leg else .09) < width/inp["height_cm"] < (.14 if leg else .29):
            raise ValueError(f"Implausible {key} width. Check arms and measurement guides.")
        if not .03 < depth/inp["height_cm"] < (.16 if leg else .28):
            raise ValueError(f"Implausible {key} depth. Check the side panel.")
        sections[key] = dict(row=r, z_cm=(floor-r)*cm, width_cm=width, depth_cm=depth,
                             views_cm=widths)
    return sections, estimated, views
