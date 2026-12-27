# Review a 180-degree studio sweep

With full silhouette matching and a sweep, the camera also captures the suit in navy, the same camera and light with gray fabric, and gray fabric under an angled key. Open `suit_inspection.png` for the three exposures at 0°, 40° and 90°. The original collar remains part of the head material. A second pass hides the grooms and overrides body and head materials temporarily for a plain clay review. The clay cameras include the two oblique mannequin angles even if they fall between sweep frames. Nothing in this inspection is saved to the playable actor.

Use `snapshot.inspect_suit: false` to skip these shots. To enable them independently, set that option to true with a measuring suit, studio mode and known height. Rebuild older suit materials with `--from playable` first. With a [mannequin package](references.md), check `mannequin_comparison.png` alongside the standard comparison board.

Set `snapshot.sweep_step_deg` to 10 with [studio capture](studio.md) enabled. A sweep takes 19 full-body screenshots from the front, past the selected profile, to the back. The character, pose and camera height stay fixed. The light and backdrop rotate with the camera. The profile direction follows `input.body_profile`, which defaults to `left`.

```json
{
  "snapshot": {
    "studio": true,
    "sweep_step_deg": 10,
    "studio_views": ["body_front", "body_side", "body_back"]
  }
}
```

Start from a playable variant and use its existing settings. Supply the character's `input.height_cm` for consistent root-to-crown framing. Use [studio pose adjustments](studio_pose.md) to match a particular A-pose. Omitting `studio_views` also captures the usual face shots. A sweep always includes the complete body sequence, even when custom views omit one of the three standard angles. Any positive integer step dividing 90 is supported. A smaller step takes more time and disk space.

```powershell
python run.py config.json --only snapshot
```

The original PNGs stay in `work/<name>/shots/`. The canonical 0°, 90° and 180° files retain the names `body_front.png`, `body_side.png` and `body_back.png`. Intermediate files use three-digit angles such as `body_010.png` and `body_170.png`. The capture records their order, degrees and file hashes in `shots/capture.json`.

## Review files

When the capture manifest includes a clay sweep, `clay_turn.html`, `clay_turn.png` and `clay_turn.mp4` (or WebP) show the Unreal geometry with temporary plain materials. The [Blender mesh inspection](multiview.md) separately renders the welded grey review form and its exact triangle edges.

* **studio_sweep.html** embeds the original screenshots. Open it locally and drag the slider or use the arrow buttons, keyboard or direct front, profile and back controls. **Play** advances through the actual captured angles and reverses at the ends. No server or network access is needed.
* **studio_sweep.png** shows labeled center crops with the complete vertical framing for each angle. Use the slider to check the original full-width frames.
* **studio_sweep.mp4** is a silent six-second forward-and-reverse loop using the [local H.264 encoder](video.md). The encoder repeats captured frames without synthesizing intermediate views. Hosts without the encoder can use Pillow with animated WebP support, which writes **studio_sweep.webp** instead.

To rebuild the review files from a completed sweep without starting Unreal, use the [turnaround environment](turnaround.md) and run the following command.

```powershell
python studio_sweep.py work/Example
```

The packager rejects missing, repeated, reordered or changed screenshots and mixed resolutions. A later ordinary snapshot replaces the capture manifest. Use separate work directories for revisions you want to keep. The sweep is a visual check of a stationary pose. Use [playback verification](physics.md) for motion measurements. Keep the generated review files private with the rest of the character assets.
