"""Inspect UE 5.9 wardrobe options, sample reference colors and export a new config."""
import argparse
import base64
from copy import deepcopy
from html import escape
import json
from pathlib import Path
import re

import cv2
import numpy as np

from reference_package import Package, digest, require, stamp
from reference_views import read
from scripts.ue.mhp_color import hair_params
from scripts.ue.mhp_common import NAME_RE


FOLDERS = dict(hair="Hair", eyebrows="Eyebrows", eyelashes="Eyelashes", beard="Beards",
               mustache="Mustaches", peachfuzz="Peachfuzz")
# ue_build.py uses these only if the entire grooms block is absent.
DEFAULTS = dict(hair="WI_Hair_M_BobBangs", eyebrows="WI_Eyebrows_M_SlightArch",
                eyelashes="WI_Eyelashes_L_ThickCurl")
PARAMS = dict(hair="hair_params", eyebrows="brow_params")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inventory(editor):
    """List only names the UE builder can load from the configured Core Data folders."""
    engine = editor.parent.parent.parent
    version = load(engine/"Build"/"Build.version")
    require((version["MajorVersion"], version["MinorVersion"]) == (5, 9), "Expected UE 5.9")
    optional = engine/"Plugins"/"MetaHuman"/"MetaHumanCharacter"/"Content"/"Optional"
    folders = {slot: optional/"Grooms"/"Bindings"/folder for slot, folder in FOLDERS.items()}
    folders["outfits"] = optional/"Clothing"
    items = {key: sorted(p.stem for p in folder.glob("WI_*.uasset") if p.is_file() and p.stat().st_size)
             for key, folder in folders.items()}
    require(any(items.values()), "No Core Data wardrobe items under " + str(optional))
    return items


def terms(label):
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", label)
    return set(re.findall("[a-z0-9]+", words.lower()))


def candidates(names, query):
    """Rank name overlap only. Report absent terms, especially for partial matches."""
    wanted = terms(query)
    require(wanted, "Use a descriptive query")
    matches = []
    for item in names:
        words = terms(item) - {"wi", "hair", "eyebrows", "eyelashes", "beard", "mustache", "peachfuzz"}
        for short, long in (("s", "short"), ("m", "medium"), ("l", "long")):
            if short in words:
                words.remove(short)
                words.add(long)
        if words & wanted:
            hits = words & wanted
            style = hits - {"short", "medium", "long"}
            rank = (-len(style), -len(hits), len(words-wanted), item)
            matches.append((rank, dict(item=item, missing=sorted(wanted-words))))
    ranked = sorted(matches)
    if any(rank[0] < 0 for rank, _ in ranked):
        ranked = [pair for pair in ranked if pair[0][0] < 0]
    return [match for _, match in ranked[:3]]


def sample_path(config, base, package, source):
    if package:
        group, _, name = source.partition(":")
        require(group in package.groups, "Use a matching group:view for managed references")
        entry = package.latest(group)
        view = entry["views"].get(name)
        require(view and not view["reference_only"], f"Missing or unreliable view {source}")
        return package.root/entry["dir"]/view["file"]
    require(source in ("face_sheet", "body_sheet", "portrait", "body_photo", "body_side") and
            config["input"].get(source), f"Unknown input source {source}")
    return base/config["input"][source]


def swatch(path, box):
    """Keep white pixels and discard transparent ones. Measure only the requested patch."""
    image = read(path)
    require(isinstance(box, list) and len(box) == 4 and all(type(x) is int for x in box),
            "Use four integer box coordinates")
    l, t, r, b = box
    require(0 <= l < r <= image.shape[1] and 0 <= t < b <= image.shape[0], f"Box outside {path.name}")
    region = image[t:b, l:r]
    pixels = region[:, :, 2::-1].reshape(-1, 3)
    total = len(pixels)
    if region.shape[2] == 4:
        pixels = pixels[region[:, :, 3].ravel() >= 250]
    require(len(pixels) >= 25 and len(pixels)*2 >= total, "Need at least 25 opaque pixels and 50% coverage")
    low, median, high = np.percentile(pixels, [10, 50, 90], axis=0)
    rgb = np.rint(median).astype(int).tolist()
    srgb = np.array(rgb)/255.
    linear = np.where(srgb <= .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)
    scale = min(1., 150/max(region.shape[:2]))
    size = tuple(max(1, round(v*scale)) for v in region.shape[1::-1])
    thumb = cv2.resize(region, size, interpolation=cv2.INTER_AREA)
    sample = dict(box=box, srgb=rgb, hex="#%02X%02X%02X" % tuple(rgb), linear_rgb=linear.round(5).tolist(),
                  opaque=len(pixels), total=total, spread=round(float(max(high-low)), 1))
    return sample, base64.b64encode(cv2.imencode(".png", thumb)[1]).decode("ascii")


def propose(config_path, plan):
    cfg, base = load(config_path), config_path.parent
    items = inventory(base/cfg["paths"]["ue_editor"])
    require(NAME_RE.fullmatch(cfg["name"]), "Use a valid character name")
    folder = base/cfg["paths"]["work_dir"]/cfg["name"]/"appearance"
    package = None
    if cfg["input"].get("reference_package"):
        package = Package(base/cfg["input"]["reference_package"])
        require(package.pending() is None, "Reference package incomplete")
    require(isinstance(plan, dict) and set(plan) <= {"query", "select", "samples"} and
            all(isinstance(entries, dict) for entries in plan.values()),
            "Use query, select and samples objects in the plan")
    new = deepcopy(cfg)
    search, warnings, samples, sources, thumbnails = {}, [], {}, {}, {}
    for slot, query in plan.get("query", {}).items():
        require(slot in items, f"Unknown slot {slot}")
        matches = candidates(items[slot], query)
        current = cfg.get("outfits", []) if slot == "outfits" else cfg.get("grooms", DEFAULTS).get(slot)
        search[slot] = dict(query=query, current=current, installed_count=len(items[slot]), matches=matches)
        if not matches or matches[0]["missing"]:
            warnings.append(f"No complete stock name match for {slot} ({query})")
    for slot, name in plan.get("select", {}).items():
        require(name in items.get(slot, ()), f"Missing stock item in {slot}: {name}")
        if slot == "outfits":
            new["outfits"] = [name]
        else:
            new.setdefault("grooms", DEFAULTS.copy())[slot] = name
    targets = set()
    for label, data in plan.get("samples", {}).items():
        require(isinstance(data, dict) and set(data) <= {"source", "box", "target"} and
                isinstance(data.get("source"), str), "Use source, box and optional target")
        source = data["source"]
        path = sample_path(cfg, base, package, source)
        sources[source] = digest(path)
        sample, thumbnails[label] = swatch(path, data["box"])
        samples[label] = dict(sample, source=source, target=data.get("target"))
        target = data.get("target")
        if sample["spread"] > 80:
            warnings.append(f"{label} has mixed colors or lighting. Choose a smaller uniform patch.")
        if target is None:
            continue
        require(target in PARAMS and target not in targets, "Use at most one hair and one eyebrows target")
        targets.add(target)
        red, green, blue = sample["srgb"]
        if sample["spread"] > 80 or max(green, blue) > red+15:
            warnings.append(f"Skipped {label} as a natural hair shader estimate")
            continue
        groom = new.get("grooms", DEFAULTS).get(target)
        require(groom in items[target], f"Select an installed {target} groom for color application")
        new.setdefault("look", {})[PARAMS[target]] = hair_params(sample["srgb"])
    diff = {k: dict(before=cfg.get(k), after=new[k]) for k in ("grooms", "outfits", "look")
            if new.get(k) != cfg.get(k)}
    if diff:
        require(not (cfg.get("conform") or {}).get("from_character"), "Preserve the existing character's look")
        require(not (cfg.get("hair") or {}).get("abc") or set(diff) == {"outfits"},
                "Keep the custom groom workflow for this character")
    if "outfits" in diff and cfg.get("outfits"):
        warnings.append("The selected outfit replaces the entire existing outfit list")
    report = dict(name=cfg["name"], search=search, samples=samples, changes=diff, warnings=warnings,
                  inputs=stamp([cfg, plan, sources, items, package.events if package else None]))
    report["revision"] = stamp(report)[:16]
    return folder/report["revision"], report, thumbnails, new


def review_html(report, thumbnails):
    cards = []
    for name, s in report["samples"].items():
        cards.append(f"""<article><strong>{escape(name)}</strong>
<div><img alt="Selected pixels" src="data:image/png;base64,{thumbnails[name]}">
<span style="background:{s['hex']}"></span></div>
<b>{s['hex']}</b> · {s['opaque']} opaque pixels<br>
{escape(s['source'])} {s['box']}<br>Linear RGB {s['linear_rgb']}</article>""")
    def pretty(section):
        return escape(json.dumps(report[section], indent=2, ensure_ascii=False))
    issues = "".join(f"<li>{escape(w)}</li>" for w in report["warnings"])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Appearance review</title>
<style>
body{{margin:4vh auto;padding:0 4vw;max-width:900px;background:#151c24;color:#e8f0f4;font:16px/1.5 system-ui}}
section{{display:flex;gap:1em;flex-wrap:wrap}}article,pre{{padding:1em;background:#222e3b;border-radius:6px}}
pre{{overflow:auto}}li{{color:#ffce8f}}b{{color:#87ecd6}}div{{display:flex;margin:12px 0}}
img,span{{width:130px;height:95px;object-fit:contain;background:#373c42}}
</style><h1>{escape(report['name'])} · Appearance review</h1>
<p>Revision {report['revision']}. The original config is unchanged.</p><ul>{issues}</ul>
<h2>Samples</h2><p>Image lighting affects these colors. The patches show observed color only.</p>
<section>{''.join(cards)}</section>
<h2>Stock wardrobe</h2><p>Search results compare installed names. Check the style visually in Creator.</p>
<pre>{pretty("search")}</pre>
<h2>Proposed config changes</h2><p>Only the changes below would be exported.</p>
<pre>{pretty("changes")}</pre></html>
"""


def process(config_path, plan, revision=None, output=None):
    folder, report, thumbs, new = propose(config_path, plan)
    files = {folder/"review.json": json.dumps(report, indent=2), folder/"index.html": review_html(report, thumbs)}
    if revision is None:
        folder.mkdir(parents=True, exist_ok=True)
        for path, content in files.items():
            if path.exists():
                require(path.read_text(encoding="utf-8") == content, "Review file changed. Restore it first.")
            else:
                with path.open("x", encoding="utf-8") as f:
                    f.write(content)
        if output is None:
            return folder/"index.html"
    else:
        require(revision == report["revision"], "Inputs changed or incorrect revision. Review the current proposal.")
        require(all(p.is_file() and p.read_text(encoding="utf-8") == content for p, content in files.items()),
                "The review files are missing or altered. Review this revision first.")
    require(report["changes"], "No changes to export")
    require(output.parent.resolve() == config_path.parent.resolve() and output.suffix.lower() == ".json",
            "Write a new .json next to the original config to preserve relative paths")
    with output.open("x", encoding="utf-8") as f:
        json.dump(new, f, indent=2)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("catalog")
    commands.add_parser("review").add_argument("plan", type=Path)
    export = commands.add_parser("export")
    export.add_argument("plan", type=Path)
    export.add_argument("revision", nargs="?", help="Optionally require this exact prior review and its files")
    export.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "catalog":
            print(json.dumps(inventory(args.config.parent/load(args.config)["paths"]["ue_editor"]), indent=2))
        elif args.command == "review":
            print(process(args.config, load(args.plan)).resolve())
        else:
            print(process(args.config, load(args.plan), args.revision, args.output).resolve())
    except (ValueError, TypeError, KeyError, OSError, cv2.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
