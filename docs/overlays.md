# Inspect the projected body

After a [sheet fit](turnaround.md), open `work/<name>/body_comparison.html` and expand **Silhouette overlays**. The strip combines the front, side and optional rear views at a shared scale. Select a view to open the full panel. The files are `body_overlay.png`, `body_overlay_front.png`, `body_overlay_side.png` and, when available, `body_overlay_back.png`.

* **Cyan** follows the measured sheet silhouette. This includes the outfit and any foreground touching it.
* **Amber** follows the orthographic projection of the exported UE LOD0 body triangles.
* **White** marks coincident edge pixels. The tinted regions show which outline extends farther.

The body mesh ends near the shoulders. The separate head and groom are outside this comparison. The render keeps the exported pose, so arm swing, hand placement and stance can produce large colored regions. A hand in front of the waist may obscure the torso in profile. Use the cross-section table to assess dimensions and inspect the marked reference bands to check for occlusions. Perspective, fabric thickness, floor shadows and hair can also affect these views.

## Calibration

The floor and crown use the same front-panel guides as measurement. All panels share the same centimeters per pixel, with UE Z zero at the floor. Each projection is shifted horizontally once to align the midpoint of the waist section with the central band of the sheet at that height. The projection keeps UE dimensions throughout. The combined strip trims blank side margins and retains the source pixel scale.

After calibration the overlay and [studio review](studio.md) suppress faint neutral shadows near the soles on opaque sheets. In the last 2% of standing height the filter compares darkening against nearby foot contrast. This can separate feet joined by a floor shadow. Check low-contrast toes and soles visually. Transparent silhouettes, measurements, pose inputs and original pixels are unchanged.

For standalone sheets the profile faces left by default. Set `input.body_profile` to `"right"` when the nose and toes point to the viewer's right. Managed packages select the direction from the approved profile name. If the projected body reaches beyond a panel, the link flags the clipping. Allow more background around the figure or widen the measured crop before repeating the fit.

The `overlays` entry in `body_comparison.json` records the scale, floor, profile direction and each panel's projected horizontal origin and clipping flag. A missing central waist contour produces a warning instead of a guessed alignment. Use the guide panels and numeric comparison alongside these images. The overlay does not contribute an additional score or imply a pose, facial or playback match.
