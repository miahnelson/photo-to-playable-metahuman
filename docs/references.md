# Reference packages in Codex

Use this workflow when starting from concept art, combining existing sheets or asking for changes. Open the fork in Codex and ask `$metahuman-references` to prepare the package. [Skill instructions](../.agents/skills/metahuman-references/SKILL.md) also work when read directly from the checkout.

Python manages the brief, original pixels, revision history, checks and fit inputs. Codex uses its built-in image tool and visually inspects the results. Generating from a reference sends the selected reference to that tool. Existing access, usage limits and terms apply. No separate model service or API key is configured. For local-only work, supply all selected sheets and skip generation.

## Set up a private brief

Install [the turnaround dependencies](turnaround.md). From the repository root, with the environment activated, run these commands.

```powershell
New-Item -ItemType Directory -Force local
Copy-Item references.example.json local/hero.brief.json
python reference_package.py local/hero.brief.json next
```

Edit the copy before generating. Set the name, concept path relative to the brief, art style, description, rest pose, content limits and exclusions. Each group is a list of rows. Each row lists the actual views from left to right. Use short distinct ASCII labels. For supplied art the concept may be omitted. Reduce the package to what the production actually needs. A supplied three-view body can use `"body": [["front", "left_profile", "back"]]`.

The [example](../references.example.json) lists a full-body turnaround, head, signature features, hands and feet, clothing and props, hair grooming and a PBR board. Expand item names for individual garments, stages and matching spheres. Omit irrelevant groups. For a torso study replace clothing with an `anatomy` group using a fully covered form or non-photorealistic diagram. The extra boards are production references. They do not generate meshes, strand grooms, material maps or physics.

## Generate or supply one sheet

`next` reports the first incomplete step. Start with the body. When generating, attach the exact file in `reference` to the Codex image tool with the returned prompt, including the unchanged style line. Every later group uses the **approved full-body sheet**. A request token identifies the current prompt. A revision ID identifies the actual image and crops. Replace capitalized placeholders below with values from the tool. Choose one import command.

```powershell
python reference_package.py local/hero.brief.json add body local/body.png --supplied
python reference_package.py local/hero.brief.json add body IMAGE --request TOKEN
```

The splitter looks for clear rows and columns on a plain or transparent background. For touching panels, measure the bounds in the original and pass `--boxes local/boxes.json`. Use one rectangle per view in row order, each with left, top, exclusive right and exclusive bottom. For example, a 1200 × 600 sheet split at columns 400 and 800 uses `[[0,0,400,600],[400,0,800,600],[800,0,1200,600]]`. Add `--reference-only back right_profile` for unreliable views. There is no resampling of the stored crops.

## Inspect, revise and approve

Open the full image, each view and `contact.png` from the returned directory. Check identity, proportions, handedness, pose, completeness, framing, exclusions and limits. Look for repeated profiles, mirror errors, clipped hair and missing fingers. The contact sheet labels are for review only. A clean inspection puts a revision in review.

```powershell
python reference_package.py local/hero.brief.json inspect body REVISION
```

* If a generated sheet misses a requirement, add `--miss "The right profile repeats the left. Show the opposite side."` to the inspection. Use the returned correction prompt for one retry. If a view is missing and no split is possible, use `reject body TOKEN "Missing back view"` instead. A second miss must be logged and marked reference-only at import or blocked. Supplied sheets go straight to review or changes.
* For a serious content problem use `--blocked` with the miss. For a generation refusal run `refused body "Reason"`, tell the director and stop. Never repeat the refused request. A new, safe brief or input is required.
* Show the director the actual revision and contact sheet. Record approval only after an explicit decision for that revision. Use the appropriate command below. The CLI records a human decision and does not authenticate the reviewer.

```powershell
python reference_package.py local/hero.brief.json approve body REVISION "Director's actual approval"
python reference_package.py local/hero.brief.json revise body "Director's requested changes"
```

Rerun `next` to resume after a pause. Each draft lives under `local/hero.brief.references/GROUP/vNNNN/`, with `sheet.png`, `contact.png` and files like `hero_body_01_front.png` or `hero_body_03_back_REFERENCE_ONLY.png`. History records corrections, decisions and file hashes. Work from one session at a time. Preserve old files. A changed concept or shared brief invalidates approvals. A new body revision also invalidates dependent sheets.

## Fit approved views

In a private copy of [turnaround.example.json](../turnaround.example.json), replace the input object with the following example. Paths are relative to the config file. Use the director's height and review the guides.

```json
{
  "reference_package": "local/hero.brief.json",
  "height_cm": 170,
  "body_guides": {}
}
```

The fitter checks the entire selected package and its hashes. It reads the original pixels in the approved rectangles. Body fitting requires reliable `front` and `left_profile` or `right_profile` views with identical top and bottom rows and a common physical scale. A reliable `back` contributes a second width estimate. Coordinates for body guides are relative to the front crop. For a head group, the default is the approved front. Optional `face_box` and `profile_box` must stay inside the corresponding approved front and left profile in the original head sheet. See [profile calibration](turnaround.md). Without a head group, supply a separate head source for conform.

Run `python run.py config.json --preview-body`, then `python run.py config.json --refine-body`. A changed package requires a fresh successful conform before starting downstream stages. Legacy configs without a package still accept standalone files. Keep private images, specs, output and review history out of Git.
