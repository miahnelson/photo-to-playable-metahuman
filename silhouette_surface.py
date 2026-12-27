"""Fit the torso of the actual posed rig to both edges of a calibrated profile."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize_scalar
from scipy.sparse import csr_matrix
from body_skin import Skin
from silhouette_fit import Silhouettes
from body_overlay import raster


def smooth(x):
    t = np.clip(x,0.,1.)
    return t*t*(3-2*t)


def relax(vertices, triangles, dy, weight, steps=20):
    """Diffuse depth on the welded surface, holding taper boundaries fixed."""
    points, ids = np.unique(vertices.round(4), axis=0, return_inverse=True)
    ids = ids.ravel()
    grouped = ids[triangles]
    source, dest = grouped.ravel(), np.roll(grouped,-1,axis=1).ravel()
    graph = csr_matrix((np.ones(len(source)),(source,dest)),shape=(len(points),)*2)
    graph = graph.maximum(graph.T)
    graph.data[:] = 1.
    count = np.bincount(ids)
    current = np.bincount(ids,weights=vertices[:,1]+dy)/count
    blend = .5*np.bincount(ids,weights=weight)/count
    neighbors = graph.sum(axis=1).A1
    blend[neighbors==0] = 0.
    for _ in range(steps):
        current += blend*((graph @ current)/np.maximum(neighbors,1)-current)
    return np.where(weight>0.,current[ids]-vertices[:,1],0.)


def limits(mask, rows, origin, sign, cm):
    """Return posterior and anterior coordinates in the same UE frame, in cm."""
    m = mask[rows]
    if not m.any(1).all():
        raise ValueError("The torso is missing at one or more heights")
    sides = np.c_[m.argmax(1)+.5, m.shape[1]-.5-m[:,::-1].argmax(1)]
    return np.sort(sign*cm*(sides-origin),axis=1)


def constrain_depth(vertices, triangles, dy, movable):
    """Project depth onto local triangle orientation constraints, welding UV seams.

    Changing just Y makes the dot product of each old and new area normal
    linear in the three offsets. Only relax points on endangered triangles.
    The caller still checks all faces before accepting any displacement.
    """
    _, ids = np.unique(vertices.round(4), axis=0, return_inverse=True)
    ids = ids.ravel()
    groups = ids[triangles]
    count = np.bincount(ids)
    free = np.bincount(ids, weights=movable) == count
    offset = free * np.bincount(ids, weights=dy) / count
    a,b,c = vertices[triangles].transpose(1,0,2)
    u,w = b-a,c-a
    normal = np.cross(u,w)
    area2 = (normal**2).sum(1)
    gb = w[:,2]*normal[:,0]-w[:,0]*normal[:,2]
    gc = u[:,0]*normal[:,2]-u[:,2]*normal[:,0]
    gradient = np.c_[-gb-gc, gb, gc]*free[groups]
    norm = (gradient**2).sum(1)
    for _ in range(40):
        deficit = -.82*area2-(gradient*offset[groups]).sum(1)
        bad = (deficit>0) & (area2>1e-9) & (norm>0)
        if not bad.any():
            break
        idx = groups[bad].ravel()
        step = gradient[bad]*(deficit[bad]/norm[bad])[:,None]
        offset += np.bincount(idx, weights=step.ravel(), minlength=len(count))/np.maximum(
            np.bincount(idx, minlength=len(count)),1)
    return offset[ids]


def upper_posture(model, target, params, head):
    """Align the visible front of the shoulder and collar before fitting the bust.

    The collar crosses two skinned meshes. Include both, excluding the hair.
    Keep the arms' forward reach and the head's viewing direction.
    """
    pose = params["studio_pose"]
    sign,cm = model.sign["side"], model.cm
    origin = model.origin["side"]+sign*params["side_offset_cm"]/cm
    mask = model.masks["side"]
    chest = target["sections"]["Chest"]["z_cm"]
    h = target["height_cm"]
    shoulder = model.skin.pivot("upperarm_l")[2]
    lower = max(chest+.043*h, shoulder-.01*h)
    upper = min(shoulder+.035*h, .836*h)
    rows = np.arange(round(model.floor-upper/cm),round(model.floor-lower/cm))
    if len(rows)<3:
        return pose
    reference = limits(mask,rows,origin,sign,cm)[:,1]
    lever = shoulder-model.skin.pivot("spine_04")[2]
    length = shoulder-model.skin.pivot("hand_l",pose)[2]
    def candidate(angle):
        arm = pose.get("arms_back_deg",0.)+angle*lever/max(length,.1*h)
        return dict(pose,spine_04_forward_deg=float(angle),arms_back_deg=float(np.clip(arm,-10.,15.)))
    def cost(angle):
        result = np.zeros_like(mask)
        trial = candidate(angle)
        for mesh, controls in ((model.skin,trial),(head,{k:v for k,v in trial.items() if k.startswith("spine")})):
            result |= raster(mask.shape,mesh.pose(controls),mesh.triangles,1,sign,origin,model.floor,cm)[0]
        delta = limits(result,rows,origin,sign,cm)[:,1]-reference
        return float(np.mean(delta**2)+.006*angle**2)
    best = minimize_scalar(cost,bounds=(-10.,10.),method="bounded",options=dict(xatol=.2))
    return candidate(best.x) if best.fun+.02 < cost(0.) else pose


def torso_offsets(model, target, params):
    skin = model.skin
    pose = params["studio_pose"]
    v = skin.pose(pose)
    height = target["height_cm"]
    sections = target["sections"]
    chest, hip = (sections[k]["z_cm"] for k in ("Chest","Hip"))
    if any(k in target.get("pinned",[]) for k in ("Chest","Waist","Hip")):
        raise ValueError("Remove manual torso pins before enabling silhouette surface fitting")
    sign, cm = model.sign["side"], model.cm
    origin = model.origin["side"]+sign*params["side_offset_cm"]/cm
    ref = model.masks["side"]
    # Keep the sleeves and hands out of the surface fit even if they cover the waist.
    arm = np.clip(skin.influence("upperarm_l")+skin.influence("upperarm_r"),0.,1.)
    triangles = skin.triangles[arm[skin.triangles].max(axis=1)<.5]
    raw,_ = raster(ref.shape, v, triangles, 1, sign, origin, model.floor, cm)
    rows = np.arange(round(model.floor-hip/cm),round(model.floor-(chest+.057*height)/cm),-1)
    z = (model.floor-rows)*cm
    before = limits(raw,rows,origin,sign,cm)
    desired = limits(ref,rows,origin,sign,cm)
    diff = desired-before
    # Rear hair and neck contours often overlap the upper back. Ignore these rows.
    join = np.searchsorted(z,chest+.012*height)
    diff[join:,0] = np.median(diff[join-4:join,0])
    diff = np.clip(diff,-.035*height,.035*height)
    diff = gaussian_filter1d(diff,.007*height/cm,axis=0)
    x,y,level = v.T
    back, front = [np.interp(level,z,side) for side in before.T]
    fraction = np.clip((y-back)/np.maximum(front-back,.1),0,1)
    # Interpolate anterior and posterior errors independently. Smooth taper at
    # shoulder, collar and hip, based on bind height to keep the head seam fixed.
    weight = smooth((level-hip)/(.056*height))*smooth((.784*height-skin.vertices[:,2])/(.021*height))
    weight *= 1.-smooth(arm/.6)
    weight *= smooth((.107*height-abs(x))/(.034*height))
    rear, anterior = [np.interp(level,z,side) for side in diff.T]
    mix = smooth(fraction)
    dy = weight*(rear*(1-mix)+anterior*mix)
    # The breastbone remains central. Concentrate positive projection off axis
    # near paired pectoral joints instead of extruding the entire rib cage.
    midline = np.exp(-np.square(x/(.022*height)))
    local = np.exp(-np.square((level-chest)/(.044*height)))
    dy -= weight*midline*local*mix*np.maximum(anterior,0.)*.12
    delta = np.zeros_like(v)
    delta[:,1] = relax(skin.vertices,skin.triangles,dy,weight)
    # Compensate the projection lost to smoothing at a convex apex. A broad
    # smooth correction keeps the fabric continuous across the sternum.
    peak = np.argmax(np.where((z>chest-.024*height)&(z<chest+.03*height),desired[:,1],-np.inf))
    v2 = skin.with_delta(delta).pose(pose)
    trial,_ = raster(ref.shape,v2,triangles,1,sign,origin,model.floor,cm)
    measured = limits(trial,rows,origin,sign,cm)
    area = abs(z-z[peak])<.01*height
    loss = np.mean(desired[area,1]-measured[area,1])
    bump = np.exp(-np.square((level-z[peak])/(.025*height)))
    delta[:,1] += np.clip(loss,-.8,1.3)*bump*weight*mix
    delta[:,1] = constrain_depth(skin.vertices, skin.triangles, delta[:,1], weight>0)
    return delta, rows, desired, before, triangles, origin


def run(work):
    work = Path(work)
    def read(name):
        return json.loads((work/name).read_text(encoding="utf-8"))
    inp = read("config.resolved.json")["input"]
    target = read("body_measurements.json")
    params = read("silhouette_fit.json")
    skin = Skin(work/"likeness"/"body.glb")
    model = Silhouettes(inp,target,skin)
    if "calf_back_deg" in params["studio_pose"]:
        from silhouette_refine import refine
        if set(target.get("pinned",[])).intersection(target["sections"]):
            raise ValueError("Remove manually pinned measurements before dense silhouette matching")
        options = dict(params["studio_pose"], hand_scale=params["hand_scale"],
                       side_offset_cm=params["side_offset_cm"])
        delta = refine(model,Skin(work/"likeness"/"face.glb"),options,target["height_cm"])
        model.skin = skin.with_delta(delta)
        stats = model.review(options, work/"silhouette_corrected.png")
        gains = [stats[k]["iou"]-params["after"][k]["iou"] for k in stats]
        if min(gains)<-.01 or sum(gains)<0:
            raise ValueError("Dense surface adjustment worsened the pose fit. Inspect the reference masks.")
        report = dict(studio_pose=params["studio_pose"],views=stats,method="multi-view",
                      max_delta_cm=float(np.linalg.norm(delta,axis=1).max()))
        payload = dict(vertices=skin.vertices.tolist(),delta=delta.tolist())
        (work/"surface_delta.json").write_text(json.dumps(payload,allow_nan=False))
        (work/"surface_fit.json").write_text(json.dumps(report,indent=2,allow_nan=False))
        print(json.dumps(report,indent=2))
        return report
    params["studio_pose"] = upper_posture(model,target,params,Skin(work/"likeness"/"face.glb"))
    delta,rows,desired,before,triangles,origin = torso_offsets(model,target,params)
    cm,sign = model.cm,model.sign["side"]
    pose = dict(params["studio_pose"],hand_scale=params["hand_scale"],side_offset_cm=params["side_offset_cm"])
    def score(profile):
        # Evaluate identifiable back below the upper chest, anterior up to collar.
        valid = np.ones_like(profile,bool)
        valid[:,0] = (model.floor-rows)*cm <= target["sections"]["Chest"]["z_cm"]+.01*target["height_cm"]
        values = (profile-desired)[valid]
        return float(np.sqrt(np.mean(values*values)))
    v,f = skin.vertices,skin.triangles
    def cross(pts):
        a,b,c = pts[f].transpose(1,0,2)
        return np.cross(b-a,c-a)
    old = cross(v)
    report = dict(before_cm=score(before),studio_pose=params["studio_pose"])
    for strength in (1.,.85,.7,.5):
        change = delta*strength
        norm_sq = (old*old).sum(1)
        dots = (old*cross(v+change)).sum(1)
        if np.any((norm_sq>1e-9) & (dots<.1*norm_sq)):
            continue
        model.skin = skin.with_delta(change)
        posed = model.skin.pose(params["studio_pose"])
        mask,_ = raster(model.masks["side"].shape,posed,triangles,1,sign,origin,model.floor,cm)
        after = limits(mask, rows,origin,sign,cm)
        if score(after) >= report["before_cm"]:
            continue
        stats = model.review(pose,work/"silhouette_corrected.png")
        gains = [stats[k]["iou"]-params["after"][k]["iou"] for k in stats]
        if min(gains) < -.01 or sum(gains) < 0:
            continue
        report.update(after_cm=score(after),strength=strength,views=stats,
                      max_delta_cm=float(abs(change).max()))
        payload = dict(vertices=v.tolist(),delta=change.tolist())
        (work/"surface_delta.json").write_text(json.dumps(payload,allow_nan=False))
        (work/"surface_fit.json").write_text(json.dumps(report,indent=2,allow_nan=False))
        print(json.dumps(report,indent=2))
        return report
    raise ValueError("No safe profile correction improved the projections")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work)
