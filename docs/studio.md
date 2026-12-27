# Capture neutral views for comparison

For a playable character, set `snapshot.studio` to `true` in the local configuration. Run these commands with the [turnaround environment](turnaround.md).

```powershell
python run.py config.json --only snapshot
python render_comparison.py work/Example
python render_audit.py work/Example
python face_review.py work/Example
```

The opt-in capture uses a temporary simulated character in the playable level. It requests the skeletal reference pose for the body, places a gray backdrop behind it, hides the floor visually and rotates the light with the camera. It leaves the level and playable assets unsaved. The neutral skeletal pose can still differ from the director's rest pose. Check hands, stance and side alignment by eye. The comparison is a perspective rendering and does not replace [geometric measurement](body_audit.md).

By default the studio captures `face_front`, `face_q`, `face_side`, `body_front`, `body_side` and `body_back`. For a shorter pass use `"studio_views": ["body_front", "body_side", "body_back"]` inside `snapshot`. Additional choices are `body_q`, `torso_front` and `torso_side`. Each selected PNG replaces the corresponding old shot. Use separate character work folders to keep revisions.

The comparison board needs all views present on the source sheet from the same snapshot pass. The studio points the profile camera to match `input.body_profile` and writes `shots/capture.json` with the view names and projected frames. With a configured height, the board uses the projected root and crown without scaling to the hair. It writes `body_render_comparison.png` and neighboring JSON listing the framing method, pose and any mirror operation. The source screenshots are unchanged.

For older renders, supply a different render work directory after the reference work directory. For example, `python render_comparison.py work/Reference work/Previous`. Without camera metadata the board estimates the centered figure against the background and assumes a right-facing profile. A differing direction is mirrored for display and labeled. Use `--keep-side` to disable mirroring. If the estimated frame includes hair or floor shadows, override one or more views with `--bounds` using JSON such as `'{"front":[640,60,670]}'` for horizontal center, crown and floor in source pixels.

## Check the visible body outline

Run `python render_audit.py work/Example` after the studio capture, preferably with the [standing pose adjusted](studio_pose.md) to the supplied sheet. Open `render_audit.html` to inspect the outlines on the original sheet. The neighboring PNG and JSON contain the comparison strip and the per-view measurements. The JSON records camera bounds, pose, any pose adjustments or landmarks recorded by Unreal, the scale and the horizontal shift in sheet pixels.

* The audit requires a stationary studio capture with projected bounds for every supplied view. It uses the measured sheet and the camera's projected crown and ground. Each view receives one horizontal correction at the waist. The side is mirrored when the profile directions differ. No shifts in height, per-region scale adjustments or automatic estimates of camera framing are used.
* Only the lower 82% of the calibrated standing height and any foot outline extending below the ground are scored. Use [face review](face_review.md) for the head. Inspect the underlying screenshots and segmentation before drawing conclusions. A subject blending into the backdrop, loose clothing and long hair extending past the shoulders can all affect the outline. The script samples the backdrop near the figure to avoid the camera's dark corners. The reference receives the same near-floor shadow filter as the [mesh overlays](overlays.md).
* The report flags foreground extending more than 2.5% of standing height below the projected floor. Those pixels count in the whole-body score, with extra display margin if needed. A separate **Above feet** row limits the comparison to 8–82% of standing height to help diagnose foot placement or stray objects near the ground.
* **IoU** is the area common to both masks divided by their combined area. A perfect overlap scores 100%. **Mean absolute edge** and **95th percentile** measure distances to the nearest opposite outline, sampling the boundary pixels of both masks. **Bias** is signed. Positive values indicate the capture tends to extend beyond the reference. Inward and outward differences can cancel in the bias.
* Regional scores group outline samples by horizontal bands. The measured chest, waist and hip heights define the torso band midpoints. The inseam separates hips and thighs. The thigh and calf anchors define the leg midpoint. The bottom 8% covers the feet. When measurements are absent the script uses approximate fractions of standing height. Each band includes all visible limbs at that height, including arms or hands. A side view can hide limbs behind the torso.

Distances are projected centimeters at the camera's reference plane. Perspective, stance and clothing can change them even when the underlying mesh matches a section closely. Keep the [mesh audit](body_audit.md) and the visual review alongside this report.

## Inspect the chest in profile

Open `upper_body_comparison.png` for pairs of front and side crops showing the head and upper torso. Both use the same camera alignment as the audit. The crops enlarge the full-body captures and preserve their original colors. Use the dedicated face shot for fine detail.

The `bust_profile` section in `render_audit.json` follows the forward edge of the central torso from just below the shoulder guide to the waist. Without shoulder guides, the scan begins below the 82% standing-height cutoff. A five-row median suppresses isolated pixels. The midpoint of the longest equally forward plateau estimates the peak height. Check `plateau_rows` before interpreting a small height change. A broad plateau limits precision.

The report shows the peak above the ground, its elevation above the waist and its forward distance from the front edge of the waist in each image. Signed changes are capture minus original, positive upward or forward. `rows` gives each smoothed edge in centimeters relative to the front of the **reference** waist. `signed_at_max_cm` locates the largest absolute error strictly between the shoulder and waist. It can occur near the shoulder even when the peak matches closely.

The profile check ignores detached strands and the rear outline. It warns when a waist-centered torso cannot be traced continuously or the peak is flat or touches the upper boundary. Overlapping sleeves, hair crossing the front, posture and camera angle can still shift the visible contour. This is an image measurement of the clothed silhouette.
