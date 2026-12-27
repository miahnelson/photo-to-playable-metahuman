"""Original-pixel panel splitting and contact sheets for reference review."""
import re
from pathlib import Path

import cv2
import numpy as np


def read(path):
    data = np.fromfile(path, np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
    if image is None or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] not in (3, 4):
        raise ValueError(f"Expected an 8-bit RGB/RGBA sheet: {path}")
    return image


def save(path, image):
    Path(path).write_bytes(cv2.imencode(".png", image)[1].tobytes())


def slug(label):
    key = re.sub("[^a-z0-9]+", "_", label.lower()).strip("_")
    if not key or len(key) > 72:
        raise ValueError(f"Use a short descriptive ASCII view name: {label}")
    return key


def edges(mask, count):
    """Locate interior clear gutters. Never guess a crop through touching subjects."""
    size = mask.shape[1]
    if count == 1:
        return [0, size]
    clear = mask.mean(axis=0) < .005
    spans = np.flatnonzero(np.diff(clear, prepend=False, append=False)).reshape(-1, 2)
    gaps = [(r-l, int((r+l)//2)) for l, r in spans
            if 0 < l < r < size and r-l >= max(2, size*.003)]
    cuts = [0] + sorted(x for _, x in sorted(gaps, reverse=True)[:count-1]) + [size]
    if len(cuts) != count+1 or min(np.diff(cuts)) < size/(count*4):
        raise ValueError("Ambiguous gaps or touching views. Supply measured --boxes in row order.")
    return cuts


def split(image, rows, boxes=None):
    height, width = image.shape[:2]
    total = sum(map(len, rows))
    if boxes is None:
        if image.shape[2] == 4 and image[:, :, 3].min() < 128:
            mask = image[:, :, 3] >= 128
        else:
            rgb = image[:, :, :3]
            border = np.concatenate((rgb[:3], rgb[-3:]), axis=0)
            background = np.median(border.reshape(-1, 3), axis=0)
            mask = np.max(abs(rgb.astype(np.float32)-background), axis=2) > 30
        boxes = []
        ys = edges(mask.T, len(rows))
        for labels, top, bottom in zip(rows, ys, ys[1:]):
            xs = edges(mask[top:bottom], len(labels))
            for left, right in zip(xs, xs[1:]):
                if not mask[top:bottom, left:right].any():
                    raise ValueError("Empty view detected. Check layout and --boxes.")
                boxes.append([left, top, right, bottom])
    if not isinstance(boxes, list) or len(boxes) != total:
        raise ValueError(f"Expected {total} measured boxes")
    for box in boxes:
        if not isinstance(box, list) or len(box) != 4 or not all(type(x) is int for x in box):
            raise ValueError("Each box must be [left,top,right,bottom] in source pixels")
        l, t, r, b = box
        if not (0 <= l < r <= width and 0 <= t < b <= height):
            raise ValueError(f"Box outside image: {box}")
    return boxes


def contact(directory, views, same_scale=False):
    columns = min(len(views), 4)
    cell_w, cell_h = 310, 370
    board = np.full((((len(views)+columns-1)//columns)*cell_h, columns*cell_w, 3), 34, np.uint8)
    common = min(min((cell_w-16)/(r-l), (cell_h-62)/(b-t))
                 for l, t, r, b in (item["box"] for item in views.values()))
    for n, (name, item) in enumerate(views.items()):
        y, x = (n//columns)*cell_h, (n%columns)*cell_w
        image = read(directory/item["file"])
        h, w = image.shape[:2]
        scale = common if same_scale else min((cell_w-16)/w, (cell_h-62)/h)
        pw, ph = max(1, round(w*scale)), max(1, round(h*scale))
        a, b = x+(cell_w-pw)//2, y+8+(cell_h-62-ph)//2
        thumb = cv2.resize(image, (pw, ph), interpolation=cv2.INTER_AREA)
        if thumb.shape[2] == 4:
            alpha = thumb[:, :, 3:]/255.
            thumb = (thumb[:, :, :3]*alpha + 125*(1-alpha)).astype(np.uint8)
        board[b:b+ph, a:a+pw] = thumb
        label = f"{n+1:02}  {name}"
        cv2.putText(board, label, (x+9, y+cell_h-29), cv2.FONT_HERSHEY_SIMPLEX,
                    min(.53, 14/len(label)), (240, 240, 240), 1, cv2.LINE_AA)
        if item["reference_only"]:
            cv2.putText(board, "REFERENCE ONLY", (x+9, y+cell_h-8), cv2.FONT_HERSHEY_SIMPLEX,
                        .45, (50, 180, 255), 1, cv2.LINE_AA)
    save(directory/"contact.png", board)
