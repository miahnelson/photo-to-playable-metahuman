# From a reference sheet to a rigged half-turn

Use the [turnaround environment](turnaround.md) and [private reference package](references.md). This workflow preserves the original character design, the selected body target and the rendered Unreal character as three separate records. A generated mannequin gives design guidance for areas hidden by clothing. It cannot measure the body under a garment.

## 1. Set up the reference

Use the known standing height in centimetres. Keep a level, orthographic view, an upright symmetrical A-pose, visible feet and hands clear of the hips. The five panels are front, front oblique, profile facing image left, rear oblique and back. The [example brief](../references.example.json) names the obliques at 40° and 135°. A 140° rear view is also supported. These labels give an intended direction. Only the rendered turn has known rotation angles. Preserve the generated obliques for review and mark them reference-only in the package.

Record one choice of proportions after inspecting the reference and the projected differences. Use the selected sheet for geometry and keep the original for face, hair, clothing and identity. Keep measurements obscured by clothing out of the original-sheet fit. Follow the package revision checks if the target changes.

## 2. Check an ImageGen redraw

For an optional preservation test on a resolved, selected mannequin, run the following from the repository root.

```powershell
python mannequin_precision.py work/Example
python mannequin_precision.py work/Example local/Example/redraw.png
```

The first command returns the original full sheet path and writes `precision/prompt.txt`. Attach that sheet to ImageGen with the returned prompt. It specifies the fixed pose, direction, left key and right fill, orthographic framing, shared crown and floor rows, scale, blank head and seamless grey material. Keep the complete canvas. Inspect the result before running the second command.

The second command uses the exact original panel rectangles. It rejects changed dimensions and clipped figures. No translation, warping or resizing is allowed. Inspect `precision/overlay.png` and `precision/precision.json` for overlap, symmetric contour distances and crown and sole shifts. An excellent score means the redraw preserved the source outline. It says nothing about unseen surfaces or the physical camera. The test leaves the selected revision unchanged.

## 3. Solve the pose, then the surface

1. Segment the foreground on each calibrated panel. Use the same crown and floor guides throughout. For height `H`, the image scale is `s = H / (floor - crown)` cm per pixel. A row at `v` estimates a height of `(floor - v) s` above the ground. This assumes a level camera, equal scale and flat feet. Shadows, garment thickness and a tilted head can change the estimate.
2. Initialize Creator from transverse widths and profile depths. Compare the front and mirrored back at the common scale. If these disagree, a single rigid form cannot reproduce both outlines exactly. The [silhouette fit](silhouette.md) uses the actual exported skin and skeleton after assembly.
3. Rasterize the posed mesh. Optimize a single set of spine, arm, hand, leg, ankle and foot controls using bounded coordinate descent. The only camera adjustment in the pose fit is the horizontal translation of the profile. The loss uses occupancy differences and blurred mask residuals. Keep the separate head and hair out of the shoulder-to-floor body loss.
4. In `silhouette_refine.py`, find starts and ends of mask runs including gaps between limbs. Match each edge with nearby edges facing the same direction, penalizing changes in height. Transfer reliable residuals to vertices near projected outlines. Use front and back for width and profile for depth. Exclude arms from the profile depth correction.
5. Solve a sparse system for smooth displacements over the welded mesh graph. Hold the face seam fixed. Map posed offsets back through the local skinning transforms and couple duplicate vertices at UV seams. Limit displacement, preserve triangle orientation and smooth residual ridges. Reject a worse total overlap or a drop greater than one percentage point in any fitted view. These checks cannot exclude every self-intersection.
6. Apply the accepted correction to the playable LOD0 body copy. Inspect the [actual Unreal renders](studio_sweep.md) and `render_audit.html`. Recheck motion independently. A high silhouette score alone cannot certify the face, depth between outlines, clothing, skin deformation or collisions.

## 4. Rebuild a review mesh and verify its skin

With a five-view managed mannequin selected, `conform.match_silhouette` enabled and a completed studio comparison, the pipeline runs this step automatically. Set `snapshot.mesh_review` to false to skip it. A standalone rebuild after matching needs the resolved config, reference package, measurements, exported GLBs and fit reports.

```powershell
python fitted_mesh.py work/Example
blender -b --factory-startup --python-exit-code 1 -P test_rigged_mannequin.py -- work/Example/fitted_mesh
```

Use the Blender 4.2 executable from the config if Blender is outside PATH. Keep the inputs and outputs private. The first command builds `fitted_mesh/mesh.npz` and `rigged_mannequin.glb`. The review form starts from the fitted body, bridges the collar to an inferred blank head and smooths the surface for a continuous grey suit. It preserves the body joint hierarchy and transfers the skin weights. Inspect `rig.json` for mapping and bind errors. The second command imports the GLB in background Blender, checks the rest geometry and bends the elbow to verify deformation. The playable MetaHuman retains its separate face, hair and animation setup. The blank form cannot validate facial performance.

## 5. Inspect exact rotations and vertices

Blender rotates a single mesh around its vertical axis. A fixed orthographic camera and fixed lights cover 0° through 180° in 10° increments. A 135° reference, if present, gets an extra diagnostic render outside the 19 steps. Cycles renders visible triangle edges at double resolution. Every wire mask must overlap the same-angle shaded mask by more than 97.5% after downsampling. Files are under `work/Example/fitted_mesh/`.

| Output | What to inspect |
| --- | --- |
| `mesh_wireframe.png` | Five columns comparing the approved reference, shaded mesh and triangle edges |
| `mesh_review.json`, `mesh_contours.png` | Silhouette intersection over union and two-way nearest contour distances at a common scale and floor |
| `mesh_obliques.png` | Nominal angle, best match in the sweep and best match facing the intended direction. Registration changes only yaw and horizontal position. A silhouette can confuse front and back |
| `turn.html`, `wire_turn.html` | The actual frames in a local angle slider. MP4 or WebP loops repeat frames for playback |
| `vertices.html` | Click a visible point in either panel and step through the turn. A dashed ring tracks the projection of a hidden vertex. Keep the adjacent PNGs with this file |
| `vertex_tracks.npz` | Blender camera projections in shaded-frame pixels, per-view visibility, angles, scale and mesh hash |

For a saved pair of complete turns, regenerate the tracks and viewer without rendering new images.

```powershell
python vertex_tracks.py work/Example/fitted_mesh --blender blender
```

The vertex index refers to the row of `mesh.npz` before display welding. The visibility ray starts ten microns toward the camera to avoid hitting its own triangle. For a view at angle θ, a vertex at `(x, y, z)` in centimetres projects to `u = W/2 + (x cos θ + y sin θ)/s` and `v = Hpx/2 - (z - zcenter)/s`. Here `s` is the Blender camera scale in cm per pixel. The viewer checks those equations against Blender's matrices, verifies the mesh and frame hashes, and checks visible points against both alpha masks with one pixel of tolerance. A small projection error tests the camera math. It gives no estimate of anatomical accuracy.

## 6. Interpret a generated wire drawing

```powershell
python wireframe_curves.py local/Example/wire.png work/Example
```

This optional diagnostic expects the calibrated sheet dimensions and the three matching body panel rectangles. It detects horizontal strokes across visible torso strips by vertical high-pass filtering, samples peak positions, and tracks them in order with skips. It rejects ambiguous or weak traces and uses shape-preserving cubic interpolation only between supported knots. `fitted_mesh/wireframe_curves.json` reports estimated heights and candidate matches. Alternating lines can agree at the wrong index. A profile often contains an arm over the torso.

To recover a point from **independent calibrated observations** one would need the same identifiable feature in at least two well-separated views. With known centres and angles, solve the horizontal projection equations for x and y by least squares. Reject a rank-deficient or poorly conditioned system, occluded points, inconsistent heights and large reprojection residuals. A silhouette extremum can move from one surface vertex to another as the view changes. ImageGen grid crossings have no verified shared indices. This pipeline keeps them out of the solver. Its 19 rendered views test the fitted model and cannot add new evidence about the original person.
