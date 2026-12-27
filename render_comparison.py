"""Compare the supplied turnaround with actual UE screenshots at one displayed height."""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
import body_sheet
from reference_views import read, save

WIDTH = 448
BACKGROUND = (31,26,22)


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


def tile(image, x, crown, floor, mirror=False, matte=False):
    if not 0 <= crown < floor <= image.shape[0] or not 0 <= x < image.shape[1]:
        raise ValueError("Check the image center, crown and floor")
    scale = 665/(floor-crown)
    matrix = np.array([[scale,0,WIDTH/2-x*scale], [0,scale,45-crown*scale]])
    panel = cv2.warpAffine(image[:,:,:3], matrix, (WIDTH,740), flags=cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_CONSTANT if matte else cv2.BORDER_REPLICATE,
                           borderValue=BACKGROUND)
    return cv2.flip(panel, 1) if mirror else panel


def reference_tiles(inp):
    """Frame visual references without using printed annotations as height guides."""
    panels = body_sheet.load_panels(inp)
    guides = inp.get("body_guides") or {}
    manual = "crown" in guides and "floor" in guides
    masks = {}
    for name, image in panels.items():
        try:
            masks[name] = body_sheet.foreground(image)
        except ValueError:
            if not manual or inp.get("mannequin_source"):
                raise
            # Only center a visual crop. Never use this fallback as a measurement.
            masks[name] = body_sheet.mannequin_mask(image)
    if manual:
        crown, floor = int(guides["crown"]), int(guides["floor"])
        if not (0 <= crown < floor <= len(panels["front"]) and floor-crown >= 200):
            raise ValueError("Invalid crown or floor row")
    else:
        crown, floor, _ = body_sheet.calibration(inp, masks)
    result = {}
    for name, image in panels.items():
        start = crown+(floor-crown)//4
        stop = crown+2*(floor-crown)//3
        cols = np.nonzero(masks[name][start:stop])[1]
        if not cols.size:
            raise ValueError("No subject at mid-height")
        # Do not stretch a printed line or a partial caption into the margins.
        result[name] = tile(image, np.median(cols), crown, floor,
                            matte=manual and not inp.get("mannequin_source"))
    return result


def shot_tiles(shots, bounds):
    return {name:tile(read(Path(shots)/f"body_{name}.png"), *box) for name,box in bounds.items()}


def paired_board(refs, actual, label, mirror):
    group_width = 2*WIDTH+28
    board = np.full((838, 12+len(refs)*group_width,3), BACKGROUND, np.uint8)
    for j,(name,ref) in enumerate(refs.items()):
        x = 16+group_width*j
        flipped = name=="side" and mirror
        shot = cv2.flip(actual[name], 1) if flipped else actual[name]
        board[81:821,x:x+WIDTH] = ref
        board[81:821,x+WIDTH+4:x+2*WIDTH+4] = shot
        for text,a,b,scale,col in ((name.upper(),0,33,.8,(251,248,241)),
            (label,0,65,.55,(194,223,138)),
            ("UNREAL 5.9"+("   /   MIRRORED" if flipped else ""),WIDTH+4,65,.55,(109,188,248))):
            cv2.putText(board, text, (x+a,b), cv2.FONT_HERSHEY_SIMPLEX, scale, col, 1, cv2.LINE_AA)
    return board


def comparison(inp, shots, bounds=None, mirror=None):
    refs = reference_tiles(inp)
    if bounds is None or mirror is None:
        frame = framing(shots, refs, bounds)
        bounds = frame["bounds"]
        if mirror is None:
            mirror = frame["profile"] != inp.get("body_profile", "left")
    label = "MANNEQUIN" if inp.get("mannequin_source") else "ORIGINAL"
    return paired_board(refs, shot_tiles(shots, bounds), label, mirror)


def review_board(original, form, actual, mirror_form, mirror_actual, source_label, form_label):
    """Match both comparisons to the source direction without mirroring the original."""
    columns = ((original,source_label,False,(240,240,240)),
               (form,form_label,mirror_form,(194,223,138)),
               (actual,"UNREAL 5.9",mirror_actual,(109,188,248)))
    board = np.full((12+len(original)*794, 12+3*(WIDTH+12), 3), BACKGROUND, np.uint8)
    for row, name in enumerate(original):
        y = row*794
        view = "PROFILE" if name == "side" else name.upper()
        for col,(images,label,mirror,color) in enumerate(columns):
            x = 12+col*(WIDTH+12)
            flip = name == "side" and mirror
            text = f"{view}   /   {label}"+("   /   MIRRORED" if flip else "")
            text_width = cv2.getTextSize(text,cv2.FONT_HERSHEY_SIMPLEX,1,1)[0][0]
            cv2.putText(board,text,(x+3,y+34),cv2.FONT_HERSHEY_SIMPLEX,
                        min(.53,(WIDTH-10)/text_width),color,1,cv2.LINE_AA)
            board[y+47:y+787,x:x+WIDTH] = cv2.flip(images[name],1) if flip else images[name]
    return board


def mannequin_board(package, shots, capture, output, guides=None):
    """Pair the five visual design views with the same camera angles on the clay rig."""
    item = package.current("mannequin")
    views = item["views"]
    front = next((key for key in ("front_three_quarter_40_degrees_facing_image_left",
                                  "40_degrees_facing_image_left") if key in views), None)
    rear = next(((key, angle) for key, angle in (
        ("rear_three_quarter_140_degrees_facing_image_left",140),
        ("140_degrees_rear_three_quarter",140),
        ("rear_three_quarter_135_degrees_facing_image_left",135),
        ("135_degrees_rear_three_quarter",135)) if key in views), None)
    side = next((key for key in ("90_degree_profile_facing_image_left","left_profile",
                                 "left_profile_facing_image_left") if key in views), None)
    if not front or not rear or not side or not {"front","back"} <= views.keys():
        return False
    targets = ("front",front,side,rear[0],"back")
    yaws = (0,40,90,rear[1],180)
    cameras = ("clay_body_front","clay_body_040","clay_body_side",
               f"clay_body_{rear[1]:03d}","clay_body_back")
    if not set(cameras).issubset(capture.get("views", ())) or not set(cameras) <= capture.get("bounds",{}).keys():
        return False
    refs = [read(package.root/item["dir"]/views[key]["file"]) for key in targets]
    masks = [body_sheet.mannequin_mask(frame) for frame in refs]
    bounds = [np.flatnonzero(mask.any(1)) for mask in masks]
    if any(not len(rows) for rows in bounds):
        raise ValueError("No silhouette for mannequin comparison")
    guides = guides or {}
    crown = int(guides.get("crown",np.median([r[0] for r in bounds])))
    floor = int(guides.get("floor",np.median([r[-1]+1 for r in bounds])))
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
    actual = shot_tiles(shots,frame["bounds"])
    target = reference_tiles(inp)
    source_label = "ORIGINAL"
    if package and not package.current("body").get("supplied"):
        source_label = "GENERATED TURNAROUND"
    target_label = "MANNEQUIN" if inp.get("mannequin_source") else source_label
    result = paired_board(target,actual,target_label,frame["mirrored"])
    output = Path(output or render_work/"body_render_comparison.png")
    save(output, result)
    output.with_suffix(".json").write_text(json.dumps(frame, indent=2), encoding="utf-8")
    if inp.get("original_body"):
        original = dict(inp["original_body"],height_cm=inp["height_cm"])
        source = reference_tiles(original)
        direction = original.get("body_profile","left")
        flip = not keep_side and frame["profile"] != direction
        save(render_work/"original_render_comparison.png",paired_board(source,actual,source_label,flip))
        form_label = "MANNEQUIN"
        if package and "mannequin" in package.groups:
            form_label = ("SUPPLIED" if package.current("mannequin").get("supplied")
                          else "GENERATED") + " MANNEQUIN"
        grid = review_board(source,target,actual,inp.get("body_profile","left") != direction,
                            flip,source_label,form_label)
        save(render_work/"original_mannequin_render_comparison.png",grid)
    if package and "mannequin" in package.groups and (shots/"capture.json").is_file():
        capture = json.loads((shots/"capture.json").read_text(encoding="utf-8"))
        mannequin_board(package,shots,capture,render_work/"mannequin_comparison.png",
                        inp.get("mannequin_guides"))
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
