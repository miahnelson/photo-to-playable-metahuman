# Review the face at a matched eye scale

Run the review after the snapshot stage. Use the [turnaround Python environment](turnaround.md) with the bundled MediaPipe models. All measurements run locally.

```powershell
python face_review.py work/Example
python face_review.py config.json
python face_review.py work/Example --reference local/front.png --shot work/Example/shots/face_front.png
```

The first form reads the resolved fit configuration and checks the reference revision. Prefer it when comparing an existing fit. A managed package must have all selected sheets approved. The reference is the approved front head crop. For direct sheets the script reads the original face panel selected by `input.face_box`. Use `--reference` for a standalone original, especially for a legacy run where the conform portrait was generated from the mesh. Use one neutral, front-facing character in each image.

Open `face_review.png` in the work directory. The comparison uses only translation, roll correction and uniform scaling to match the eye centers. Each eye center is the midpoint between its two corners. Skin, lighting, expression and hair remain as captured. The frame focuses on facial features, so inspect the original images for the full hairstyle and silhouette.

The two passes in `face_review.json` use standard and refined MediaPipe landmarks on equally framed images. Both normalize the distance between eye centers to 100 units. The reported landmark RMSE is the root mean square 2D displacement of 468 corresponding points in those units. Each feature records its reference value, render value, signed difference and relative change. A positive change means a larger projected dimension. Eye and brow measurements average the two sides. Eye opening measures central lid separation. Lip height measures the combined outer lip span at the center. Jaw width spans the lower jaw angles.

The CLI flags pairs for visual inspection when the models disagree by at least five percentage points, disagree in direction or encounter a very small denominator. This is a review heuristic. Both passes share assumptions and can miss the same feature. Eyebrow color and density, lens perspective, yaw, pitch, facial expression, shadows and low source resolution can all move landmarks. Keep the camera and expression consistent between runs. These 2D differences cannot establish likeness, recover true 3D measurements or prescribe slider changes.

## Optional correction before rigging

To test a second fit, keep the original `face_sheet` and `face_box` and add `"face_feedback": "D:/project/work/Previous/shots/face_front.png"` to `input` in the new fit's configuration. Use a separate work name and a clear, neutral studio shot of the same character. Leave this key out for the original one-pass fit. The conform stage starts with a fresh neutral template on every run.

The correction subtracts the rendered landmarks from the source after matching eye scale and roll. It averages the standard and refined landmark residuals, mirrors them around the face center and smooths them with a thin-plate spline. The extra correction acts in the template camera plane, fades out before the upper forehead and neck seam, and preserves the profile depth. The gain is 70%, bounded by 3.5% of the template eye span or eight pixels in the 1024-pixel template image, whichever is smaller.

The local `mh/face_feedback.json` records the measured residual, gain, maximum added displacement and affected vertex count. A large mismatch above 10 normalized units RMS stops the fit. This guard cannot identify the subject or validate expression. Check the new capture against the same original and compare both reviews. Each pass starts from the template, so successive passes do not accumulate corrections automatically.
