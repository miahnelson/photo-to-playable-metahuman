"""Fit remaining front, back and profile residuals on the skinned LOD0 body."""
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.sparse import csr_matrix, diags
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

from body_overlay import raster
from silhouette_fit import minimize_views, RANGES


def stance(model, params):
    """Allow the shin and foot to move independently before changing the body."""
    keys = ("calf_back_deg", "knee_in_deg", "foot_turn_in_deg", "leg_spread_deg",
            "spine_forward_deg", "spine_04_forward_deg", "arms_back_deg",
            "arms_down_deg", "hand_down_deg")
    bounds = {k: RANGES[k] for k in keys}
    bounds["side_offset_cm"] = (-8., 8.)
    bounds["hand_scale"] = (.72, 1.18)
    start = dict.fromkeys(keys, 0.)
    start.update(params)
    return minimize_views(model.loss, bounds, start, passes=2)


def edges(mask, sign, origin, floor, cm):
    """Run starts and ends in model coordinates. Don't pair opposite-facing edges."""
    row, col = np.nonzero(np.diff(mask.astype(np.int8), axis=1, prepend=0, append=0))
    inward = (col < mask.shape[1]) & mask[row, np.minimum(col, mask.shape[1]-1)]
    return np.c_[sign*(col-origin)*cm, (floor-row-.5)*cm, np.where(inward,sign,-sign)]


def observations(points, source, target, cm):
    """Transfer silhouette residuals only to surface points close to a visible edge."""
    rhs = np.zeros(len(points))
    weight = np.zeros(len(points))
    for direction in (-1, 1):
        a, b = (s[s[:,2] == direction,:2] for s in (source,target))
        if not len(a) or not len(b):
            continue
        distance, i = cKDTree(a).query(points)
        error, j = cKDTree(b*[1.,2.]).query(a*[1.,2.])
        delta = b[j,0]-a[:,0]
        conf = np.exp(-np.square(distance/max(.57,2*cm)))
        conf *= np.clip(1.-(error[i]-3.)/2., 0., 1.)
        rhs += conf*np.clip(delta[i],-3.2,3.2)
        weight += conf
    return rhs, weight


def graph(v, f):
    _, ids = np.unique(v.round(4),axis=0,return_inverse=True)
    ids = ids.ravel()
    n = ids.max()+1
    tri = ids[f]
    src, dst = tri.ravel(), np.roll(tri,-1,axis=1).ravel()
    matrix = csr_matrix((np.ones(len(src)), (src,dst)),shape=(n,n))
    matrix = matrix.maximum(matrix.T)
    matrix.data[:] = 1.
    degree = matrix.sum(1).A1
    lap = diags(degree)-matrix
    return ids, lap


def fair_body(model, posed, height, arm, options, lap, ids, hold):
    """Fair ridges left by refitting the template, with fixed neck and extremities."""
    n = len(hold)
    count = np.bincount(ids)
    def weld(values):
        return np.bincount(ids,weights=values)/count

    v = np.column_stack([weld(a) for a in posed.T])
    x,y,z = v.T
    h = z/height
    arms = weld(arm)
    def fade(u):
        return np.clip(u,0,1)**2*(3-2*np.clip(u,0,1))
    zone = fade((h-.44)/.12)*fade((.835-h)/.045)
    # Minimize discrete curvature of the actual surface, preserving limb detail
    # and the shared boundary of the separate head mesh.
    smooth = 5.2*zone*(1.-.75*arms)
    fidelity = 1.+hold*1.e5
    result = spsolve(diags(fidelity)+lap@diags(smooth)@lap,fidelity[:,None]*v)
    # Transfer the measured anterior contour over the *whole* upper trunk.
    # At a sharp crease the silhouette points alone leave the lower fold hidden.
    mask = model.masks["side"]
    sign = model.sign["side"]
    front = np.where(sign<0,mask.argmax(1)+.5,mask.shape[1]-.5-mask[:,::-1].argmax(1))
    rows = np.arange(len(mask))
    contour = sign*(front-model.origin["side"])*model.cm-options["side_offset_cm"]
    curve = gaussian_filter1d(contour,.004*height/model.cm)
    xx,yy,zz = result.T
    peak = np.interp(model.floor-zz/model.cm,rows,curve)
    # Use the joint center to avoid bias from an off-center root.
    center = model.skin.pivot("spine_01")[0]
    radius = abs(xx-center)/height
    wide = np.maximum(0.,radius-.024)
    section = peak-height*(5.5*wide**2+.004*np.exp(-np.square(radius/.017)))
    portion = (fade((h-.647)/.054)*fade((.789-h)/.034)*fade((.071-radius)/.026)
               *fade((yy/height-.025)/.029)*(1.-arms))
    yy += .97*portion*np.clip(section-yy,-3.,3.)
    # Suppress local kinks between neighbouring contour constraints.
    result = spsolve(diags(fidelity)+lap@diags(.45*smooth)@lap,fidelity[:,None]*result)
    result[hold] = v[hold]
    return (result-v)[ids]


def project_faces(v, f, ids, change, hold):
    """Enforce positive signed areas relative to the original bind-pose normals."""
    tri = ids[f]
    a,b,c = v[f].transpose(1,0,2)
    normals = np.cross(b-a,c-a)
    area = (normals**2).sum(1)
    change = change.copy()
    change[hold] = 0.
    for _ in range(48):
        a,b,c = (v+change[ids])[f].transpose(1,0,2)
        gap = .22*area - (normals*np.cross(b-a,c-a)).sum(1)
        bad = (gap>1.e-10) & (area>1.e-9)
        if not bad.any():
            break
        index = tri[bad]
        gb = np.cross(c[bad]-a[bad],normals[bad])
        gc = np.cross(normals[bad],b[bad]-a[bad])
        grad = np.stack([-gb-gc,gb,gc],axis=1)*(~hold[index])[:,:,None]
        step = grad*(gap[bad]/np.maximum((grad**2).sum((1,2)),1.e-20))[:,None,None]
        counts = np.maximum(1,np.bincount(index.ravel(),minlength=len(change)))
        np.add.at(change,index,step/counts[index,None])
    for factor in (1.,.9,.75,.5,.25):
        delta = factor*change[ids]
        a,b,c = (v+delta)[f].transpose(1,0,2)
        if np.all(((normals*np.cross(b-a,c-a)).sum(1) >= .1*area) | (area<=1.e-9)):
            return delta
    return np.zeros_like(v)


def refine(model, head, options, height, rounds=2):
    """Use screened Laplacian offsets with hard constraints along the head seam."""
    skin = model.skin
    v, f = skin.vertices, skin.triangles
    pose = {k:value for k,value in options.items() if k in RANGES}
    hands = options["hand_scale"]
    arm = skin.influence("upperarm_l")+skin.influence("upperarm_r")
    hand = skin.influence("hand_l")+skin.influence("hand_r")
    ids, lap = graph(v,f)
    count = np.bincount(ids)
    # Each step uses the true linear portion of the same per-vertex skinning
    # transform as the pose solver. Solve on welded vertices to avoid UV splits.
    start = skin.pose(pose,hands)
    jac = np.stack([skin.with_delta(np.broadcast_to(e,v.shape)).pose(pose,hands)-start
                    for e in np.eye(3)],axis=2)
    seam = cKDTree(head.vertices).query(v)[0] < .002
    if not seam.any():
        raise ValueError("Expected a shared body and head boundary")
    fixed = seam | (hand>.5) | (v[:,2]<.079*height)
    hold = np.bincount(ids,weights=fixed)>0
    regularizer = .20*lap+1.1*(lap@lap)
    correction = np.zeros_like(v)
    for _ in range(rounds):
        posed = start+np.einsum("nij,nj->ni",jac,correction)
        shift = np.zeros_like(v)
        for axis, views in ((0,["front","back"]),(1,["side"])):
            rhs = np.zeros(len(v))
            weight = np.zeros(len(v))
            for key in views:
                if key not in model.masks:
                    continue
                target, sign = model.masks[key],model.sign[key]
                center = model.origin[key]+axis*sign*options["side_offset_cm"]/model.cm
                triangles = f if not axis else f[arm[f].max(1)<.5]
                mask = raster(target.shape,posed,triangles,axis,sign,center,model.floor,model.cm)[0]
                args = sign,center,model.floor,model.cm
                values,w = observations(posed[:,[axis,2]],edges(mask,*args),edges(target,*args),model.cm)
                rhs += values
                weight += w
            usable = (posed[:,2]<.824*height)&(~fixed)
            if axis:
                usable &= arm < .3
            rho = usable/len(views)
            lhs = regularizer+diags(.009+hold*1.e4+np.bincount(ids,weights=rho*weight)/count)
            shift[:,axis] = spsolve(lhs,np.bincount(ids,weights=rho*rhs)/count)[ids]
        update = np.linalg.solve(jac,shift[:,:,None])[:,:,0]
        trial = correction+.94*update
        norm = np.linalg.norm(trial,axis=1)
        trial *= np.minimum(1.,.023*height/np.maximum(norm,.001))[:,None]
        welded = np.column_stack([np.bincount(ids,weights=d)/count for d in trial.T])
        correction = project_faces(v,f,ids,welded,hold)
    posed = start+np.einsum("nij,nj->ni",jac,correction)
    shift = fair_body(model,posed,height,arm,options,lap,ids,hold)
    trial = correction+np.linalg.solve(jac,shift[:,:,None])[:,:,0]
    welded = np.column_stack([np.bincount(ids,weights=d)/count for d in trial.T])
    return project_faces(v,f,ids,welded,hold)
