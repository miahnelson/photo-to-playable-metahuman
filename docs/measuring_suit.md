# Fitted measuring suit

Set `play.measuring_suit` to `true` in a private pipeline config to make a navy suit variant. It can run alone or with [body motion](physics.md).

Add `"suit_color": "gray"` under `play` for plain matte grey in the playable level and animation captures. The material starts with its inspection parameter set to grey. Matching also extends the grey finish across the shoulders on the head UV atlas. A new playable package preserves the navy variant. The studio inspection still includes a navy exposure for comparison.

```json
{
  "play": {
    "measuring_suit": true,
    "body_motion": { "enabled": true }
  }
}
```

Start from an existing rig and cinematic assembly with the default garment. Run the turnaround Python environment with NumPy and OpenCV installed. The editor needs the bundled Geometry Script and Mesh Modeling Toolset plugins. After retarget and any head scaling, run `python run.py config.json --from playable --to verify` without resume. Set the same options for snapshots. Check the cuff edges, head seam, hands, feet and folds at multiple poses. Disable the option to return to the normal wardrobe.

Some assemblies remove triangles beneath the default clothing. The script checks the body skeleton and creates a full-body copy from the character's rig. It uses the assembled skeleton, post-process graph and physics asset. The original character, wardrobe, main body mesh and ordinary playable Blueprint remain separate. The variant goes to `PlaySuit` or `PlaySuitMotion`. The suit replaces the default garment only after the material compiles and is assigned to the copied body.

The texture baker uses UE Geometry Script to read rest-space triangles and UV0, then rasterizes navy fabric, blue piping, a zip and printed registration dots into a 2048-pixel color map. The marks are visual details. The body material mixes the fabric and assembled hand color using wrist and digit weights. Its output stays opaque. The suit follows the body's skeleton and any active body springs. The neckline ends at the seam with the head mesh. The face and grooms are left untouched.

This is a fitted surface material. It has no separate cloth thickness, movable fasteners, independent folds or collision solver. The material requires a single-tile body UV0, a matching full exported rig and the standard cinematic body color texture. It does not convert arbitrary wardrobe meshes. The bake and editor stages use local files only. Generated assets belong in the UE project and stay out of this fork.

## Optional LOD0 shape adjustment

For a correction calculated from this character's own exported bind pose, supply a displacement field in the private config.

```json
{
  "play": {
    "measuring_suit": true,
    "body_motion": {"enabled": true, "force_lod0": true},
    "surface_delta": "work/Example/surface_delta.json"
  }
}
```

The file must contain two equally sized arrays, `vertices` and `delta`. Each row gives three numbers in the body's Unreal component coordinates, in centimeters. Use original LOD0 positions from [the fitted GLB](studio_pose.md) for `vertices` and offsets from those positions for `delta`. Include zero offsets wherever the shape stays unchanged. Use the path relative to the config file.

The builder matches every vertex within 0.01 cm of the original and averages offsets where the GLB splits identical positions at UV seams. It rejects unmatched vertices. A fingerprint of the displacement file selects a separate playable asset directory. Geometry Script writes only to a dedicated full-body copy, preserving the original vertex order and recomputing normals and tangents. The standard rig, skeleton pivots, facial geometry, lower-detail meshes, physics asset and character capsule keep their original shapes.

The build reads the modified mesh back. The separate verification stage reopens the final mesh with secondary motion, checks the pawn uses it and confirms LOD0 during running. Inspect `surface_delta` in `result_verify.json` for the number of moved points, maximum displacement, bone count, skin weight differences and position error. The latter measures whether the correction was applied correctly. It does not measure similarity to a person. Inspect silhouettes, seams and animated joints before accepting a revision.

Only LOD0 receives this correction. Keep the synchronized LOD override enabled, and budget for the added cost at distance. Remove `surface_delta` to return to the unadjusted suit. A different rig or new source fit requires recalculating the offsets.
