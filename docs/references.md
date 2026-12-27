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

The [example](../references.example.json) starts with a full-body turnaround, a matte mannequin and a dressed turnaround. Optional groups cover quarter turns, upper body, head, features, hands and feet, clothing and props, hair and PBR materials. Omit irrelevant groups. Existing briefs without a mannequin and direct image inputs retain their original workflow.

## Choose the body proportions

Ask whether the director wants to keep the silhouette or change it. Offer specific controls for chest fullness, width and projection, waist, hip width, seat projection, thighs, shoulder breadth and muscle distribution. Accept "keep as shown". Use a band, cup and sizing system together only as a design cue. Prefer measured spans with units or a visual description. A size label alone does not define 3D geometry.

Record any requested differences separately from the original description. For example, add this object to the brief.

```json
{
  "proportions": {
    "Shoulders": "Increase total width by 2 cm",
    "Seat": "More rear projection, keep the original hip width",
    "Musculature": "More definition in shoulders and upper arms, preserve the thighs"
  }
}
```

The body sheet remains the identity reference. The next group is a continuous gray mannequin, with front, front three-quarter, profile, rear three-quarter and back views. After inspecting the sheet, review the actual estimates at the same physical heights. The form may differ from the request. Image generation approximates directions, including requests in centimeters. For a known constraint use the [measurement controls](turnaround.md) and check the result.

```powershell
python reference_package.py local/hero.brief.json inspect mannequin REVISION
python mannequin_review.py local/hero.brief.json --height-cm 165 --config config.json
```

The config is optional. Use `input.body_guides` for the original and `input.mannequin_guides` for the form. The latter uses the same schema with coordinates in the new front crop. The comparison places `proportions.png` and `proportions.json` beside the mannequin. Width is the mean of usable front and rear spans. Depth is a profile span. The generated angles are approximate and are used for visual checks. Inspect shadows, arms, crown and soles before trusting the numbers.

Show the director the form and the comparison at the **proportions** checkpoint. Wait for their decision. Record only the requested choice.

* For the mannequin, run `python reference_package.py local/hero.brief.json approve REVISION --source mannequin`. Add `--choose EARLIER_REVISION` if the director explicitly selects an earlier inspected form from this same turnaround. This choice authorizes the three canonical views as design targets, including when the original crops were reference-only. Neither angled view supplies a calibrated dimension.
* For the original, use `--source body` instead.
* For changes, run `python reference_package.py local/hero.brief.json revise mannequin "specific changes"`. Generate and inspect the new sheet, then review the differences again. A new selection invalidates dependent boards. The original body is retained.

The fitted body group combines the original identity with the chosen shape. Later sheets inherit the same decision plus the dressed turnaround. Optional `production` overrides for `art_style`, `description` and `limits` allow a separate dressed-character brief when the initial brief described a mannequin. Inspect generated images for drift. The fit uses the chosen measurement sheet directly.

## Generate or supply one sheet

`next` reports the first incomplete step. Start with the body. When generating, attach the exact files in `references` in order to the Codex image tool with the returned prompt, including the unchanged style line. Every later group uses the **current full-body sheet**. A request token identifies the current prompt. A revision ID identifies the actual image and crops. Replace capitalized placeholders below with values from the tool. Choose one import command.

```powershell
python reference_package.py local/hero.brief.json add body local/body.png --supplied
python reference_package.py local/hero.brief.json add body IMAGE --request TOKEN
```

The splitter looks for clear rows and columns on a plain or transparent background. For touching panels, measure the bounds in the original and pass `--boxes local/boxes.json`. Use one rectangle per view in row order, each with left, top, exclusive right and exclusive bottom. For example, a 1200 × 600 sheet split at columns 400 and 800 uses `[[0,0,400,600],[400,0,800,600],[800,0,1200,600]]`. Add `--reference-only back right_profile` for unreliable views. There is no resampling of the stored crops.

## Inspect, revise and continue

Open the full image, each view and `contact.png` from the returned directory. Check identity, proportions, handedness, pose, completeness, framing, exclusions and limits. Look for repeated profiles, mirror errors, clipped hair and missing fingers. The contact sheet labels are for review only. Inspection records quality issues without asking for a separate decision.

```powershell
python reference_package.py local/hero.brief.json inspect body REVISION
```

* If a generated sheet misses a requirement, add `--miss "The right profile repeats the left. Show the opposite side."` to the inspection. Use the returned correction prompt for one retry. If a view is missing and no split is possible, use `reject body TOKEN "Missing back view"` instead. A second miss must be logged and marked reference-only at import or blocked. Supplied sheets go straight to review or changes.
* For a serious content problem use `--blocked` with the miss. For a generation refusal run `refused body "Reason"`, tell the director and stop. Never repeat the refused request. A new, safe brief or input is required.
* Continue automatically after inspection except for the mannequin decision. Keep corrections in the revision history, for example with `python reference_package.py local/hero.brief.json revise body "Straighten the camera"`.

Rerun `next` to resume after a pause. Each draft lives under `local/hero.brief.references/GROUP/vNNNN/`, with `sheet.png`, `contact.png` and files like `hero_body_01_front.png` or `hero_body_03_back_REFERENCE_ONLY.png`. History records corrections, decisions and file hashes. Work from one session at a time. Preserve old files. A changed concept or shared brief invalidates affected references. A new body revision also invalidates dependent sheets.

## Fit current views

In a private copy of [turnaround.example.json](../turnaround.example.json), replace the input object with the following example. Paths are relative to the config file. Use the director's height and review the guides.

```json
{
  "reference_package": "local/hero.brief.json",
  "height_cm": 170,
  "body_guides": {}
}
```

The fitter checks the entire selected package and its hashes. It reads the original pixels in the current rectangles. Body fitting requires reliable `front` and `left_profile` or `right_profile` views with identical top and bottom rows and a common physical scale. A reliable `back` contributes a second width estimate. Coordinates for body guides are relative to the front crop. For a head group, the default is the current front. Optional `face_box` and `profile_box` must stay inside the corresponding current front and left profile in the original head sheet. See [profile calibration](turnaround.md). Without a head group, supply a separate head source for conform.

Run `python run.py config.json` with `conform.surface_fit` and `snapshot.studio` enabled. Add `--to conform` to keep the run local. Ask for approval once on the combined studio comparison. A changed package requires a fresh successful conform before starting downstream stages. Legacy configs without a package still accept standalone files. Keep private images, specs, output and review history out of Git.
