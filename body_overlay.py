"""Orthographic LOD0 silhouettes on the original, calibrated turnaround pixels."""
import json
from pathlib import Path

import cv2
import numpy as np

from body_sheet import bands, calibration, foreground, load_panels
from reference_views import save


def review_mask(panel, mask, crown, floor):
    """Remove faint, neutral floor shadows from a copy after calibrating the original."""
    result = mask.copy()
    if panel.shape[2] == 4 and panel[:, :, 3].min() < 128:
        return result
    height = floor-crown
    # Estimate foot contrast just above the shadow. A strong sole, a bright
    # toe or a hue change should survive even if the background is gray.
    start = floor-round(.05*height)
    feet = floor-round(.02*height)
    rgb = panel[start:floor, :, :3]
    background = np.median(np.hstack((rgb[:, :5], rgb[:, -5:])), axis=1)
    delta = background[:, None, :]-rgb
    contrast = np.linalg.norm(delta, axis=2)
    samples = contrast[:feet-start][mask[start:feet]]
    if samples.size:
        limit = min(120., .65*np.percentile(samples, 25))
        shadow = (contrast < limit) & (delta.min(axis=2) > 0) & (np.ptp(delta, axis=2) < 12)
        result[feet:floor] &= ~shadow[feet-start:]
    return result


def torso_center(vertices, triangles, z):
    """Midpoint of the torso section, ignoring disjoint arm loops."""
    import trimesh
    mesh = trimesh.Trimesh(vertices, triangles, process=False)
    section = mesh.section(plane_normal=[0, 0, 1], plane_origin=[0, 0, z])
    if section is not None:
        for loop in section.discrete:
            lo, hi = loop[:, :2].min(axis=0), loop[:, :2].max(axis=0)
            if lo[0] < 0 < hi[0] and min(hi-lo) > 2:
                return (lo+hi)/2
    return None


def sheet_center(mask, row):
    """Use the central component, excluding detached hands in front and rear views."""
    centers = []
    for line in mask[max(0, row-2):row+3]:
        spans = bands(line)
        if spans:
            mid = np.median(np.flatnonzero(line)) + .5
            centers.append(min(((l+r)/2 for l, r in spans), key=lambda c: abs(c-mid)))
    if not centers:
        raise ValueError("Missing torso at the overlay anchor. Check the sheet and guides.")
    return float(np.median(centers))


def raster(shape, vertices, triangles, axis, sign, origin_x, floor, cm):
    """Union of projected triangles. UE uses centimeters, +Y forward, +Z up."""
    u = origin_x + sign*vertices[:, axis]/cm
    v = floor - vertices[:, 2]/cm
    h, w = shape
    clipped = bool(u.min() < 0 or u.max() > w or v.min() < 0 or v.max() > h)
    # Pixel center (0, 0) is half a pixel inside the panel. Retain subpixel
    # coordinates and fill separately to avoid cancelling overlapping faces.
    points = np.rint((np.column_stack((u, v))-.5)*16).astype(np.int32)
    silhouette = np.zeros(shape, np.uint8)
    for triangle in points[triangles]:
        cv2.fillConvexPoly(silhouette, triangle, 1, shift=4)
    return silhouette.astype(bool), clipped


def paint(panel, sheet, mesh):
    """Tint differences only where the body exists. The head is a separate UE mesh."""
    image = panel[:, :, :3].copy()
    if panel.shape[2] == 4:
        alpha = panel[:, :, 3:]/255.
        image = (image*alpha + 78*(1-alpha)).astype(np.uint8)
    rows = np.flatnonzero(mesh.any(axis=1))
    if not len(rows):
        raise ValueError("The body projects outside the sheet. Check the scale and pose.")
    top = rows[0]
    size = max(1, round(len(panel)/420))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*size+1, 2*size+1))
    edges = []
    for mask, color in ((sheet, (229, 219, 38)), (mesh, (61, 163, 255))):
        difference = mask & (sheet != mesh)
        difference[:top] = False
        image[difference] = .65*image[difference] + .35*np.array(color)
        edge = mask & ~cv2.erode(mask.astype(np.uint8), kernel).astype(bool)
        edge[:top] = False
        edges.append(edge)
    image[edges[0]] = (229, 219, 38)
    image[edges[1]] = (61, 163, 255)
    image[edges[0] & edges[1]] = (255, 255, 255)
    return image


def overlays(work, target, data):
    """Write individual panels and an equal-scale review strip for a sheet run."""
    work = Path(work)
    path = work/"config.resolved.json"
    if not path.exists():
        return {}
    inp = json.loads(path.read_text(encoding="utf-8"))["input"]
    if not inp.get("body_sheet"):
        return {}
    panels = load_panels(inp)
    masks = {name: foreground(panel) for name, panel in panels.items()}
    crown, floor, cm = calibration(inp, masks)
    vertices = np.asarray(data["vertices"], float)
    triangles = np.reshape(data["triangles"], (-1, 3))
    waist = target["sections"]["Waist"]
    if abs((floor-waist["row"])*cm-waist["z_cm"]) > .01:
        raise ValueError("Overlay calibration differs from the measured body. Rerun the preview.")
    center = torso_center(vertices, triangles, waist["z_cm"])
    if center is None:
        return {"warning": "No central waist contour in the UE body. Overlay unavailable."}
    profile = inp.get("body_profile", "left")
    axes = {"front": (0, -1), "side": (1, -1 if profile == "left" else 1), "back": (0, 1)}
    result = dict(cm_per_pixel=cm, floor_row=floor, profile=profile, views={})
    strip = []
    for name, panel in panels.items():
        sheet = review_mask(panel, masks[name], crown, floor)
        axis, sign = axes[name]
        origin = sheet_center(sheet, waist["row"]) - sign*center[axis]/cm
        projected, clipped = raster(sheet.shape, vertices, triangles, axis, sign, origin, floor, cm)
        image = paint(panel, sheet, projected)
        file = f"body_overlay_{name}.png"
        save(work/file, image)
        result["views"][name] = dict(file=file, origin_x_px=float(origin), clipped=clipped)
        # Trim only unused horizontal margins in the strip. Preserve the source
        # view scale, floor, all visible pixels and the individual full panels.
        cols = np.flatnonzero((sheet | projected).any(axis=0))
        margin = max(8, len(panel)//20)
        strip.append(image[:, max(0, cols[0]-margin):cols[-1]+margin+1])
    save(work/"body_overlay.png", np.hstack(strip))
    return result


def overlay_html(result):
    if not result:
        return ""
    if "warning" in result:
        from html import escape
        return f"<p>{escape(result['warning'])}</p>"
    links = []
    for name, view in result["views"].items():
        label = name.title() if name != "side" else f'{result["profile"].title()} profile'
        if view["clipped"]:
            label += " (mesh exceeds panel)"
        links.append(f'<a style="color:#b6c5d3" href="{view["file"]}">{label}</a>')
    return f"""<details open><summary>Silhouette overlays</summary>
<p><b style="color:#26dbe5">Reference</b> · <b style="color:#ffa33d">UE mesh</b> ·
<b style="color:white">Overlapping edges</b> &nbsp; {' · '.join(links)}</p>
<a href="body_overlay.png"><img src="body_overlay.png" style="max-height:72vh"
alt="Orthographic mesh outlines over the supplied body views"></a>
<p>All views share the measured scale and floor. Each is centered once at the waist.
The head is excluded. Arm position, stance, clothing and camera angle can shift these outlines.
Use the section measurements to check individual dimensions.</p></details>"""
