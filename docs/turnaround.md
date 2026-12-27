# Fit and check a full body from reference sheets

This experimental UE 5.9 workflow measures **both width and depth**. A circumference alone cannot tell a wide, shallow shape from a narrow, deep one. Estimated circumferences drive Creator. A second pass slices the resulting LOD0 body and reports the width and depth errors separately. An independent audit also checks planes between measurements.

## Inputs and setup

For generation or managed references use [Codex reference packages](references.md). For a standalone turnaround, use the direct sheet inputs below.

Start with the Windows project and plugins in the [README](../README.md). Use a separate Python 3.10 or 3.11 environment. The local fit uses [these libraries](reuse.md). It needs no inference account or hosted model.

```powershell
python -m venv local/venv
local/venv/Scripts/python -m pip install -r requirements-turnaround.txt
Copy-Item turnaround.example.json config.json
```

Set your editor, project and Blender paths. Use a fresh character name for each fit you want to keep. Provide:

* **body_sheet** — One PNG or JPG in equal-width columns, front, side, back. Use `body_panels: 2` for just front and side. Keep scale, ground, camera distance, clothing and pose consistent. Use a plain contrasting background or transparent PNG. Leave space on each side and separate arms and feet in the front view. Prefer a long lens. A tight suit works better than loose clothing.
* **height_cm** — Standing height without hair, footwear or floor shadow.
* **face_sheet** — A separate neutral, straight-on face image, or a sheet with `face_box` set to [left, top, right, bottom] in original pixels. For optional profile fitting, use `profile_box` on the same sheet around the left-facing outline from forehead through chin. Leave a clear margin in front of the nose. Set `profile_eye_y` to the eye row in the full image. Use the same scale in both panels. For instance, a 1200×600 sheet could have `"face_box": [0,0,600,600], "profile_box": [650,155,890,475], "profile_eye_y": 250`. Adapt the boxes to the subject.
* Alternatively, omit `face_sheet` and use an existing head OBJ, Blender prep or `conform.from_character` as in the original pipeline. The body sheet replaces separate body photos. Leave `conform.body_mesh` unset.

## Calibrate and fit locally

```powershell
local/venv/Scripts/python run.py config.json --preview-body
local/venv/Scripts/python run.py config.json --check --to conform
local/venv/Scripts/python run.py config.json --to conform
```

Review `work/<name>/body_front.png`, `body_side.png`, `body_back.png` and `body_measurements.json`. Blue lines show the height calibration. Yellow marks show the sample locations. For a ponytail, correct the crown. For overlapped arms check the actual chest band. Override any automatic guide via `input.body_guides`. Example for a hypothetical 1000-pixel-tall panel:

```json
{
  "crown": 40, "floor": 960,
  "shoulders": [[160, 210], [340, 210]],
  "chest_row": 295, "waist_row": 360,
  "hip_row": 475, "crotch": 515
}
```

Coordinates are original pixels relative to the front panel. The floor is the row immediately below the soles. Specifying shoulders and hip_row together bypasses pose inference. A fused chest band may move down to separate it from the arms. A missing crotch gap disables automatic inseam and leg estimates. Review the results and set any known measurement in `conform.body_constraints` to override the corresponding estimate. Match the supplied height to the reference scale.

The face path captures a neutral head from Unreal, keeps its skin surface with Blender, and deforms that template toward facial landmarks with optional profile correction. This is a starting likeness. It cannot recover unseen geometry, clothing or hair. Conform replaces the generated character at the configured output path. It saves the new asset and exports its body before cloud rigging.

## Measure the result

Open `work/<name>/body_comparison.html` or read `body_comparison.json`. Positive deltas mean the mesh is larger. Width averages front and back when available. Depth comes from the profile. For legs we average the left and right mesh spans. The report compares cross-sections at fixed heights above the floor. It does not infer true tissue properties, remove clothing thickness, register different poses, or prove anatomical accuracy. Arm occlusion and joined or fragmented sections can skew results. Unresolved sections are not counted as matches.

## Refine locally

Run `python run.py config.json --refine-body` with a new character name. The default run continues to rigging, assembly and review. For a local fit add `--to conform`. For a configured pipeline, `conform.refine_body` enables the same search during conform. Use `--to conform` for a local stop when using the config option alone.

The driver runs SciPy outside Unreal. It probes available chest, waist, hip, thigh and calf controls, then tries up to five bounded least-squares steps. Each trial commits the body state in memory and measures the exported mesh. Manual constraints, height, shoulder width and inseam stay fixed as input targets. Unreal may still couple regions or clamp values. Missing baseline sections stop refinement.

The optimizer requires a lower combined root mean square error (RMSE) without increasing either width or depth RMSE. Each absolute regional error may grow by at most 0.5 cm from baseline. It replays the chosen controls and checks the final export independently. Review the before and after measurements in `body_comparison.html`. The corresponding JSON records the final measurements. `body_refinement.json` records probes, scores and selected controls. A failed final check stops the run. The saved local asset may already have changed.

Review the largest residuals, adjust guides or explicit Creator constraints, and rerun the local fit. Different shapes may require a sculpt even when all Creator targets match.

To resume a local run, `--from rig` starts Epic AutoRig and the subsequent assembly stages, including texture requests. To compare an existing generated rig without rebuilding, run `--compare-body` with its name and sheet. This reads the Rig package. The character must already be rigged. `snapshot.turnaround` adds full-body side and rear captures. All work folders and reference files under local/ are ignored by Git.

Run `local/venv/Scripts/python -m unittest -v` for synthetic checks without UE or reference images.
