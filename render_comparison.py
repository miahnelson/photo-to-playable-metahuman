"""Compare the supplied turnaround with actual UE screenshots at one displayed height."""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
import body_sheet
from reference_views import read, save

WIDTH = 448


def detect_bounds(image):
    """Estimate a centered legacy shot from the row background, rejecting floor shadows."""
    h, w = image.shape[:2]
    if min(h, w) < 100:
        raise ValueError("Body shot too small for automatic framing")
    smooth = cv2.GaussianBlur(image[:, :, :3], (9, 9), 2)
    edges = np.hstack([smooth[:, :w//5], smooth[:, -w//5:]])
    bg = np.median(edges, axis=1)
    difference = np.linalg.norm(smooth-bg[:, None, :], axis=2)
    for threshold in (60, 45, 32, 78):
        mask = (difference > threshold).astype(np.uint8)
        margin = max(0, (w-h)//2)
        if margin:
            mask[:, :margin] = mask[:, -margin:] = 0
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 7), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        for index in np.argsort(stats[1:, 4])[::-1]+1:
            x, y, width, height, _ = map(int, stats[index])
            if not (.65*h < height < .98*h and .07*height < width < .8*height and
                    y > 0 and y+height < h and x < w/2 < x+width):
                continue
            _, cols = np.nonzero(labels[y+height//3:y+2*height//3] == index)
            if cols.size:
                return [float(np.median(cols)), y, y+height]
    raise ValueError("Cannot identify a centered figure. Supply --bounds or take a studio shot.")


def framing(shots, names, bounds=None):
    shots = Path(shots)
    metadata = shots/"capture.json"
    capture = json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else {}
    result = {}
    source = {}
    for name in names:
        key = "body_"+name
        if "views" in capture and key not in capture["views"]:
            raise ValueError(f"{key} was not captured in the latest session. Retake the turnaround.")
        if bounds and name in bounds:
            result[name], source[name] = bounds[name], "manual"
        elif key in capture.get("bounds", {}):
            result[name], source[name] = capture["bounds"][key], "projected"
        else:
            result[name] = detect_bounds(read(shots/(key+".png")))
            source[name] = "estimated"
    return dict(bounds=result, source=source, profile=capture.get("profile", "right"),
                pose=capture.get("pose", "unknown"))


def tile(image, x, crown, floor, mirror=False):
    if not 0 <= crown < floor <= image.shape[0] or not 0 <= x < image.shape[1]:
        raise ValueError("Check the image center, crown and floor")
    scale = 665/(floor-crown)
    matrix = np.array([[scale,0,WIDTH/2-x*scale], [0,scale,45-crown*scale]])
    panel = cv2.warpAffine(image[:,:,:3], matrix, (WIDTH,740), flags=cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
    return cv2.flip(panel, 1) if mirror else panel


def comparison(inp, shots, bounds=None, mirror=None):
    panels = body_sheet.load_panels(inp)
    masks = {name:body_sheet.foreground(v) for name,v in panels.items()}
    crown, floor, _ = body_sheet.calibration(inp, masks)
    if bounds is None or mirror is None:
        frame = framing(shots, panels, bounds)
        bounds = frame["bounds"]
        if mirror is None:
            mirror = frame["profile"] != inp.get("body_profile", "left")
    group_width = 2*WIDTH+28
    board = np.full((838, 12+len(panels)*group_width,3), (31,26,22), np.uint8)
    for j,(name,image) in enumerate(panels.items()):
        x = 16+group_width*j
        y = (floor+crown)//2
        span = np.flatnonzero(masks[name][y])
        if not len(span):
            raise ValueError("No subject at mid-height")
        ref = tile(image, (span.min()+span.max())/2, crown, floor)
        flipped = name=="side" and mirror
        shot = tile(read(shots/f"body_{name}.png"), *bounds[name], mirror=flipped)
        board[81:821,x:x+WIDTH] = ref
        board[81:821,x+WIDTH+4:x+2*WIDTH+4] = shot
        for label,a,b,scale,col in ((name.upper(),0,33,.8,(251,248,241)),
            ("MANNEQUIN" if inp.get("mannequin_source") else "ORIGINAL",0,65,.55,(194,223,138)),
            ("UNREAL 5.9"+("   /   MIRRORED" if flipped else ""),WIDTH+4,65,.55,(109,188,248))):
            cv2.putText(board, label, (x+a,b), cv2.FONT_HERSHEY_SIMPLEX, scale, col, 1, cv2.LINE_AA)
    return board


def mannequin_board(package, shots, capture, output):
    """Pair the five visual design views with the same camera angles on the clay rig."""
    item = package.current("mannequin")
    views = item["views"]
    targets = ("front","40_degrees_facing_image_left","90_degree_profile_facing_image_left",
               "135_degrees_rear_three_quarter","back")
    cameras = ("clay_body_front","clay_body_040","clay_body_side","clay_body_135","clay_body_back")
    if not set(targets).issubset(views) or not set(cameras).issubset(capture["views"]):
        return False
    refs = [read(package.root/item["dir"]/views[key]["file"]) for key in targets]
    masks = [body_sheet.mannequin_mask(frame) for frame in refs]
    bounds = [np.flatnonzero(mask.any(1)) for mask in masks]
    if any(not len(rows) for rows in bounds):
        raise ValueError("No silhouette for mannequin comparison")
    crown = int(np.median([r[0] for r in bounds]))
    floor = int(np.median([r[-1]+1 for r in bounds]))
    yaws = (0,40,90,135,180)
    width = WIDTH+8
    board = np.full((1600,8+5*width,3),(31,26,22),np.uint8)
    for i,(cam,ref,mask,angle) in enumerate(zip(cameras,refs,masks,yaws)):
        x = 8+i*width
        flip = capture["profile"]=="right" and angle not in (0,180)
        center = np.median(np.where(mask)[1])
        generated = tile(ref,center,crown,floor)
        actual = tile(read(shots/(cam+".png")),*capture["bounds"][cam],mirror=flip)
        board[52:792,x:x+WIDTH] = generated
        board[850:1590,x:x+WIDTH] = actual
        label = "GENERATED" if not item.get("supplied") else "SUPPLIED"
        cv2.putText(board,f"{label} FORM   /   ~{angle} deg",(x+10,35),
                    cv2.FONT_HERSHEY_SIMPLEX,.66,(194,223,138),1,cv2.LINE_AA)
        match = "   MIRRORED" if flip else ""
        cv2.putText(board,f"UNREAL CLAY   /   {angle} deg{match}",(x+10,830),
                    cv2.FONT_HERSHEY_SIMPLEX,.64,(109,188,248),1,cv2.LINE_AA)
    save(output,board)
    return True


def render(reference_work, render_work=None, bounds=None, keep_side=False, output=None):
    reference_work = Path(reference_work)
    render_work = Path(render_work or reference_work)
    cfg = json.loads((reference_work/"config.resolved.json").read_text(encoding="utf-8"))
    inp = cfg["input"]
    if not inp.get("body_sheet"):
        raise ValueError("Use a calibrated sheet work directory as the first argument.")
    package = None
    if inp.get("reference_package"):
        from reference_package import Package
        package = Package(inp["reference_package"])
        if package.bind({}) != cfg.get("reference_revision"):
            raise ValueError("The approved package changed. Check the reference work directory.")
    shots = render_work/"shots"
    names = ("front", "side", "back")[:inp.get("body_panels", 3)]
    frame = framing(shots, names, bounds)
    frame["mirrored"] = not keep_side and frame["profile"] != inp.get("body_profile", "left")
    result = comparison(inp, shots, frame["bounds"], frame["mirrored"])
    output = Path(output or render_work/"body_render_comparison.png")
    save(output, result)
    output.with_suffix(".json").write_text(json.dumps(frame, indent=2), encoding="utf-8")
    if inp.get("original_body"):
        original = dict(inp["original_body"],height_cm=inp["height_cm"])
        save(render_work/"original_render_comparison.png",comparison(original,shots))
    if package and "mannequin" in package.groups and (shots/"capture.json").is_file():
        capture = json.loads((shots/"capture.json").read_text(encoding="utf-8"))
        mannequin_board(package,shots,capture,render_work/"mannequin_comparison.png")
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference_work", type=Path)
    cli.add_argument("render_work", type=Path, nargs="?", help="Default to the reference directory")
    cli.add_argument("--bounds", help="Optional JSON map with [center X, crown Y, floor Y] per rendered view")
    cli.add_argument("--keep-side", action="store_true")
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    try:
        print(render(args.reference_work, args.render_work, json.loads(args.bounds) if args.bounds else None,
                     args.keep_side, args.output))
    except (OSError, KeyError, ValueError, TypeError, ImportError, cv2.error) as exc:
        cli.error(str(exc))
