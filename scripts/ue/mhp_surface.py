"""Export LOD0 topology in UE centimeters for external geometric verification."""
import json
import unreal


def export_surface(path, work):
    mesh = unreal.load_asset(path)
    if not mesh:
        raise ValueError(f"Body mesh missing: {path}")
    vertices, indices = unreal.MetaHumanCharacterEditorSubsystem.get_mesh_data_for_conforming(mesh)
    if not vertices or not indices:
        raise ValueError("Empty LOD0 mesh")
    with open(work + "/body_surface.json", "w", encoding="utf-8") as output:
        json.dump(dict(asset=path, vertices=[[v.x, v.y, v.z] for v in vertices], triangles=list(indices)), output)
    return len(vertices)
