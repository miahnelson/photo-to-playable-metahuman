"""Codex reference workflow. Local files only. Codex handles image generation and visual inspection."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import cv2

from reference_views import contact, read, save, slug, split

STYLE = ("Style: neutral gray studio background, soft uniform lighting, minimal shadows, "
         "accurate proportions, high detail, professional modeling reference for 3D production and Unreal Engine.")
NOTES = {
    "body": "Full body from crown to soles. Align ground, scale and orthographic camera in all views.",
    "head": "Complete head and neck. Pull hair back if it obscures the skull.",
    "features": "Show signature features, including the specified transformation stages and angles.",
    "extremities": "Show hands and feet clearly. Keep every digit and the entire silhouette in frame.",
    "clothing": "Show each garment, construction details and close-ups of the props.",
    "anatomy": "Use a fully covered, opaque form study or non-photorealistic anatomical diagrams.",
    "hair": "Grooming reference with hairline, parting and strand-group close-ups.",
    "pbr": "Close-up PBR material samples and corresponding spheres under matching lighting.",
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def require(test, reason):
    if not test:
        raise ValueError(reason)


class Package:
    def __init__(self, spec):
        spec = Path(spec).resolve()
        self.root = spec.with_suffix(".references")
        self.spec = json.loads(spec.read_text(encoding="utf-8-sig"))
        self.name = slug(self.spec["name"])
        self.concept = spec.parent/self.spec["concept"] if self.spec.get("concept") else None
        sheets = self.spec["sheets"]
        require("body" in sheets and set(sheets) <= NOTES.keys(), "Include body and use known group names")
        self.groups = [k for k in NOTES if k in sheets]
        self.layout = {}
        for k in self.groups:
            rows = sheets[k]
            require(isinstance(rows, list) and rows and all(isinstance(r, list) and r for r in rows),
                    "Each group needs nonempty rows of view names")
            self.layout[k] = [[slug(v) for v in row] for row in rows]
            names = self.names(k)
            require(len(set(names)) == len(names), f"View names must be unique in {k}")
        self.path = self.root/"history.json"
        self.events = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def names(self, group):
        return sum(self.layout[group], [])

    def latest(self, group):
        return next((e for e in reversed(self.events) if e["group"] == group), None)

    def reference(self, group):
        if group == "body":
            return self.concept
        body = self.latest("body")
        return self.root/body["dir"]/"sheet.png" if body and body.get("dir") else None

    def key(self, group):
        spec = {k: v for k, v in self.spec.items() if k != "sheets"}
        source = self.reference(group)
        parent = (self.latest("body") or {}).get("id") if group != "body" else None
        return stamp([spec, group, self.layout[group], parent, STYLE, NOTES[group],
                      digest(source) if source and source.is_file() else None])

    def log(self, event, state, **updates):
        entry = dict(event, **updates, state=state, time=datetime.now(timezone.utc).isoformat())
        self.events.append(entry)
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.events, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        return entry

    def current(self, group):
        event = self.latest(group)
        if not event or event["key"] != self.key(group):
            return None
        if event.get("files"):
            for name, sha in event["files"].items():
                path = self.root/event["dir"]/name
                require(path.is_file() and digest(path) == sha, f"Changed review file: {name}. Restore the reviewed files.")
        return event

    def pending(self):
        for k in self.groups:
            if (self.current(k) or {}).get("state") != "approved":
                return k
        return None

    def request(self):
        group = self.pending()
        if not group:
            return {"state": "approved", "groups": self.groups}
        event = self.current(group) or {}
        state = event.get("state", "new")
        source = self.reference(group)
        info = dict(group=group, state=state, reference=str(source) if source else None)
        if state in ("inspect", "review", "refused", "blocked"):
            return dict(info, revision=event.get("id"), note=event.get("note", ""),
                        directory=str(self.root/event["dir"]) if event.get("dir") else None)
        if not source or not source.is_file():
            return dict(info, state="supply", note="Supply a clean sheet or add a concept to the brief.")
        s = self.spec
        order = "; then next row ".join(", ".join(v.replace("_", " ") for v in row)
                                          for row in self.layout[group])
        views = f"{group} in this exact order, left to right: {order}. {NOTES[group]}"
        if group == "body":
            views += " Rest pose: " + s["rest_pose"] + "."
        views += " Keep a continuous clear gutter between panels. No cropped extremities."
        limits = s["limits"]
        if s.get("removed"):
            limits += " Omit " + ", ".join(s["removed"]) + "."
        if event.get("note"):
            limits += " Required correction: " + event["note"]
        prompt = (f'Using the character in the reference image as the exact identity reference, create a '
                  f'{s["art_style"]} 3D character reference sheet for "{s["name"]}." '
                  f'{s["description"]} Show {views} Identical anatomy, clothing and features in every view. '
                  f'{STYLE} {limits} No added text.')
        return dict(info, prompt=prompt, request=stamp([self.key(group), prompt, len(self.events)])[:16])

    def add(self, group, image, supplied=False, boxes=None, unreliable=(), request=None):
        require(group == self.pending(), "Complete the next group in order. Use revise to change an approval.")
        req = self.request()
        require(req["state"] in ("new", "retry", "revise", "supply"), "Review or resolve the pending revision first")
        if not supplied:
            require(req.get("prompt") and request == req["request"], "Generate from the current request first")
        names = self.names(group)
        require(set(unreliable) <= set(names), "Unknown reference-only views")
        rgb = read(image)
        rects = split(rgb, self.layout[group], boxes)
        version = len(self.events)+1
        folder = self.root/group/f"v{version:04}"
        while folder.exists():
            version += 1
            folder = self.root/group/f"v{version:04}"
        folder.mkdir(parents=True, exist_ok=False)
        save(folder/"sheet.png", rgb)
        views = {}
        for i, (name, box) in enumerate(zip(names, rects), 1):
            l, t, r, b = box
            suffix = "_REFERENCE_ONLY" if name in unreliable else ""
            file = f"{self.name}_{group}_{i:02}_{name}{suffix}.png"
            save(folder/file, rgb[t:b, l:r])
            views[name] = dict(file=file, box=box, reference_only=bool(suffix))
        contact(folder, views, same_scale=group == "body")
        files = {p.name: digest(p) for p in folder.glob("*.png")}
        ident = stamp([self.key(group), folder.name, files])[:16]
        item = dict(group=group, key=self.key(group), id=ident, dir=folder.relative_to(self.root).as_posix(),
                    supplied=supplied, files=files, views=views, reference=req["reference"],
                    prompt=None if supplied else req["prompt"], retried=req["state"] == "retry")
        return self.log(item, "inspect")

    def inspect(self, group, token, miss="", blocked=False):
        entry = self.review_item(group, token, "inspect")
        if blocked:
            require(miss, "Log the content problem")
            return self.log(entry, "blocked", note=miss)
        if miss and not entry["supplied"] and not entry["retried"]:
            return self.log(entry, "retry", note=miss)
        if miss:
            require(any(v["reference_only"] for v in entry["views"].values()),
                    "Mark unreliable views on import or block this draft and request changes.")
        return self.log(entry, "review", note=miss)

    def review_item(self, group, token, state):
        require(group == self.pending(), "Earlier groups must be approved")
        entry = self.current(group)
        require(entry and entry["state"] == state and entry["id"] == token, "Wrong review state or revision")
        return entry

    def approve(self, group, token, decision):
        entry = self.review_item(group, token, "review")
        require(decision.strip(), "Record the director's explicit approval")
        return self.log(entry, "approved", decision=decision)

    def revise(self, group, note):
        require(group in self.groups and note.strip(), "Specify group and director change request")
        require((self.current(group) or {}).get("state") != "refused",
                "Tell the director. Change the brief to a safe alternative before continuing.")
        require(group == self.pending() or (self.current(group) or {}).get("state") == "approved",
                "Revise the pending or an approved group")
        return self.log(dict(group=group, key=self.key(group)), "revise", note=note)

    def refused(self, group, note):
        req = self.request()
        require(req.get("group") == group and req.get("prompt") and note.strip(), "No pending prompt")
        return self.log(dict(group=group, key=self.key(group), prompt=req["prompt"]), "refused", note=note)

    def reject(self, group, token, miss, blocked=False):
        """Record a generation that cannot even be split, e.g. a missing view."""
        req = self.request()
        require(req.get("group") == group and token and token == req.get("request") and miss.strip(),
                "Specify the pending generation request and the failure")
        state = "blocked" if blocked or req["state"] == "retry" else "retry"
        return self.log(dict(group=group, key=self.key(group), prompt=req["prompt"]), state, note=miss)

    def bind(self, inp):
        """Bind the approved, original-resolution views to the measurement pipeline."""
        pending = self.pending()
        require(not pending, f"Director review incomplete for {pending}. Run reference_package.py BRIEF next.")
        require(not any(inp.get(k) for k in ("body_sheet", "body_photo", "body_side")),
                "Use reference_package alone for the body")
        body = self.latest("body")
        usable = {k: v["box"] for k, v in body["views"].items() if not v["reference_only"]}
        side = usable.get("left_profile") or usable.get("right_profile")
        require("front" in usable and side, "Fit needs reliable body front and left_profile or right_profile")
        boxes = [usable["front"], side]
        if "back" in usable:
            boxes.append(usable["back"])
        require(len({(b[1], b[3]) for b in boxes}) == 1, "Body views must share the same top and bottom")
        inp["body_sheet"] = str(self.root/body["dir"]/"sheet.png")
        inp["body_panels"] = len(boxes)
        inp["body_boxes"] = boxes
        if "head" in self.groups:
            head = self.latest("head")
            require(not inp.get("face_sheet"), "Use the approved head or omit head from the brief")
            inp["face_sheet"] = str(self.root/head["dir"]/"sheet.png")
            for key, name in (("face_box", "front"), ("profile_box", "left_profile")):
                if key == "profile_box" and key not in inp:
                    continue
                view = head["views"].get(name)
                require(view and not view["reference_only"], f"Fit needs a reliable head {name}")
                l, t, r, b = view["box"]
                x, y, right, bottom = inp.setdefault(key, view["box"])
                require(l <= x < right <= r and t <= y < bottom <= b, f"{key} outside approved {name}")
        return stamp([(k, self.latest(k)["id"]) for k in self.groups])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spec")
    commands = cli.add_subparsers(dest="op", required=True)
    commands.add_parser("next")
    add = commands.add_parser("add")
    add.add_argument("group")
    add.add_argument("image")
    mode = add.add_mutually_exclusive_group(required=True)
    mode.add_argument("--supplied", action="store_true")
    mode.add_argument("--request")
    add.add_argument("--boxes", type=Path, help="JSON list of measured [left,top,right,bottom] boxes")
    add.add_argument("--reference-only", nargs="+", default=[])
    reject = commands.add_parser("reject")
    reject.add_argument("group")
    reject.add_argument("request")
    reject.add_argument("miss")
    reject.add_argument("--blocked", action="store_true")
    check = commands.add_parser("inspect")
    check.add_argument("group")
    check.add_argument("revision")
    check.add_argument("--miss", default="")
    check.add_argument("--blocked", action="store_true")
    for action in ("approve", "revise", "refused"):
        cmd = commands.add_parser(action)
        cmd.add_argument("group")
        if action == "approve":
            cmd.add_argument("revision")
        cmd.add_argument("note")
    a = cli.parse_args()
    try:
        p = Package(a.spec)
        if a.op == "add":
            boxes = json.loads(a.boxes.read_text(encoding="utf-8")) if a.boxes else None
            p.add(a.group, a.image, a.supplied, boxes, a.reference_only, a.request)
        elif a.op == "reject":
            p.reject(a.group, a.request, a.miss, a.blocked)
        elif a.op == "inspect":
            p.inspect(a.group, a.revision, a.miss, a.blocked)
        elif a.op == "approve":
            p.approve(a.group, a.revision, a.note)
        elif a.op in ("refused", "revise"):
            getattr(p, a.op)(a.group, a.note)
        print(json.dumps(p.request(), indent=2))
    except (KeyError, OSError, ValueError, TypeError, cv2.error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
