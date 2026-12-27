"""Build an inferred, seamless display mannequin from front, profile and back outlines."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d

from body_sheet import bands, calibration, foreground, load_panels, measure
from reference_package import Package, digest, require, turn_instructions
from reference_views import read, save
from scripts.ue.mhp_sweep import frames
import studio_sweep


def sections(masks, crown, floor):
    """Measure the gaps between limbs and the central span at each elevation."""
    h = floor - crown
    centers = {k: np.median(np.where(m[crown:crown+round(.11*h)])[1])
               for k,m in masks.items()}
    samples = []
    for i in range(h):
        r = crown + i
        trunk, gap, arms, outside = [], [], [], []
        for k in ("front","back"):
            runs = bands(masks[k][r])
            if not runs:
                continue
            mid = centers[k]
            # Paired legs can be separate even when a hand passes the hip.
            left = [(mid-b,mid-a) for a,b in runs if b<=mid][::-1]
            right = [(a-mid,b-mid) for a,b in runs if a>=mid]
            outer = (runs[-1][1]-runs[0][0])/2
            outside.append(outer)
            main = [(b-a)/2 for a,b in runs if a<mid<b]
            if main:
                trunk.append(main[0])
                gap.append(0.)
            elif i>.42*h and left and right:
                leg = np.mean([left[0],right[0]],axis=0)
                trunk.append(leg[1])
                gap.append(leg[0])
                left,right = left[1:],right[1:]
            if .19*h<i<.67*h and left and right:
                arms.append([(left[0][0]+right[0][0])/2,outer])
        side = np.flatnonzero(masks["side"][r])
        depth = ([side[0],side[-1]+1]-centers["side"]) if len(side) else [np.nan]*2
        av = lambda a: np.mean(a) if len(a) else np.nan
        arm = np.mean(arms,axis=0) if arms else [np.nan]*2
        samples.append((av(trunk),av(gap),av(outside),*arm,*depth))
    return np.array(samples).T / h


def smoothstep(v):
    v = np.clip(v,0,1)
    return v*v*(3-2*v)


def fitted_surface(directory, form, cm):
    """Reuse only a completed fit belonging to this revision, scale and measurement setup."""
    work = directory.parent
    files = ("config.resolved", "body_measurements", "surface_fit", "silhouette_fit", "surface_delta")
    paths = [work/(name+".json") for name in files]
    if not all(p.is_file() for p in paths):
        return None
    cfg, target, fit, silhouette = (json.loads(p.read_text(encoding="utf-8")) for p in paths[:-1])
    inp = cfg.get("input",{})
    revision, height, guides = form["mannequin_source"],form["height_cm"],form["body_guides"]
    if (inp.get("mannequin_source") != revision or target.get("height_cm") != height
            or inp.get("height_cm") != height or not np.isclose(silhouette.get("cm_per_pixel",-1),cm)
            or any(inp.get("body_guides",{}).get(k)!=v for k,v in guides.items())):
        return None
    if measure(dict(form))[0] != target.get("sections"):
        return None
    surface = json.loads(paths[-1].read_text(encoding="utf-8"))
    return fit["studio_pose"],silhouette["hand_scale"],surface


def template(directory, pose, hand_scale, surface=None):
    """Pose local LOD0 body and matching shoulder patch. Discard all face geometry."""
    import trimesh
    from scipy.spatial import cKDTree
    from body_skin import Skin
    body = Skin(directory/"body.glb")
    head = Skin(directory/"face.glb")
    if surface is not None:
        require(np.array_equal(surface["vertices"],body.vertices),
                "Surface fit has a different GLB template. Refresh the fit before previewing.")
        a = body.with_delta(surface["delta"]).pose(pose,hand_scale)
    else:
        a = body.pose(pose,hand_scale)
    b = head.pose({k:v for k,v in pose.items() if k.startswith("spine")})
    # Match in bind space since skin weights can change at the shared seam.
    distances,idx = cKDTree(body.vertices).query(head.vertices)
    shared = distances < .002
    require(shared.sum()>=30, "Use matching full-resolution UE body and head exports")
    b[shared] = a[idx[shared]]
    cut = body.pivot("neck_01",pose)[2]+.3*(body.pivot("head",pose)[2]-body.pivot("neck_01",pose)[2])
    triangles = head.triangles[b[head.triangles,2].max(axis=1)<cut]
    base = trimesh.Trimesh(np.vstack([a,b]).round(5),np.vstack([body.triangles,triangles+len(a)]))
    base.remove_unreferenced_vertices()
    base.merge_vertices(digits_vertex=4)
    distance, indices = cKDTree(a).query(base.vertices)
    arms = body.influence("upperarm_l")+body.influence("upperarm_r")
    base.vertex_attributes["arms"] = np.where(distance<.002,arms[indices],0.)
    edges = base.edges[trimesh.grouping.group_rows(base.edges_sorted,require_count=1)]
    rim = np.unique(edges)
    require(len(rim)==len(edges) and base.vertices[rim,2].min()>cut-2,
            "The preview needs a single open neck on the welded body")
    # Retain connectivity when ordering the neck opening.
    links = dict(edges)
    ring = [int(rim[0])]
    for _ in range(len(rim)-1):
        ring.append(links[ring[-1]])
    require(len(set(ring))==len(rim),"Unexpected neck topology")
    base.vertices[:,:2] *= -1
    return base, np.array(ring),body


def blank_head(mesh,ring,rows,height,align_profile=False):
    """Follow the observed cranium and chin with a rounded cap on the original neckline."""
    import trimesh
    v = mesh.vertices.copy()
    z = v[ring,2].mean()
    t = np.arange(rows.shape[1])/rows.shape[1]
    def curve(a):
        good = np.isfinite(a)
        return gaussian_filter1d(np.interp(t,t[good],a[good]),len(t)*.006)
    width,front,rear = [curve(rows[i]) for i in (0,5,6)]
    head_radius = np.median(width[(t>.035)&(t<.061)])
    depth_radius = np.median((rear-front)[(t>.035)&(t<.061)])/2
    # Smooth the measured radii, then force the crown to a single apex.
    r = v[ring,:2]
    neck_y = (r[:,1].min()+r[:,1].max())/2
    shift = neck_y-height*np.interp(1-z/height,t,(front+rear)/2)
    if align_profile:
        shift = 0.
    angles = np.unwrap(np.arctan2(*(r-(r.min(0)+r.max(0))/2).T[::-1]))
    theta = angles[0]+np.sign(angles[-1]-angles[0])*np.arange(len(ring))*2*np.pi/len(ring)
    rings, faces = [v],[mesh.faces]
    j = len(v)
    for h in np.linspace(z,height,68)[1:-1]:
        level = 1-h/height
        rx,lo,hi = (height*np.interp(level,t,a) for a in (width,front,rear))
        dome = np.sqrt(max(0,1-(1-level/.055)**2))
        weight = smoothstep((.104-level)/.045)
        rx += weight*(height*head_radius*dome-rx)
        depth = (hi-lo)/2
        depth += weight*(height*depth_radius*dome-depth)
        c = (lo+hi)/2+shift
        xy = np.c_[rx*np.cos(theta), c+depth*np.sin(theta)]
        fade = smoothstep((h-z)/(.021*height))
        xy = r + fade*(xy-r)
        rings.append(np.c_[xy,np.full(len(xy),h)])
        nxt = j+np.arange(len(xy))
        faces.extend([np.c_[ring,nxt,np.roll(nxt,-1)],np.c_[ring,np.roll(nxt,-1),np.roll(ring,-1)]])
        ring = nxt
        j += len(ring)
    rings.append([[0,c,height]])
    faces.append(np.c_[ring,np.roll(ring,-1),np.full(len(ring),j)])
    result = trimesh.Trimesh(np.vstack(rings),np.vstack(faces),process=False)
    result.fix_normals()
    require(result.is_watertight, "Open mannequin template")
    return result


def refine_display(base, ring, rows, height):
    """Keep the posed anatomy, correcting the outline of the suit around it."""
    from body_overlay import raster
    vertices = base.vertices
    x,y,z = vertices.T
    z -= z.min()
    x -= np.median(x[ring])
    n = rows.shape[1]
    t = np.arange(n)/n
    u = 1-z/height
    arm = smoothstep(base.vertex_attributes["arms"]/.8)

    def sample(values, sigma=.015):
        valid = np.isfinite(values)
        if valid.sum()<5:
            return np.zeros_like(x)
        curve = np.interp(t,t[valid],values[valid])
        return np.interp(u,t,gaussian_filter1d(curve,n*sigma))

    def span(faces, axis):
        mask,_ = raster((n,n),vertices,faces,axis,1,n/2,n,height/n)
        lo = mask.argmax(axis=1)/n-.5
        hi = .5-mask[:,::-1].argmax(axis=1)/n
        lo[~mask.any(1)] = hi[~mask.any(1)] = np.nan
        return lo,hi

    # Adjust upper arm and forearm girth about each local center. The arm
    # influence keeps these changes away from torso vertices at the same height.
    idx = np.clip(np.rint(u*n).astype(int),0,n-1)
    def arm_center(axis):
        weights = gaussian_filter1d(np.bincount(idx,arm,minlength=n),.012*n)
        sums = gaussian_filter1d(np.bincount(idx,arm*axis,minlength=n),.012*n)
        return (sums/np.maximum(weights,1e-6))[idx]
    narrowing = .16*arm*smoothstep((u-.218)/.075)*smoothstep((.463-u)/.07)
    y -= narrowing*(y-arm_center(y))
    x -= narrowing*(x-np.sign(x)*arm_center(abs(x)))
    lo,hi = span(base.faces,0)
    residual = rows[2]-(hi-lo)/2
    residual[(t<.161)|(t>.48)] = np.nan
    reach = np.clip(sample(residual,.010),-.012,.028)*height
    shoulder = smoothstep((u-.144)/.031)*smoothstep((.31-u)/.06)
    x += reach*np.sign(x)*smoothstep((.52-u)/.085)*np.maximum(
        arm,shoulder*smoothstep(abs(x)/(.075*height)))
    z += .008*height*np.exp(-((u-.19)/.041)**2)*smoothstep(abs(x)/(.08*height))

    # Use only the body triangles for the forward/back profile. A hand
    # over the hip must never push the entire torso backwards.
    core = base.faces[arm[base.faces].max(axis=1)<.35]
    lo,hi = span(core,1)
    blend = np.clip((y/height-sample(lo))/np.maximum(.025,sample(hi-lo)),0,1)
    shift = (1-blend)*sample(rows[5]-lo,.011)+blend*sample(rows[6]-hi,.011)
    y += height*np.clip(shift,-.022,.022)*(1-arm)*smoothstep((.50-u)/.10)
    # The body and shoulder patch meet across the upper torso. Blend the
    # anterior seam into a smooth garment envelope based on the side view.
    fx = abs(x)/height
    width = sample(np.where((t>.286)&(t<.38),rows[0],np.nan))
    arch = np.clip(fx/np.maximum(.058,width),0,1)
    contour = sample(rows[5],.008) + .038*arch**2
    # Keep the center line slightly behind the paired areas of projection.
    fullness = np.exp(-((u-.253)/.037)**2)
    contour += fullness*(.005-.016*np.exp(-((fx-.036)/.025)**2))
    fabric = (1-arm)*smoothstep((.080-fx)/.024)*smoothstep((-y/height-.008)/.02)
    fabric *= smoothstep((u-.185)/.032)*smoothstep((.32-u)/.038)
    y += fabric*height*np.clip(contour-y/height,-.012,.012)*.86
    # Blend the scan's neck opening into the smaller display-form collar.
    # Match the measured throat and nape at the rim, not the head's width.
    neck = smoothstep((.171-u)/.024)
    target_lo,target_hi = (height*np.interp(np.mean(u[ring]),t,a) for a in rows[5:7])
    span = np.ptp(y[ring])
    if np.isfinite(target_lo+target_hi) and span>0:
        desired = target_lo+(y-y[ring].min())*(target_hi-target_lo)/span
        y += neck*np.clip(desired-y,-.02*height,.02*height)
    x *= 1-.20*neck
    # Keep the hips and feet close to their source spacing.
    x += .005*height*np.sign(x)*(1-arm)*np.exp(-((u-.48)/.068)**2)*smoothstep(fx/.09)
    x -= np.sign(x)*smoothstep((u-.89)/.078)*np.clip(-y/height,0,.12)*.23*height


def mesh(masks,crown,floor,height,directory,fitted=None):
    """Match a skinned base to measured spans while keeping local anatomical detail."""
    from body_overlay import raster
    from scipy.interpolate import PchipInterpolator
    rows = sections(masks,crown,floor)
    pose = dict(spine_forward_deg=4.,arms_down_deg=6.5,arms_back_deg=0.,
                hand_down_deg=9.,elbow_back_deg=35.,leg_spread_deg=-1.6)
    base,ring,skin = template(directory,*(fitted or (pose,.86)))
    v = base.vertices
    if fitted:
        refine_display(base,ring,rows,height)
        return finish(base,ring,rows,height)
    shoulder = skin.pivot("upperarm_l",pose)[2]
    knee = skin.pivot("calf_l",pose)[2]
    hip = skin.pivot("thigh_l",pose)[2]
    z0 = v[:,2].min()
    neck = v[ring,2].mean()
    scale = height/skin.pivot("head",pose)[2]*.90
    v[:,:2] *= scale
    v[:,2] = PchipInterpolator([z0,knee,hip,shoulder,neck],
                               np.array([0,.302,.535,.787,.859])*height)(v[:,2])
    v[:,0] -= np.median(v[ring,0])
    v[:,1] -= .004*height
    # Fit the body in the orthographic cameras using a smooth change per
    # elevation. Ignore the sleeves where they conceal the torso.
    h = floor-crown
    t = np.arange(h)/h
    x,y,z = v.T
    u = 1-z/height
    arm = smoothstep(base.vertex_attributes["arms"]/.75)
    core = base.faces[arm[base.faces].max(1)<.4]
    def sample(a,sigma=.01):
        good = np.isfinite(a)
        require(good.sum()>4,"No usable section spans")
        smooth = gaussian_filter1d(np.interp(t,t[good],a[good]),sigma*h)
        return np.interp(u,t,smooth)
    def extent(axis,triangles):
        mask,_ = raster((h,h),v,triangles,axis,1,h/2,h,height/h)
        lo = (mask.argmax(axis=1)-h/2)/h
        hi = .5-mask[:,::-1].argmax(axis=1)/h
        lo[~mask.any(1)] = hi[~mask.any(1)] = np.nan
        return lo,hi
    width,gap,outline,inner,outer,front,rear = rows
    lo,hi = extent(1,core)
    delta0,delta1 = sample(front-lo),sample(rear-hi)
    amount = np.clip((y/height-sample(lo))/np.maximum(.02,sample(hi-lo)),0.,1.)
    dy = np.clip(delta0+(delta1-delta0)*amount,-.045,.045)
    y += height*dy*(1-arm)
    # Soften the transition from neck to shoulders. Attach the neck to
    # the observed base of the blank head before building the crown.
    blend = smoothstep((.185-u)/.043)
    cx = np.mean(x[ring])
    cy = (y[ring].max()+y[ring].min())/2
    neck_center = np.interp(.141,t,(front+rear)/2)
    y += blend*(neck_center*height-cy)
    x -= blend*cx
    x *= 1-.12*blend
    # A narrow arm should retain the articulation of the wrist and fingers.
    lo,hi = extent(0,base.faces)
    reach = np.where(np.isfinite(outer),outer-(hi-lo)/2,np.nan)
    x += np.sign(x)*height*arm*np.clip(sample(reach,.017),-.025,.025)
    lo,hi = extent(0,core)
    desired = width.copy()
    desired[(t<.30)&(t>.198)] = np.nan
    body = (hi-lo)/2
    delta = np.clip(sample(desired-body,.014),-.018,.018)
    fraction = np.clip(abs(x)/height/np.maximum(sample(body),.02),0,1)
    x += np.sign(x)*height*delta*fraction*(1-arm)*smoothstep((u-.27)/.06)
    # Keep the full hand and foot topology. Angle the feet toward the front.
    foot = smoothstep((u-.88)/.085)
    x -= np.sign(x)*foot*np.clip(-y/height+.018,0,.13)*.33*height
    return finish(base,ring,rows,height)


def finish(base,ring,rows,height):
    from scipy.sparse import csr_matrix
    # Smooth local surface detail into one opaque grey display suit. The
    # underlying project meshes and all animation weights stay unchanged.
    figure = blank_head(base,ring,rows,height)
    a,b = figure.edges.T
    mat = csr_matrix((np.ones(len(a)),(a,b)),shape=(len(figure.vertices),)*2)
    mat = mat.multiply(1/np.maximum(1,mat.sum(axis=1).A1)[:,None]).tocsr()
    points = figure.vertices.copy()
    x,y,z = points.T
    torso = (abs(x)<.11*height)&(z>.455*height)&(z<.825*height)
    # Diffuse fine detail across the suit while preserving the extremities.
    for n in range(38):
        active = (n<3) | (torso & (n<23)) | ((z>.79*height)&(z<.88*height))
        points += (.42*active[:,None])*(mat@points-points)
    points[:,2] -= points[:,2].min()
    points *= height/np.ptp(points[:,2])
    return points,figure.faces


def prepare(package,options):
    entry = package.current("mannequin")
    require(entry and entry["state"] in ("proportions","approved"), "Inspect a mannequin first")
    height = options["height_cm"]
    require(100<=height<=250,"Supply standing height in cm")
    form = dict(package.mannequin_input(entry), height_cm=height, body_guides=options.get("mannequin_guides",{}))
    masks = {k:foreground(p) for k,p in load_panels(form).items()}
    crown,floor,cm = calibration(form,masks)
    directory = Path(options["mannequin_template"])
    fitted = fitted_surface(directory,form,cm)
    print("Using fitted GLB and studio pose" if fitted else "Using neutral GLB and projected outlines")
    vertices,faces = mesh(masks,crown,floor,height,directory,fitted)
    folder = package.root/entry["dir"]/"turn"
    folder.mkdir(exist_ok=True)
    np.savez(folder/"mesh.npz",vertices=vertices,faces=faces)
    (folder/"instructions.txt").write_text(turn_instructions(package.spec,entry.get("directions",[])),encoding="utf-8")
    return folder


def inspect_frame(img,angle):
    require(img.shape==(1000,512,4),f"Expected a 512 x 1000 RGBA render at {angle} degrees")
    mask = img[:,:,3] >= 128
    y,x = np.where(mask)
    require(len(y) and min(x.min(),y.min(),511-x.max(),999-y.max())>1,
            f"Empty or clipped mannequin at {angle} degrees")
    top,floor = int(y.min()),int(y.max()+1)
    return mask, dict(angle_deg=angle, crown_px=top, floor_px=floor,
                      width_px=int(x.max()+1-x.min()),area_px=len(y))


def review(folder,revision,height,character):
    # Retain the individual alpha masks at full scale. These are projections
    # of the design, never additional independent observations of the subject.
    meta = dict(revision=revision,height_cm=height,source="inferred mannequin",
                profile="left",sweep_step_deg=10,sweep=[],mesh_sha256=digest(folder/"mesh.npz"))
    data, hashes, silhouettes = [], set(), {}
    for angle,_ in frames(10):
        path = folder/f"frame_{angle:03d}.png"
        img = read(path)
        mask,item = inspect_frame(img,angle)
        sha = digest(path)
        require(sha not in hashes,f"Duplicate mannequin render at {angle} degrees")
        hashes.add(sha)
        if meta["sweep"]:
            start = meta["sweep"][0]
            require(all(abs(item[k]-start[k])<=2 for k in ("crown_px","floor_px")),
                    f"Scale or floor changed at {angle} degrees")
        silhouettes[f"deg_{angle:03d}"] = mask
        meta["sweep"].append(dict(item,view=path.name,sha256=sha))
        alpha = img[:,:,3:4].astype(np.float32)/255
        matte = np.rint(img[:,:,:3]*alpha+80*(1-alpha)).astype(np.uint8)
        data.append(cv2.imencode(".png",matte)[1].tobytes())
    with TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp)
        save(out/"turn.png",studio_sweep._contact(meta,data,"MANNEQUIN   /   INFERRED HALF TURN"))
        page = studio_sweep._html(character+" / Inferred mannequin",meta,data)
        (out/"turn.html").write_text(page,encoding="utf-8")
        movie = studio_sweep._loop(out,data,half_turn=True)
        movie = movie.rename(out/("turn"+movie.suffix))
        np.savez_compressed(out/"silhouettes.npz",**silhouettes)
        meta["video"] = movie.name
        (out/"turn.json").write_text(json.dumps(meta,indent=2),encoding="utf-8")
        for file in ("turn.png","turn.html",movie.name,"silhouettes.npz","turn.json"):
            (out/file).replace(folder/file)
    return folder/"turn.png"


def run(config, angles=None):
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    options = cfg["input"]
    package = Package(config.parent/options["reference_package"])
    options["mannequin_template"] = config.parent/options["mannequin_template"]
    folder = prepare(package,options)
    entry = package.current("mannequin")
    if angles:
        previous = json.loads((folder/"turn.json").read_text(encoding="utf-8"))
        require(previous["mesh_sha256"]==digest(folder/"mesh.npz") and
                previous["revision"]==entry["id"], "Mannequin changed. Render all angles.")
    script = Path(__file__).resolve().parent/"scripts"/"blender"/"render_mannequin.py"
    subprocess.run([str(config.parent/cfg["paths"]["blender"]),"-b","--factory-startup",
                    "--python-exit-code","1","-P",str(script),"--",str(folder/"mesh.npz"),str(folder),
                    *map(str,angles or [])],check=True)
    return review(folder,entry["id"],options["height_cm"],package.spec["name"])


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config",type=Path)
    cli.add_argument("--angles",nargs="+",type=int,choices=range(0,181,10),
                     help="Re-render specific frames of the same mannequin")
    args = cli.parse_args()
    print(run(args.config.resolve(),args.angles))
