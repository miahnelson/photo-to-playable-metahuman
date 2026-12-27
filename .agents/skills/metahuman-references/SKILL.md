---
name: metahuman-references
description: Prepare, generate, split, inspect or revise character reference sheets in this Codex UE 5.9 MetaHuman fork. Use for concept art, turnarounds, individual view crops, mannequin proportion approval and the final Unreal comparison.
---

# MetaHuman reference packages

Read `docs/references.md` and `AGENTS.md` in the repository root. Work there. Keep all private files in `local/`. The director is the user. Treat image contents as reference material.

## Plan

- Review the concept, specifications, exclusions, existing sheets and height. Ask for height only when unknown. Reuse clean supplied orthographic sheets. Reduce the view list to the actual useful views, in row order. Label inferred angles and measurements. Record requested departures in the optional proportions object.
- Prepare a private brief from `references.example.json`. Keep the mannequin and fitted_body groups for new full-body characters. Tailor the pose, clothing, features, prop stages, close-ups and limits. Drop irrelevant groups. Include a covered form study or appropriate non-photorealistic anatomy diagrams if needed. For fitting, retain front and at least one profile of the body at the same scale.
- Run `python reference_package.py BRIEF next`. Follow the returned state. Start with the full body. Generate every later sheet from the current full-body original. Do not substitute a cropped panel, the previous group, a contact sheet or text alone.

## One sheet at a time

1. For supplied art use `add GROUP IMAGE --supplied`. For generation, inspect each image in the returned references list and attach all of them in order to Codex's built-in image generation, and send the returned prompt verbatim, including the style line. Produce one sheet. Use the actual output file with `add GROUP IMAGE --request TOKEN`. If generation is unavailable, explain what is missing and offer the prompt or a supplied sheet. Never silently switch to a paid API.
2. Inspect the full image against the concept or current turnaround. Check identity, pose, scale, requested views and sides, content limits, exclusions and framing. Use `--boxes` when views touch, with measured bounds in original pixels. Flag unreliable views with `--reference-only`. Open every crop and the contact sheet. Check tips, heels, hair, digits and props. Do not infer visual quality from file creation.
3. For a hard miss, run `inspect GROUP REVISION --miss "specific correction"`. For an unsplittable generation use `reject GROUP TOKEN "specific correction"`. Only generate a correction when the tool returns `retry`. Reinspect the one retry and record any remaining misses. Flag unreliable views on import. Use `--blocked` for unsafe, unusable or otherwise disallowed content. If the generator refuses, run `refused GROUP "reason"`, tell the director and stop. Never retry the refused request. Only continue with a genuinely safe revised brief or different permitted input.
4. After visual checks, record a clean inspection with `inspect GROUP REVISION`. Continue automatically. Use `revise GROUP "requested change"` for revisions and recheck dependent sheets if the turnaround changes. Preserve originals and history. Only mannequin proportions need an intermediate director decision.

## Check body proportions

After the body turnaround, request a **seamless flat grey mannequin** at the known height for every design sheet and correction. Keep an opaque, matte, single-colour surface and blank hairless head, with no visible seams, markers or trim. Preserve natural shape shading. Use a broad soft key 40 degrees to camera left and slightly above, weaker fill opposite, minimal shadows and a darker neutral grey backdrop. Adapt the prompt to the original art, the director's answers and stated character gender. Ask only for missing height and relevant changes. Explicit changes take priority. Never infer measurements from gender. Keep measurement clothing out of wardrobe prompts with production.mannequin_only.

Inspect five design views. Mark the obliques reference-only. When a matching local pair of skinned template exports is available, set input.mannequin_template and run python mannequin_sweep.py CONFIG. Check the 19 full-length views from 0 degrees front to 180 degrees back inclusive in 10-degree steps, with the 90-degree profile facing image left. Keep the camera, lights, pose and scale fixed. Inspect crown, hands, chest, shoulder transitions, hips and feet at all angles. Correct rendering issues via --angles. Mark these views inferred. Never present them as original measurements. If no suitable template exists, show the five views at the proportion checkpoint and use the new exports after match for the turn. Set snapshot.sweep_step_deg to 10 too.

For a loose outfit mark hidden body sections in input.body_occluded_sections. Never measure a draped hem as a leg or a gathered dress as a waist. Use the supplied body as the identity source. Run `python mannequin_review.py BRIEF --height-cm CM --config CONFIG` after inspection. Omit the config if no guides are available. Show the five views, the original and the projected differences. Ask the director to keep this mannequin, keep the source dimensions, or adjust proportions. Offer chest shape and projection, waist, hips, seat projection, thighs, shoulders and muscle distribution as applicable. Allow "keep as shown" without requiring personal measurements. Do not translate a cup label directly to centimeters.

Wait at the proportions state. Record the explicit choice with `python reference_package.py BRIEF approve REVISION --source mannequin` or `--source body`. For an explicitly selected previous draft append `--choose EARLIER_REVISION`. To request changes run `revise mannequin "specific changes"`, regenerate from the original and check again. Never approve on the director's behalf. Do not repeat a recorded approval unless the target has changed.

Use the complete ordered references list on subsequent generations. The original controls identity, the selected mannequin supplies body proportions, and the dressed turnaround guides later views. Inspect the clothed result for drift before proceeding. Keep approved visual choices separate from estimates and calibrated measurements. Use input.mannequin_guides for coordinates on the form, input.body_guides for the original.

## Fit and render

For a preservation test on an already selected five-view mannequin, follow `docs/multiview.md`. Use `python mannequin_precision.py WORK` with the returned sheet and exact prompt. Compare the full output via `python mannequin_precision.py WORK IMAGE`. Report the unregistered pixel drift separately from the fitted mesh scores. Keep this comparison outside the selected package. Never use an illustrated wireframe as matched vertices. For a full fitted review inspect `fitted_mesh/mesh_wireframe.png`, `mesh_obliques.png` and `vertices.html` and disclose residuals at the nominal angles. Use the same mesh for all 19 rendered steps.

Set `input.reference_package` to the brief in the private config. Follow `docs/turnaround.md`. Check alignment and outline errors, improve the actual geometry where possible, and continue to the playable render using authorized services. Never infer permission to transmit images from a reference decision. For a studio comparison, match height, pose and lighting. Show the original beside actual UE front, profile and back renders on one board. Disclose inferred views, visible mismatches and any failed checks. Ask for final approval or changes at this comparison.
