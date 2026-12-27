"""Fit a neutral UE head to a frontal panel and optional left-facing profile."""
import json
from pathlib import Path
import cv2
import numpy as np
from scipy.interpolate import RBFInterpolator
from scipy.ndimage import gaussian_filter1d

from body_sheet import read_image


def panel(sheet, box):
    if not isinstance(box, (list, tuple)) or len(box) != 4 or not all(isinstance(v, int) for v in box):
        raise ValueError("Expected a panel [left, top, right, bottom] in pixels")
    x, y, r, b = box
    if not (0 <= x < r <= sheet.shape[1] and 0 <= y < b <= sheet.shape[0]):
        raise ValueError("Panel exceeds the reference sheet")
    return sheet[y:b, x:r, :3].copy()


def landmarks(image):
    import mediapipe as mp
    with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, max_num_faces=1,
                                         min_detection_confidence=.4) as model:
        result = model.process(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    if not result.multi_face_landmarks:
        raise ValueError("No frontal face detected. Check face_box and image quality.")
    return np.array([(p.x*image.shape[1], p.y*image.shape[0])
                     for p in result.multi_face_landmarks[0].landmark])


def feedback_residual(reference, rendered):
    """Estimate reference minus capture at a common eye scale, averaging two trackers."""
    import mediapipe as mp
    from face_review import crop, detect, normalized
    options = dict(static_image_mode=True, max_num_faces=2, min_detection_confidence=.4)
    with mp.solutions.face_mesh.FaceMesh(**options) as model:
        images = [crop(im, detect(model, im)) for im in (reference, rendered)]
        a, b = [normalized(detect(model, im)) for im in images]
    with mp.solutions.face_mesh.FaceMesh(**options, refine_landmarks=True) as model:
        c, d = [normalized(detect(model, im)) for im in images]
    residual = ((a-b)+(c-d))/2
    if np.sqrt(np.mean(np.sum(residual**2, axis=1))) > 10:
        raise ValueError("Feedback face differs too much. Use the same character in a neutral front view.")
    return residual


def feedback_offsets(neutral, residual, uv, front):
    """Smooth bounded correction on the neutral template. No depth or seam change."""
    from face_review import frame
    center, rotation, span = frame(neutral)
    # Work in the neutral eye frame. Reflect and average the predictions to
    # avoid turning a small camera yaw into permanent facial asymmetry.
    xy = (neutral-center) @ rotation.T / span
    points = (uv-center) @ rotation.T / span
    reflect = np.array([-1., 1.])
    warp = RBFInterpolator(np.vstack((xy, xy*reflect)),
                           np.vstack((residual, residual*reflect)),
                           kernel="thin_plate_spline", smoothing=.012)
    x, y = points.T
    fade = np.clip(np.minimum.reduce(((y+.60)/.28, (1.89-y)/.22, (1.22-abs(x))/.28)), 0, 1)
    weight = front*fade**2*(3-2*fade)
    active = weight > 0
    result = np.zeros_like(points)
    if active.any():
        delta = np.vstack([warp(q) for q in np.array_split(points[active], 16) if len(q)])
        # Apply 70% of the residual, limited to 3.5% of eye span and 8 template pixels.
        delta = delta @ rotation * (.7*span/100)
        maximum = min(8., .035*span)
        length = np.linalg.norm(delta, axis=1)
        result[active] = delta*(weight[active]*maximum/np.maximum(maximum, length))[:, None]
    return result


def prepare(inp, folder):
    sheet = read_image(inp["face_sheet"])
    crop = panel(sheet, inp.get("face_box", [0, 0, sheet.shape[1], sheet.shape[0]]))
    neutral = landmarks(read_image(folder/"portrait.png"))
    ref = landmarks(crop)
    eyes = [33, 133, 263, 362]
    center, origin = neutral[eyes].mean(0), ref[eyes].mean(0)
    # Register in the 1024px UE capture using eye span and eye-to-chin height.
    scale = np.mean([(neutral[263, 0]-neutral[33, 0])/(ref[263, 0]-ref[33, 0]),
                     (neutral[152, 1]-center[1])/(ref[152, 1]-origin[1])])
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid eye/chin alignment")
    affine = np.c_[np.eye(2)*scale, center-scale*origin]
    portrait = cv2.warpAffine(crop, affine, (1024, 1024))
    cam = json.loads((folder/"camera.json").read_text())
    header, xyz, triangles = (folder/"head_ue.txt").read_text().splitlines()
    v = np.fromstring(xyz, sep=" ").reshape(-1, 3)
    camera = np.asarray(cam["location"])
    x, y, z = (v-camera).T
    f = 512/np.tan(np.deg2rad(cam["fov"]/2))
    uv = np.c_[512-f*x/y, 512+f*z/y]
    # Mirror displacements to suppress residual yaw. Fade toward skull and neck.
    delta = (ref-origin)*scale+center-neutral
    anchors = np.vstack([neutral, neutral*[-1, 1]+[1024, 0]])
    warp = RBFInterpolator(anchors, np.vstack([delta, delta*[-1, 1]]),
                           kernel="thin_plate_spline", smoothing=850)
    front = np.clip((v[:, 1]-1)/5, 0, 1)*np.clip((uv[:, 1]-230)/100, 0, 1)*np.clip((944-uv[:, 1])/92, 0, 1)
    front = front**2*(3-2*front)
    feedback = None
    if inp.get("face_feedback"):
        path = Path(inp["face_feedback"])
        if not path.is_absolute() or not path.is_file():
            raise ValueError("face_feedback requires an absolute path to the previous frontal render")
        residual = feedback_residual(crop, read_image(path))
        feedback = feedback_offsets(neutral, residual, uv, front)
    offsets = np.vstack([warp(q) for q in np.array_split(uv, 32)])
    uv += np.clip(offsets, -31, 31)*front[:, None]
    if inp.get("profile_box"):
        profile = panel(sheet, inp["profile_box"])
        if inp.get("face_profile","left") not in ("left","right"):
            raise ValueError("face_profile should specify left or right")
        if inp.get("face_profile")=="right":
            profile = profile[:,::-1]
        # A same-scale left-facing profile, with a plain margin in front of the nose.
        bg = np.median(profile[:, :5], axis=1)
        mask = np.linalg.norm(profile-bg[:, None, :], axis=2) > 35
        if not mask.any(axis=1).all() or mask[:, 0].any():
            raise ValueError("Profile needs a clear outline on every row, from forehead through chin")
        edge = mask.argmax(axis=1)
        rows = np.arange(len(edge))
        if "profile_eye_y" not in inp:
            raise ValueError("Set profile_eye_y to the profile eye row")
        eye = int(inp["profile_eye_y"])-inp["profile_box"][1]
        if not 0 <= eye < len(edge):
            raise ValueError("profile_eye_y must be inside profile_box")
        py = (rows-eye)*scale+center[1]
        forward = np.array([np.max(v[(abs(x)<.95) & (abs(uv[:, 1]-r)<19), 1], initial=0) for r in py])
        depth = (edge[eye]-edge)*scale*(camera[1]-forward[eye])/f
        dy = gaussian_filter1d(depth+forward[eye]-forward, max(1, 15/scale))
        correction = np.interp(uv[:, 1], py, np.clip(dy, -.65, .65), left=0, right=0)
        taper = np.clip((uv[:, 1]-py.min())/40, 0, 1)*np.clip((py.max()-uv[:, 1])/30, 0, 1)
        v[:, 1] += correction*np.exp(-(x/3.35)**2)*front*taper
    if feedback is not None:
        uv += feedback
        report = dict(residual_rmse_per_100_eye_span=float(np.sqrt(np.mean(np.sum(residual**2, axis=1)))),
                      max_displacement_px=float(np.linalg.norm(feedback, axis=1).max()),
                      gain=.7, affected_vertices=int(np.count_nonzero(np.any(feedback, axis=1))))
        (folder/"face_feedback.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    v[:, 0] = camera[0]+(uv[:, 0]-512)*(camera[1]-v[:, 1])/f
    v[:, 2] = camera[2]-(uv[:, 1]-512)*(camera[1]-v[:, 1])/f
    (folder/"portrait.png").write_bytes(cv2.imencode(".png", portrait)[1].tobytes())
    (folder/"head_ue.txt").write_text(header+"\n"+" ".join(f"{n:.4f}" for n in v.ravel())+"\n"+triangles+"\n")
