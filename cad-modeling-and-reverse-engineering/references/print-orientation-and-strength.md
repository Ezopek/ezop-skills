# Print orientation and strength

`scripts/print_strength.py` (solver in `scripts/print_strength_fem.py`) answers, for one part under one load: which build pose is stronger, where the layers would part, and gives an STL already turned to that pose. "Keep the pose you have" is a normal answer.

It is a linear, isotropic, solid, static model with ideal clamps. Use it to **compare** poses or variants of one part and to locate weak spots. It does not model walls and infill, contact, impact, fatigue or creep, and it does not promise a breaking load.

## Run

1. Ask what the part does, what holds it, what pushes or pulls on it and how hard. Write the load case (below) beside the part.
2. `uv run scripts/print_strength.py mark part.stl load.json` draws held zones blue and loaded zones red with arrows (`mark.png`). The user confirms the picture, not the JSON.
3. `uv run scripts/print_strength.py analyse part.stl load.json` writes `report.md`, `weak-spots.png`, `result.npz` (grid, unit-load displacements and stresses, scored poses) and one STL per offered pose.
4. Open the chosen STL in the slicer and check the pose and the layer preview.

Output goes to `<part>-strength/` beside the part, or `-o DIR`; the source is never written. `uv` reads the dependencies from the script header. Input is an STL or a single-object, unpainted 3MF in millimetres, closed and solid; a painted or multi-object 3MF is refused.

## Load case

```json
{"use": "wall hook, a bag hangs on the tip",
 "wall_mm": 3,
 "material": {"type": "PETG"},
 "fixed": [{"box": [[0, 0, 0], [3, 20, 60]]}],
 "cases": [{"name": "bag on the tip",
            "loads": [{"region": {"box": [[35, 0, 40], [40, 20, 40]]}, "force_N": 30,
                       "direction": [0, 0, -1], "set": "fixed"}]}]}
```

- Coordinates are those of the source file, millimetres. `wall_mm` is the thinnest **loaded** wall; it sets the voxel size. Measure it, do not guess.
- A region is a `box` (two corners) and/or a `cylinder` with `axis`, optional `center` (a point on the axis), `r` `[from, to]` and `along` `[from, to]` measured from the centre. Both keys together mean their intersection. A flat face is a box of zero thickness. Regions grow by 0.6 voxel.
- `set`: `fixed` (the direction as given), `either_sign` (also reversed), `any` (26 directions, no `direction` needed).
- Loads in one case act together. Cases are alternatives; the worst counts.
- `"around": {"axis": [0, 0, 1], "center": [0, 0, 0]}` on a case: the load may act at any angle about that axis. The script checks which turns leave part and clamps unchanged and solves the remaining load positions, so a part with little symmetry takes several times longer.
- `material`: a `type` (table below; PLA if omitted), or your own measured `X_MPa` (printed lying) and `Z_MPa` (printed standing). Only own values add a breaking-load estimate to the report.

## Reading the result

- **Times weaker than the strongest** is the figure to act on. Poses within 1.15 count as equal: on a generated flanged hub the score moved by up to 6 % between voxel size h and h/2, and on a thin-walled real part pose ratios moved by up to 15 % between a too coarse and an adequate grid.
- Offered: the strongest, the one with the fewest supports, and one in between when it keeps most of both. **Keep as is** means the file's pose is in the equal band and needs no more support.
- A **tilted** pose is offered only when clearly stronger than the resting faces near it; it needs feet or fins (`design-and-fit-gates.md`, section 1.1) and often much support. Weigh that before recommending it.
- The score is the single worst point, so it follows stress concentrations. A sharp inside corner raises it; that is where printed parts start to split, but read the picture to see how local it is.
- Support volume, contact area and height compare poses; they are not the slicer's numbers.
- A warning "walls under-resolved, ranking only" means the budget forced less than two voxels across `wall_mm`.

## Method and budget

- Voxel grid of 8-node bricks with incompatible bending modes, one conjugate-gradient solve per load direction and position, smoothed-aggregation multigrid.
- Voxel size `wall_mm / 3` while that stays under 150,000 elements, otherwise `/ 2`, otherwise `/ 1` with the warning above; `--h` overrides.
- Stress is fitted linearly over a 2 mm window around each voxel and read at the voxel corners, so bending reaches its surface value and single-voxel peaks are smoothed. Fixed and loaded zones, grown by 2 mm, are not scored.
- For a build direction n: pull across layers is the tension part of n·S·n, shear is what remains of S·n; D(n) is the largest of `sqrt(pull² + shear²) / (Z/X)` and the largest principal tension. Candidates are the file's pose, stable resting faces and 306 directions on the sphere.
- Safeguards: voxels come from 2D sections, never point-in-mesh tests; cells and elements are estimated and refused before allocation (12 million cells, 300,000 elements), load states are capped, threads are 4 and process memory 12 GiB. A part of about 90,000 elements takes one to two minutes; `any` loads and low symmetry multiply that.

## Strength by filament type

Hobby test rigs, few samples, other brands and printers: use for direction, not for load ratings. X is printed lying, Z standing. The default Z/X is a choice near the low end of what was seen, not a measurement. Own `X_MPa` and `Z_MPa` values are accepted instead and are better.

| Type | X MPa | Z MPa | Z/X seen | Default Z/X | Sources |
|---|---|---|---|---|---|
| `PLA` | 57-63 | 31-43 | 0.49-0.75 | 0.5 | [45 degrees](https://www.cnckitchen.com/blog/stop-printing-flat-the-45-secret-for-stronger-parts), [PLA and PLA+](https://www.cnckitchen.com/blog/the-difference-of-pla-and-pla-tested-feat-polymaker), [salt](https://www.cnckitchen.com/blog/testing-the-strength-of-3d-prints-re-melted-in-salt), [temperature](https://www.cnckitchen.com/blog/the-influence-of-extrusion-temperature-on-layer-adhesion) |
| `PLA+` (tough) | 43-54 | 30-32 | 0.56-0.75 | 0.55 | PLA and PLA+, salt |
| `PETG` | 52-58 | 23-40 | 0.40-0.73 | 0.5 | [transparent](https://www.cnckitchen.com/blog/transparent-fdm-3d-prints-are-clearly-stronger), salt, [IPA](https://www.cnckitchen.com/blog/effect-of-disinfectant-70-ipa-on-common-3d-printing-materials) |
| `ABS`, open printer | 35-42 | 14-21 | 0.35-0.54 | 0.4 | [chamber](https://www.cnckitchen.com/blog/does-a-heated-chamber-make-your-3d-prints-stronger), salt, IPA |
| `ABS-chamber`, 65 °C | 39 | 29 | 0.75 | 0.7 | chamber |
| `PC` (PC blend) | 68-71 | 25-43 | 0.35-0.61 | 0.5 | [PC Blend](https://www.cnckitchen.com/blog/prusament-pc-blend-review) |
| `ASA` | none | none | 0.29-0.35 (hooks, kg) | 0.3 | [PLA, PETG, ASA](https://www.cnckitchen.com/blog/comparing-pla-petg-amp-asa-feat-prusament) |

No usable value was found for TPU, carbon-filled PLA or PETG, or standing nylon.

## Strengthening fixes

The report names the kind of each weak spot. Change a named sibling, never the source, keep mating surfaces untouched, and run `analyse` again on the changed part.

| Kind of spot | Try |
|---|---|
| Layer pull at an inside corner | An offered pose that loads the corner less; a fillet or chamfer in the geometry. More walls change nothing where the section already prints solid. |
| Layer pull across a thin wall | Another pose; a thicker wall or a rib; better layer adhesion (temperature, layer height); splitting the part so each piece lies well. |
| Bending or tension within layers | A thicker section; wider lines and more walls. |
| Shear along layers | Another pose; better layer adhesion. |

Measured process tips:

| Tip | Measured | Limits | Source |
|---|---|---|---|
| Lines up to about 150 % of nozzle width | PLA hooks: 2 walls at 100 % 20 kg, 4 walls at 100 % 33 kg, 2 walls at 200 % 39 kg; layer adhesion peaks near 150 % | overhang artefacts from about 160 %; needs hotend flow | [extrusion width](https://www.cnckitchen.com/blog/the-effect-of-extrusion-width-on-strength-and-quality-of-3d-prints) |
| Print hot enough | between layers, PLA: 190 °C 20 MPa, 200 37, 210 39, 230 40, 250 37, 270 32; PETG: 200 18, 215 22, 230 30, 245 32, 260 24 | stringing; other printer and filament | [temperature](https://www.cnckitchen.com/blog/the-influence-of-extrusion-temperature-on-layer-adhesion) |
| Layer height at most half the nozzle | 0.4 mm nozzle, standing hooks: 0.15 best, 0.3 about half of it, 0.4 almost nothing | thinner than that adds time, not strength | [layer height](https://www.cnckitchen.com/blog/the-influence-of-layer-height-on-the-strength-of-fdm-3d-prints) |
| Staggered ("brick") walls | layer adhesion PLA +14 %, PETG about +10 % at 0.25 mm layers | not significant at 0.2 and 0.3 mm | [brick layers](https://www.cnckitchen.com/blog/brick-layers-make-3d-prints-stronger) |
| Oven annealing of PLA | tensile +7.5 %, standing hooks unchanged | up to 10 % size change; does not help layer adhesion, do not use for that | [annealing](https://www.cnckitchen.com/blog/better-performing-3d-prints-with-annealing-but-part-1-pla) |
| PETG annealed in plaster | standing hooks 36 to 100 kg | hard to remove; PLA lost over 30 % | [plaster](https://www.cnckitchen.com/blog/annealing-3d-prints-in-plaster) |

No measurement was found in the pages read for part-cooling fan, walls against infill, screws or rods in compression, extra cut-outs or fillets. See also `design-and-fit-gates.md`, section 1; slicer settings and material behaviour belong to the printing workflow.
