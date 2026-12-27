# Body secondary motion in UE 5.9

Add this `play` setting to a private config, preserving existing play keys. The feature is off by default. The two distance settings are upper limits in centimeters for each helper bone's vertical translation. The values below are artistic defaults. A static reference image cannot measure tissue stiffness or damping.

```json
{
  "play": {
    "body_motion": {
      "enabled": true,
      "chest_cm": 0.8,
      "thigh_cm": 0.5,
      "stiffness": 650,
      "damping": 38
    }
  }
}
```

Use `chest_cm` from 0 to 2 and `thigh_cm` from 0 to 1.5. Zero disables a region. At least one region must remain active. Stiffness accepts 100–1800 and damping accepts 10–75. Lower displacement limits first if the motion looks too strong. Increase damping to reduce oscillation after a sudden stop.

## Run on an existing playable MetaHuman

The project must have its assembled body, post-process Animation Blueprint, retargeted animations, stock Third Person template and UE's Mesh Modeling Toolset for skin-weight inspection. Close the editor first. For an existing character that has completed retarget, nocr and any requested head scaling, run the following without `--resume`.

```powershell
python run.py config.json --from playable --to verify
```

These stages run locally. The feature also runs during a full build when enabled. Rebuild the playable stage after changing settings. Use the same settings for snapshots and playback checks.

The motion variant lives in the character's `PlayMotion` directory in Unreal. It has its own playable Blueprint, GameMode and level. The pipeline copies the body mesh and its post-process Animation Blueprint into that directory. Source content and settings identify the copies, so changing either creates a fresh pair. Allow disk space for a new mesh per variant. Disable motion to use the ordinary `Play` directory again. The work directory stores the most recent logs for each stage.

## What the spring does

The fork appends native [Spring Controllers](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-blueprint-spring-controller-in-unreal-engine) after MetaHuman corrective poses. They operate on the left and right `clavicle_pec` and posterior thigh `thigh_bck` helper bones. Placing springs before the corrective pass can erase their effect. The main locomotion graph, capsule, foot placement and bone rotations stay unchanged. The nodes accept vertical movement only and reset on large teleports. They run in the engine during play without a Python runtime.

If the assembled outfit removed the mesh beneath the clothing, one or more helpers can have zero skin influence. Use [the fitted measuring suit](measuring_suit.md) to restore the full rig in a separate playable variant or set the affected region to zero centimeters. The motion builder preserves original skin weights.

This is localized, bone-driven motion. It provides no finite-element tissue model, body collisions or garment simulation. Clothing with independent weights and distant LODs may respond differently. Inspect actual running, jumping, stops and outfit intersections in the generated level at your target camera distance.

Ordinary gameplay uses automatic LOD selection. Lower-detail body meshes can omit helper bones. For a close-up demo, setting `play.body_motion.force_lod0` to `true` forces all synchronized components on the motion pawn to the highest detail level, including face and hair. This has a substantial performance cost. The field defaults to false. Compare `run_body_lod` and `probe_body_lod` in the verification report before judging visual coverage at gameplay distances.

## Optional hand sizing

With body motion enabled, `play.body_motion.hand_scale` accepts a shared scale between 0.72 and 1.18. The default 1.0 preserves the original hands. The post-process graph scales both hands and their descendants uniformly around the wrist joints. The wrist centers stay fixed and the existing weights blend the transition to the forearm. Check finger contacts, prop grips, wrist seams and hand collisions when adjusting scale. A mitten or glove on a separate rig may need its own fitting pass. [Studio captures](studio_pose.md) repeat the same scale while the gameplay graph is disabled.

## Read the results

* `result_tp_build.json` gives the copied asset paths, configured limits and LOD0 vertex influence counts for each helper. The stage stops if an active helper remains unweighted.
* `result_verify.json` records the body bone count and checks for central and bilateral landmarks, including fingers and toes. `logs/verify.log` lists the entire body skeleton. Normal travel, foot step and locomotion checks still run.
* When hand sizing is configured, `hand_scale` in the verification report gives the observed minimum and maximum local scale for each wrist over the steady portion of the run. All three axes on both sides must stay within 0.005 of the requested scale.
* After locomotion the PIE test requests LOD0 on the transient test pawn, holds a retargeted idle pose, drives a temporary vertical excursion of 3 cm at 3 Hz and measures helper translation relative to its parent. It repeats the same stimulus with the original post-process graph for a control. The first second of each pass settles the spring. The next two seconds measure RMS scatter about the mean in centimeters. This isolates the secondary response from whole-body travel and moving joint correctives.
* The probe requires at least eight samples per phase, control scatter at most 0.01 cm, an increase of at least 0.01 cm and active scatter no larger than the limit plus 0.02 cm. A failed probe may indicate very small settings, removed helpers, an overridden graph or disabled post-processing at the test LOD. These are functional checks under a controlled stimulus. Actual skin displacement depends on the weights and motion.
