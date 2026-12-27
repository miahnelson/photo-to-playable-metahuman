"""Create a seamless review mannequin and a visible-edge board from the fitted body."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve

from body_sheet import calibration, foreground, load_panels
from body_overlay import sheet_center
from mannequin_sweep import template, blank_head, sections, smoothstep, review
from reference_package import require
from silhouette_refine import graph
import mesh_review


def dress_form(body, ring, rows, height):
    """Join the collar and head to the fitted body and smooth the grey suit across the seam."""
    # The review form is independent of the playable asset. A welded suit can
    # cross the rigid boundary that must stay fixed in the MetaHuman.
    form = blank_head(body,ring,rows,height,align_profile=True)
    vertices = form.vertices.copy()
    arm = np.zeros(len(vertices))
    arm[:len(body.vertices)] = body.vertex_attributes["arms"]
    ids,lap = graph(vertices,form.faces)
    require(len(vertices)==lap.shape[0],"Unexpected coincident review vertices")
    t = np.arange(rows.shape[1])/rows.shape[1]
    def curve(a, level):
        good = np.isfinite(a)
        smooth = gaussian_filter1d(np.interp(t,t[good],a[good]),.006*len(t))
        return height*np.interp(level,t,smooth)
    v = vertices[np.argsort(ids)]
    arms = np.clip(arm[np.argsort(ids)],0,1)
    x,y,z = v.T
    u = 1-z/height
    zone = smoothstep((.50-u)/.10)*smoothstep((u-.095)/.06)
    neck = smoothstep((.18-u)/.031)
    # Keep hand and foot detail while softening seams across the torso.
    weights = zone*(1.-.9*arms)
    eye = diags(np.ones(len(v)))
    q = spsolve(eye+lap@diags(4.*weights+.06)@lap,v)
    for _ in range(3):
        x,y,z = q.T
        level = 1-z/height
        front,rear = (curve(rows[i],level) for i in (5,6))
        mid = (front+rear)*.5
        radius = np.clip(np.abs(x)/height,0,1)
        # Keep transverse curvature. The two smooth maxima follow the chest
        # region of the reference while the neck transitions to an ellipse.
        torso = front+height*(5.*radius**2)
        high = np.exp(-np.square((level-.253)/.038))
        torso += height*high*(.007-.014*np.exp(-np.square((radius-.034)/.026)))
        blend = (1.-arms)*smoothstep((.075-radius)/.03)*smoothstep((mid-y)/(.04*height))
        blend *= smoothstep((level-.163)/.025)*smoothstep((.37-level)/.065)
        y += .92*blend*(torso-y)
        # A display form has no throat detail or larynx.
        m = (level>.10)&(level<.21)
        rx = np.clip(curve(rows[0],level),.017*height,.040*height)
        ry = np.maximum(.015*height,(rear-front)*.5)
        r = np.sqrt((x/rx)**2+((y-mid)/ry)**2)
        factor = np.clip(1./np.maximum(r,.1),.68,1.28)
        amount = neck*m*smoothstep((level-.104)/.026)
        x += amount*(factor-1)*x
        y += amount*(factor-1)*(y-mid)
        q = spsolve(eye+lap@diags(.6*weights+.012)@lap,q)
    # Reduce spurious dents at the welded shoulder boundary.
    blend = smoothstep((.258-u)/.07)*smoothstep((u-.12)/.05)
    q = spsolve(eye+lap@diags(14.*blend)@lap,q)
    # The blank head uses the observed width, so a small change at ear height
    # should not widen the entire cranium.
    x,y,z = q.T
    ear = np.exp(-np.square((z/height-.925)/.012)-np.square((y/height+.006)/.009))
    x += np.sign(x)*.004*height*ear
    q[:,2] -= q[:,2].min()
    q *= height/np.ptp(q[:,2])
    return q[ids],form.faces


def run(work, folder=None, turn=True, wire=True):
    work = Path(work).resolve()
    folder = Path(folder).resolve() if folder else work/"fitted_mesh"
    cfg = json.loads((work/"config.resolved.json").read_text(encoding="utf-8"))
    inp, views = mesh_review.source_views(work)
    masks = {k:foreground(img) for k,img in load_panels(inp).items()}
    crown,floor,cm = calibration(inp,masks)
    height = inp["height_cm"]
    def read(name):
        return json.loads((work/(name+".json")).read_text(encoding="utf-8"))
    pose = read("surface_fit")["studio_pose"]
    match = read("silhouette_fit")
    require(np.isclose(match["cm_per_pixel"],cm),"Recompute the fit for the current height")
    hand,offset = match["hand_scale"],match["side_offset_cm"]
    base,ring,_ = template(work/"likeness",pose,hand,read("surface_delta"))
    base.vertices[:,1] -= offset
    rows = sections(masks,crown,floor)
    center = np.median(np.where(masks["side"][crown:crown+round(.11*(floor-crown))])[1])
    anchor = read("body_measurements")["sections"]["Hip"]["row"]
    rows[5:] += (center-sheet_center(masks["side"],anchor))/(floor-crown)
    vertices,faces = dress_form(base,ring,rows,height)
    folder.mkdir(exist_ok=True)
    np.savez(folder/"mesh.npz",vertices=vertices,faces=faces,bind_vertices=base.vertices)
    (folder/"pose.json").write_text(json.dumps(dict(pose,hand_scale=hand,side_offset_cm=offset)),encoding="utf-8")
    shutil.copyfile(work/"surface_delta.json",folder/"surface_delta.json")
    script = Path(__file__).resolve().parent/"scripts"/"blender"/"render_mannequin.py"
    angles = sorted(set(views) | (set(range(0,181,10)) if turn else set()))
    subprocess.run([cfg["paths"]["blender"],"-b","--factory-startup","--python-exit-code","1",
                    "-P",str(script),"--",str(folder/"mesh.npz"),str(folder),*map(str,angles)],check=True)
    if turn:
        review(folder,inp["mannequin_source"],height,cfg["name"])
    from rigged_mannequin import export
    report = mesh_review.run(folder,work,wire=wire)
    report["rig"] = export(folder,work)
    (folder/"rig.json").write_text(json.dumps(report["rig"],indent=2),encoding="utf-8")
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work",type=Path)
    parser.add_argument("--folder",type=Path)
    parser.add_argument("--anchors-only",action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.work,args.folder,not args.anchors_only),indent=2))
