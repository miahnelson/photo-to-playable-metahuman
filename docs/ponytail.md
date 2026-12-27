# Generate a high ponytail

The optional local generator creates a single Alembic groom. A base layer covers the scalp beneath swept locks, with finer flyaways along the hairline. A folded strand band wraps the tie, a long wavy tail falls behind the head, and short curls frame the face. The reference style is a design preset. Adjustments use the fitted head geometry. The tool does not reconstruct hair from arbitrary portraits.

Use the [turnaround environment](turnaround.md), Blender 4.2 with Alembic support and a config with an existing assembled MetaHuman. The character needs a stock Hair component with a material. Enable Groom and Alembic Hair Importer in the Unreal project. Keep generated curves, configs and Epic model exports in private folders.

## Make the strands

Export the fitted face skeletal mesh in its bind pose to an uncompressed UE binary glTF containing the `head` joint. Use the original mesh coordinates. The tool reads vertex positions and the joint transform in centimeters.

```powershell
python ponytail.py local/hero.json --glb local/face.glb --output local/hero-pony.json
```

For an initial preview from a completed face sheet conform, omit `--glb`. The generator uses `mh/head_ue.txt` and the earlier `mh/char_head.glb` under the work directory. This approximation can require placement adjustments once Unreal solves the actual head.

* `--length 40` controls the nominal drop in cm, from 25 to 55.
* `--sweep 6.5` sets the lateral drift in cm. Positive values take the tail toward the wearer's right shoulder, on the left of the front view. Use zero to center it or negative values for the opposite shoulder. The range is −11 to 11.
* `--density 1` sets the strand count multiplier. The default produces 44,900 strands. Use 0.1 to 2.
* `--seed 19` selects repeatable lock placement and waves.
* `--body-space` keeps the rig origin and computes the inverse head transform. The default centers strands on the head joint. Use the matching generated config in both cases.

The output config must be a new file next to the input so its paths remain valid. Each invocation gives the groom a distinct `hair.variant` identifier. This isolates provisional imports, simulation-disabled copies and groom Blueprints. The playable output path still follows the character's play settings. Keep only one variant live at that path.

## Inspect placement

Open `projection.png` beside the generated `ponytail.abc`. The three orthographic projections use a subset of strands, a simplified head silhouette and placeholder colors to check positioning. Unreal uses the existing hair material for every strand, including the tie. The band provides shape only. Hair material settings control the color.

```powershell
python run.py local/hero-pony.json --only hair
python run.py local/hero-pony.json --from playable --to snapshot
```

If the animation stages have not run, run from `hair` through `snapshot` in one pass instead. Review front, profile and rear captures and test the jog. The groom follows the head bone rigidly. It has no strand simulation or collision against clothing. Check clearances around the ears, nape, brows and shoulders. See [custom hair placement](optional_custom_hair.md) for manual controls.

The playable Blueprint attaches the groom at BeginPlay. Studio captures can reconstruct components while setting the pose and lose that socket. Snapshot and video capture restore the configured attachment to `Body:head` on the temporary actor. Check `logs/snapshot.log` or `logs/video.log` for the groom and head positions. With the default head-centered archive they should coincide. A body-space archive has its pivot near the feet.

The automated tests cover procedural strand geometry, joint transforms, socket recovery and variant isolation. Run `python -m unittest -v test_ponytail` with the turnaround dependencies installed.
