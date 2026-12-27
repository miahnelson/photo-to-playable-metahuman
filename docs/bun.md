# Generate a low, loose bun

The `bun` preset gathers dark or light hair into a single knot just behind the ears. It fits the scalp of the exported head, wraps several layers around one low anchor and adds loose tips at the nape, temples and cheeks. The default density produces 40,669 strands. The shape is procedural. The material on the MetaHuman's Hair component supplies the color.

Use the [turnaround environment](turnaround.md), Blender 4.2 with Alembic support and a UE 5.9 project with Groom and Alembic Hair Importer enabled. The assembly needs an installed stock groom to supply the Hair component and material.

## Include the bun in a full-body fit

Merge the relevant keys into an existing private sheet config. Keep the other grooming and appearance settings. This example uses a dark brown stock material and enables the matching stage.

```json
{
  "grooms": { "hair": "WI_Hair_S_LowPonytail" },
  "hair": { "preset": "bun" },
  "look": {
    "hair_params": { "hairMelanin": 0.94, "hairRedness": 0.17, "WhiteAmount": 0.0 }
  },
  "snapshot": { "fit_pose": true }
}
```

The normal build uses the stock item first. Once the character is rigged and assembled, the `match` stage exports the fitted head and generates the bun. The `hair` stage imports the Alembic curves into a separate groom and Blueprint. To regenerate for an already assembled character with sheet inputs and pose matching enabled, run the following without `--resume`.

```powershell
python run.py local/hero.json --from match --to snapshot
```

## Generate a separate groom locally

For an existing assembly outside the automatic match workflow, export a head once and use the standalone command. This writes a new config next to the original. Existing output config files are protected.

```powershell
python run.py local/hero.json --export-likeness
python ponytail.py local/hero.json --glb work/Hero/likeness/face.glb --preset bun --output local/hero-bun.json
python run.py local/hero-bun.json --from hair --to snapshot
```

Adjust `--seed` to vary the loose strands or `--density` from 0.1 to 2 for the strand count. The `--length` and `--sweep` options belong to the [high ponytail](ponytail.md).

Inspect `projection.png` next to the generated `bun.abc` under `work/<name>/bun_*/`. The simplified front, side and rear projections use placeholder colors and a subset of fibers. Check the actual rendered hairline, wisps near the eyes, and contact with clothing during the [jog review](video.md). The strands follow the head rigidly and have no independent collision or simulation. Keep the head export, groom, configs and captures private.

Run `python -m unittest test_bun test_ponytail` to verify the knot location, strand taper, repeatability, preset selection and head transform with synthetic fixtures.
