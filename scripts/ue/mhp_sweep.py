"""Shared frame names and angles for a full-body studio camera sweep."""

ANCHORS = {0: "body_front", 90: "body_side", 180: "body_back"}
INSPECTION = ("navy", "gray", "side_light")
ANGLES = (0, 40, 90)


def inspect_suit(cfg):
    sc = cfg.get("snapshot", {})
    enabled = sc.get("inspect_suit", bool(sc.get("sweep_step_deg") and
                                        cfg.get("conform", {}).get("match_silhouette")))
    if type(enabled) is not bool:
        raise ValueError("snapshot.inspect_suit must be true or false")
    if enabled and not (sc.get("studio") and cfg.get("play", {}).get("measuring_suit")
                        and cfg.get("input", {}).get("height_cm")):
        raise ValueError("Suit inspection needs studio mode, measuring_suit and height_cm")
    return enabled


def inspections():
    return [(f"inspect_{mode}_{angle:03d}", mode, angle, 0)
            for mode in INSPECTION for angle in ANGLES]


def clay_views(step):
    """Include the reference angles even when they fall between regular samples."""
    angles = dict(frames(step or 30))
    for angle in (40,135):
        angles.setdefault(angle,f"body_{angle:03d}")
    return [("clay_"+name,"body",angle,0) for angle,name in sorted(angles.items())]


def frames(step):
    if type(step) is not int or step <= 0 or 90 % step:
        raise ValueError("snapshot.sweep_step_deg must be a positive integer divisor of 90")
    return [(angle, ANCHORS.get(angle, f"body_{angle:03d}")) for angle in range(0, 181, step)]


def views(selected, step):
    """Insert the full ordered sequence at the first selected canonical body view."""
    body = [(name, "body", angle, 0) for angle, name in frames(step)]
    output = []
    for item in selected:
        if item[0] in ANCHORS.values():
            output.extend(body)
            body = []
        else:
            output.append(item)
    return output + body
