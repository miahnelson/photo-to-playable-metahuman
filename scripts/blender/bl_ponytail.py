"""Export sampled hair curves through Blender's native Alembic strand writer."""
import sys
import bpy
import numpy as np


source, output = sys.argv[sys.argv.index("--")+1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
with np.load(source) as data:
    points = data["positions"]
    counts = data["counts"]
    radii = data["radii"]
assert counts.sum() == len(points) == len(radii)
curves = bpy.data.hair_curves.new("Gathered")
curves.add_curves(counts.tolist())
# Blender exports (x,z,-y) to Alembic. Store centimeters in the archive.
xyz = np.column_stack((points[:, 0], -points[:, 2], points[:, 1]))
curves.attributes["position"].data.foreach_set("vector", xyz.ravel())
radius = curves.attributes.get("radius") or curves.attributes.new("radius", "FLOAT", "POINT")
radius.data.foreach_set("value", radii)
obj = bpy.data.objects.new("Gathered", curves)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.update()
result = bpy.ops.wm.alembic_export(filepath=output, start=1, end=1, curves_as_mesh=False,
                                   export_hair=True, as_background_job=False)
if "FINISHED" not in result:
    raise RuntimeError("Alembic export failed")
print(f"Exported {len(counts)} strands, {len(points)} vertices")
