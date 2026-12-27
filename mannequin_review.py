"""Measure the mannequin against the original before choosing body proportions."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from body_audit import lateral
from body_sheet import bands, calibration, foreground, load_panels, measure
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


def analyze(package, height, guides=None, mannequin_guides=None):
    entry = package.current("mannequin")
    require(entry and entry["state"] in ("proportions","approved","retry"),
            "Inspect the mannequin before comparing proportions")
    require(100 <= height <= 250, "Supply height between 100 and 250 cm")
    original = dict(package.body_input(),height_cm=height,body_guides=guides or {})
    form = dict(package.mannequin_input(entry),height_cm=height,body_guides=mannequin_guides or {})
    sections,_,_ = measure(original)
    panels = load_panels(form)
    masks = {key:foreground(p) for key,p in panels.items()}
    crown,floor,cm = calibration(form,masks)
    report = dict(revision=entry["id"],height_cm=height,cm_per_pixel=cm,sections={})
    centers = {k:float(np.median(np.where(m)[1])) for k,m in masks.items()}
    for key,source in sections.items():
        row = round(floor-source["z_cm"]/cm)
        sizes = {k:at_height(m,row,centers[k],key,k=="side",cm,height) for k,m in masks.items()}
        width = None if sizes["front"] is None or sizes["back"] is None else (sizes["front"]+sizes["back"])/2
        item = dict(z_cm=source["z_cm"],mannequin_row=row,views_cm=sizes)
        for axis,value in (("width",width),("depth",sizes["side"])):
            observed = source[axis+"_cm"]
            item[axis] = dict(body_cm=observed,mannequin_cm=value,
                              change_cm=None if value is None else value-observed)
        report["sections"][key] = item

    # Use the same crown-to-sole scale for each visual pair. Never warp a
    # region to improve the apparent match. Keep the original color samples.
    views = load_panels(original)
    source_masks = {k:foreground(v) for k,v in views.items()}
    top,base,_ = calibration(original,source_masks)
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
    label(f"Projected dimensions in cm at the same heights     /     height {height:g} cm",22,851,scale=.88)
    for x,txt in ((22,"SECTION"),(260,"HEIGHT"),(505,"WIDTH     source   /   form   /   change"),
                  (1160,"DEPTH     source   /   form   /   change")):
        label(txt,x,900,(137,207,242),.62)
    for i,(key,item) in enumerate(report["sections"].items()):
        y = 944+i*43
        label(key,22,y)
        label(f'{item["z_cm"]:.1f}',260,y)
        for x,axis in ((505,"width"),(1160,"depth")):
            values = item[axis]
            label(f'{values["body_cm"]:.1f}',x+125,y)
            if values["mannequin_cm"] is None:
                label("obscured",x+257,y)
            else:
                label(f'{values["mannequin_cm"]:.1f}',x+245,y)
                label(f'{values["change_cm"]:+.1f}',x+370,y,(150,222,197))
    folder = package.root/entry["dir"]
    save(folder/"proportions.png",board)
    (folder/"proportions.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    return folder/"proportions.png"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("brief")
    cli.add_argument("--height-cm",type=float,required=True)
    cli.add_argument("--config",type=Path,help="Use the optional body_guides and mannequin_guides in this config")
    args = cli.parse_args()
    options = json.loads(args.config.read_text(encoding="utf-8-sig"))["input"] if args.config else {}
    print(analyze(Package(args.brief),args.height_cm,options.get("body_guides"),options.get("mannequin_guides")))
