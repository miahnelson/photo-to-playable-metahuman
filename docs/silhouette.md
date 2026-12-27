# Match a playable MetaHuman to a body silhouette

Start with the [UE 5.9 setup](turnaround.md) and [example config](../turnaround.example.json). Use an upright, level A-pose with arms clear of the waist, an unobstructed profile, and a known crown-to-floor height. Keep the original photos, generated references, the UE project and work folders private.

## Choose the input

For concept art, use the [Codex reference workflow](references.md). The director chooses the original or a particular mannequin revision. The selected front, side and back provide dimensions. The original head and hair references remain separate.

For a prepared, equally spaced three-panel sheet and a portrait, run the following command from the activated environment.

```powershell
python run.py config.json --image local/body.png --height "5ft 2in" --head local/portrait.png
```

Omit `--head` for a face crop from the front view. A small face limits detail. Omit the height to enter it interactively. For unequal crops, corrected guides or managed packages, use the input object in your config and run `python run.py config.json`. The shortcut replaces the input object. A single perspective photo does not provide an observed profile.

## How the fit works

1. The measuring pass calibrates the selected sheet in centimeters and samples torso and leg widths and depths. Elliptical estimates initialize Creator. Pinned measurements override automatic controls.
2. `conform.surface_fit` enables the Creator refinement and fits additional sections on the character's original topology. The script isolates arms and legs by connectivity and limits displacements. The [audit](body_audit.md) samples separate rows between fitted planes. Inspect the exported geometry in `body_comparison.html`. Stop at `--to conform` for a local pass. The full run uses Epic AutoRig and texture services.
3. After assembly the match stage exports the actual skinned head and body to GLB. A common set of bounded joint rotations is selected against the visible outlines. Only the profile can translate horizontally. The shoulder-to-floor region excludes the separate head and hair. The calibrated pose applies only to studio capture.
4. `conform.match_silhouette` enables surface fitting, the fitted suit and a [multi-view match](multiview.md). It scales both hands together and refines stance before fitting width and depth. The solver couples UV seam duplicates, protects the neck boundary and checks triangle orientations, aggregate overlap and per-view regressions. The final displacement applies to the playable LOD0 body copy. It requires enabled post-process body motion with forced LOD0. Remove manual section pins before using this pass. For pose matching alone use `snapshot.fit_pose` with full matching off.
5. If a face sheet is present, the stage projects [portrait detail](face_detail.md). To use an earlier front render for subsequent head fitting, set `input.face_feedback` to a matching frontal shot. A `hair.preset` of `ponytail` generates the [static groom](ponytail.md) on the fitted scalp and requires the Alembic Groom Importer.
6. After [playback checks](physics.md), compare the actual [studio images](studio.md) and [half-turn](studio_sweep.md). The calibrated still pose and the running animation differ. A high outline overlap cannot demonstrate that the whole surface or facial identity matches.

## Review and rerun

* `silhouette_before.png`, `silhouette_after.png` and `silhouette_corrected.png` show the mesh projection at successive stages. Cyan marks the target and amber marks the mesh. White shows coincident edges.
* `silhouette_fit.json` records the selected pose, hand scale and edge distances. The multi-view `surface_fit.json` records the final per-view scores and maximum displacement. `match_record.json` binds derived settings to the exact source, rig and generated assets. Use `--from match` to regenerate the correction for a current assembly. A new source or geometry needs a new conform and rig.
* `body_render_comparison.png` compares the chosen shape to the actual suited render. With a mannequin selection, `original_render_comparison.png` also preserves the identity source. `mannequin_comparison.png` pairs the five standard generated views with plain Unreal geometry. The generated angles are approximate. The Unreal angles are camera settings.
* Inspect `render_audit.html` and `upper_body_comparison.png` for remaining shape and pose differences. Use `python face_review.py work/Example` for separate face diagnostics.

The suit follows the body surface. It has no independent fabric thickness. The final adjustment retains the skeleton, skin weights and collision asset. Lower detail meshes and collisions do not inherit the fine contour correction. See [the measuring suit](measuring_suit.md) for validation and limitations.
