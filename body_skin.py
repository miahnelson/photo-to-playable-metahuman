"""Evaluate a UE skeletal GLB in mesh-local centimeters, using only NumPy.

This reads the dense, uncompressed, single-skin subset of glTF 2.0 exported
by UE. The preview uses linear blend skinning and omits runtime correctives.
"""
import copy
import json
from pathlib import Path
import struct

import numpy as np

from scripts.ue.mhp_studio_pose import rotations


def _load(path):
    raw = Path(path).read_bytes()
    if len(raw) < 28:
        raise ValueError("Truncated GLB")
    magic, version, size, n, kind = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, size, kind) != (b"glTF", 2, len(raw), b"JSON") or n + 28 > size:
        raise ValueError("Expected a binary glTF 2.0 file")
    data = json.loads(raw[20:20+n])
    length, kind = struct.unpack_from("<I4s", raw, 20+n)
    if kind != b"BIN\0" or length+n+28 > size:
        raise ValueError("Expected a complete GLB binary chunk")
    binary = memoryview(raw)[28+n:28+n+length]

    def read(index, shape, types):
        a = data["accessors"][index]
        if a["type"] != shape or a["componentType"] not in types or "sparse" in a:
            raise ValueError(f"Unsupported GLB accessor {index}, expected dense {shape}")
        view = data["bufferViews"][a["bufferView"]]
        dtype = np.dtype({5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]])
        width = {"VEC3": 3, "VEC4": 4, "SCALAR": 1, "MAT4": 16}[shape]
        stride = view.get("byteStride", width*dtype.itemsize)
        base, offset, count = view.get("byteOffset", 0), a.get("byteOffset", 0), a["count"]
        end = offset + (count-1)*stride + width*dtype.itemsize
        if (view["buffer"] != 0 or min(base, offset) < 0 or count < 1 or stride < width*dtype.itemsize
                or end > view["byteLength"] or base + end > length):
            raise ValueError(f"GLB accessor {index} outside buffer")
        return np.ndarray((count, width), dtype, binary, base+offset, (stride, dtype.itemsize))

    return data, read


def _rotation(pitch, roll, yaw=0.):
    """UE FRotator acting on column vectors, with yaw applied last."""
    p, r = np.deg2rad([pitch, roll])
    cp, cr, sp, sr = np.cos(p), np.cos(r), np.sin(p), np.sin(r)
    matrix = np.array([[cp, sp*sr, -sp*cr], [0., cr, sr], [sp, -cp*sr, cp*cr]])
    if yaw:
        y = np.deg2rad(yaw)
        cy, sy = np.cos(y), np.sin(y)
        matrix = np.array([[cy, -sy, 0.], [sy, cy, 0.], [0., 0., 1.]]) @ matrix
    return matrix


class Skin:
    def __init__(self, path):
        data, read = _load(path)
        nodes = data["nodes"]
        meshes = [n for n in nodes if "skin" in n and "mesh" in n]
        if len(meshes) != 1:
            raise ValueError("Expected one skinned mesh in the UE GLB")
        mesh = meshes[0]
        skin = data["skins"][mesh["skin"]]
        joints = np.array(skin["joints"], dtype=int)
        self._bones = {nodes[i]["name"]: i for i in joints}
        self._parents = {child: i for i, node in enumerate(nodes) for child in node.get("children", [])}
        inverse = read(skin["inverseBindMatrices"], "MAT4", (5126,))
        if len(inverse) != len(joints) or len(self._bones) != len(joints):
            raise ValueError("Expected a unique name and inverse bind matrix per joint")
        # glTF serializes matrices column-major. An inverse bind matrix
        # maps a point from mesh space to the joint's bind space.
        bind = np.linalg.inv(inverse.astype(float).reshape(-1, 4, 4).transpose(0, 2, 1))
        self._pivots = dict(zip(joints, bind[:, [0, 2, 1], 3]*100))
        positions, triangles, influences = [], [], []
        groups = {}
        total = 0
        for prim in data["meshes"][mesh["mesh"]]["primitives"]:
            if prim.get("mode", 4) != 4:
                raise ValueError("Expected GLB triangles")
            a = prim["attributes"]
            pairs = [(a["JOINTS_"+k[8:]], a[k]) for k in sorted(a) if k.startswith("WEIGHTS_")]
            key = (a["POSITION"], tuple(pairs))
            if key not in groups:
                v = read(a["POSITION"], "VEC3", (5126,))
                if not pairs or not np.isfinite(v).all():
                    raise ValueError("Missing weights or invalid GLB vertices")
                ids, values = [], []
                for ji, wi in pairs:
                    j = read(ji, "VEC4", (5121, 5123))
                    w = read(wi, "VEC4", (5121, 5123, 5126))
                    if len(v) != len(j) or j.shape != w.shape or j.max() >= len(joints):
                        raise ValueError("Invalid GLB vertex joints")
                    ids.append(joints[j])
                    values.append(w.astype(float)/(np.iinfo(w.dtype).max if w.dtype.kind == "u" else 1.))
                weights = np.hstack(values)
                sums = weights.sum(axis=1, keepdims=True)
                if (weights < 0).any() or (sums <= 0).any() or not np.isfinite(sums).all():
                    raise ValueError("Invalid GLB skin weights")
                influences.append((np.hstack(ids), weights/sums))
                positions.append(v[:, [0, 2, 1]].astype(float)*100)
                groups[key] = total, len(v)
                total += len(v)
            start, count = groups[key]
            idx = (read(prim["indices"], "SCALAR", (5121, 5123, 5125)).astype(int).ravel()
                   if "indices" in prim else np.arange(count))
            if idx.size % 3 or idx.max() >= count:
                raise ValueError("Invalid GLB triangle indices")
            # Swapping Y and Z changes handedness. Reverse winding as well.
            triangles.append(idx.reshape(-1, 3)[:, [0, 2, 1]] + start)
        self.vertices = np.ascontiguousarray(np.vstack(positions))
        self.triangles = np.ascontiguousarray(np.vstack(triangles))
        self._groups = influences
        self._influence = {}
        self._active = {}
        self._nodes = nodes

    def with_delta(self, delta):
        """Create an independent surface trial sharing the topology and skin weights."""
        delta = np.asarray(delta, dtype=float)
        if delta.shape != self.vertices.shape or not np.isfinite(delta).all():
            raise ValueError("Expected one finite XYZ displacement per GLB vertex")
        trial = copy.copy(self)
        trial.vertices = self.vertices + delta
        trial._active = {}
        return trial

    def pivot(self, bone, options=None, hand_scale=1.):
        """Return a joint's component position (cm), optionally in a studio pose."""
        joint = self._bones[bone]
        point = self._pivots[joint]
        if not options and hand_scale == 1.:
            return point.copy()
        transforms = {self._bones[name]: (r, t) for name, r, t, _, _ in self._transforms(options, hand_scale)}
        while joint is not None and joint not in transforms:
            joint = self._parents.get(joint)
        if joint is None:
            return point.copy()
        r, t = transforms[joint]
        return r @ point + t

    def influence(self, bone):
        """Sum each vertex's normalized weights on this joint and descendants."""
        if bone not in self._influence:
            selected = np.zeros(len(self._nodes), dtype=bool)
            todo = [self._bones[bone]]
            while todo:
                i = todo.pop()
                if selected[i]:
                    raise ValueError("Invalid GLB node hierarchy")
                selected[i] = True
                todo.extend(self._nodes[i].get("children", []))
            weights = np.concatenate([(selected[j]*w).sum(axis=1) for j, w in self._groups])
            weights.flags.writeable = False
            self._influence[bone] = weights
        return self._influence[bone]

    def _transforms(self, options, hand_scale):
        transforms = {None: (np.eye(3), np.zeros(3))}
        offsets = rotations(options) if options else {}
        if hand_scale != 1.:
            if not .72 <= hand_scale <= 1.18:
                raise ValueError("hand_scale must be between 0.72 and 1.18")
            for bone in ("hand_l", "hand_r"):
                offsets.setdefault(bone, (0., 0.))
        for bone, angles in offsets.items():
            joint = self._bones[bone]
            ancestor = self._parents.get(joint)
            while ancestor not in transforms:
                ancestor = self._parents.get(ancestor)
            old_r, old_t = transforms[ancestor]
            pivot = old_r @ self._pivots[joint] + old_t
            delta = _rotation(*angles)
            if bone in ("hand_l", "hand_r"):
                delta *= hand_scale
            r = delta @ old_r
            t = delta @ (old_t - pivot) + pivot
            transforms[joint] = r, t
            yield bone, r, t, old_r, old_t

    def pose(self, options, hand_scale=1.):
        """Apply the same proximal-first component rotations used by UE studio capture."""
        vertices = self.vertices.copy()
        for bone, r, t, old_r, old_t in self._transforms(options, hand_scale):
            # Add the change from the ancestor's full transform to the
            # joint's full transform. Blending already blended points would
            # apply the parent's weight twice near a shared boundary.
            if bone not in self._active:
                weights = self.influence(bone)
                i = np.flatnonzero(weights)
                self._active[bone] = i, weights[i, None], self.vertices[i]
            i, w, points = self._active[bone]
            vertices[i] += w * (points @ (r-old_r).T + (t-old_t))
        return vertices
