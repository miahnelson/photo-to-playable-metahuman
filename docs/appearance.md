# Review wardrobe items and reference colors

Use this optional local step before assembly. It reads the configured UE 5.9 installation and character references without opening Unreal or contacting a service. Install [the turnaround dependencies](turnaround.md). These examples use a private `local/hero.json` config with paths relative to that file. Keep reference images, plans and reports private.

## Inspect the available options

```powershell
python appearance.py local/hero.json catalog
Copy-Item appearance.example.json local/appearance.plan.json
```

The catalog lists the nonempty `WI_*.uasset` files in the same MetaHuman Character Core Data folders as the build script. A file name establishes availability on disk. Actual slot compatibility still needs confirmation in Creator. Install the optional Core Data content if the catalog is missing.

Edit [the example plan](../appearance.example.json) for this character. Each section is optional.

* **Query** compares the words in the specified style against installed names. Slots are `hair`, `eyebrows`, `eyelashes`, `beard`, `mustache`, `peachfuzz` and `outfits`. The top three candidates list any missing words. For example, a low ponytail is a partial match for a high ponytail. Check the actual shape in Creator.
* **Select** requests exact installed IDs, such as `"select": {"hair": "WI_Hair_S_LowPonytail"}`. Search alone leaves all slots unchanged. An explicit `outfits` selection replaces the whole list with one stock item. Preserve custom outfits by omitting that key. Use [the garment workflow](garments.md) when the stock garment differs from the design.
* **Samples** maps descriptive names to image regions. Set the optional `target` to `hair` or `eyebrows` for an estimate of the corresponding stock shader parameters. Only one sample per target is supported. Omit the target for fabric, accessory or other material swatches.

For a complete [managed reference package](references.md), use a reliable `group:view` crop as the source, such as `head:back` or `pbr:brass_sample`. Standalone configs accept `face_sheet`, `body_sheet`, `portrait`, `body_photo` or `body_side`. Select coordinates on the full standalone source or on the individual crop. Each box is in original pixels, ordered left, top, exclusive right, exclusive bottom.

## Export directly

Write a new config next to the original to preserve relative paths. This command also writes the sample report and HTML preview under `work/<name>/appearance/<revision>/`. There is no separate review command required. Export changes only explicitly selected items and sample targets.

```powershell
python appearance.py local/hero.json export local/appearance.plan.json local/hero-look.json
```

The original config stays intact and existing files cannot be replaced. Config copies retain the same character name and Unreal asset paths. **Running the pipeline with the new config can update the existing character.** Choose a separate character name before fitting if both versions must survive.

## Preview without exporting

```powershell
python appearance.py local/hero.json review local/appearance.plan.json
```

Open the printed `index.html` and compare the sample crops to their swatches. Review current selections, missing style details and every proposed config change. The matching `review.json` includes the revision ID. For adjustments, change the private plan and run the review again.

Choose a uniform, evenly lit patch clear of borders, highlights, seams and shadows. At least 25 pixels and half the region must be opaque (alpha at least 250). The sampler takes the median per channel and reports sRGB, hexadecimal and [linear RGB](https://www.w3.org/TR/css-color-4/#predefined-sRGB). Convert to standard 8-bit sRGB before sampling. Lighting influences the result. An image alone cannot establish reflectance, roughness, normal maps or metalness.

A channel spread above 80 levels between the 10th and 90th percentiles flags a mixed patch. These samples and pronounced cool colors skip automatic hair estimates. Accepted targets use the same heuristic as the portrait tracker. A config override takes priority over later automatic estimates. Confirm the result under neutral lighting after assembly.

## Optionally pin a previous review

Include the revision ID from the preview to require an exact match during export.

```powershell
python appearance.py local/hero.json export local/appearance.plan.json REVISION local/hero-reviewed.json
```

Pinned export rechecks the config, plan, sampled references, package history, inventory names and review files. To use a changed proposal, export directly or generate a new preview and supply its ID.

For a character copied with `conform.from_character`, preserve its existing look in Creator. For a custom Alembic groom, use [the custom hair workflow](optional_custom_hair.md). The local review never starts rigging, texture requests or assembly.

## Correct a shadowed skin sample in a playable variant

Check the assembled `likeness/skin.png` and the [face detail preview](face_detail.md) under neutral lighting first. A portrait lit from above or to one side can lead the automatic skin picker to select a shade much darker than the intended base color. The optional `play.skin_gain_rgb` applies a local color adjustment to the head texture and the exposed hands in the [measuring suit](measuring_suit.md).

Merge the desired values into the existing `play` section. This example is a strong correction for a very dark sample. Start closer to `[1, 1, 1]` for smaller changes.

```json
{
  "play": {
    "measuring_suit": true,
    "skin_gain_rgb": [2.8, 3.4, 3.7]
  }
}
```

Each number multiplies the corresponding red, green or blue channel in linear light. Use values greater than zero and at most 8. The example turns an sRGB patch of 115, 72, 54 into approximately 184, 129, 103. Large gains can clip highlights. The adjustment also affects color baked into the face, including lips and brows. It preserves skin texture alpha, suit fabric and the painted collar. Omit the option to retain the original behavior. The earlier `look.skin_scale` is a separate adjustment applied to the sampled portrait before assembly.

For a fully assembled character with `conform.match_silhouette` enabled and a frontal face sheet, rerun matching and rebuild the playable variant without resume.

```powershell
python run.py local/hero.json --from match --to snapshot
```

For a standalone navy suit workflow outside automatic matching, rebake the [face map](face_detail.md) using the same gains as the hands.

```powershell
python face_detail.py work/Hero --suit --skin-gain-rgb 2.8 3.4 3.7
```

Merge both printed fields into the existing `play` section before rebuilding from `playable`. The face PNG contains the corrected RGB values. The hand material applies its own gain to the original body texture. Changing only the hand setting leaves an existing face PNG unchanged. Check the front, both profiles and the wrist seams under the same light. The source head and body textures stay intact.
