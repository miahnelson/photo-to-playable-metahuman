"""Match a single articulated UE body to all calibrated reference silhouettes."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import minimize_scalar

from body_overlay import paint, raster, sheet_center, review_mask
from body_sheet import calibration, foreground, load_panels
from reference_views import save
from scripts.ue.mhp_studio_pose import RANGES


def contour_stats(a, b, cm):
    """Pixel occupancy and symmetric boundary distance, including internal gaps."""
    if not a.any() or not b.any():
        raise ValueError("Cannot compare empty silhouettes")
    def edge(mask):
        return mask & ~cv2.erode(mask.astype(np.uint8), np.ones((3,3), np.uint8)).astype(bool)

    def distance(boundary):
        return cv2.distanceTransform((~boundary).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)

    left, right = edge(a), edge(b)
    values = np.concatenate((distance(left)[right], distance(right)[left]))*cm
    return dict(iou=float(np.count_nonzero(a & b)/np.count_nonzero(a | b)),
                mean_edge_cm=float(values.mean()), p95_edge_cm=float(np.percentile(values, 95)))


def reference_consistency(front, back, front_center, back_center, top, cm):
    """Compare opposite targets at their shared scale, independent of any UE mesh."""
    if front.shape[0]!=back.shape[0]:
        raise ValueError("Reference heights differ")
    width = 2*max(front.shape[1],back.shape[1])+2
    def place(mask, center):
        output = np.zeros((len(mask)-top,width),bool)
        start = width//2-round(center)
        output[:,start:start+mask.shape[1]] = mask[top:]
        return output
    a = place(front,front_center)
    b = place(back[:,::-1],back.shape[1]-back_center)
    result = contour_stats(a,b,cm)
    result["different_pixels"] = int(np.count_nonzero(a^b))
    return result


def minimize_views(evaluate, bounds, initial, passes=3):
    """Bounded coordinate descent with a no-change candidate for every step."""
    best = dict(initial)
    loss = evaluate(best)
    history = [loss]
    for step in range(passes):
        previous = loss
        for name, (lo, hi) in bounds.items():
            width = (hi-lo)*(.5**step)
            center = best[name]
            section = (max(lo, center-width), min(hi, center+width))
            def probe(value):
                return evaluate(dict(best, **{name: float(value)}))
            result = minimize_scalar(probe, bounds=section, method="bounded",
                                     options=dict(xatol=.08, maxiter=13))
            if result.fun < loss:
                best[name] = float(result.x)
                loss = float(result.fun)
        history.append(loss)
        if previous-loss < .0001:
            break
    return best, history


class Silhouettes:
    """The only camera adjustment is one horizontal shift for the profile."""
    def __init__(self, inp, target, skin):
        self.panels = load_panels(inp)
        self.masks = {k:foreground(v) for k,v in self.panels.items()}
        self.skin = skin
        crown, self.floor, self.cm = calibration(inp, self.masks)
        self.masks = {k:review_mask(self.panels[k], m, crown, self.floor) for k,m in self.masks.items()}
        # Ignore head and neck. Keep the shoulder-to-ground region fixed across trials.
        h = target["height_cm"]
        self.top = round(self.floor-.83*h/self.cm)
        anchor = target["sections"]["Hip"]["row"]
        self.sign = {"front":-1, "back":1, "side":-1 if inp.get("body_profile","left")=="left" else 1}
        self.origin = {k:sheet_center(mask, anchor) for k,mask in self.masks.items()}
        # Scale down only the optimization raster. Review the final pose at native scale.
        self.scale = min(1., 480*self.cm/h)
        self.small = {}
        for name,m in self.masks.items():
            w, hpx = round(m.shape[1]*self.scale), round(m.shape[0]*self.scale)
            self.small[name] = cv2.resize(m.astype(np.uint8), (w,hpx), interpolation=cv2.INTER_NEAREST).astype(bool)

    def project(self, params, full=False):
        offset = params.get("side_offset_cm",0.)
        options = {k:float(v) for k,v in params.items() if k in RANGES}
        scale_hands = params.get("hand_scale",1.)
        verts = self.skin.pose(options, hand_scale=scale_hands)
        scale = 1. if full else self.scale
        masks = self.masks if full else self.small
        # At orthographic scale the back projection is an exact reflection of
        # the front. During optimization reuse one raster for both directions.
        projected = {}
        for name, mask in masks.items():
            axis = int(name == "side")
            origin = self.origin[name]+(self.sign[name]*offset/self.cm if axis else 0.)
            if not full and name == "back":
                center = scale*(self.origin["front"]+origin)
                projected[name] = cv2.warpAffine(projected["front"].astype(np.uint8),
                    np.array([[-1.,0.,center-1.],[0.,1.,0.]]), mask.shape[::-1],
                    flags=cv2.INTER_NEAREST).astype(bool)
                continue
            projected[name], clipped = raster(mask.shape, verts, self.skin.triangles, axis,
                                               self.sign[name], origin*scale, self.floor*scale, self.cm/scale)
            if clipped and full:
                print(f"Warning: mesh exceeds {name} frame")
        return projected

    def loss(self, params):
        mesh = self.project(params)
        top = round(self.top*self.scale)
        scores = []
        for k, ref in self.small.items():
            r, m = ref[top:], mesh[k][top:]
            # Multi-scale blurred masks give large gaps a useful search direction
            # even before the silhouettes of the hands and limbs overlap.
            delta = m.astype(np.float32)-r
            soft = cv2.GaussianBlur(delta,(0,0),max(1., 1.4*self.scale/self.cm))
            scores.append((np.count_nonzero(delta)+np.sum(soft*soft))/max(1,np.count_nonzero(m|r)))
        return float(np.mean(scores))

    def review(self, params, output):
        projected = self.project(params, full=True)
        images, stats = [], {}
        for k, ref in self.masks.items():
            mask = projected[k]
            stats[k] = contour_stats(ref[self.top:], mask[self.top:], self.cm)
            panel = paint(self.panels[k], ref, mask)
            cols = np.flatnonzero((ref|mask).any(axis=0))
            images.append(panel[:,max(0,cols[0]-12):cols[-1]+13])
        save(output, np.hstack(images))
        return stats


def run(work, passes=3, hands=False):
    from body_skin import Skin
    work = Path(work)
    def read(name):
        return json.loads((work/name).read_text(encoding="utf-8"))
    inp = read("config.resolved.json")["input"]
    target = read("body_measurements.json")
    model = Silhouettes(inp, target, Skin(work/"likeness"/"body.glb"))
    bounds = {"side_offset_cm": (-8.,8.)}
    for k in ("leg_spread_deg", "arms_down_deg", "elbow_back_deg", "arms_back_deg", "spine_forward_deg",
              "hand_down_deg"):
        bounds[k] = RANGES[k]
    initial = dict.fromkeys(bounds,0.)
    if hands:
        bounds["hand_scale"] = (.72,1.18)
        initial["hand_scale"] = 1.
    before = model.review(initial, work/"silhouette_before.png")
    print("Initial",before, flush=True)
    best, history = minimize_views(model.loss, bounds, initial, passes)
    if hands:
        from silhouette_refine import stance
        best, extra = stance(model, best)
        history.extend(extra[1:])
    after = model.review(best, work/"silhouette_after.png")
    report = dict(before=before, after=after, loss_history=history, top_px=model.top, cm_per_pixel=model.cm,
                  side_offset_cm=best.pop("side_offset_cm"), hand_scale=best.pop("hand_scale",1.),studio_pose=best)
    if "back" in model.masks:
        report["front_vs_mirrored_back"] = reference_consistency(
            model.masks["front"],model.masks["back"],model.origin["front"],model.origin["back"],
            model.top,model.cm)
    (work/"silhouette_fit.json").write_text(json.dumps(report,indent=2,allow_nan=False), encoding="utf-8")
    print(json.dumps(report,indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work",type=Path)
    parser.add_argument("--hands",action="store_true",help="fit a shared scale about both wrist joints")
    parser.add_argument("--passes",type=int,choices=range(1,8),default=3)
    args = parser.parse_args()
    run(args.work,args.passes,args.hands)
