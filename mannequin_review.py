"""Measure the mannequin against the original before choosing body proportions."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from body_audit import REGIONS, lateral
from body_sheet import bands, calibration, foreground, load_panels, mannequin_mask, measure
from reference_package import Package, require
from reference_views import save
from render_comparison import tile, WIDTH


def at_height(mask, row, center, key, side, cm, height):
    """Require at least three unambiguous samples in a five-pixel window."""
    samples = []
    for y in range(row-2, row+3):
        if not 0 <= y < len(mask):
            continue
        if side:
            spans = bands(mask[y])
            if len(spans) != 1:
                continue
            (left,right), = spans
            size = (right-left)*cm
        else:
            size, reason = lateral(mask,y,center,key in ("Thigh","Calf"),key=="Chest",cm,height,set())
            if reason:
                continue
        samples.append(size)
    return float(np.median(samples)) if len(samples)>=3 else None


def sample_section(masks, row, key, cm, height):
    """Sample all available views at a shared level. Keep an obscured axis missing."""
    sizes = {}
    for name, mask in masks.items():
        center = float(np.median(np.nonzero(mask)[1]))
        sizes[name] = at_height(mask, row, center, key, name == "side", cm, height)
    lateral_sizes = [v for k,v in sizes.items() if k != "side"]
    width = None if None in lateral_sizes else sum(lateral_sizes)/len(lateral_sizes)
    return dict(row=row, width_cm=width, depth_cm=sizes["side"], views_cm=sizes)


def analyze(package, height, guides=None, mannequin_guides=None, body_occluded_sections=None):
    entry = package.current("mannequin")
    require(entry and entry["state"] in ("proportions","approved","retry"),
            "Inspect the mannequin before comparing proportions")
    require(100 <= height <= 250, "Supply height between 100 and 250 cm")
    covered = [] if body_occluded_sections is None else body_occluded_sections
    require(isinstance(covered, list) and all(k in REGIONS for k in covered)
            and len(set(covered)) == len(covered),
            "body_occluded_sections must list distinct names from " + ", ".join(REGIONS))
    original = dict(package.body_input(),height_cm=height,body_guides=guides or {})
    form = dict(package.mannequin_input(entry),height_cm=height,body_guides=mannequin_guides or {})
    # A gown's silhouette can locate the figure for display, but it cannot
    # supply body levels or dimensions beneath the fabric.
    sections,_,_ = measure(form if covered else original)
    panels = load_panels(form)
    masks = {key:foreground(p) for key,p in panels.items()}
    crown,floor,cm = calibration(form,masks)
    views = load_panels(original)
    source_masks = {}
    for k,v in views.items():
        try:
            source_masks[k] = foreground(v)
        except ValueError:
            # Dark, annotated concept cards often have nonuniform borders.
            # Use the fallback only to center a visual reference.
            if set(covered) != set(REGIONS):
                raise
            source_masks[k] = mannequin_mask(v)
    top,base,source_cm = calibration(original,source_masks)
    report = dict(revision=entry["id"],height_cm=height,cm_per_pixel=cm,
                  body_cm_per_pixel=source_cm,body_occluded_sections=covered,
                  level_source="mannequin" if covered else "body",sections={})
    for key in REGIONS if covered else sections:
        anchor = sections.get(key, {})
        z = anchor.get("z_cm")
        if covered:
            mannequin = anchor
            source = {}
            if z is not None and key not in covered:
                source = sample_section(source_masks,round(base-z/source_cm),key,source_cm,height)
        else:
            source = anchor
            mannequin = sample_section(masks,round(floor-z/cm),key,cm,height)
        item = dict(z_cm=z, covered=key in covered, body_row=source.get("row"),
                    mannequin_row=mannequin.get("row"),
                    views_cm=mannequin.get("views_cm",dict.fromkeys(masks)),
                    body_views_cm=source.get("views_cm",dict.fromkeys(source_masks)))
        for axis in ("width","depth"):
            observed = source.get(axis+"_cm")
            value = mannequin.get(axis+"_cm")
            status = ("covered" if key in covered else "missing_mannequin" if value is None
                      else "missing_source" if observed is None else "compared")
            item[axis] = dict(body_cm=observed,mannequin_cm=value,status=status,
                              change_cm=value-observed if status == "compared" else None)
        report["sections"][key] = item

    # Use the same crown-to-sole scale for each visual pair. Never warp a
    # region to improve the apparent match. Keep the original color samples.
    columns = len(views)*2
    margin = 12
    board = np.full((1160,margin+columns*(WIDTH+margin),3),(32,27,24),np.uint8)
    def label(text,x,y,color=(229,228,225),scale=.72):
        cv2.putText(board,text,(x,y),cv2.FONT_HERSHEY_SIMPLEX,scale,color,1,cv2.LINE_AA)
    for i,(name,image) in enumerate(views.items()):
        for j,(img,m,first,last) in enumerate(((image,source_masks[name],top,base),
                                                (panels[name],masks[name],crown,floor))):
            x = margin+(i*2+j)*(WIDTH+margin)
            center = np.median(np.where(m)[1])
            flip = name=="side" and j==1 and original["body_profile"]=="right"
            lab = ("MANNEQUIN" if j else "SOURCE")+"   /   "+name.upper()
            label(lab+("   MIRRORED" if flip else ""),x+5,39,(150,222,197) if j else (233,224,208))
            board[58:798,x:x+WIDTH] = tile(img,center,first,last,mirror=flip)
    label(f"Projected dimensions in cm at the same heights     /     height {height:g} cm",22,838,scale=.88)
    note = ("Levels from the mannequin. Covered areas have no source measurement. " if covered else
            "Levels from the original. ")
    label(note+"Missing values and covered areas cannot be compared.",22,873,(137,207,242),.65)
    for x,txt in ((22,"SECTION"),(260,"HEIGHT"),(505,"WIDTH"),(1160,"DEPTH")):
        label(txt,x,914,(137,207,242),.62)
    for x in (505,1160):
        for dx,txt in ((125,"SOURCE"),(280,"FORM"),(425,"CHANGE")):
            label(txt,x+dx,914,(137,207,242),.62)
    for i,(key,item) in enumerate(report["sections"].items()):
        y = 955+i*43
        label(key,22,y)
        label(f'{item["z_cm"]:.1f}' if item["z_cm"] is not None else "missing",260,y)
        for x,axis in ((505,"width"),(1160,"depth")):
            values = item[axis]
            for dx,field in ((125,"body_cm"),(280,"mannequin_cm"),(425,"change_cm")):
                value = values[field]
                if value is None:
                    text = "covered" if field == "body_cm" and item["covered"] else "missing"
                    label("N/A" if field == "change_cm" else text,x+dx,y,(137,207,242))
                elif field == "change_cm":
                    label(f"{value:+.1f}",x+dx,y,(150,222,197))
                else:
                    label(f"{value:.1f}",x+dx,y)
    folder = package.root/entry["dir"]
    save(folder/"proportions.png",board)
    (folder/"proportions.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    return folder/"proportions.png"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("brief")
    cli.add_argument("--height-cm",type=float,required=True)
    cli.add_argument("--config",type=Path,help="Read body_guides, mannequin_guides and body_occluded_sections")
    args = cli.parse_args()
    options = json.loads(args.config.read_text(encoding="utf-8-sig"))["input"] if args.config else {}
    print(analyze(Package(args.brief),args.height_cm,options.get("body_guides"),
                  options.get("mannequin_guides"),options.get("body_occluded_sections")))
