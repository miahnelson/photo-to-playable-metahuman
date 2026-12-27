# Add portrait color and brow detail to a fitted head

Use this optional pass after fitting a neutral, front-facing head panel, rigging and assembling the same character. It needs the [turnaround environment](turnaround.md), the existing `mh/portrait.png` and `mh/camera.json`, and the assembled head's own skin texture. A synthetic portrait rendered from a mesh cannot supply new photographic details.

## Export and bake

Close the editor on this project. For a character named `Hero` with its work folder at `work/Hero`, run these commands from the repository root.

```powershell
python run.py local/hero.json --export-likeness
python face_detail.py work/Hero
```

The export uses the local editor to write the LOD0 rigged head and original base color to `likeness/face.glb` and `likeness/skin.png`. The second command runs entirely outside the editor. It writes three local files beside those exports, replacing earlier results from this same command.

* `face_detail.png` preserves the original atlas dimensions and alpha. The tested cinematic export is a 2048 × 2048, 8-bit BGRA PNG.
* `face_review.png` places the portrait beside the unlit skin before and after the pass. The preview shows only the skin mesh. Empty eye sockets are expected. No eye, tooth or hair assets are part of this projection.
* `face_detail.json` records the projected and detected eye centers in portrait pixels, the vertex count, transfer strength and number of changed texels.

Use `--strength 0.65` for a gentler pass if the existing brow groom and the painted brows together appear too dark. Valid values range from 0.1 to 1. Save a separate copy of the PNG before trying other settings if you need the earlier output.

## Use the result in Unreal

Copy the printed `face_detail` value into the existing `play` section of a private config. Keep the character name, project, rig and other play settings the same. The printed path is absolute. After retargeting and preparing the animation Blueprints, run the following without `--resume`.

```powershell
python run.py local/hero.json --from playable --to snapshot
```

The playable builder adds a hash of the image to the output package. It imports an sRGB texture with the matching streaming mode, duplicates the baked skin material instances for the active LODs, and sets their base-color parameter on the copied Blueprint. The original assembly and other material slots remain intact. Inspect `result_tp_build.json` for the actual overrides and check the [front render](face_review.md) along with both profiles. Remove `play.face_detail` to return to the ordinary play variant.

## Scope and limitations

The projection uses the same pinhole camera as the face fit. A single rotation, translation and scale align the projected eye centers with the visible eye corners. UV0 triangles interpolate the sample locations. Depth and normal checks suppress hidden surfaces. The face oval fades toward its edges and landmark masks protect the eyes, nostrils and mouth. The pass transfers limited color variation, small-scale luminance detail and localized brow darkness. It leaves the original normal, roughness and animated detail maps in place.

The source needs even lighting and clear brows. Filtering removes broad luminance gradients, but sharp shadows, makeup, stray hair and specular highlights can still leave traces. Review the preview before judging likeness in engine. This pass cannot recover unseen skin or correct head geometry. Keep portraits, face exports and generated textures outside source control. The export and bake use local files and require no additional service requests.
