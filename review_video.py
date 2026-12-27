"""Capture an in-engine jog on a built playable MetaHuman and encode a silent MP4."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import run


FPS = 24


def encoder():
    exe = os.environ.get("IMAGEIO_FFMPEG_EXE") or shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            exe = Path(os.environ.get("ProgramFiles", "C:/Program Files"))/"Krita (x64)"/"bin"/"ffmpeg.exe"
    if not Path(exe).is_file():
        raise ValueError("Install imageio-ffmpeg or set IMAGEIO_FFMPEG_EXE to an FFmpeg executable")
    codecs = subprocess.check_output([str(exe), "-hide_banner", "-encoders"], text=True, errors="replace")
    if " libx264 " in codecs:
        return str(exe), ["-c:v", "libx264", "-crf", "16", "-preset", "medium"]
    if " libopenh264 " in codecs:
        return str(exe), ["-c:v", "libopenh264", "-b:v", "8M"]
    raise ValueError("FFmpeg needs libx264 or libopenh264")


def encode(folder, ffmpeg, orbit=False):
    poses = json.loads((folder/"poses.json").read_text(encoding="utf-8"))
    count = len(poses)
    if count < 2 or any(p["frame"] != i or not (folder/f"frame_{i:04}.png").is_file() for i, p in enumerate(poses)):
        raise ValueError("Incomplete frame sequence")
    heights = [p["foot_l"][2] for p in poses]
    if orbit:
        angles = [p["yaw"] for p in poses]
        if max(angles)-min(angles) < 45:
            raise ValueError("Not enough camera travel for an orbit")
    elif max(heights)-min(heights) < 3:
        raise ValueError("No measurable jog")
    exe, codec = ffmpeg
    video = folder/("orbit.mp4" if orbit else "jog.mp4")
    subprocess.run([exe, "-v", "error", "-n", "-stream_loop", "2", "-framerate", str(FPS),
                    "-i", str(folder/"frame_%04d.png"), "-frames:v", str(count*3), "-an", *codec,
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)], check=True)
    return video


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    parser.add_argument("--frames", type=int, choices=range(48, 73), default=64, metavar="48..72")
    parser.add_argument("--encode-only", type=Path, help="Existing capture folder")
    parser.add_argument("--orbit", action="store_true", help="Encode an existing camera-only review as orbit.mp4")
    args = parser.parse_args()
    if args.orbit and not args.encode_only:
        parser.error("--orbit requires an existing --encode-only folder")
    ffmpeg = encoder()
    print("Encoder", ffmpeg)
    if args.encode_only:
        folder = args.encode_only.resolve()
    else:
        cfg, paths, _ = run.resolve_config(args.config)
        state_path = Path(paths["work"])/"state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        run.check_reference_revision(cfg.get("reference_revision"), state, ["snapshot"])
        root = Path(paths["work"])/"review_video"
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="jog_", dir=root)).resolve()
        cfg["review_video"] = dict(folder=folder.as_posix(), frames=args.frames, fps=FPS)
        settings = folder/"capture.json"
        settings.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        print("Capture folder", folder)
        ok, msg, log = run.run_ue_script(cfg, paths, "ue_video", str(settings), False, "motion_shots")
        if not ok:
            raise SystemExit(f"{msg} (see {log})")
        print(msg)
    print(encode(folder, ffmpeg, args.orbit))


if __name__ == "__main__":
    main()
