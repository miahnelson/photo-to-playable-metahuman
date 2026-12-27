# Capture a jog review video

Start from a character that has passed the playable stage. Keep the same config, character name, asset root and playback settings. Close any editor using that project. Install [the turnaround dependencies](turnaround.md) for sheet configs and OpenCV tests. The optional encoder needs a local FFmpeg build with `libx264` or `libopenh264`.

```powershell
python -m pip install imageio-ffmpeg
python -u review_video.py config.json
```

Skip installation if FFmpeg is already on PATH. To select a specific executable set `IMAGEIO_FFMPEG_EXE` to its absolute path. The tool also checks the standard Windows Krita install as a fallback.

The driver launches the editor offscreen and loads the playable level in simulation mode. It spawns the playable Blueprint, samples its retargeted forward jog, and orbits a full-body camera from front to side and back. Camera framing stays fixed relative to the ground while the character moves. Lighting and focal length follow the config's `snapshot` settings. No level changes are saved. The capture uses the assembled character and the project's rendered surroundings. It never sends images to an external service.

The default capture samples 64 moments across an integral number of strides. Adjust `--frames` from 48 through 72. FFmpeg plays the sequence three times at 24 fps, resulting in an eight-second default silent MP4. Repeated loops allow comparison of the same motion. No frames are interpolated. The motion is sampled in place at a speed close to the source clip. It is useful for checking silhouette, facial likeness in motion, and clothing intersections. Fixed animation sampling bypasses runtime locomotion logic. Validate game input, root movement and physics separately in playback.

Each run writes a fresh folder inside `work/<name>/review_video/`. Keep it private.

The neutral-expression review actor uses the body as the face component's pose leader. This keeps the shared joints synchronized while the editor seeks a pose between screenshots. Capture stops if the head, neck or upper spine joint positions disagree by more than 0.1 cm. A scaled head uses a private post-process graph for the sampled jog. Inspect `result_video.json` for the maximum joint gap and, when enabled, the sampled head scale on body, face and attached hair. These checks do not evaluate facial expressions or guarantee a visually seamless collar.

* `jog.mp4` contains the finished 1280 × 720 H.264 review.
* `frame_0000.png` onward are the actual editor renders. The initial camera warm-up image is excluded.
* `poses.json` records frame indices, animation sample times, camera angles and the left foot socket position in cm. Both capture and encode reject a sequence with less than 3 cm of vertical foot motion.
* `capture.json` stores the resolved local settings. See `logs/video.log` and `result_video.json` in the character work directory for diagnostic details.

For an interrupted encode with a complete capture, run `python review_video.py config.json --encode-only CAPTURE_FOLDER` after correcting the encoder issue. FFmpeg refuses to overwrite an existing video.

If the camera moved but the character stayed in one pose, the jog check fails. To keep a camera-only review from a complete frame sequence, use `python review_video.py config.json --encode-only CAPTURE_FOLDER --orbit`. This requires at least 45 degrees of camera travel and writes `orbit.mp4`. Treat that file as a silhouette review only. It gives no evidence of successful animation or simulation.

The standalone tests use synthetic moving rectangles and can run without Unreal via `python -m unittest -v test_review_video`.
