"""Render a gray industrial form in Blender 4.2 from an untextured triangle mesh.

blender -b --factory-startup --python-exit-code 1 -P scripts/blender/render_mannequin.py -- MESH.npz OUTPUTDIR [0 90 180]

Supply vertices in centimeters, with +X right, +Z up and -Y forward, and
zero-based triangle indices in faces. The default sweep uses 10-degree steps.
Append --wire to render visible triangle edges to wire_*.png at twice the resolution.
"""
import argparse
import hashlib
import math
from pathlib import Path
import sys
import time

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np


WIDTH, HEIGHT = 512, 1000


def geometry(path, weld=True):
    with np.load(path, allow_pickle=False) as data:
        vertices = np.asarray(data["vertices"], dtype=np.float64)
        faces = data["faces"]
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
            or not np.isfinite(vertices).all() or np.ptp(vertices[:, 2]) <= 0):
        raise ValueError("Expected finite XYZ vertices with nonzero height")
    if (faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
            or faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("Expected zero-based integer triangle indices into vertices")
    vertices *= .01
    mesh = bpy.data.meshes.new("Mannequin")
    mesh.from_pydata(vertices.tolist(), [], faces.tolist())
    if not weld:
        # The opaque wire material needs no normals. Keep the precise input
        # triangles, including coincident vertices at UV boundaries.
        mesh.update()
        return mesh, vertices
    # Coincident vertices from separate UV islands need one shared normal.
    # Weld only within one micron. Preserve the fitted shape and proportions.
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
        if not bm.faces:
            raise ValueError("Empty mannequin after welding")
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), dtype=np.bool_))
    mesh.update()
    return mesh, vertices


def matte():
    material = bpy.data.materials.new("Matte gray")
    material.use_nodes = True
    graph = material.node_tree
    graph.nodes.clear()
    diffuse = graph.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (.345, .345, .345, 1.)
    diffuse.inputs["Roughness"].default_value = .15
    output = graph.nodes.new("ShaderNodeOutputMaterial")
    graph.links.new(diffuse.outputs[0], output.inputs["Surface"])
    return material


def wire_material():
    """Show edges only at the first camera hit, including each triangle diagonal."""
    material = bpy.data.materials.new("Visible triangle edges")
    material.use_nodes = True
    graph = material.node_tree
    graph.nodes.clear()
    wire = graph.nodes.new("ShaderNodeWireframe")
    wire.use_pixel_size = True
    wire.inputs["Size"].default_value = .95
    colors = graph.nodes.new("ShaderNodeMixRGB")
    colors.inputs[1].default_value = (.006,.022,.034,1.)
    colors.inputs[2].default_value = (.32,.75,.85,1.)
    graph.links.new(wire.outputs[0], colors.inputs[0])
    emit = graph.nodes.new("ShaderNodeEmission")
    graph.links.new(colors.outputs[0], emit.inputs["Color"])
    output = graph.nodes.new("ShaderNodeOutputMaterial")
    graph.links.new(emit.outputs[0], output.inputs["Surface"])
    return material


def add(scene, data):
    obj = bpy.data.objects.new(data.name, data)
    scene.collection.objects.link(obj)
    return obj


def studio(scene, vertices):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 12
    scene.cycles.max_bounces = 0
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.render.use_persistent_data = True
    scene.render.resolution_x, scene.render.resolution_y = WIDTH, HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "Standard"
    low, high = vertices[:, 2].min(), vertices[:, 2].max()
    height = high-low
    center = Vector((0., 0., (high+low)/2))
    camera = add(scene, bpy.data.cameras.new("Orthographic"))
    camera.data.type = "ORTHO"
    camera.data.sensor_fit = "VERTICAL"
    # One fixed scale across all angles, including when rendering subsets.
    radius = np.hypot(vertices[:, 0], vertices[:, 1]).max()
    camera.data.ortho_scale = max(height/.9, 2*radius*HEIGHT/WIDTH/.98)
    camera.location = center + Vector((0., -3*height, 0.))
    camera.rotation_euler = (math.pi/2, 0., 0.)
    scene.camera = camera

    scene.world = bpy.data.worlds.new("Soft ambient")
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (1., 1., 1., 1.)
    background.inputs["Strength"].default_value = .105
    # Wide angular diameters soften the self-shadows. Directional lights
    # keep illumination consistent from the top of the form to its base.
    for name, azimuth, elevation, spread, power in (
            ("Key", -40, 29, 45, 2.65), ("Fill", 48, 8, 70, .78)):
        light = add(scene, bpy.data.lights.new(name, "SUN"))
        light.data.energy = power
        light.data.angle = math.radians(spread)
        a, e = math.radians(azimuth), math.radians(elevation)
        direction = Vector((math.sin(a)*math.cos(e), -math.cos(a)*math.cos(e), math.sin(e)))
        light.location = center + direction*height
        light.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()


def project_vertices(scene, figure, vertices, angles, args):
    """Project the original, unwelded indices. Occlusion uses a ray toward the camera."""
    camera = scene.camera
    bpy.context.view_layer.update()
    projection = camera.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(), x=WIDTH, y=HEIGHT)
    view = camera.matrix_world.inverted()
    with np.load(args.mesh, allow_pickle=False) as data:
        tree = BVHTree.FromPolygons(vertices.tolist(), data["faces"].tolist(), all_triangles=True)
    points = np.column_stack((vertices, np.ones(len(vertices))))
    xy, visible = [], []
    for angle in angles:
        figure.rotation_euler.z = -math.radians(angle)
        bpy.context.view_layer.update()
        model_view = view @ figure.matrix_world
        clip = points @ np.asarray(projection @ model_view).T
        uv = clip[:, :2]/clip[:, 3:4]
        xy.append((uv * (1, -1) + 1) * (WIDTH/2, HEIGHT/2))
        direction = (model_view.to_3x3().transposed() @ Vector((0., 0., 1.))).normalized()
        # Step ten microns off the sampled surface to avoid hitting the origin triangle.
        starts = vertices + np.asarray(direction)*1.e-5
        visible.append([tree.ray_cast(p, direction)[2] is None for p in starts.tolist()])
    np.savez_compressed(args.output/"vertex_tracks.npz",
                        mesh_sha256=hashlib.sha256(args.mesh.read_bytes()).hexdigest(),
                        angles_deg=angles, xy_px=np.asarray(xy, np.float32), visible=visible,
                        frame_size_px=(WIDTH, HEIGHT), cm_per_pixel=camera.data.ortho_scale*100/HEIGHT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("angles", nargs="*", type=int, metavar="ANGLE")
    parser.add_argument("--wire", action="store_true")
    parser.add_argument("--project-only", action="store_true", help="Export vertex tracks without rendering")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    angles = args.angles or list(range(0, 181, 10))
    if any(angle < 0 or angle > 180 for angle in angles):
        parser.error("Angles must be integers from 0 to 180 degrees")
    start = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    mesh, vertices = geometry(args.mesh, weld=not (args.wire or args.project_only))
    figure = add(scene, mesh)
    mesh.materials.append(wire_material() if args.wire else matte())
    studio(scene, vertices)
    if args.wire:
        scene.render.resolution_percentage = 200
        scene.cycles.samples = 8
        scene.cycles.use_denoising = False
        scene.cycles.filter_width = 1.
    prefix = "wire" if args.wire else "frame"
    args.output.mkdir(parents=True, exist_ok=True)
    if args.wire or args.project_only:
        project_vertices(scene, figure, vertices, angles, args)
        if args.project_only:
            return
    for angle in angles:
        figure.rotation_euler.z = -math.radians(angle)
        path = (args.output/f"{prefix}_{angle:03d}.png").resolve()
        scene.render.filepath = str(path)
        if "FINISHED" not in bpy.ops.render.render(write_still=True) or not path.is_file():
            raise RuntimeError(f"Blender could not render {path}")
    print(f"Rendered {len(angles)} mannequin views in {time.perf_counter()-start:.2f}s", flush=True)


if __name__ == "__main__":
    main()
