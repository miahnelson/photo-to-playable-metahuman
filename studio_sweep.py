"""Pack an existing UE studio half-turn into a local slider, contact sheet and silent loop."""
import argparse
import base64
import hashlib
import html
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from reference_views import read, save
from scripts.ue.mhp_sweep import frames, inspections, ANGLES, INSPECTION


def _load(shots, prefix=""):
    meta = json.loads((shots/"capture.json").read_text(encoding="utf-8"))
    if prefix:
        meta["sweep"] = meta.get(prefix+"sweep")
    if not meta.get("studio") or not meta.get("sweep") or meta.get("profile") not in ("left", "right"):
        raise ValueError("The latest capture needs snapshot.studio and snapshot.sweep_step_deg")
    angles = frames(meta.get("sweep_step_deg"))
    if len(angles) != len(meta["sweep"]):
        raise ValueError("Incomplete studio sweep")
    data, seen = [], set()
    shape = None
    for (angle, name), entry in zip(angles, meta["sweep"]):
        name = prefix+name
        if (entry["angle_deg"], entry["view"]) != (angle, name) or name not in meta["views"]:
            raise ValueError(f"Incorrect camera sequence at {name}")
        path = shots/(name+".png")
        if not path.is_file():
            raise ValueError(f"Missing studio frame {name}")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != entry.get("sha256"):
            raise ValueError(f"Studio frame {name} changed after capture")
        if digest in seen:
            raise ValueError(f"Repeated studio frame at {name}. Check camera movement.")
        seen.add(digest)
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Invalid studio PNG {name}")
        if shape is not None and shape != img.shape:
            raise ValueError("All studio frames must share one resolution")
        shape = img.shape
        data.append(raw)
    return meta, data


def _contact(meta, images, title="STUDIO   /   HALF TURN"):
    count = len(images)
    cols = min(count, 5)
    rows = (count+cols-1)//cols
    size, pad, label = 300, 12, 35
    width = cols*(size+pad)+pad
    canvas = np.full((83+rows*(size+pad+label), width, 3), (31, 25, 22), np.uint8)
    ink, accent = (243, 242, 239), (205, 214, 114)

    def put(text, x, y, scale, color):
        cv2.putText(canvas, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)

    put(title, pad, 32, .8, ink)
    put(f"{count} CAMERA VIEWS     {meta['sweep_step_deg']} DEG STEPS     {meta['profile'].upper()} PROFILE",
        pad, 60, .5, accent)
    names = {0: "FRONT", 90: meta["profile"].upper()+" PROFILE", 180: "BACK"}
    for i, (entry, raw) in enumerate(zip(meta["sweep"], images)):
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        h, w = image.shape[:2]
        # One fixed center crop, retaining the whole frame height. The slider
        # and movie retain the original horizontal framing as well.
        if w > h:
            image = image[:, (w-h)//2:(w-h)//2+h]
        x, y = pad+i%cols*(size+pad), 79+i//cols*(size+pad+label)
        pw = max(1, round(size*image.shape[1]/h))
        left = x+(size-pw)//2
        canvas[y:y+size, left:left+pw] = cv2.resize(image, (pw, size), interpolation=cv2.INTER_AREA)
        angle = entry["angle_deg"]
        put(f"{angle:03d} DEG", x+1, y+size+24, .57, accent if angle in names else ink)
        if angle in names:
            put(names[angle], x+119, y+size+23, .47, accent)
    if rows*cols == count+1:
        # The 10-degree layout leaves one square for a camera-position key.
        x = pad+(cols-1)*(size+pad)
        y = 79+(rows-1)*(size+pad+label)
        center = x+size//2, y+216
        cv2.ellipse(canvas, center, (108, 108), 0, 180, 360, (96, 88, 80), 1, cv2.LINE_AA)
        for entry in meta["sweep"]:
            angle = entry["angle_deg"]
            r = np.radians(angle)
            p = round(center[0]-108*np.cos(r)), round(center[1]-108*np.sin(r))
            cv2.circle(canvas, p, 6 if angle in names else 3, accent if angle in names else ink, -1, cv2.LINE_AA)
        put("FRONT", x+15, y+245, .46, ink)
        put("BACK", x+236, y+245, .46, ink)
        put(names[90], x+97, y+84, .46, accent)
        put("CAMERA ARC", x+93, y+205, .53, accent)
    return canvas


_PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>$NAME / Studio half turn</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#12161a;color:#eef2f4;font:16px system-ui,sans-serif}
main{max-width:1280px;margin:auto;padding:clamp(12px,2vw,27px)}
header,footer,nav{display:flex;align-items:center;gap:.65rem;justify-content:space-between}
header{margin-bottom:14px}h1{font-size:clamp(16px,2vw,23px);margin:0;font-weight:550}
small{color:#9fa9b3;letter-spacing:.12em;font-size:11px;text-transform:uppercase}
output{color:#83dfd0;font-size:28px;font-variant-numeric:tabular-nums}
img{display:block;width:100%;height:min(69vh,690px);object-fit:contain;background:#181e23}
button{border:1px solid #404951;color:#eee;background:#20282e;border-radius:6px;padding:.6rem .9rem;
font:inherit;cursor:pointer}button:focus-visible,input:focus-visible{outline:2px solid #83dfd0}
button[aria-pressed=true],button:hover{background:#83dfd0;color:#111}
input{width:100%;margin:14px 0 0;accent-color:#83dfd0;cursor:ew-resize;height:25px}
nav button{border:none;color:#b2bfc9;background:none;font-size:.85rem;padding:.25rem .35rem}
footer{margin-top:.9rem}footer span{margin-right:auto;font-variant-numeric:tabular-nums;color:#a8b4bd}
@media(max-width:600px){img{height:min(55vh,95vw);object-fit:cover}button{font-size:14px;padding:.5rem}}
</style>
<main>
<header><div><small>Studio &nbsp; / &nbsp; Half turn</small><h1>$NAME</h1></div><output id="angle" for="view"></output></header>
<img id="shot" alt="Full-body studio view">
<input id="view" aria-label="Camera angle" type="range" min="0" max="$LAST" value="0" step="1">
<nav aria-label="Jump to view"><button data-frame="0">Front</button>
<button data-frame="$MID">$PROFILE profile</button><button data-frame="$LAST">Back</button></nav>
<footer><span id="count"></span><button id="prev" aria-label="Previous view">&#8592;</button>
<button id="play" aria-pressed="false">Play</button><button id="next" aria-label="Next view">&#8594;</button></footer>
</main>
<script>
const frames=$FRAMES, step=$STEP, last=frames.length-1;
const el=id=>document.getElementById(id), slider=el('view'), play=el('play');
let i=0,direction=1,timer;
function show(index){
 i=Math.max(0,Math.min(last,index));
 slider.value=i;
 const label=(i*step)+'°';
 slider.setAttribute('aria-valuetext',label);
 el('angle').textContent=label;
 el('count').textContent='View '+(i+1)+' / '+frames.length;
 el('shot').src='data:image/png;base64,'+frames[i];
 el('shot').alt='Full-body studio view at '+label;
}
function pause(){
 clearInterval(timer);timer=null;play.textContent='Play';play.setAttribute('aria-pressed','false');
}
function select(index){pause();show(index)}
slider.oninput=()=>select(Number(slider.value));
document.querySelectorAll('[data-frame]').forEach(button=>button.onclick=()=>select(Number(button.dataset.frame)));
el('prev').onclick=()=>select(i-1);
el('next').onclick=()=>select(i+1);
play.onclick=()=>{
 if(timer){pause();return}
 play.textContent='Pause';play.setAttribute('aria-pressed','true');
 timer=setInterval(()=>{if(i===last)direction=-1;if(i===0)direction=1;show(i+direction)},3000/last);
};
show(0);
</script></html>"""


def _html(title, meta, images):
    last = len(images)-1
    return (_PAGE.replace("$LAST", str(last)).replace("$MID", str(last//2))
            .replace("$STEP", str(meta["sweep_step_deg"])).replace("$PROFILE", meta["profile"].title())
            .replace("$FRAMES", json.dumps([base64.b64encode(raw).decode("ascii") for raw in images]))
            .replace("$NAME", html.escape(title)))


def _loop(folder, images, half_turn=False):
    from review_video import encoder
    order = list(range(len(images)))
    if not half_turn:
        order.extend(range(len(images)-2, 0, -1))
    try:
        exe, codec = encoder()
    except ValueError:
        # Pillow offers a local alternative on hosts without an H.264 encoder.
        from io import BytesIO
        from PIL import Image
        output = folder/"studio_sweep.webp"
        frames = [Image.open(BytesIO(raw)).convert("RGB") for raw in images]
        frames[0].save(output, save_all=True, append_images=[frames[n] for n in order[1:]],
                       loop=0, duration=round(6000/len(order)), quality=95)
        return output
    output = folder/"studio_sweep.mp4"
    for n, index in enumerate(order):
        (folder/f"view_{n:04d}.png").write_bytes(images[index])
    fps = max(24, (len(order)+5)//6)
    subprocess.run([exe, "-v", "error", "-n", "-framerate", f"{len(order)}/6",
                    "-i", str(folder/"view_%04d.png"), "-an", "-vf", f"fps={fps}",
                    *codec, "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)],
                   check=True, timeout=180)
    return output


def suit_board(work):
    """Crop all inspection exposures equally. Preserve the original pixel values."""
    work = Path(work)
    shots = work/"shots"
    meta = json.loads((shots/"capture.json").read_text(encoding="utf-8"))
    views = inspections()
    if not meta.get("studio") or any(v[0] not in meta["views"] for v in views):
        raise ValueError("Missing suit inspection views in this session")
    tiles = {}
    shape = None
    for name, mode, angle, _ in views:
        img = read(shots/(name+".png"))[:,:,:3]
        if shape is not None and shape != img.shape:
            raise ValueError("Inspection camera frames have different dimensions")
        shape = img.shape
        h,w = shape[:2]
        cx = w//2
        half = min(cx,round(h*.355))
        tiles[mode,angle] = img[:,cx-half:cx+half]
    for angle in ANGLES:
        if np.array_equal(tiles["navy",angle],tiles["gray",angle]):
            raise ValueError("No change in the inspection material")
    gap, top = 5, 66
    width = 2*half
    board = np.full(((h+top+gap)*3, (width+gap)*3+gap, 3), (32,27,24), np.uint8)
    labels = ["01    NAVY     /     STUDIO", "02    MATTE GRAY     /     STUDIO",
              "03    MATTE GRAY     /     ANGLED LIGHT"]
    for row,mode in enumerate(INSPECTION):
        y = row*(h+top+gap)
        cv2.putText(board, labels[row], (19,y+42), cv2.FONT_HERSHEY_SIMPLEX,
                    .72,(214,225,232),1,cv2.LINE_AA)
        for col,angle in enumerate(ANGLES):
            x = gap+col*(width+gap)
            board[y+top:y+top+h,x:x+width] = tiles[mode,angle]
            cv2.putText(board, f"{angle} deg", (x+width-95,y+42), cv2.FONT_HERSHEY_SIMPLEX,
                        .62,(175,213,146),1,cv2.LINE_AA)
    output = work/"suit_inspection.png"
    save(output, board)
    return output


def _package(work, meta, data, clay=False):
    stem = "clay_turn" if clay else "studio_sweep"
    name = work.name+" / Unreal clay" if clay else work.name
    title = "UNREAL CLAY   /   HALF TURN" if clay else "STUDIO   /   HALF TURN"
    with TemporaryDirectory(dir=work) as temp:
        folder = Path(temp)
        page = folder/(stem+".html")
        page.write_text(_html(name, meta, data), encoding="utf-8")
        board = folder/(stem+".png")
        save(board, _contact(meta, data, title))
        movie = _loop(folder, data, half_turn=clay)
        report = dict(frame_count=len(data), step_deg=meta["sweep_step_deg"], profile=meta["profile"])
        for key, file in (("html", page), ("contact", board), ("video", movie)):
            report[key] = file.replace(work/(stem+file.suffix)).as_posix()
    return report


def run(work):
    work = Path(work)
    meta, data = _load(work/"shots")
    clay = _load(work/"shots", "clay_") if "clay_sweep" in meta else None
    inspection = suit_board(work) if any(v.startswith("inspect_") for v in meta["views"]) else None
    report = _package(work, meta, data)
    if inspection:
        report["inspection"] = inspection.as_posix()
    if clay:
        report["clay"] = _package(work, *clay, clay=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="Character work directory containing shots/capture.json")
    print(json.dumps(run(parser.parse_args().work), indent=2))
