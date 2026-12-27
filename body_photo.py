"""Estimate MetaHuman measurements from upright, tightly dressed silhouettes."""
import json
import math
from pathlib import Path

import cv2
import numpy as np


def silhouette(path):
    path = Path(path)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty photo: {path}")
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype != np.uint8:
        raise ValueError(f"Expected an 8-bit image: {path}")
    h, w = image.shape[:2]
    if min(h, w) < 64:
        raise ValueError("Photo is too small")
    if max(h, w) > 1200:
        scale = 1200 / max(h, w)
        image = cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))))
        h, w = image.shape[:2]
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    rgb = image[:, :, :3].copy()
    if image.shape[2] == 4 and image[:, :, 3].min() < 128:
        mask = (image[:, :, 3] >= 128).astype(np.uint8)
    else:
        mask = np.zeros((h, w), np.uint8)
        cv2.grabCut(rgb, mask, (2, 2, w-4, h-4), None, None, 5, cv2.GC_INIT_WITH_RECT)
        mask &= 1
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        raise ValueError("No silhouette found. Try a transparent PNG.")
    index = 1 + stats[1:, 4].argmax()
    x, y, width, height, area = map(int, stats[index])
    if (height < 200 or height < width or area < .055*height**2
            or min(x, y, w-x-width, h-y-height) <= 2):
        raise ValueError("Need a full standing figure with clear margins around head, arms and feet")
    body = labels == index
    rgb[~body] //= 4
    widths = {}
    for key, fraction in (("Chest", .275), ("Waist", .375), ("Hip", .475)):
        center = y + round(fraction*height)
        radius = round(.012*height)
        rows = []
        for row in range(center-radius, center+radius+1):
            edges = np.flatnonzero(np.diff(body[row], prepend=False, append=False))
            if len(edges):
                a, b = max(edges.reshape(-1, 2), key=lambda pair: pair[1]-pair[0])
                rows.append((int(b-a), row, int(a), int(b)))
        if len(rows) < radius+1:
            raise ValueError(f"Missing {key} silhouette")
        span, row, a, b = sorted(rows)[len(rows)//2]
        widths[key] = span / height
        cv2.line(rgb, (a, row), (b-1, row), (0, 210, 255), 2)
    return widths, rgb


def fit(cfg, work):
    inp = cfg["input"]
    conform = cfg.get("conform") or {}
    if conform.get("body_mesh"):
        raise ValueError("Choose either input.body_photo or conform.body_mesh")
    height = inp.get("height_cm")
    if not isinstance(height, (float, int)) or not 100 <= height <= 250:
        raise ValueError("Set input.height_cm to the person's standing height in cm (100–250)")
    estimated = {"Height": height}
    sections = {}
    if inp.get("body_sheet"):
        from body_sheet import foreground, load_panels, measure
        for view, panel in load_panels(inp).items():
            mask = foreground(panel).astype(np.uint8)*255
            (Path(work)/f"silhouette_{view}.png").write_bytes(cv2.imencode(".png", mask)[1].tobytes())
        sections, extra, views = measure(inp)
        estimated.update(extra)
        diameters = {k: (v["width_cm"], v["depth_cm"]) for k, v in sections.items()}
    else:
        front, preview = silhouette(inp["body_photo"])
        views = {"front": preview}
        side = {}
        if inp.get("body_side"):
            side, views["side"] = silhouette(inp["body_side"])
        diameters = {}
        for key, ratio in {"Chest": .72, "Waist": .77, "Hip": .73}.items():
            width = front[key]
            depth = side.get(key, width*ratio)
            if not .10 <= width <= .30 or not .065 <= depth <= .29:
                raise ValueError(f"Implausible {key} span. Check arm clearance and background.")
            diameters[key] = (height*width, height*depth)
    for key, (width, depth) in diameters.items():
        # Ramanujan ellipse perimeter using the two projected diameters.
        estimated[key] = round(math.pi/2 * (3*(width+depth) - math.sqrt((3*width+depth)*(width+3*depth))), 1)
    manual = conform.get("body_constraints") or {}
    effective = {**estimated, **manual}
    conform["body_constraints"] = effective
    cfg["conform"] = conform
    for view, image in views.items():
        (Path(work) / f"body_{view}.png").write_bytes(cv2.imencode(".png", image)[1].tobytes())
    report = dict(height_cm=height, sections=sections, estimated=estimated, effective=effective,
                  pinned=list(manual))
    (Path(work)/"body_measurements.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Photo estimates (cm)", estimated, "Effective constraints", effective)
