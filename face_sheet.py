"""Fit a neutral UE head to a frontal panel and optional left-facing profile."""
import json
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
    offsets = np.vstack([warp(q) for q in np.array_split(uv, 32)])
    uv += np.clip(offsets, -31, 31)*front[:, None]
    if inp.get("profile_box"):
        profile = panel(sheet, inp["profile_box"])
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
    v[:, 0] = camera[0]+(uv[:, 0]-512)*(camera[1]-v[:, 1])/f
    v[:, 2] = camera[2]-(uv[:, 1]-512)*(camera[1]-v[:, 1])/f
    (folder/"portrait.png").write_bytes(cv2.imencode(".png", portrait)[1].tobytes())
    (folder/"head_ue.txt").write_text(header+"\n"+" ".join(f"{n:.4f}" for n in v.ravel())+"\n"+triangles+"\n")
