"""Bounded measurement fitting. Runs in the driver Python, never imports Unreal."""
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import lsq_linear

from body_compare import measure_surface

# Neighborhood sizes in cm. Do not change length anchors, sculpt sliders or manual pins.
LIMITS = {"Chest": 6., "Waist": 4., "Hip": 5., "Thigh": 4., "Calf": 3.}


def residuals(result, keys):
    if result["unresolved"] or set(keys) != set(result["sections"]):
        return None
    values = np.array([result["sections"][key]["delta_cm"] for key in keys], float)
    return values if values.size and np.isfinite(values).all() else None


def metrics(errors):
    return {k: round(float(np.sqrt(np.mean(np.square(a)))), 4)
            for k, a in (("rmse_cm", errors), ("width_rmse_cm", errors[:, 0]),
                         ("depth_rmse_cm", errors[:, 1]))}


def better(errors, best, baseline):
    if errors is None:
        return False
    # A lower average cannot hide a worse view or a large regional regression.
    return (np.mean(errors**2) < np.mean(best**2) - 1e-5
            and np.all(np.mean(errors**2, axis=0) <= np.mean(best**2, axis=0) + 1e-8)
            and np.all(abs(errors) <= abs(baseline) + .5))


def optimize(target, limits, sample, steps=5):
    """sample(overrides) returns measured signed width/depth errors, or None for a bad cut."""
    base = sample({})
    if base is None:
        raise ValueError("Cannot refine unresolved baseline sections. Review the sheet guides.")
    pinned = set(target["pinned"])
    variables = {}
    for key, radius in LIMITS.items():
        if key in pinned or key not in limits or key not in target["sections"]:
            continue
        start, low, high = limits[key]
        if not np.isfinite([start, low, high]).all() or high <= low:
            continue
        lo, hi = max(-radius, min(0, low-start)), min(radius, max(0, high-start))
        if hi-lo >= .25:
            variables[key] = start, lo, hi
    log = []
    best, winner = base, {}
    report = {"baseline": metrics(base), "pinned": sorted(pinned), "history": log}

    def finish(reason):
        return dict(report, selected=metrics(best), overrides=winner, reason=reason)

    if not variables or abs(base).max() <= .25:
        return finish("all controls pinned or within tolerance")
    origin, lo, hi = np.array(list(variables.values())).T
    x = np.zeros(len(origin))

    def trial(point, kind):
        nonlocal best, x, winner
        controls = {key: round(float(v), 3) for key, v, shift in zip(variables, origin+point, point)
                    if abs(shift) > .001}
        errors = sample(controls)
        accepted = better(errors, best, base)
        log.append(dict(kind=kind, overrides=controls, accepted=bool(accepted),
                        scores=metrics(errors) if errors is not None else None))
        if accepted:
            best, x, winner = errors, point.copy(), controls
        return errors

    # Measure a local sensitivity column for each UE control. Separate probes avoid
    # assuming that changing one circumference affects only one cross-section.
    # A second solve with the same controls may settle differently after the head
    # solve. Subtract that response instead of attributing it to every variable.
    origin_errors = sample({})
    if origin_errors is None:
        raise ValueError("Unresolved sections after replaying the initial controls")
    jac = np.zeros((base.size, len(x)))
    for i in range(len(x)):
        probe = np.zeros_like(x)
        probe[i] = min(1., hi[i]) if hi[i] >= .5 or hi[i] >= -lo[i] else max(-1., lo[i])
        observed = trial(probe, "probe")
        if observed is not None:
            jac[:, i] = (observed-origin_errors).ravel()/probe[i]
    radius = 3.
    weights = np.ones(2)
    for _ in range(steps):
        # Increase the weight of a regressing view on the next attempt.
        active = best if winner else origin_errors
        a = np.vstack([jac*np.tile(weights, len(active))[:, None], .08*np.eye(len(x))])
        b = np.r_[-(active*weights).ravel(), -.08*x]
        step = lsq_linear(a, b, bounds=(np.maximum(lo-x, -radius), np.minimum(hi-x, radius))).x
        if abs(step).max() < .04 or abs(best).max() <= .25:
            return finish("converged")
        old = best
        observed = trial(x+step, "step")
        if observed is not None:
            mismatch = (observed-active).ravel()-jac@step
            jac += np.outer(mismatch, step)/(step@step)
            worse = np.mean(observed**2, axis=0) > np.mean(old**2, axis=0)
            weights[worse] *= 1.7
        if old is best:
            radius *= .5
    return finish("step limit")


def fit(work, exchange):
    """Exchange numeric controls only. The editor writes the current LOD0 to a scratch folder."""
    target = json.loads((work/"body_measurements.json").read_text(encoding="utf-8"))
    keys = list(target["sections"])
    limits = json.loads(input())
    first = None

    def sample(values):
        nonlocal first
        print(json.dumps({"try": values}, allow_nan=False), flush=True)
        if input() != "ready":
            raise RuntimeError("Editor did not return a mesh")
        data = json.loads((exchange/"body_surface.json").read_text(encoding="utf-8"))
        measured = measure_surface(target, data)
        if first is None:
            first = measured
        return residuals(measured, keys)

    report = optimize(target, limits, sample)
    report["initial_sections"] = first["sections"]
    # Replay the winner. The engine is stateful, so a proposal is not proof of improvement.
    if report["overrides"]:
        check = sample(report["overrides"])
        base = residuals(first, keys)
        if not better(check, base, base):
            report.update(overrides={}, reason="replay did not improve both views")
        else:
            report["selected"] = metrics(check)
    if not report["overrides"]:
        report["selected"] = report["baseline"]
    report["constraints"] = {**target["effective"], **report["overrides"]}
    (exchange/"refinement.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"finish": report["overrides"]}), flush=True)


if __name__ == "__main__":
    fit(Path(sys.argv[1]), Path(sys.argv[2]))
