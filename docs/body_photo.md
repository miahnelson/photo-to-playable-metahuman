# Full-body photos in UE 5.9

This experimental path estimates chest, waist and hip circumference in centimeters. Unreal applies these constraints and your height after fitting the head. It needs either the usual head input or an existing MetaHuman Character asset. It cannot recover a face, garments, limb lengths or a detailed mesh from one photo.

## Preview locally

Use Python 3.10+ and a separate environment. From the repository root in PowerShell run

```powershell
python -m pip install -r requirements-body.txt
Copy-Item config.example.json config.json
```

Put images under the ignored local/ directory. In config.json update the existing input fields, for example

```json
{
  "body_photo": "local/front.png",
  "body_side": null,
  "height_cm": 178
}
```

Use one standing person facing the camera, feet and crown visible with margin, close-fitting clothes and arms separated from the torso. Use a plain contrasting background or a transparent PNG. For better depth estimates set body_side to a profile shot with arms clear of the torso. Paths are relative to the config.

Run `python run.py config.json --preview-body`. Inspect the yellow lines on body_front.png and optionally body_side.png under work/MyHead. The local preview contains the original subject. Check that each line crosses just the intended body section. Use a cutout if background removal fails. Set known measurements in conform.body_constraints to override individual estimates, for example `{"Waist": 81}`. Leave conform.body_mesh null.

The estimator samples the widest connected span near 27.5%, 37.5% and 47.5% of standing height from the top. Each view is scaled independently. Without a side view, assumed depth/width ratios are 0.72, 0.77 and 0.73. These are uncalibrated heuristics. Elliptical cross sections, hair, clothing, perspective and posture can cause substantial errors.

## Test in the editor

Set paths to Blender, UnrealEditor.exe and a UE 5.9 Third Person project copy with the plugins listed in the README. Set conform.from_character to an existing asset such as /Game/Characters/MHC_Base and choose a distinct output name. Run

```powershell
python run.py config.json --from conform --check
python run.py config.json --only conform
```

Compare result_conform.json with config.resolved.json and inspect the saved character in Creator. Then run `python run.py config.json --from rig` to exercise cloud rigging, assembly, retargeting, play verification and snapshots. With a head OBJ instead, leave from_character null and start at prep. When changing photos rerun conform and downstream stages. Photo mode always reruns these stages if included in --resume.

The example requires a positive head morph count. Set rig.expect_head_morphs to a verified count for stricter checks. The upstream 858 count came from a 5.8 sample. Run `python -m unittest -v` for local synthetic tests. These do not validate Unreal APIs or real-person accuracy.

If a separate fitter has already generated the head, start at `--from conform` with `conform.from_character` unset. Preflight checks for `head_ue.txt`, `portrait.png` and `camera.json` in the character's `mh` work folder. Use matching camera and mesh coordinates in the same format as the Blender export. This path doesn't require the original OBJ. Running conform again replaces the generated character asset, so give different fits distinct character names.

## UE 5.9.0 integration test

On Windows with UE build 61469031, Blender 4.2 and the Blueprint Third Person template, commit e622cbf completed the sample in 570 seconds. The test used samples/male1 for the head and portrait, the transparent front silhouette from test_body_photo.py, height 178 cm and the sample body overrides.

The conform step returned chest 96.8, waist 82.8 and hip 105.4 cm. Auto-rig produced 858 head morphs. Assembly produced 245 assets and 27 animations were retargeted. The playable pawn moved 28.82 m at a mean 6 m/s in PIE. Seven snapshots were saved. The front close-up showed dark, speckled shadows around the eyes.

This verifies data flow and playback. It does not establish measurement accuracy on real photos or cover optional garment, custom groom or existing-character workflows.
