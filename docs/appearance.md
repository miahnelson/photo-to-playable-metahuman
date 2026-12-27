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
