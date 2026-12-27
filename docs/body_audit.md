# Check body shape between fitted sections

Use the [turnaround Python environment](turnaround.md) after a conform run has exported the mesh. The audit reads the original calibrated sheet and the actual mesh for this character. No UE session or online service is needed.

```powershell
python body_audit.py work/Example
```

Open `work/Example/body_audit.html`. The summary lists the number of usable heights, root mean square error (RMSE), mean signed differences and the largest absolute discrepancy on each axis, with its sign. Follow a peak link to the corresponding original row. Positive width or depth means the mesh is larger than the sheet. The plot shows both axes against height above the floor. The table includes all sampled and excluded rows. The underlying values are in `body_audit.json`.

## Sampling

* The default samples are 0.5, 1.5, 2.5 cm and so on above the floor. Each height is rounded to a source row. Mesh slicing uses the actual height of that row. Choose another grid with `--spacing-cm` and `--offset-cm`.
* The audit excludes the five measured bands, including the two pixels above and below each fitted row. It also excludes any additional row numbers recorded in `body_measurements.json` under `fit_rows` or in `body_refinement.json` under `surface_fit.fit_rows`. For additional fitting samples, call `reference_rows(inp, target)` using its default integer-centimeter grid. Skip records with nonempty `excluded` and record the actual row numbers used.
* Chest, waist and hip regions divide the torso halfway between neighboring fitted heights. The crotch splits torso from legs. Thigh and calf regions meet halfway between their measured heights. These labels group nearby samples for review. They do not localize anatomical joints.
* Width uses the central front span and averages it with the rear span when available. Separate sleeves and hands are ignored. For legs, the two widths are averaged. Depth comes from the profile. The mesh uses the same Trimesh plane intersections as the fitted-section report. For this standing pose the audit also requires one closed leg contour per side within 14% of the standing height from the midline, preventing two hanging hands from counting as thighs.

## Interpretation

The combined RMSE gives equal weight to each width and depth observation, so longer usable regions contribute more observations. Always read the counts and peaks too. A region with no usable rows has no score. The audit skips the head, shoulders, feet, crotch transition, visibly merged armpits or legs, ambiguous profiles, unresolved mesh sections and inconsistent front/rear spans.

A single continuous profile can still include overlapping legs, a forearm, a hand or hair. The report flags these risks. Inspect the [silhouette overlays](overlays.md) and original sheet at the peak locations before adjusting shape. Clothing, stance, joint height and camera differences can all produce large errors.

These are held-out **rows of the same reference**, useful for checking interpolation across the surface. Neighboring rows remain correlated. Once a reviewer uses results to tune a fit, that grid becomes a diagnostic. Reserve separate samples for later validation.
