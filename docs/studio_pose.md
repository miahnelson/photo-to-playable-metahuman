# Studio pose adjustments

Set `snapshot.studio` to `true` and include optional offsets in `snapshot.studio_pose` for a standing A-pose comparison. The following example is a starting point for a sheet with the legs farther apart and hands farther back than the MetaHuman reference pose.

```json
{
  "snapshot": {
    "studio": true,
    "studio_views": ["body_front", "body_side", "body_back"],
    "studio_pose": {
      "leg_spread_deg": 2.5,
      "arms_down_deg": 3,
      "elbow_back_deg": 18
    }
  }
}
```

Run `python run.py config.json --only snapshot` after building the playable variant. All angles are additive degrees per side. Omitted controls are zero. Removing `studio_pose` uses the original studio rest pose.

| Control | Range | Positive rotation |
| --- | --- | --- |
| `leg_spread_deg` | −4 to 12 | Moves each thigh outward and counterrotates the foot |
| `knee_in_deg` | −6 to 6 | Angles the lower legs inward at the knees with ankle compensation |
| `calf_back_deg` | 0 to 14 | Moves the ankles back while compensating at the feet |
| `foot_turn_in_deg` | 0 to 40 | Turns both toes inward |
| `arms_down_deg` | −15 to 15 | Brings the upper arms toward the torso |
| `spine_forward_deg` | −15 to 15 | Leans the torso forward about the first spine bone, preserving neck and upper-arm orientation |
| `spine_02_forward_deg`, `spine_03_forward_deg`, `spine_04_forward_deg` | −10 to 10 each | Adds forward rotation about a specific vertebra. The angles accumulate along the spine. The neck and arms compensate for total lean |
| `arms_back_deg` | −10 to 15 | Moves the hanging arms backward independently of the torso lean |
| `elbow_back_deg` | −15 to 45 | Moves each forearm back to reduce forward flexion |
| `hand_down_deg` | −25 to 25 | Turns the hands down and toward the body around the wrist |

The capture builds a separate Animation Blueprint under the character's `Anim/Studio` folder, using UE's reference pose and [Transform Bone](https://dev.epicgames.com/documentation/unreal-engine/animation-blueprint-transform-bone-in-unreal-engine?lang=en-US) controls. It assigns that class only to the temporary studio pawn. Gameplay retains its locomotion and secondary motion setup. Different settings create distinct studio assets.

After a body capture, inspect `result_snapshot.json` for `pose_angles` and `pose_landmarks`. The ankle, elbow and wrist spans are distances across the component's X axis. The wrist offsets measure forward distance from the elbow and shoulder, averaged over the two sides. `spine_01_yz_cm` gives the torso pivot in component coordinates. Compare these against the supplied orthographic reference. These offsets change only the evaluation pose. They do not change anatomy, measurements or skin weights.

## Local pose estimates

Use the fitted body's own `likeness/body.glb` to evaluate the same controls before starting Unreal. `body_skin.Skin` reads the dense GLB 2.0 positions, triangles, skin weights and inverse bind matrices exported by UE. It swaps the Y and Z axes and converts meters to centimeters. The linear blend uses the transformed pivots of all preceding controls. The pose does not include runtime correctives, cloth, secondary motion or camera perspective.

```python
from body_skin import Skin
from scripts.ue.mhp_studio_pose import landmarks

skin = Skin("work/Example/likeness/body.glb")
angles = {"leg_spread_deg": 2.5, "arms_down_deg": 3., "elbow_back_deg": 18.}
posed = skin.pose(angles)
print(landmarks(lambda bone: skin.pivot(bone, angles)))
```

Compare these predicted values to the measurements in the studio capture. `skin.vertices` holds the original mesh, `skin.triangles` gives triangle indices and `skin.influence("hand_l")` gives the summed weight of the named bone and its descendants at each vertex. To evaluate the optional [hand sizing](physics.md), pass the same `hand_scale` to `skin.pose(angles, hand_scale=0.9)` and `skin.pivot(bone, angles, hand_scale=0.9)`. To test a [surface adjustment](measuring_suit.md), use `trial = skin.with_delta(delta)` and call the same methods on the trial. The original bind pose remains untouched.
