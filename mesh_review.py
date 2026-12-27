"""Review five local Blender projections against the approved mannequin design."""
import argparse
import json
from pathlib import Path
import subprocess

import cv2
import numpy as np
from scipy.spatial import cKDTree

from body_overlay import paint
from body_sheet import mannequin_mask
from reference_package import Package, digest, require
from reference_views import read, save
from render_comparison import BACKGROUND, WIDTH, tile


def source_views(work):
    cfg = json.loads((work/"config.resolved.json").read_text(encoding="utf-8"))
    inp = cfg["input"]
    package = Package(inp["reference_package"])
    require(package.bind({}) == cfg.get("reference_revision"), "Reference package changed. Refit first.")
    item = package.current("mannequin")
    require(item and item.get("state") == "approved" and item["id"] == inp.get("mannequin_source"),
            "Use the approved mannequin selected for this fit")
    refs = {}
    for key, view in item["views"].items():
        if key == "front":
            angle = 0
        elif key == "back":
            angle = 180
        elif key in ("90_degree_profile_facing_image_left","left_profile","left_profile_facing_image_left"):
            angle = 90
        elif key in ("40_degrees_facing_image_left","front_three_quarter_40_degrees_facing_image_left"):
            angle = 40
        elif key in ("rear_three_quarter_140_degrees_facing_image_left","140_degrees_rear_three_quarter"):
            angle = 140
        elif key in ("135_degrees_rear_three_quarter","rear_three_quarter_135_degrees_facing_image_left"):
            angle = 135
        else:
            continue
        require(angle not in refs, "Ambiguous reference angle")
        refs[angle] = (package.root/item["dir"]/view["file"],key)
    require(len(refs)==5 and {0,40,90,180} <= refs.keys(), "Need the five known mannequin views")
    return inp, dict(sorted(refs.items()))


def limits(mask):
    y,x = np.nonzero(mask)
    require(len(y)>0 and min(x.min(),y.min(),mask.shape[1]-1-x.max(),len(mask)-1-y.max())>0,
            "Empty or clipped figure")
    return int(y.min()),int(y.max()+1)


def center(mask,crown,floor):
    # A single translation per camera using the median horizontal center
    # between waist and hips. Include detached arms symmetrically.
    h = floor-crown
    rows = mask[round(crown+.34*h):round(crown+.48*h)]
    centers = [np.median(np.flatnonzero(row))+.5 for row in rows if row.any()]
    require(len(centers)>0,"No torso to center")
    return float(np.median(centers))


def boundary(mask, x, floor, cm):
    erosion = cv2.erode(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3)))
    yy,xx = np.nonzero(mask & (erosion == 0))
    return np.column_stack((xx+.5-x,floor-yy-.5))*cm


def best_horizontal_shift(reference, shot):
    """Maximize IoU at fixed scale by maximizing intersection along one row of shifts."""
    # The masks already have blank side margins wider than either projection.
    # Keep the entire silhouette in the window so union area cannot be cropped.
    cols = np.flatnonzero(shot.any(axis=0))
    left, right = int(cols[0]), int(cols[-1])+1
    columns = np.flatnonzero(reference.any(axis=0))
    start = max(0,int(columns[0])-(right-left))
    stop = min(reference.shape[1],int(columns[-1])+1+(right-left))
    scores = cv2.matchTemplate(reference[:,start:stop].astype(np.uint8),
                               shot[:,left:right].astype(np.uint8),cv2.TM_CCORR)[0]
    # Intersection counts are integers. Resolve ties near the original position.
    offsets = np.flatnonzero(np.rint(scores)==np.rint(scores.max()))+start-left
    return int(offsets[np.argmin(abs(offsets))])


def compare(reference, actual, source_bounds, render_bounds, height, register=False):
    """Use native contour coordinates for distances and the reference grid for IoU."""
    top, floor = source_bounds
    crown, base = render_bounds
    rx, ax = center(reference,top,floor),center(actual,crown,base)
    cm, acm = height/(floor-top),height/(base-crown)
    r = boundary(reference,rx,floor,cm)
    a = boundary(actual,ax,base,acm)
    scale = acm/cm
    pad = int(np.ceil(max(actual.shape)*scale))
    matrix = np.array([[scale,0,pad+rx-.5-(ax-.5)*scale],[0,scale,floor-.5-(base-.5)*scale]])
    ref = np.pad(reference,((0,0),(pad,pad)))
    shot = cv2.warpAffine(actual.astype(np.uint8),matrix,ref.shape[::-1],
                          flags=cv2.INTER_NEAREST).astype(bool)
    require(not shot[[0,-1]].any(),"Render extends past reference height")
    if register:
        shift = best_horizontal_shift(ref,shot)
        shot = np.roll(shot,shift,axis=1)
        a[:,0] += shift*cm
    forward = cKDTree(a).query(r)[0]
    reverse = cKDTree(r).query(a)[0]
    stats = dict(iou=float((ref&shot).sum()/(ref|shot).sum()),
                 mean_edge_cm=float((forward.mean()+reverse.mean())/2),
                 p95_edge_cm=float(np.percentile(np.r_[forward,reverse],95)),
                 source_center_px=rx,render_center_px=ax,
                 reference_to_render_cm=float(forward.mean()),render_to_reference_cm=float(reverse.mean()))
    if register:
        stats.update(shift_reference_px=shift,shift_cm=shift*cm,aligned_render_center_px=ax-shift/scale)
    return stats,ref,shot,pad


def label(panel,text,x,y,color=(236,236,236),size=.64):
    cv2.putText(panel,text,(x,y),cv2.FONT_HERSHEY_SIMPLEX,size,color,1,cv2.LINE_AA)


def render_wire(folder, work, angles):
    config = json.loads((work/"config.resolved.json").read_text(encoding="utf-8"))
    script = Path(__file__).resolve().parent/"scripts"/"blender"/"render_mannequin.py"
    mesh = folder/"mesh.npz"
    with np.load(mesh,allow_pickle=False) as data:
        triangles = len(data["faces"])
    with (folder/"wire.log").open("w") as log:
        subprocess.run([config["paths"]["blender"],"-b","--factory-startup","--python-exit-code","1",
                        "-P",str(script),"--",str(mesh),str(folder),*map(str,angles),"--wire"],
                        check=True,stdout=log,stderr=subprocess.STDOUT)
    return dict(mesh_sha256=digest(mesh),triangle_count=triangles,board="mesh_wireframe.png")


def composite(render,background):
    opacity = render[:,:,3:4].astype(np.float32)/255.
    return np.rint(render[:,:,:3]*opacity+np.asarray(background)*(1-opacity)).astype(np.uint8)


def add_wire_column(board, index, folder, view, ref, source, render, camera):
    angle = view["angle_deg"]
    wirefile = folder/f"wire_{angle:03d}.png"
    image = read(wirefile)
    require(image.shape == (2000,1024,4),"Expected a double resolution wire frame")
    wire_mask = cv2.resize(image[:,:,3],(512,1000),interpolation=cv2.INTER_AREA)>=128
    alpha = render[:,:,3]>=128
    overlap = float((wire_mask&alpha).sum()/(wire_mask|alpha).sum())
    require(overlap > .975,f"Wireframe at {angle} degrees does not match the shaded frame")
    view.update(wire_frame=wirefile.name,wire_sha256=digest(wirefile),wire_shaded_iou=overlap)
    # Average subpixels first to retain fine edges, then apply one identical
    # translation to both Blender passes. The camera scale stays fixed.
    lines = cv2.resize(composite(image,(27,19,13)),(512,1000),interpolation=cv2.INTER_AREA)
    mid = view["render_center_px"]
    direction = "ABOUT " if view["approximate_reference"] else ""
    panels = (
        (ref[:,:,:3],view["source_center_px"],source,f"APPROVED   /   {direction}",(194,223,138)),
        (composite(render,80),mid,camera,"SHADED   /   ",(109,188,248)),
        (lines,mid,camera,"WIREFRAME   /   ",(239,226,128)),
    )
    x = 12+index*534
    for row,(picture,center_x,rows,title,color) in enumerate(panels):
        y = 75+row*1060
        factor = (camera[1]-camera[0])/(rows[1]-rows[0])
        matrix = np.array([[factor,0,261-center_x*factor],[0,factor,camera[0]-rows[0]*factor]])
        board[y+48:y+1048,x:x+522] = cv2.warpAffine(
            picture,matrix,(522,1000),borderMode=cv2.BORDER_REPLICATE)
        label(board,f"{title}{angle} DEG",x+10,y+33,color,.79)


def rank_view(trial, nominal):
    return trial["iou"],-abs(trial["angle_deg"]-nominal),-abs(trial["shift_cm"])


def register_obliques(folder, report, references):
    """Compare approximate references to a complete, fixed-scale turn without changing the fit."""
    files = {a:folder/f"frame_{a:03d}.png" for a in range(0,181,10)}
    missing = [a for a,p in files.items() if not p.is_file()]
    if missing:
        return dict(available=False,missing_angles_deg=missing)
    manifest = folder/"turn.json"
    hashes = {}
    if manifest.is_file():
        turn = json.loads(manifest.read_text(encoding="utf-8"))
        hashes = {v["angle_deg"]:v["sha256"] for v in turn.get("sweep",[]) if "sha256" in v}
        if (folder/"mesh.npz").is_file() and turn.get("mesh_sha256") and (
                turn["mesh_sha256"]!=digest(folder/"mesh.npz")):
            return dict(available=False,reason="Mesh changed since the turn was rendered")
    camera,source = report["render_rows"],report["reference_rows"]
    results = dict(available=True,step_deg=10,board="mesh_obliques.png",views=[])
    board = np.full((1720,12+5*(WIDTH+12),3),BACKGROUND,np.uint8)
    label(board,"OBLIQUE VIEWS   /   Closest outline in the 10 degree sweep",16,38,size=.86)
    label(board,"Same scale and floor. Only angle and horizontal position vary.",16,76)
    label(board,"An outline can confuse front and back. The overlay keeps the intended side.",1110,38)
    label(board,"Cyan   /   reference       Amber   /   mesh",1110,76)
    sweep = {}
    for angle,path in files.items():
        shot = read(path)
        require(shot.shape==(1000,512,4),f"Expected 512 x 1000 RGBA frame at {angle} degrees")
        alpha = shot[:,:,3]>=128
        require(max(abs(a-b) for a,b in zip(limits(alpha),camera))<=2,
                f"Camera scale or floor changed at {angle} degrees")
        sha = digest(path)
        if hashes and hashes.get(angle)!=sha:
            return dict(available=False,reason=f"Frame at {angle} degrees does not match the turn")
        sweep[angle] = alpha,sha
    for index,nominal in enumerate(v for v in report["views"] if v["approximate_reference"]):
        angle = nominal["angle_deg"]
        ref,mask = references[angle]
        trials = []
        for candidate,(alpha,sha) in sweep.items():
            stats = compare(mask,alpha,source,camera,report["height_cm"],register=True)[0]
            stats.update(angle_deg=candidate,sha256=sha)
            trials.append(stats)
        best = max(trials,key=lambda t:rank_view(t,angle))
        # A front and rear three-quarter view can have nearly identical outlines.
        # Retain the unrestricted result and separately respect the known facing.
        facing = max((t for t in trials if (t["angle_deg"]-90)*(angle-90)>0),
                     key=lambda t:rank_view(t,angle))
        chosen = best["angle_deg"]
        side = facing["angle_deg"]
        results["views"].append(dict(nominal_deg=angle,nominal_iou=nominal["iou"],
            closest_deg=chosen,registered_iou=best["iou"],unmatched_fraction=1-best["iou"],
            mean_edge_cm=best["mean_edge_cm"],p95_edge_cm=best["p95_edge_cm"],
            shift_cm=best["shift_cm"],facing_preserved=chosen==side,same_facing=facing,trials=trials))
        _,r,a,pad = compare(mask,sweep[side][0],source,camera,report["height_cm"],register=True)
        outline = paint(np.full((*r.shape,3),55,np.uint8),r,a)
        captions = (
            (f"APPROVED   /   ABOUT {angle} DEG",tile(ref,best["source_center_px"],*source)),
            (f"NOMINAL {angle} DEG   /   {nominal['iou']:.1%}",
             tile(composite(read(folder/nominal["frame"]),80),nominal["render_center_px"],*camera)),
            (f"CLOSEST {chosen} DEG   /   {best['iou']:.1%}",
             tile(composite(read(files[chosen]),80),best["aligned_render_center_px"],*camera)),
            (f"SAME SIDE {side} DEG   /   {facing['iou']:.1%}",
             tile(composite(read(files[side]),80),facing["aligned_render_center_px"],*camera)),
            (f"MEAN EDGE   /   {facing['mean_edge_cm']:.2f} cm",
             tile(outline,best["source_center_px"]+pad,*source)))
        for column,(caption,panel) in enumerate(captions):
            x,y = 12+column*(WIDTH+12),95+index*805
            label(board,caption,x+2,y+32)
            board[y+49:y+789,x:x+WIDTH] = panel
    save(folder/results["board"],board)
    return results


def wire_turn(folder, mesh_hash):
    """Cross-check every wireframe against its same-camera shaded projection."""
    from tempfile import TemporaryDirectory
    import studio_sweep
    meta = dict(mesh_sha256=mesh_hash, profile="left", sweep_step_deg=10, sweep=[])
    frames = []
    for angle in range(0,181,10):
        path = folder/f"wire_{angle:03d}.png"
        full = read(path)
        require(full.shape==(2000,1024,4),"Incorrect wire resolution")
        alpha = read(folder/f"frame_{angle:03d}.png")[:,:,3]>=128
        reduced = cv2.resize(full,(512,1000),interpolation=cv2.INTER_AREA)
        mask = reduced[:,:,3]>=128
        overlap = (mask&alpha).sum()/max(1,(mask|alpha).sum())
        require(overlap>.975,f"Wireframe drift at {angle} degrees")
        meta["sweep"].append(dict(angle_deg=angle,view=path.name,sha256=digest(path),iou=float(overlap)))
        frames.append(cv2.imencode(".png",composite(full,66))[1].tobytes())
    require(len({v["sha256"] for v in meta["sweep"]})==19,"Duplicate wireframes")
    with TemporaryDirectory(dir=folder) as tmp:
        movie = studio_sweep._loop(Path(tmp),frames,half_turn=True)
        meta["video"] = "wire_turn"+movie.suffix
        movie.replace(folder/meta["video"])
    save(folder/"wire_turn.png",studio_sweep._contact(meta,frames,"VISIBLE TRIANGLES   /   FITTED MESH"))
    (folder/"wire_turn.html").write_text(studio_sweep._html("Wireframe",meta,frames),encoding="utf-8")
    (folder/"wire_turn.json").write_text(json.dumps(meta,indent=2),encoding="utf-8")
    return meta["video"]


def run(folder,work,wire=False):
    folder,work = Path(folder),Path(work)
    inp, paths = source_views(work)
    height = inp["height_cm"]
    guides = inp.get("mannequin_guides") or inp.get("body_guides",{})
    board = np.full((1690, 12+3*(2*WIDTH+28),3),BACKGROUND,np.uint8)
    edges = np.full((840,12+5*(WIDTH+12),3),BACKGROUND,np.uint8)
    report = dict(mannequin_source=inp["mannequin_source"],height_cm=height,views=[])
    obliques = {}
    if wire:
        complete = (folder/"turn.json").is_file() and all(
            (folder/f"frame_{a:03d}.png").is_file() for a in range(0,181,10))
        angles = sorted(set(range(0,181,10)) | set(paths)) if complete else paths
        report["wire"] = render_wire(folder,work,angles)
        if complete:
            report["wire"]["video"] = wire_turn(folder,report["wire"]["mesh_sha256"])
            from vertex_tracks import run as track_vertices
            report["wire"]["projections"] = track_vertices(folder)
        wires = np.full((3*1060+75,12+5*534,3),BACKGROUND,np.uint8)
        count = report["wire"]["triangle_count"]
        label(wires,f"FITTED MESH    /    {count:,} input triangles    /    {height:g} cm",
              22,49,size=1.05)
        label(wires,"All views at one scale.   Oblique reference angles are approximate.",
              1440,47,size=.84)
    for index,(angle,(path,key)) in enumerate(paths.items()):
        file = folder/f"frame_{angle:03d}.png"
        ref,render = read(path),read(file)
        require(render.shape==(1000,512,4),f"Expected 512 x 1000 RGBA frame at {angle} degrees")
        mask = mannequin_mask(ref)
        alpha = render[:,:,3]>=128
        bounds = limits(alpha)
        if index == 0:
            first,last = limits(mask)
            source = int(guides.get("crown",first)),int(guides.get("floor",last))
            require(0<=source[0]<source[1]<=len(mask),"Check mannequin crown and floor")
            camera = bounds
            report.update(reference_rows=source,render_rows=camera)
        require(max(abs(a-b) for a,b in zip(bounds,camera)) <= 2, "Camera scale or floor changed")
        stats,r,a,pad = compare(mask,alpha,source,camera,height)
        approximate = angle not in (0,90,180)
        if approximate:
            obliques[angle] = ref,mask
        report["views"].append(dict(angle_deg=angle,approximate_reference=approximate,
                                    source=key,frame=file.name,sha256=digest(file),**stats))
        matte = composite(render,80)
        left = tile(ref,stats["source_center_px"],*source)
        right = tile(matte,stats["render_center_px"],*camera)
        x = 12+(index%3)*(2*WIDTH+28)
        y = 845*(index//3)
        direction = "ABOUT " if approximate else ""
        if wire:
            add_wire_column(wires,index,folder,report["views"][-1],ref,source,render,camera)
        label(board,f"APPROVED   /   {direction}{angle} DEG",x+5,y+35,(194,223,138))
        label(board,f"BLENDER   /   {angle} DEG",x+WIDTH+10,y+35,(109,188,248))
        board[y+50:y+790,x:x+WIDTH] = left
        board[y+50:y+790,x+WIDTH+4:x+2*WIDTH+4] = right
        metric = f"Overlap {stats['iou']:.1%}      Mean edge {stats['mean_edge_cm']:.2f} cm"
        label(board,metric,x+5,y+820)
        ex = 12+index*(WIDTH+12)
        label(edges,f"{direction}{angle} DEG",ex,y=34)
        blank = np.full((*r.shape,3),55,np.uint8)
        outline = paint(blank,r,a)
        edges[48:788,ex:ex+WIDTH] = tile(outline,pad+stats["source_center_px"],*source)
        label(edges,metric,ex,820,size=.55)
    x = 40+2*(2*WIDTH+28)
    for j,text in enumerate(("FITTED MESH    /    FIVE VIEWS",
        f"Normalized standing height {height:g} cm",
        "The mannequin angles at the two oblique views are approximate.",
        "Pose and camera differences affect the outlines.",
        "Cyan   /   approved mannequin", "Amber   /   Blender projection", "White   /   shared contour")):
        label(board,text,x,1060+55*j,((229,219,38) if j==4 else (61,163,255) if j==5 else (240,240,240)),
              .9 if j==0 else .66)
    report["oblique_registration"] = register_obliques(folder,report,obliques)
    save(folder/"mesh_review.png",board)
    save(folder/"mesh_contours.png",edges)
    if wire:
        save(folder/"mesh_wireframe.png",wires)
    (folder/"mesh_review.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("work",type=Path)
    cli.add_argument("--wire",action="store_true",help="Also render visible triangle edges with Blender")
    args = cli.parse_args()
    report = run(args.folder,args.work,args.wire)
    for data in report["views"]:
        print(f"{data['angle_deg']:3} deg   IoU {data['iou']:.1%}   Edge {data['mean_edge_cm']:.2f} cm")
    diagnostic = report["oblique_registration"]
    for view in diagnostic.get("views",[]):
        side = view["same_facing"]
        print(f"About {view['nominal_deg']} deg   closest {view['closest_deg']} deg "
              f"({view['registered_iou']:.1%})   same side {side['angle_deg']} deg "
              f"({side['iou']:.1%})   Edge {side['mean_edge_cm']:.2f} cm")
    if not diagnostic["available"]:
        print("Oblique registration skipped.",diagnostic.get("reason","Incomplete 10 degree sweep."))
