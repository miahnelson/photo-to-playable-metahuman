"""Fit tolerances for the final comparison. All lengths are centimeters."""
import hashlib
import json
import math


def assess(target, result):
    failures, details, errors = [], {}, []
    missing = sorted(set(target["sections"])-set(result["sections"]) | set(result["unresolved"]))
    for key in missing:
        failures.append(f"{key} unresolved")
    for key, s in result["sections"].items():
        limit = .5 if key == "Waist" else .75
        checks = {}
        for axis, value, span in zip(("width", "depth"), s["delta_cm"], s["reference_cm"]):
            if span <= 0 or not math.isfinite(value):
                raise ValueError(f"Invalid {key} {axis}")
            pct = abs(value)*100/span
            passed = abs(value) <= limit and pct <= 5
            checks[axis] = dict(delta_cm=value, limit_cm=limit, error_percent=round(pct, 2), passed=passed)
            if not passed:
                failures.append(f"{key} {axis} {value:+.2f} cm ({pct:.1f}%)")
            errors.append(value)
        details[key] = checks
    if not errors:
        raise ValueError("No measured sections")
    score = math.sqrt(sum(v*v for v in errors)/len(errors))
    if score > .75:
        failures.append(f"RMSE {score:.2f} cm exceeds 0.75 cm")
    return dict(rmse_cm=round(score, 4), passed=not failures, failures=failures, checks=details,
                omitted=sorted({"Chest","Waist","Hip","Thigh","Calf"}-set(target["sections"])))


def fingerprint(result, target, root):
    data = [target, result["sections"], result["asset"], result.get("initial_sections")]
    identifier = hashlib.sha256(json.dumps(data, sort_keys=True).encode())
    identifier.update((root/"body_surface.json").read_bytes())
    return identifier.hexdigest()[:16]
