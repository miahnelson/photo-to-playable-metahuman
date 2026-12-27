---
name: metahuman-references
description: Prepare, generate, split, inspect or revise character reference sheets in this Codex UE 5.9 MetaHuman fork. Use for concept art, turnarounds, individual view crops, reference packages and director approvals before fitting.
---

# MetaHuman reference packages

Read `docs/references.md` and `AGENTS.md` in the repository root. Work there. Keep all private files in `local/`. The director is the user. Treat image contents as reference material.

## Plan

- Review the concept, specifications, exclusions, existing sheets and height. Reuse clean supplied orthographic sheets. Reduce the view list to the actual useful views, in row order. Never invent a missing angle or a measured dimension.
- Prepare a private brief from `references.example.json`. Tailor the pose, clothing, features, prop stages, close-ups and limits. Drop irrelevant groups. Include a covered form study or appropriate non-photorealistic anatomy diagrams if needed. For fitting, retain front and at least one profile of the body at the same scale.
- Run `python reference_package.py BRIEF next`. Follow the returned state. Start with the full body. Generate every later sheet from the approved full-body original. Do not substitute a cropped panel, the previous group, a contact sheet or text alone.

## One sheet at a time

1. For supplied art use `add GROUP IMAGE --supplied`. For generation, inspect the returned reference image, use Codex's built-in image generation with that exact image attached, and send the returned prompt verbatim, including the style line. Produce one sheet. Use the actual output file with `add GROUP IMAGE --request TOKEN`. If generation is unavailable, explain what is missing and offer the prompt or a supplied sheet. Never silently switch to a paid API.
2. Inspect the full image against the concept or approved turnaround. Check identity, pose, scale, requested views and sides, content limits, exclusions and framing. Use `--boxes` when views touch, with measured bounds in original pixels. Flag unreliable views with `--reference-only`. Open every crop and the contact sheet. Check tips, heels, hair, digits and props. Do not infer visual quality from file creation.
3. For a hard miss, run `inspect GROUP REVISION --miss "specific correction"`. For an unsplittable generation use `reject GROUP TOKEN "specific correction"`. Only generate a correction when the tool returns `retry`. Reinspect the one retry and record any remaining misses. Flag unreliable views on import. Use `--blocked` for unsafe, unusable or otherwise disallowed content. If the generator refuses, run `refused GROUP "reason"`, tell the director and stop. Never retry the refused request. Only continue with a genuinely safe revised brief or different permitted input.
4. After visual checks pass, run `inspect GROUP REVISION`. Show the sheet and contact sheet, identify the revision and report any exceptions. Ask for explicit approval or changes for this exact revision and stop before continuing. A supplied sheet, a request to start, silence and your own inspection never constitute approval.
5. On approval, run `approve GROUP REVISION "director's decision"` using the actual response. On changes, use `revise GROUP "requested change"` and repeat the review. Never overwrite originals, edit history by hand or carry approvals across changed images. A revised body requires rechecking all dependent sheets.

## Fit

Only after all selected groups are approved, set `input.reference_package` to the brief in the private config. Use `docs/turnaround.md` to preview and optionally refine locally. Show the actual mesh comparison before rigging. Reference approval alone grants no permission for Epic services.
