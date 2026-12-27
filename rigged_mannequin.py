"""Bind a fitted gray display mannequin for local Blender posing tests.

python rigged_mannequin.py FIT_FOLDER CHARACTER_FOLDER

FIT_FOLDER contains mesh.npz, pose.json and surface_delta.json. The character
folder supplies the matching likeness/body.glb and likeness/face.glb. The
output is a new rest pose with body joints and linear skinning. It has no
facial rig, corrective animation, original materials or UE gameplay controls.
"""
import argparse
import json
from pathlib import Path
import struct

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from body_skin import Skin, _load


def _blender_to_gltf(points):
    """Map Blender XYZ centimeters to glTF XYZ meters."""
    return points[:, [0, 2, 1]] * [.01, .01, -.01]


def _parent(skin, node, joints):
    while node is not None and node not in joints:
        node = skin._parents.get(node)
    return node


def skeleton(path, body, pose, hands, offset):
    """Rebind at the posed joint frames. Bake hand size into joint spacing."""
    data, read = _load(path)
    entry, = [n for n in data["nodes"] if "skin" in n and "mesh" in n]
    inverse = read(data["skins"][entry["skin"]]["inverseBindMatrices"], "MAT4", (5126,))
    source = np.linalg.inv(inverse.astype(float).reshape(-1, 4, 4).transpose(0, 2, 1))
    names = list(body._bones)
    indices = {n:i for i, n in enumerate(body._bones.values())}
    transforms = {body._bones[name]:(r,t) for name,r,t,_,_ in body._transforms(pose, hands)}
    transforms[None] = np.eye(3), np.zeros(3)
    world = np.tile(np.eye(4), (len(names), 1, 1))
    swap = np.eye(3)[[0, 2, 1]]
    reflect = np.diag([-1., 1., 1.])
    for joint, i in indices.items():
        r, t = transforms[_parent(body, joint, transforms)]
        point = r @ body._pivots[joint] + t
        world[i,:3,3] = np.array([-point[0], point[2], point[1]+offset]) * .01
        # Preserve the UE joint axes. A reflection must act on both the
        # world and local basis to keep the resulting quaternion proper.
        rot = r / np.linalg.norm(r[:,0])
        axes = reflect @ swap @ rot @ swap @ source[i,:3,:3] @ reflect
        world[i,:3,:3] = Rotation.from_matrix(axes).as_matrix()
    inverse = np.linalg.inv(world)
    nodes = [dict(name=name) for name in names]
    roots = []
    for joint, i in indices.items():
        parent = _parent(body, body._parents.get(joint), indices)
        local = world[i]
        if parent is None:
            roots.append(i)
        else:
            j = indices[parent]
            nodes[j].setdefault("children", []).append(i)
            local = inverse[j] @ world[i]
        nodes[i].update(translation=local[:3,3].tolist(),
                        rotation=Rotation.from_matrix(local[:3,:3]).as_quat().tolist())
    if len(roots) != 1:
        raise ValueError("Expected a single rooted skeleton")
    return nodes, roots[0], inverse


def influences(skin, target):
    """Map each source joint to its closest ancestor in the body skeleton."""
    common = {joint:target[name] for name,joint in skin._bones.items() if name in target}
    table = np.full(len(skin._nodes), -1, dtype=int)
    for joint in skin._bones.values():
        match = _parent(skin, joint, common)
        if match is not None:
            table[joint] = common[match]
    width = max(w.shape[1] for _,w in skin._groups)
    ids = np.zeros((len(skin.vertices), width), dtype=int)
    weights = np.zeros_like(ids, dtype=float)
    start = 0
    for joints,w in skin._groups:
        end = start+len(w)
        ids[start:end,:w.shape[1]] = table[joints]
        weights[start:end,:w.shape[1]] = w
        start = end
    return ids, weights


def transfer(vertices, body, pose, hands, face_path):
    target = {name:i for i,name in enumerate(body._bones)}
    points = body.pose(pose, hands)
    distance, closest = cKDTree(points).query(vertices)
    matched = distance < .01
    if matched.sum() < min(len(vertices), len(points))*.8:
        raise ValueError("The mannequin and posed body disagree. Check the pose, offset and surface.")
    ids, weights = (a[closest] for a in influences(body, target))
    stats = dict(collar_vertices=0, cap_vertices=0)
    if not matched.all():
        if "head" not in target or "neck_01" not in target:
            raise ValueError("No matching head and neck joints for the blank cap")
        face = Skin(face_path)
        spine = {k:v for k,v in pose.items() if k.startswith("spine")}
        neck = body.pivot("neck_01", pose)
        if np.linalg.norm(body.pivot("neck_01")-face.pivot("neck_01")) > .05:
            raise ValueError("The face and body belong to different skeletons")
        dist, nearest = cKDTree(face.pose(spine)).query(vertices[~matched])
        patch = dist < .01
        if np.any(vertices[~matched,2][~patch] < neck[2]-1.):
            raise ValueError("Unmatched body vertices below the neck")
        # The face GLB supplies weights only. Its facial descendants collapse
        # to the body head joint, leaving no facial geometry or control bones.
        j, w = influences(face, target)
        width = max(j.shape[1], ids.shape[1])
        def pad(data):
            return np.pad(data, ((0,0),(0,width-data.shape[1])))
        ids, weights = pad(ids), pad(weights)
        ids[~matched], weights[~matched] = pad(j[nearest]), pad(w[nearest])
        stats.update(collar_vertices=int(patch.sum()), cap_vertices=int((~patch).sum()))
    if np.any((ids < 0) & (weights > 0)):
        raise ValueError("Unmapped skin weights")
    # Several facial bones can collapse to one head index. glTF requires
    # unique nonzero joint entries per vertex, even across weight sets.
    for k in range(1, ids.shape[1]):
        same = ids[:,:k] == ids[:,k,None]
        first = same.argmax(axis=1)
        rows = np.flatnonzero(same.any(axis=1))
        weights[rows,first[rows]] += weights[rows,k]
        weights[rows,k] = 0.
    order = np.argsort(-weights, axis=1, kind="stable")
    weights = np.take_along_axis(weights, order, axis=1)
    weights /= weights.sum(axis=1, keepdims=True)
    ids = np.where(weights>0, np.take_along_axis(ids, order, axis=1), 0)
    sets = (int((weights>0).sum(axis=1).max())+3)//4
    stats.update(body_vertices=int(matched.sum()), max_body_error_cm=float(distance[matched].max()),
                 median_body_error_cm=float(np.median(distance[matched])))
    return ids[:,:4*sets], weights[:,:4*sets], stats


def encode(vertices, faces, nodes, root, inverse, ids, weights):
    """One GLB, one gray mesh, one skin. No external files or animation."""
    views, accessors, binary = [], [], bytearray()

    def add(values, kind, dtype, bounds=False):
        a = np.ascontiguousarray(values, dtype=dtype)
        if not np.isfinite(a).all():
            raise ValueError("Non-finite geometry or transforms")
        binary.extend(bytes(-len(binary)%4))
        item = dict(bufferView=len(views), componentType={"<f4":5126,"<u2":5123,"<u4":5125}[dtype],
                    type=kind, count=len(a))
        if bounds:
            item.update(min=a.min(axis=0).tolist(), max=a.max(axis=0).tolist())
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=a.nbytes))
        binary.extend(a.tobytes())
        accessors.append(item)
        return len(accessors)-1

    p = _blender_to_gltf(vertices)
    a,b,c = p[faces].transpose(1,0,2)
    normals = np.zeros_like(p)
    triangle = np.cross(b-a,c-a)
    for i in range(3):
        np.add.at(normals, faces[:,i], triangle)
    magnitude = np.linalg.norm(normals, axis=1)
    if np.any(magnitude == 0):
        raise ValueError("The fitted mesh contains unreferenced or degenerate vertices")
    attr = dict(POSITION=add(p, "VEC3", "<f4", True),
                NORMAL=add(normals/magnitude[:,None], "VEC3", "<f4"))
    for k in range(0, weights.shape[1], 4):
        attr[f"JOINTS_{k//4}"] = add(ids[:,k:k+4], "VEC4", "<u2")
        attr[f"WEIGHTS_{k//4}"] = add(weights[:,k:k+4], "VEC4", "<f4")
    primitive = dict(attributes=attr, material=0, indices=add(faces.ravel(), "SCALAR", "<u4"))
    matrices = add(inverse.transpose(0,2,1).reshape(-1,16), "MAT4", "<f4")
    gray = dict(baseColorFactor=[.48,.48,.48,1.], metallicFactor=0., roughnessFactor=.86)
    skin = dict(name="Posed body", joints=list(range(len(nodes))), skeleton=root, inverseBindMatrices=matrices)
    data = dict(asset=dict(version="2.0",generator="rigged_mannequin.py"), scene=0,
                scenes=[dict(nodes=[root,len(nodes)])],
                nodes=nodes+[dict(name="Mannequin", mesh=0, skin=0)], skins=[skin],
                meshes=[dict(name="Fitted surface", primitives=[primitive])],
                materials=[dict(name="Matte gray",pbrMetallicRoughness=gray)],
                accessors=accessors, bufferViews=views, buffers=[dict(byteLength=len(binary))])
    payload = json.dumps(data,separators=(",",":"),allow_nan=False).encode("utf-8")
    payload += b" " * (-len(payload)%4)
    return (struct.pack("<4sIII4s", b"glTF",2,28+len(payload)+len(binary),len(payload),b"JSON")
            + payload + struct.pack("<I4s",len(binary),b"BIN\0") + binary)


def export(folder, character):
    folder, source = Path(folder), Path(character)/"likeness"
    pose = json.loads((folder/"pose.json").read_text(encoding="utf-8"))
    hands = pose.pop("hand_scale", 1.)
    offset = pose.pop("side_offset_cm", 0.)
    with np.load(folder/"mesh.npz", allow_pickle=False) as mesh:
        vertices = np.asarray(mesh["vertices"], dtype=float)
        faces = mesh["faces"]
        bind = mesh.get("bind_vertices")
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices) or not np.isfinite(vertices).all()
            or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces) or faces.dtype.kind not in "ui"
            or faces.min()<0 or faces.max()>=len(vertices)):
        raise ValueError("Expected finite XYZ vertices and zero-based triangle indices")
    path = source/"body.glb"
    body = Skin(path)
    surface = json.loads((folder/"surface_delta.json").read_text(encoding="utf-8"))
    if not np.array_equal(body.vertices, surface["vertices"]):
        raise ValueError("Surface and body GLB do not match")
    body = body.with_delta(surface["delta"])
    points = vertices * [-1.,-1.,1.] - [0.,offset,0.]
    # dress_form preserves vertex IDs but smooths the rendered surface.
    # Bind by the original welded positions, never by smoothed proximity.
    mapping = "original"
    if bind is None and "neck_01" in body._bones:
        distances = cKDTree(points).query(body.pose(pose,hands))[0]
        if np.median(distances) > .01:
            from mannequin_sweep import template
            base, _, _ = template(source, pose, hands, surface)
            if not np.array_equal(np.sort(base.faces, axis=1), np.sort(faces[:len(base.faces)],axis=1)):
                raise ValueError("The fitted form changed the original welded topology")
            bind = base.vertices.copy()
            bind[:,1] -= offset
            mapping = "reconstructed"
    if bind is not None:
        if mapping == "original":
            mapping = "stored"
        if bind.ndim != 2 or bind.shape[1]!=3 or not 0<len(bind)<=len(points):
            raise ValueError("Expected the original welded body positions before the cap")
        points[:len(bind)] = bind * [-1.,-1.,1.] - [0.,offset,0.]
    ids, weights, stats = transfer(points, body, pose, hands, source/"face.glb")
    nodes, root, inverse = skeleton(path, body, pose, hands, offset)
    glb = encode(vertices, faces, nodes, root, inverse, ids, weights)
    output = folder/"rigged_mannequin.glb"
    output.write_bytes(glb)
    return dict(output=str(output), mapping=mapping, vertices=len(vertices), triangles=len(faces), joints=len(nodes),
                max_influences=int((weights>0).sum(axis=1).max()), **stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("character", type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.folder, args.character), indent=2))
