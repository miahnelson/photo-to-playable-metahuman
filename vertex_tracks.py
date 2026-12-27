"""Check Blender vertex projections against both render passes and make a local inspector."""
import argparse
import base64
import json
from pathlib import Path
import subprocess

import cv2
import numpy as np

from reference_package import digest, require
from reference_views import read


def validate_projection(vertices, xy, visible, angles, size, cm):
    """Check the actual camera matrices against a fixed, left-facing orthographic turn."""
    n = len(vertices)
    require(n and vertices.shape == (n, 3) and np.isfinite(vertices).all(), "Invalid vertices")
    require(xy.shape == (len(angles), n, 2) and visible.shape == xy.shape[:2]
            and visible.dtype == bool and visible.any(axis=1).all(), "Invalid visibility or pixel tracks")
    require(np.isfinite(cm) and cm > 0 and np.all((xy >= 0) & (xy < size)), "Invalid scale or framing")
    x, y, z = vertices.T
    radians = np.deg2rad(angles)[:, None]
    u = size[0]/2 + (x*np.cos(radians) + y*np.sin(radians))/cm
    v = size[1]/2 - (z-(z.max()+z.min())/2)/cm
    error = float(np.hypot(xy[:, :, 0]-u, xy[:, :, 1]-v).max())
    require(error < .01, f"Vertex tracks drift from the camera by {error:.3g} px")
    return error


def verify_pass(folder, prefix, manifest, mesh_hash, indices, xy, visible, scale):
    require(manifest["mesh_sha256"] == mesh_hash, "Turn does not belong to this mesh")
    require([item["angle_deg"] for item in manifest["sweep"]] == list(range(0, 181, 10)),
            "Need an ordered 19-view turn")
    for index, item in zip(indices, manifest["sweep"]):
        path = folder/f"{prefix}_{item['angle_deg']:03d}.png"
        require(item["view"] == path.name and item["sha256"] == digest(path), f"Frame changed at {path.name}")
        image = read(path)
        require(image.shape == (1000*scale, 512*scale, 4), "Unexpected frame dimensions")
        alpha = cv2.dilate(image[:, :, 3], np.ones((3, 3), np.uint8))
        x, y = (scale*xy[index, visible[index]]).astype(int).T
        require(np.all(alpha[y, x]), f"Visible vertices outside {path.name}")


def packed(data):
    return base64.b64encode(data.tobytes()).decode("ascii")


def run(folder):
    folder = Path(folder)
    mesh_hash = digest(folder/"mesh.npz")
    with np.load(folder/"mesh.npz", allow_pickle=False) as mesh:
        vertices = mesh["vertices"]
    with np.load(folder/"vertex_tracks.npz", allow_pickle=False) as tracks:
        require(str(tracks["mesh_sha256"]) == mesh_hash, "Vertex tracks are stale")
        size, cm = tracks["frame_size_px"], float(tracks["cm_per_pixel"])
        require(size.tolist() == [512, 1000], "Unexpected camera resolution")
        xy, visibility = tracks["xy_px"], tracks["visible"]
        angles = tracks["angles_deg"]
    residual = validate_projection(vertices, xy, visibility, angles, size, cm)
    # Older reference packages can include a diagnostic 135-degree anchor.
    require(np.array_equal(angles, np.unique(angles)) and set(range(0,181,10)) <= set(angles),
            "Missing or duplicate vertex angles")
    indices = np.searchsorted(angles, np.arange(0,181,10))
    for prefix, name, scale in [("frame","turn",1), ("wire","wire_turn",2)]:
        manifest = json.loads((folder/(name+".json")).read_text(encoding="utf-8"))
        verify_pass(folder, prefix, manifest, mesh_hash, indices, xy, visibility, scale)
    shown = visibility[indices]
    report = dict(mesh_sha256=mesh_hash, vertices=len(vertices), views=len(indices),
                  visible_in_turn=int(shown.any(axis=0).sum()), max_projection_error_px=residual,
                  cm_per_pixel=cm, viewer="vertices.html", tracks="vertex_tracks.npz")
    template = Path(__file__).with_name("vertex_viewer.html").read_text(encoding="utf-8")
    data = dict(xyz=packed(vertices.astype("<f4")), xy=packed(xy[indices].astype("<f4")),
                visible=packed(shown.astype("u1")), height=round(float(np.ptp(vertices[:,2])), 2))
    (folder/report["viewer"]).write_text(template.replace("__DATA__", json.dumps(data)), encoding="utf-8")
    (folder/"vertex_tracks.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--blender", help="Reproject without rendering, using the local Blender executable")
    args = parser.parse_args()
    if args.blender:
        script = Path(__file__).parent/"scripts"/"blender"/"render_mannequin.py"
        subprocess.run([args.blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P",
                        str(script), "--", str(args.folder/"mesh.npz"), str(args.folder), "--project-only"],
                       check=True)
    print(json.dumps(run(args.folder), indent=2))
