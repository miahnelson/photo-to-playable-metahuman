"""Project a fitted frontal portrait onto the assembled head's existing UV0 albedo."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import trimesh

from body_sheet import read_image
from face_sheet import landmarks
from reference_views import save
from scripts.ue.mhp_suit import skin_gain


def geometry(path):
    """UE's LOD0 rig export has a head primitive and two separate eyeballs."""
    scene = trimesh.load_scene(path, process=False)
    eyes, heads = [], []
    for mesh in scene.geometry.values():
        name = getattr(getattr(mesh.visual, "material", None), "name", "") or ""
        if name == "M_GrayTexture_Eyes":
            eyes.append(mesh.bounds.mean(0))
        elif name == "M_GrayTexture_Head":
            heads.append(mesh)
    if len(heads) != 1 or len(eyes) != 2:
        raise ValueError("Expected the UE rig head GLB with one skin and two eye primitives")
    mesh = heads[0]
    # Trimesh uses bottom-left UVs. The PNG's first row is at the top.
    uv = np.array(getattr(mesh.visual, "uv", None), dtype=np.float32)
    if uv.shape != (len(mesh.vertices), 2) or not np.isfinite(uv).all() or uv.min() < 0 or uv.max() > 1:
        raise ValueError("Expected a single UV0 tile on the head")
    uv[:, 1] = 1 - uv[:, 1]
    vertices = mesh.vertices[:, [0, 2, 1]] * 100
    normal = mesh.vertex_normals[:, [0, 2, 1]]
    eyes = np.array(sorted(eyes, key=lambda p: p[0]))[:, [0, 2, 1]] * 100
    return vertices, normal, mesh.faces, uv, eyes


def project(points, camera):
    """Same square pinhole camera as face_sheet.prepare, looking down negative Y."""
    if camera["rotation"] != dict(pitch=0, yaw=-90, roll=0) or not 0 < camera["fov"] < 120:
        raise ValueError("Expected the original front-facing conform camera")
    x, y, z = (points - np.asarray(camera["location"])).T
    if not np.all(y < 0):
        raise ValueError("Head lies behind camera")
    center = camera["res"]/2
    focal = center / np.tan(np.radians(camera["fov"]/2))
    return np.column_stack((center - focal*x/y, center + focal*z/y))


def register(points, eyes, reference):
    """Fit only a similarity from the two eye centers. Keep all skin geometry intact."""
    a, b = eyes[1] - eyes[0], reference[1] - reference[0]
    span = np.linalg.norm(b)
    if not span > 1 or not .8*span < np.linalg.norm(a) < 1.2*span:
        raise ValueError("Eye span differs too much between portrait and fitted rig")
    dot, cross = a@b, a[0]*b[1]-a[1]*b[0]
    if dot <= 0 or abs(cross) > .2*dot or np.max(np.linalg.norm(eyes-reference, axis=1)) > .32*span:
        raise ValueError("Portrait alignment is inconsistent with the fitted rig")
    transform = np.array([[dot, cross], [-cross, dot]])/(a@a)
    return (points-eyes.mean(0))@transform + reference.mean(0)


def smooth(x):
    x = np.clip(x, 0., 1.)
    return x*x*(3-2*x)


def fields(portrait, lm):
    """Prepare a feathered skin mask, brow density, high-pass luminance and chroma."""
    eyes = np.array([lm[[33, 133]].mean(0), lm[[362, 263]].mean(0)])
    middle = eyes.mean(0)
    span = np.linalg.norm(eyes[1]-eyes[0])
    size = portrait.shape[:2]
    if not .12*size[1] < span < .4*size[1]:
        raise ValueError("Expected a single fitted portrait with both eyes visible")
    y, x = np.indices(size, dtype=np.float32)
    x, y = (x-middle[0])/span, (y-middle[1])/span
    radius = np.sqrt((x/.92)**2 + ((y-.33)/1.52)**2)
    mask = smooth((1-radius)/.21)

    def regions(groups, padding, fade):
        shape = np.zeros(size, dtype=np.uint8)
        for group in groups:
            hull = cv2.convexHull(np.rint(lm[group]).astype(np.int32))
            cv2.fillConvexPoly(shape, hull, 1)
        margin = cv2.distanceTransform(1-shape, cv2.DIST_L2, 5)/span
        return 1-smooth((margin-padding)/fade)

    # Do not transfer eye whites, lashes, mouth opening, lips or nostril shadows.
    protect = regions([[33, 160, 159, 158, 133, 153, 145, 144],
                       [362, 385, 386, 387, 263, 373, 374, 380],
                       [61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91],
                       [98, 2, 327, 1]], .042, .07)
    brows = regions([[70, 63, 105, 66, 107, 55, 65, 52, 53, 46],
                     [300, 293, 334, 296, 336, 285, 295, 282, 283, 276]], .008, .047)
    # Taper the tails before the temples, where loose strands often cross the brow.
    brows *= smooth((.79-abs(x))/.13)
    mask = np.maximum(mask, brows) * (1-protect)
    lab = cv2.cvtColor(portrait.astype(np.float32)/255, cv2.COLOR_BGR2LAB)
    light = lab[:, :, 0]
    # A vertical lock can leave a baked dark line and a bright halo on both
    # sides of its former location when the groom moves. Find narrow, sustained
    # dark streaks by closing horizontally and opening along the strand.
    half_width = max(2, round(.04*span))
    filled = cv2.morphologyEx(light, cv2.MORPH_CLOSE, np.ones((1, 2*half_width+1), np.uint8))
    dark = ((filled-light > 10) & (abs(x) > .32) & (abs(x) < .9)).astype(np.uint8)
    streaks = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((max(5, round(.065*span)), 1), np.uint8))
    if streaks.any():
        distance = cv2.distanceTransform(1-streaks, cv2.DIST_L2, 5)/span
        mask *= smooth((distance-.019)/.047)
    cheek = (abs(x) < .62) & (abs(x) > .32) & (y > .28) & (y < .64)
    median = np.median(light[cheek])
    # Preserve only small-scale luminance variation. Exclude unusually dark
    # patches outside the brows to suppress makeup, cast shadows and loose hair.
    fine = light - cv2.GaussianBlur(light, (0, 0), .023*span)
    fine = np.clip(fine, -7, 5) * smooth((light-median+28)/17)
    brow = np.clip((median-light-9)*.72, 0, 32)*brows
    chroma = cv2.GaussianBlur(lab[:, :, 1:], (0, 0), .013*span)
    return eyes, np.dstack((mask, fine, brow, chroma)).astype(np.float32)


def triangles(xy, shape, faces):
    # Painter's order for the front view. UV charts are non-overlapping.
    index = np.full(shape, -1, dtype=np.int32)
    for i, tri in enumerate(np.rint(xy[faces]*16).astype(np.int32)):
        cv2.fillConvexPoly(index, tri, i, shift=4)
    return index


def interpolate(shape, xy, faces, values):
    """Interpolate vertex attributes at pixel centers in bounded batches."""
    ids = triangles(xy, shape, faces)
    rows, cols = np.nonzero(ids >= 0)
    for start in range(0, len(rows), 100000):
        r, c = rows[start:start+100000], cols[start:start+100000]
        tri = faces[ids[r, c]]
        a, b, d = xy[tri].transpose(1, 0, 2)
        p = np.column_stack((c, r)) - a
        def cross(s, t):
            return s[:, 0]*t[:, 1] - s[:, 1]*t[:, 0]
        det = cross(b-a, d-a)
        det[abs(det) < 1e-7] = 1.
        u, v = cross(p, d-a)/det, cross(b-a, p)/det
        w = np.maximum(np.column_stack((1-u-v, u, v)), 0.)
        w /= w.sum(axis=1)[:, None]
        yield r, c, np.einsum("ij,ijk->ik", w, values[tri]).astype(np.float32)


def shade(base, sample, strength):
    lab = cv2.cvtColor(base.reshape(-1, 1, 3).astype(np.float32)/255, cv2.COLOR_BGR2LAB)[:, 0]
    amount, fine, brow, a, b = sample.T
    amount = amount*strength
    lab[:, 0] += amount*(fine-brow)
    lab[:, 1:] += amount[:, None]*np.clip((np.c_[a, b]-lab[:, 1:])*.52, -6, 6)
    color = cv2.cvtColor(lab[:, None, :], cv2.COLOR_LAB2BGR)[:, 0]
    return np.rint(color*255).clip(0, 255).astype(np.uint8)


def gain_texture(texture, gain):
    """Correct the encoded albedo in linear light. Preserve texture alpha exactly."""
    gain = skin_gain(gain)
    if gain == (1., 1., 1.):
        return texture
    # The source is an 8-bit sRGB PNG. Apply a per-channel lookup table in BGR
    # order, matching the linear multiplication performed by UE on sampled RGB.
    encoded = np.arange(256, dtype=float)/255.
    linear = np.where(encoded <= .04045, encoded/12.92, ((encoded+.055)/1.055)**2.4)
    scaled = np.clip(linear[:, None]*gain[::-1], 0., 1.)
    srgb = np.where(scaled <= .0031308, 12.92*scaled, 1.055*scaled**(1/2.4)-.055)
    lut = np.rint(255*srgb).astype(np.uint8)
    out = texture.copy()
    for channel in range(3):
        out[:, :, channel] = lut[texture[:, :, channel], channel]
    return out


def bake(skin, mesh, camera, portrait, lm, strength=1., skin_gain_rgb=None):
    vertices, normal, faces, uv, eyes = mesh
    target, detail = fields(portrait, lm)
    projected = project(eyes, camera)
    xy = register(project(vertices, camera), projected, target)
    pixels = uv*np.array(skin.shape[1::-1]) - .5
    view = np.asarray(camera["location"]) - vertices
    facing = (normal*view).sum(1)/np.linalg.norm(view, axis=1)
    # Sort by forward position and reject the back of the head, hidden texels
    # and grazing angles. This also protects the inside of the mouth.
    depth = vertices[:, 1]
    faces = faces[facing[faces].max(1) > .12]
    faces = faces[np.argsort(depth[faces].mean(1))]
    visible = np.full(portrait.shape[:2], -1000., dtype=np.float32)
    lookup = np.full((*visible.shape, 2), -1, dtype=np.float32)
    for r, c, values in interpolate(visible.shape, xy, faces, np.c_[depth, pixels]):
        visible[r, c], lookup[r, c] = values[:, 0], values[:, 1:]
    result = skin.copy()
    for r, c, values in interpolate(skin.shape[:2], pixels, faces, np.c_[xy, facing, depth]):
        x, y, direction, z = values.T
        px, py = np.rint(x).astype(int), np.rint(y).astype(int)
        valid = (px >= 0) & (px < visible.shape[1]) & (py >= 0) & (py < visible.shape[0])
        valid[valid] &= z[valid] >= visible[py[valid], px[valid]] - .2
        if not valid.any():
            continue
        # Sample channels together without exceeding remap's 32767-pixel edge limit.
        pos = values[valid, :2]
        samples = np.vstack([cv2.remap(detail, chunk[:, None, :], None, cv2.INTER_LINEAR)[:, 0]
                             for chunk in np.array_split(pos, 1+len(pos)//32000)])
        samples[:, 0] *= smooth((direction[valid]-.12)/.55)
        keep = samples[:, 0] > .01
        r, c = r[valid][keep], c[valid][keep]
        if len(r):
            result[r, c, :3] = shade(skin[r, c, :3], samples[keep], strength)
    changed = np.count_nonzero(np.any(result != skin, axis=2))
    if changed < .002*skin.shape[0]*skin.shape[1]:
        raise ValueError("Insufficient visible facial detail. Check the rig and reference alignment.")
    # Apply before the collar is painted, so the collar and suit remain matched.
    result = gain_texture(result, skin_gain_rgb)
    def frontal(texture):
        return cv2.remap(texture[:, :, :3], lookup, None, cv2.INTER_LINEAR, borderValue=(90, 90, 90))
    panels = [portrait, frontal(skin), frontal(result)]
    preview = np.hstack([cv2.resize(im, (480, 480), interpolation=cv2.INTER_AREA) for im in panels])
    info = dict(changed_pixels=int(changed), skin_vertices=len(vertices), strength=strength,
                projected_eyes=projected.round(2).tolist(), reference_eyes=target.round(2).tolist())
    if skin_gain_rgb is not None:
        info["skin_gain_rgb"] = list(skin_gain(skin_gain_rgb))
        info["detail_pixels"] = int(changed)
        info["changed_pixels"] = int(np.count_nonzero(np.any(result != skin, axis=2)))
    return result, preview, info


def collar(texture, mesh, gray=False):
    """Continue a fitted suit onto the shoulders carried by the head UV atlas."""
    vertices, _, faces, uv, eyes = mesh
    pixels = uv*np.array(texture.shape[1::-1])-.5
    top = vertices[:,2].max()
    limit = eyes[:,2].mean() - 1.24*(top-eyes[:,2].mean())
    result = texture.copy()
    marker = np.zeros(result.shape[:2], np.uint8)
    faces = faces[vertices[faces,2].min(axis=1) <= limit]
    for r,c,xyz in interpolate(texture.shape[:2],pixels,faces,vertices):
        x,y,z = xyz.T
        active = z < limit
        color = np.tile(np.array([76,46,39],np.uint8),(len(x),1))
        color[z>limit-.6]=[40,29,24]
        color[(abs(x)<.28)&(y>1)] = [34,24,20]
        color[np.abs(abs(x)-(4.+.58*(limit-z)))<.23]=[155,118,80]
        if gray:
            color[:] = 118  # 18% linear grey encoded in sRGB
        result[r[active],c[active],:3] = color[active]
        marker[r[active],c[active]] = 1
    # Pad UV seams without pulling in the underlying strap color.
    for _ in range(16):
        outer = cv2.dilate(marker,None)
        ring = outer>marker
        result[ring,:3] = cv2.dilate(result[:,:,:3]*marker[:,:,None],None)[ring]
        marker = outer
    return result


def run(work, strength=1., suit=False, skin_gain_rgb=None):
    if not .1 <= strength <= 1:
        raise ValueError("Use --strength from 0.1 to 1")
    skin_gain(skin_gain_rgb)
    folder, mh = Path(work)/"likeness", Path(work)/"mh"
    camera = json.loads((mh/"camera.json").read_text(encoding="utf-8"))
    skin = read_image(folder/"skin.png")
    portrait = read_image(mh/"portrait.png")[:, :, :3]
    if portrait.shape[:2] != (camera["res"],)*2 or skin.shape[2] != 4:
        raise ValueError("Use the original square conform portrait and 8-bit BGRA skin export")
    mesh = geometry(folder/"face.glb")
    result, preview, info = bake(skin, mesh, camera, portrait,
                                 landmarks(portrait), strength, skin_gain_rgb)
    if suit:
        result = collar(result,mesh,gray=suit=="gray")
        info["suit_collar"] = True
    for name, image in (("face_detail", result), ("face_review", preview)):
        save(folder/(name + ".png"), image)
    (folder/"face_detail.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return (folder/"face_detail.png").resolve().as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="Character work folder with mh/ and likeness/")
    parser.add_argument("--strength", type=float, default=1.)
    parser.add_argument("--suit", action="store_true", help="extend the measuring suit up to the neck")
    parser.add_argument("--skin-gain-rgb", type=float, nargs=3, metavar=("RED", "GREEN", "BLUE"),
                        help="Optional multipliers for linear skin color")
    args = parser.parse_args()
    play = dict(face_detail=run(args.work, args.strength, args.suit, args.skin_gain_rgb))
    if args.skin_gain_rgb is not None:
        play["skin_gain_rgb"] = args.skin_gain_rgb
    print(json.dumps({"play":play}))


if __name__ == "__main__":
    main()
