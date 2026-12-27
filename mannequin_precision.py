"""Make a calibrated redraw prompt and compare a candidate without selecting it for fitting."""
import argparse
import json
from pathlib import Path

import numpy as np

from body_sheet import mannequin_mask
from mesh_review import limits, source_views
from reference_package import Package, digest, precision_prompt, require
from reference_views import read, save
from silhouette_fit import contour_stats
from body_overlay import paint


def compare_panels(before, after, cm):
    require(before.shape==after.shape,"Expected identical image dimensions")
    a,b = (mannequin_mask(img) for img in (before,after))
    top,bottom = limits(a)
    y,z = limits(b)
    # Deliberately no alignment. A shifted or resized view counts as drift.
    stats = contour_stats(a,b,cm)
    stats.update(original_rows=[top,bottom],candidate_rows=[y,z],
                 crown_shift_px=y-top,floor_shift_px=z-bottom)
    return stats,paint(before,a,b)


def canvas_rows(boxes, top, base):
    """Convert crop-relative measurement guides to one shared original canvas."""
    left, y, right, bottom = boxes[0]
    require(0 <= top < base <= bottom-y, "Invalid crown or floor in front crop")
    for l, t, r, b in boxes[1:]:
        require(l >= right and t <= y+top and b >= y+base, "Expected one ordered row of panels")
        right = r
    return y+top, y+base


def run(work, candidate=None):
    work = Path(work)
    inp, paths = source_views(work)
    package = Package(inp["reference_package"])
    revision = package.current("mannequin")
    output = work/"precision"
    output.mkdir(exist_ok=True)
    source = Path(inp["body_sheet"])
    original = read(source)
    guides = inp.get("body_guides",{})
    a,b = limits(mannequin_mask(read(paths[0][0])))
    top,base = guides.get("crown",a),guides.get("floor",b)
    boxes = [revision["views"][key]["box"] for _,key in paths.values()]
    top,base = canvas_rows(boxes,top,base)
    height = inp["height_cm"]
    prompt = precision_prompt(package.spec,height,top,base,len(original),list(paths))
    (output/"prompt.txt").write_text(prompt,encoding="utf-8")
    if candidate is None:
        return dict(prompt=prompt,reference=str(source))
    proposed = read(candidate)
    require(original.shape[:2]==proposed.shape[:2],"Redraw must preserve the entire canvas")
    cm = height/(base-top)
    report = dict(reference=revision["id"],candidate_sha256=digest(candidate),cm_per_pixel=cm,
                  crown_canvas_px=top,floor_canvas_px=base,alignment="unchanged_pixels",views=[])
    panels = []
    for angle,(path,key) in paths.items():
        left,y,right,z = revision["views"][key]["box"]
        stats,panel = compare_panels(read(path)[:,:,:3],proposed[y:z,left:right,:3],cm)
        report["views"].append(dict(angle_deg=angle,**stats))
        panels.append(np.pad(panel, ((y,len(original)-z),(0,0),(0,0))))
    save(output/"overlay.png",np.hstack(panels))
    (output/"precision.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("candidate",nargs="?",type=Path)
    args = cli.parse_args()
    print(json.dumps(run(args.work,args.candidate),indent=2))
