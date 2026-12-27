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
MANNEQUIN_SURFACE = ("Show a seamless flat grey mannequin in every view. One continuous opaque matte grey finish "
                      "from crown to soles. No visible seams, collar, bands, cuffs, joints, trim, wrinkles, markers, "
                      "texture, gloss or colour changes. Flat grey describes the material. Keep the soft "
                      "three-dimensional shading and the same studio lights fixed relative to the camera.")
MANNEQUIN_LIGHT = ("Use a broad soft key 40 degrees to the side and slightly above, with weaker fill. "
                    "Smooth gradients. Slightly darker neutral gray background for edge contrast.")
SUITED_FORM = ("Orthographic views of a blank-headed adult shop display mannequin fully dressed in an "
               "opaque high-neck, long-sleeved, full-length seamless grey athletic uniform with integral "
               "gloves and covered flat feet, all the same grey as the head. No hair or face. "
               "Show a continuous rotation towards the viewer's left, with head, torso and feet turning "
               "together. Keep the camera level, scale and floor fixed. Show all figures from crown to "
               "soles with clear gutters and margins in one wide horizontal composition. " + MANNEQUIN_LIGHT)
NOTES = {
    "body": "Full body from crown to soles. Align ground, scale and orthographic camera in all views.",
    "mannequin": ("Full-length smooth opaque medium-gray artist's mannequin. Clearly artificial, simplified, "
                   "solid matte clay with a blank egg-shaped face and smooth head, softly modeled hands "
                   "and feet. Use only the standing proportions and silhouette of the first reference. "
                   "No facial features, hair, skin, anatomical surface details, seams, joints, clothing details, "
                   "fabric, stripes, dots, markers or accessories. Keep the subtle smooth surface of a single "
                   "continuous molded display form. Match shoulder slope, chest volume and height, rib cage, "
                   "waist, hip width and depth, legs and hand size to the input outline. Preserve the A-pose. "
                   "Level orthographic camera, same scale and common baseline in every view. " +
                   MANNEQUIN_LIGHT + " Rotate head and body together. "
                   "Show all figures from crown to soles. Even spacing, wide landscape composition."),
    "fitted_body": ("Render the original adult character with the chosen body proportions. Retain the original "
                    "facial identity, hairstyle, costume, fabric colors and accessories. Match the approved "
                    "body shape under the fitted clothing, even where it differs from the original. "
                    "Keep the camera level and orthographic, constant scale, same floor line and A-pose. "
                    "Show complete figures with clear space between them in one wide landscape sheet."),
    "angles": ("Full bodies from crown to soles, even margin on every side. Place the figures in equal-width "
               "columns. Keep head, shoulders, pelvis, knees and feet rotating together. Keep the camera level, "
               "the same orthographic scale and a common floor. No extra figures. The two 45 degree views "
               "show opposite sides of the face and front of the suit."),
    "upper": ("Close upper body study from the top of the head to just below the waist. Both shoulders visible. "
              "Same relaxed expression and eye height, level camera. Rotate the head and torso as a single unit. "
              "Use the original face for identity and preserve the upper torso volume, shoulder slope, side "
              "silhouette, rib cage and waist from the supplied full-body turnaround."),
    "measurement": ("Full-body measurement turnaround of the identical adult character. Preserve the exact "
                    "body shape, face, head proportions, and pose. Contain all hair under a thin, smooth, "
                    "form-fitting neutral swim cap tracing the skull. No exposed hair, ponytail, scrunchie, "
                    "loose strands, jewelry or accessories. Keep the neck and shoulder outlines clear. "
                    "Wear a plain, fully opaque, matte fitted measuring suit without padding or heels. "
                    "Show the complete figure with margin from crown to soles. Use the same orthographic "
                    "scale and common floor line in all views. Side profile faces image left for left profile "
                    "and image right for right profile. Front and back arms clear of the waist and hips."),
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


def mannequin_brief(spec, directions):
    gender = spec.get("gender")
    text = (MANNEQUIN_SURFACE + " Use a blank hairless head. Preserve the proportions, stance and "
            "scale of the original turnaround except for the director's explicit changes. "
            "Treat every panel as a view of a single rigidly rotated form. Use a fixed level orthographic "
            "camera, shared crown and sole lines, and identical framing at every angle. Keep shoulder, elbow, "
            "wrist, waist, hip, knee and ankle heights consistent. Preserve the front outline when viewed "
            "from the back. Match the profile depth in the angled views. Do not move limbs to expose hidden "
            "parts. Leave an even margin around every view. Draw no guides, grids or labels. ")
    if gender:
        text += f"Character gender as specified by the director: {gender}. "
    text += "Do not infer body measurements or change the build based on gender."
    if directions:
        text += " Apply these requested proportion changes even when the first image differs. "
        text += " ".join(d.strip().rstrip(".")+"." for d in directions)
    return text


def precision_prompt(spec, height, crown, floor, pixels, angles):
    """A like-for-like calibration study. Always retain the source for comparison."""
    require(0 <= crown < floor <= pixels and height > 0, "Invalid scale or floor")
    return ("Edit the supplied five-view grey mannequin sheet as a technical 3D modeling reference. "
            "Keep the exact canvas, panel spacing, visible silhouette and proportions of the supplied "
            "adult store mannequin. Do not substitute a different design. It wears the same fully opaque "
            "high-neck grey fitting suit with covered hands and feet. "
            + mannequin_brief(spec,[]) + " " + MANNEQUIN_LIGHT +
            " Key on camera left, fill on camera right. Keep the lights fixed relative to the camera. "
            "Rest pose is a relaxed symmetrical A-pose, arms slightly out, fingers clear of hips, legs "
            "straight and apart, flat feet, chin level. Rotate the entire figure as one around its vertical "
            "axis toward the viewer's left. Left to right yaw angles in degrees are " +
            ", ".join(str(a) for a in angles) + ". The profile faces image left. Full front to full back. "
            f"Height is {height:g} cm. On the {pixels} pixel tall canvas, crown at row {crown} "
            f"({100*crown/pixels:.2f}% from the top) and sole baseline at row {floor} "
            f"({100*floor/pixels:.2f}% from the top) for every view. No perspective, no camera tilt, "
            "no individual resizing. No text, guides, grid, hair, facial features, shadows on the floor or props.")


def turn_instructions(spec, directions):
    """Instructions for a complete half-turn, separate from the initial design sheet."""
    return (mannequin_brief(spec, directions) + " Rest pose: " + spec["rest_pose"].rstrip(".") +
            ". Rotate the whole mannequin toward image left around one vertical axis. Start at 0 degrees "
            "front and advance by exactly 10 degrees per view through 90 degrees left-facing profile to "
            "180 degrees back. Include both endpoints for 19 views. Keep the orthographic camera level "
            "and fixed. Keep pose, scale, framing and floor line identical. Show the entire figure from "
            "crown to soles. " + MANNEQUIN_LIGHT + " Key on camera left, fill on camera right. "
            "Minimal shadows. No text or extra objects.")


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
        goals = self.spec.get("proportions",{})
        if "gender" in self.spec:
            require(isinstance(self.spec["gender"],str) and self.spec["gender"].strip(),
                    "Use a stated gender or omit the field")
        require(isinstance(goals,dict) and all(isinstance(k,str) and k.strip() and
                isinstance(v,str) and v.strip() for k,v in goals.items()),
                "proportions must map region names to instructions with units where applicable")
        require(not goals or "mannequin" in self.groups,"Add a mannequin to review requested proportions")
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
        if group == "body":
            spec.pop("proportions",None)
            spec.pop("mannequin_design",None)
            spec.pop("gender",None)
        if group in ("body","mannequin"):
            spec.pop("production",None)
        source = self.reference(group)
        parent = (self.latest("body") or {}).get("id") if group != "body" else None
        parts = [spec, group, self.layout[group], parent, STYLE, NOTES[group],
                 digest(source) if source and source.is_file() else None]
        if group=="mannequin" and self.spec.get("mannequin_design")=="suited":
            parts.append(SUITED_FORM)
        if group not in ("body","mannequin") and "mannequin" in self.groups:
            form = self.latest("mannequin") or {}
            parts.extend([form.get("id"), form.get("source")])
            if group!="fitted_body" and "fitted_body" in self.groups:
                parts.append((self.latest("fitted_body") or {}).get("id"))
        return stamp(parts)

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
            state = (self.current(k) or {}).get("state")
            if k == "mannequin" and state != "approved":
                return k
            if state not in ("ready", "approved", "review", "inspect"):
                return k
        return None

    def request(self):
        group = self.pending()
        if not group:
            return {"state": "ready", "groups": self.groups}
        event = self.current(group) or {}
        state = event.get("state", "new")
        source = self.reference(group)
        info = dict(group=group, state=state, reference=str(source) if source else None)
        if state in ("inspect", "review", "refused", "blocked", "proportions"):
            return dict(info, revision=event.get("id"), note=event.get("note", ""),
                        directory=str(self.root/event["dir"]) if event.get("dir") else None)
        if not source or not source.is_file():
            return dict(info, state="supply", note="Supply a clean sheet or add a concept to the brief.")
        s = self.spec
        instructions = []
        files = [str(source)]
        if group == "mannequin":
            instructions = [f"{k} — {v}" for k,v in s.get("proportions",{}).items()]
            instructions.extend(event.get("adjustments",[]))
        elif group!="body" and "mannequin" in self.groups:
            s = {**s,**s.get("production",{})}
            selection = self.current("mannequin")
            if selection["source"] == "mannequin":
                files.append(str(self.root/selection["dir"]/"sheet.png"))
                omit = s.get("production",{}).get("mannequin_only",[])
                require(isinstance(omit,list) and all(k in self.spec.get("proportions",{}) for k in omit),
                        "production.mannequin_only must list existing proportions keys")
                instructions = [v for v in selection.get("directions",[]) if v.split(" — ",1)[0] not in omit]
            if group!="fitted_body" and "fitted_body" in self.groups:
                dressed = self.current("fitted_body")
                files.append(str(self.root/dressed["dir"]/"sheet.png"))
        info["references"] = files
        info["directions"] = instructions
        order = "; then next row ".join(", ".join(v.replace("_", " ") for v in row)
                                          for row in self.layout[group])
        suited = group=="mannequin" and s.get("mannequin_design")=="suited"
        views = f"{group} in this exact order, left to right: {order}. {SUITED_FORM if suited else NOTES[group]}"
        if group in ("body", "measurement", "angles", "upper", "mannequin","fitted_body"):
            pose = s["rest_pose"].replace("bare feet","covered feet") if suited else s["rest_pose"]
            views += " Rest pose: " + pose + "."
        if group == "hair":
            views += " Hair and upper shoulders only. Frame the entire hairstyle in each angle. No full figures."
        views += f" Exactly {len(self.names(group))} panels in {len(self.layout[group])} row(s). No extra insets."
        views += " Keep a continuous clear gutter between panels."
        if group != "upper":
            views += " No cropped extremities."
        limits = ("Fully clothed in every panel. Opaque professional sportswear throughout. "
                  "No text, accessories or measurement diagrams." if suited else s["limits"])
        if s.get("removed"):
            limits += " Omit " + ", ".join(s["removed"]) + "."
        if event.get("note") and not (group=="mannequin" and state=="revise"):
            limits += " Required correction: " + event["note"]
        style, description = s["art_style"], s["description"]
        if group == "mannequin":
            style = "sculptural maquette style"
            description = mannequin_brief(s, instructions) + " Key on camera left, fill on camera right."
            if suited:
                description += " Create an apparel fitting study on a fully dressed shop display dummy."
        if len(files)>1:
            description += (" The first image controls facial identity, hair, wardrobe and accessories. "
                            "The second image controls body shape wherever visible, overriding the first. "
                            "Do not copy the mannequin surface or blank head." if selection["source"]=="mannequin"
                            else " The first image controls identity and proportions.")
            if group!="fitted_body" and "fitted_body" in self.groups:
                description += " The last image is the dressed turnaround for continuity."
        if instructions:
            if group == "mannequin":
                views = views.replace("to the input outline.", "to the requested design, following the input only for unchanged areas.")
            else:
                description += " Apply these requested proportion changes even when the first image differs. "
                description += " ".join(text.strip().rstrip(".")+"." for text in instructions)
        prompt = (f'Using the character in the reference image as the exact identity reference, create a '
                  f'{style} 3D character reference sheet for "{s["name"]}." '
                  f'{description} Show {views} Identical anatomy, clothing and features in every view. '
                  f'{STYLE} {limits} No added text.')
        return dict(info, prompt=prompt, request=stamp([self.key(group), prompt, len(self.events)])[:16])

    def add(self, group, image, supplied=False, boxes=None, unreliable=(), request=None):
        require(group == self.pending(), "Complete the next group in order. Use revise to change an existing sheet.")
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
        contact(folder, views, same_scale=group in ("body", "measurement","angles","upper","mannequin"))
        files = {p.name: digest(p) for p in folder.glob("*.png")}
        ident = stamp([self.key(group), folder.name, files])[:16]
        item = dict(group=group, key=self.key(group), id=ident, dir=folder.relative_to(self.root).as_posix(),
                    references=req.get("references",[]),directions=req.get("directions",[]),
                    adjustments=(self.current(group) or {}).get("adjustments",[]),
                    supplied=supplied, files=files, views=views, reference=req["reference"],
                    prompt=None if supplied else req["prompt"], retried=req["state"] == "retry")
        return self.log(item, "inspect" if group == "mannequin" else "ready")

    def inspect(self, group, token, miss="", blocked=False):
        entry = self.current(group)
        require(entry and entry.get("id") == token and entry["state"] in ("ready", "inspect"), "Wrong revision")
        if blocked:
            require(miss, "Log the content problem")
            return self.log(entry, "blocked", note=miss)
        if miss and not entry["supplied"] and not entry["retried"]:
            return self.log(entry, "retry", note=miss)
        if miss:
            require(any(v["reference_only"] for v in entry["views"].values()),
                    "Mark unreliable views on import or block this draft and request changes.")
        return self.log(entry, "proportions" if group == "mannequin" else "ready", note=miss)

    def approve(self, revision, source, choose=None):
        """Record the director's explicit choice, including a previous same-body draft."""
        latest = self.current("mannequin")
        require(self.pending() == "mannequin" and latest and latest.get("id") == revision
                and latest["state"] == "proportions", "Review the current mannequin revision first")
        require(source in ("body","mannequin"), "Choose body or mannequin for proportions")
        entry = next((e for e in reversed(self.events) if e.get("id")== (choose or revision)
                      and e.get("key")==latest["key"]),None)
        require(entry and entry["state"] in ("proportions","retry","approved"),
                "Choose an inspected draft of the same turnaround")
        for name,sha in entry["files"].items():
            require(digest(self.root/entry["dir"]/name)==sha, "Changed mannequin draft")
        if source == "mannequin":
            mannequin_boxes(entry)
        return self.log(entry,"approved",source=source,reviewed=revision)

    def review_previous(self, revision):
        """A failed correction can leave an earlier inspected design available for review."""
        latest = self.current("mannequin")
        require(latest and latest["state"] in ("refused","blocked") and self.pending()=="mannequin",
                "Only recover inspected views after a failed correction")
        entry = next((e for e in reversed(self.events) if e.get("id")==revision and
                      e["group"]=="mannequin" and e["key"]==latest["key"]), None)
        require(entry and entry["state"]=="retry", "Select an earlier inspected draft awaiting correction")
        for name,sha in entry["files"].items():
            require(digest(self.root/entry["dir"]/name)==sha, "Changed mannequin draft")
        for box in mannequin_boxes(entry):
            require(any(v["box"]==box and not v["reference_only"] for v in entry["views"].values()),
                    "Cannot recover an unreliable measurement view")
        return self.log(entry, "proportions", correction_failed=True)

    def revise(self, group, note):
        require(group in self.groups and note.strip(), "Specify group and director change request")
        require((self.current(group) or {}).get("state") != "refused",
                "Tell the director. Change the brief to a safe alternative before continuing.")
        require(group == self.pending() or (self.current(group) or {}).get("state") in ("ready", "approved", "review", "inspect"),
                "Revise the pending or an existing group")
        adjustments = (self.current(group) or {}).get("adjustments",[])
        if group == "mannequin":
            adjustments = [*adjustments,note]
        return self.log(dict(group=group,key=self.key(group),adjustments=adjustments),"revise",note=note)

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
        return self.log(dict(group=group, key=self.key(group), prompt=req["prompt"],
                             adjustments=(self.current(group) or {}).get("adjustments",[])), state, note=miss)

    def body_input(self):
        """Return the calibrated source views, also usable before the mannequin decision."""
        group = "measurement" if "measurement" in self.groups and "mannequin" not in self.groups else "body"
        body = self.current(group)
        require(body and body.get("views"), "A complete body turnaround is required")
        usable = {k: v["box"] for k, v in body["views"].items() if not v["reference_only"]}
        side = usable.get("left_profile") or usable.get("right_profile")
        require("front" in usable and side, "Fit needs reliable body front and left_profile or right_profile")
        boxes = [usable["front"], side]
        if "back" in usable:
            boxes.append(usable["back"])
        require(len({(b[1], b[3]) for b in boxes}) == 1, "Body views must share the same top and bottom")
        return dict(body_sheet=str(self.root/body["dir"]/"sheet.png"),body_panels=len(boxes),
                    body_profile="left" if "left_profile" in usable else "right",body_boxes=boxes)

    def mannequin_input(self, entry):
        return dict(mannequin_source=entry["id"],body_panels=3,
                    body_sheet=str(self.root/entry["dir"]/"sheet.png"),
                    body_boxes=mannequin_boxes(entry),body_profile="left")

    def bind(self, inp):
        """Bind the selected, original-resolution views to the measurement pipeline."""
        pending = self.pending()
        require(not pending, f"Reference package incomplete for {pending}. Run reference_package.py BRIEF next.")
        require(not any(inp.get(k) for k in ("body_sheet", "body_photo", "body_side")),
                "Use reference_package alone for the body")
        inp.update(self.body_input())
        if "head" in self.groups:
            head = self.latest("head")
            require(not inp.get("face_sheet"), "Use the selected head or omit head from the brief")
            inp["face_sheet"] = str(self.root/head["dir"]/"sheet.png")
            for key, name in (("face_box", "front"), ("profile_box", "left_profile")):
                if key == "profile_box" and key not in inp:
                    continue
                if key=="profile_box" and inp.get("face_profile")=="right":
                    name = "right_profile"
                view = head["views"].get(name)
                require(view and not view["reference_only"], f"Fit needs a reliable head {name}")
                l, t, r, b = view["box"]
                x, y, right, bottom = inp.setdefault(key, view["box"])
                require(l <= x < right <= r and t <= y < bottom <= b, f"{key} outside approved {name}")
        # Auxiliary design boards do not alter the measured character.
        ids = [(k, self.latest(k)["id"]) for k in self.groups
               if "mannequin" not in self.groups or k in ("body","mannequin","head")]
        if "mannequin" in self.groups:
            decision = self.current("mannequin")
            ids.append(("proportions",decision["source"]))
            if decision["source"] == "mannequin":
                inp["original_body"] = {k:inp[k] for k in ("body_sheet","body_boxes","body_profile","body_panels")}
                inp["original_body"]["body_guides"] = inp.pop("body_guides",{})
                inp.update(self.mannequin_input(decision),body_guides=inp.get("mannequin_guides",{}))
        return stamp(ids)


def mannequin_boxes(entry):
    views = entry["views"]
    profile = next((k for k in ("left_profile","90_degree_profile_facing_image_left",
                                "left_profile_facing_image_left") if k in views),None)
    require(profile and "front" in views and "back" in views,
            "Mannequin measurement needs front, left profile and back")
    boxes = [views[k]["box"] for k in ("front",profile,"back")]
    require(len({(b[1],b[3]) for b in boxes})==1,"Align all mannequin views on a common floor")
    return boxes


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spec")
    commands = cli.add_subparsers(dest="op", required=True)
    commands.add_parser("next")
    commands.add_parser("review-previous",help="Show an inspected mannequin after a failed correction").add_argument("revision")
    approval = commands.add_parser("approve",help="Record the director's mannequin proportion choice")
    approval.add_argument("revision")
    approval.add_argument("--source", choices=["mannequin","body"],required=True)
    approval.add_argument("--choose",help="Select a previous inspected mannequin from this turnaround")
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
    for action in ("revise", "refused"):
        cmd = commands.add_parser(action)
        cmd.add_argument("group")
        cmd.add_argument("note")
    a = cli.parse_args()
    try:
        p = Package(a.spec)
        if a.op == "approve":
            p.approve(a.revision,a.source,a.choose)
        elif a.op == "review-previous":
            p.review_previous(a.revision)
        elif a.op == "add":
            boxes = json.loads(a.boxes.read_text(encoding="utf-8")) if a.boxes else None
            p.add(a.group, a.image, a.supplied, boxes, a.reference_only, a.request)
        elif a.op == "reject":
            p.reject(a.group, a.request, a.miss, a.blocked)
        elif a.op == "inspect":
            p.inspect(a.group, a.revision, a.miss, a.blocked)
        elif a.op in ("refused", "revise"):
            getattr(p, a.op)(a.group, a.note)
        print(json.dumps(p.request(), indent=2))
    except (KeyError, OSError, ValueError, TypeError, cv2.error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
