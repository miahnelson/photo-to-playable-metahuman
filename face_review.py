"""Compare a neutral UE front shot to the original face at the same eye scale."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from reference_views import read, save


def frame(points):
    """Screen left/right eye centers from the canthi. Return a similarity transform."""
    p = np.asarray(points, dtype=float)
    if p.ndim != 2 or p.shape[0] < 468 or p.shape[1] != 2 or not np.isfinite(p).all():
        raise ValueError("Expected the 468 finite Face Mesh landmarks")
    left, right = p[[33, 133]].mean(axis=0), p[[362, 263]].mean(axis=0)
    dx, dy = right-left
    span = float(np.hypot(dx, dy))
    if dx <= 0 or span < 8:
        raise ValueError("Unreliable eye spacing. Use a larger upright front portrait.")
    rotation = np.array([[dx, dy], [-dy, dx]])/span
    return (left+right)/2, rotation, span


def normalized(points):
    center, rotation, span = frame(points)
    return (points[:468]-center) @ rotation.T * (100/span)


def crop(image, points, span=160, size=(640, 640), origin=(320, 320)):
    center, rotation, source_span = frame(points)
    linear = rotation*(span/source_span)
    matrix = np.c_[linear, origin-linear@center]
    return cv2.warpAffine(image[:, :, :3], matrix, size, borderValue=(34, 30, 26))


def contact(images, points):
    """Show the original color images with only roll, translation and uniform scale."""
    board = np.full((690, 1040, 3), (34, 30, 26), np.uint8)
    for x, label, image, p in zip((0, 524), ("Reference", "UE render"), images, points):
        board[:640, x:x+516] = crop(image, p, 144, (516, 640), (258, 330))
        cv2.putText(board, label, (x+16, 672), cv2.FONT_HERSHEY_SIMPLEX,
                    .66, (232, 232, 232), 1, cv2.LINE_AA)
    return board


def dimensions(p):
    """Projected dimensions per 100 units between eye centers, averaged bilaterally."""
    x, y = p.T
    return {
        "eye_opening": np.mean(y[[145, 374]]-y[[159, 386]]),
        "eye_width": np.mean(x[[133, 263]]-x[[33, 362]]),
        "brow_height": -np.mean(y[[52, 282, 105, 334]]),
        "inner_brow_height": -np.mean(y[[55, 285, 107, 336]]),
        "outer_brow_height": -np.mean(y[[46, 276, 70, 300]]),
        "cheek_width": x[454]-x[234],
        "jaw_width": x[397]-x[172],
        "chin_width": x[400]-x[176],
        "eye_to_chin": y[152],
        "nose_width": x[327]-x[98],
        "eye_to_nose_tip": y[1],
        "eye_to_nose_base": y[2],
        "mouth_width": x[291]-x[61],
        "eye_to_mouth": np.mean(y[[13, 14]]),
        "lip_height": y[17]-y[0],
        "lower_lip_to_chin": y[152]-y[17],
    }


def errors(reference, rendered):
    ref, ue = normalized(reference), normalized(rendered)
    a, b = dimensions(ref), dimensions(ue)
    measures = {}
    for name, value in a.items():
        difference = b[name]-value
        pct = round(float(100*difference/value), 1) if value > 1 else None
        measures[name] = dict(reference=round(float(value), 2), render=round(float(b[name]), 2),
                              difference=round(float(difference), 2), percent_change=pct)
    rms = float(np.sqrt(np.mean(np.sum((ue-ref)**2, axis=1))))
    return dict(landmark_rmse=round(rms, 2), measurements=measures)


def detect(model, image):
    faces = model.process(cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2RGB)).multi_face_landmarks
    if not faces or len(faces) != 1:
        raise ValueError("Provide a single unobstructed frontal face per image.")
    return np.array([(p.x*image.shape[1], p.y*image.shape[0]) for p in faces[0].landmark])


def review(reference, rendered):
    import mediapipe as mp
    images = (reference, rendered)
    options = dict(static_image_mode=True, max_num_faces=2, min_detection_confidence=.4)
    with mp.solutions.face_mesh.FaceMesh(**options) as model:
        points = [detect(model, image) for image in images]
        # Equalize the framing before measuring to limit detector crop sensitivity.
        squares = [crop(im, p) for im, p in zip(images, points)]
        base = errors(*(detect(model, im) for im in squares))
    with mp.solutions.face_mesh.FaceMesh(refine_landmarks=True, **options) as model:
        refined = errors(*(detect(model, im) for im in squares))
    flags = []
    for key, values in base["measurements"].items():
        a, b = values["percent_change"], refined["measurements"][key]["percent_change"]
        if a is None or b is None or abs(a-b) >= 5 or a*b < 0:
            flags.append(key)
    report = dict(units="100 units between eye centers. Positive change means larger in UE.",
                  eye_span_px=[round(frame(p)[2], 2) for p in points], standard=base,
                  refined=refined, check_visually=flags)
    return contact(images, points), report


def inputs(work, reference=None):
    """Prefer the approved, uncropped head panel to a synthetic conform portrait."""
    work = Path(work).resolve()
    config = work if work.is_file() else work/"config.resolved.json"
    cfg = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
    if work.is_file():
        work = config.parent/cfg["paths"]["work_dir"]/cfg["name"]
    inp = cfg.get("input", {})
    if reference:
        return work, read(reference)
    if inp.get("reference_package"):
        from reference_package import Package
        package = Package(config.parent/inp["reference_package"])
        revision = package.bind({})
        if cfg.get("reference_revision", revision) != revision:
            raise ValueError("Approved reference differs from this fit. Check the work directory.")
        if "head" in package.groups:
            head = package.latest("head")
            return work, read(package.root/head["dir"]/head["views"]["front"]["file"])
    if inp.get("face_sheet"):
        from face_sheet import panel
        sheet = read(config.parent/inp["face_sheet"])
        return work, panel(sheet, inp["face_box"]) if inp.get("face_box") else sheet
    raise ValueError("Supply --reference FRONT.png or configure a head sheet.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", help="Character work directory or config JSON")
    cli.add_argument("--reference", type=Path, help="Single original front panel for comparison")
    cli.add_argument("--shot", type=Path, help="Override the default shots/face_front.png")
    args = cli.parse_args()
    try:
        work, ref = inputs(args.work, args.reference)
        board, report = review(ref, read(args.shot or work/"shots"/"face_front.png"))
        work.mkdir(parents=True, exist_ok=True)
        save(work/"face_review.png", board)
        (work/"face_review.json").write_text(json.dumps(report, indent=2, allow_nan=False),
                                             encoding="utf-8")
        print(work/"face_review.png")
        print("UE change (%)                 Standard    Refined    * Check visually")
        for k, entry in report["standard"]["measurements"].items():
            a, b = entry["percent_change"], report["refined"]["measurements"][k]["percent_change"]
            print(f"{k:26} {str(a):>10} {str(b):>10}", "*" if k in report["check_visually"] else "")
    except (OSError, ValueError, TypeError, KeyError, ImportError, cv2.error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
