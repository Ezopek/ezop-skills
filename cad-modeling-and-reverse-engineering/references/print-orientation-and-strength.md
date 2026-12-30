# Print orientation and strength

`scripts/print_strength.py` (solver in `scripts/print_strength_fem.py`) answers, for one part under one load: which build pose is stronger, where the layers would part, and gives an STL already turned to that pose. It also measures changed copies of the part against it: still usable, how much stronger, how much plastic. `scripts/print_strength_show.py` turns such a comparison into a picture and a film. "Keep the pose you have" is a normal answer.

It is a linear, isotropic, static model with ideal clamps that counts walls, top and bottom layers and infill, with layer height lowering the default strength between layers. Use it to **compare** poses or variants of one part and to locate weak spots. It does not model infill patterns, the weakness between neighbouring lines, contact, impact, fatigue or creep, and it does not promise a breaking load.

## Run

1. Ask what the part does, what holds it, what pushes or pulls on it and how hard. Write the load case (below) beside the part.
2. `uv run scripts/print_strength.py mark part.stl load.json` draws held zones blue and loaded zones red with arrows (`mark.png`). The user confirms the picture, not the JSON.
3. `uv run scripts/print_strength.py analyse part.stl load.json` writes `report.md`, `weak-spots.png`, `result.npz` (grid, unit-load displacements and stresses, scored poses) and one STL per offered pose.
4. Open the chosen STL in the slicer and check the pose and the layer preview.
5. For changed copies (chamfer, rib, holes, thinner sections): `uv run scripts/print_strength.py compare part.stl load.json copy1.stl copy2.stl` writes `<part>-compare/compare.md` and, beside it, `compare.png` and `compare.npz` (see Reinforcing and slimming). With no copy it measures the part alone, so that a single part can be pictured and filmed.

Output goes to `<part>-strength/` (`<part>-compare/` for `compare`) beside the part, or `-o DIR`; the source is never written. `uv` reads the dependencies from the script header. Input is an STL or a single-object, unpainted 3MF in millimetres, closed and solid; a painted or multi-object 3MF is refused.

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
- `"around": {"axis": [0, 0, 1], "center": [0, 0, 0]}` on a case: the load may act at any angle about that axis. The script checks which turns leave part and clamps unchanged and solves the remaining load positions, so a part with little symmetry takes several times longer. A turn counts as unchanged when at most 0.5 % of sampled surface points end up more than 0.1 mm off the part, and at most 0.5 % change between held and free; `report.md` names the symmetry used, so check it against the part: a detail smaller than that share goes unnoticed.
- `print`: how the part is printed. Defaults, each overridable: `{"walls": 3, "line_mm": 0.42, "top_layers": 4, "bottom_layers": 4, "layer_mm": 0.2, "infill": 0.20, "infill_interior": 0.08, "infill_exponent": 1.5}`. `infill` is the density at the surface and `infill_interior` at the deepest point of the part; `infill` given alone, or both equal, is uniform infill. `"solid": true` (at the top level) models plain solid plastic instead. Ask what the user really prints with.
- `keep` and `keep_out`, used by `compare`: lists of regions. In `keep` the geometry must stay as it is (fits, mating faces); in `keep_out` no material may be added. Both are checked by the volume of added and removed material inside the region: up to 0.5 mm³ is ignored as export noise, and a dimension of zero (a face) is padded by 0.1 mm each way. So the reported volume is only what lies inside the region, and a flat face under 5 mm² can never be flagged: give its box some depth.
- `material`: a `type` (table below; PLA if omitted), or your own measured `X_MPa` (printed lying) and `Z_MPa` (printed standing). Only own values add an estimate to the report of how many times the stated loads the part holds (a multiple, not newtons: cases and loads can differ in size).

## Reading the result

- Two figures per pose. **Times weaker, solid screen**: every candidate pose, as solid plastic. **Times weaker, with walls and infill**: only the listed poses, each voxelised in its own print frame. The choice, the STLs and the weak spots follow the second; act on it.
- Poses within 1.15 count as equal: on a generated flanged hub the score moved by up to 5 % between voxel size h and h/2, and on a thin-walled real part a pose ratio moved by about 16 % between a too coarse and an adequate grid, slightly outside this band.
- Offered, from the file's pose and the resting faces: the strongest, the one with the fewest supports (only when it saves more than 0.5 cm³ of support), and one in between when it keeps most of both. **Keep as is** means the file's pose is within the equal band of the pose that would otherwise be advised and needs no more support: a gain inside the band never buys support. The two bands can stack, so the lowest demand among the poses can be up to about 1.32 times lower than that of keep as is; the verdict then names that pose and its support.
- A **tilted** pose never leads (unless no resting pose fits the bed). One clearly stronger than every resting pose is an extra row, `stronger if tilted`, with its STL and a sentence in the verdict. It has no face on the bed, needs feet or fins (`design-and-fit-gates.md`, section 1.1) and often much support, and its lead rests on a single peak that another way of measuring can erase. Consider it only if the corner cannot be reinforced.
- The figures choose between poses and variants; they do not promise a load.
- The score is the single worst point, so it follows stress concentrations. A sharp inside corner raises it; that is where printed parts start to split, but read the picture to see how local it is.
- Support volume, contact area and height compare poses; they are not the slicer's numbers.
- A warning "walls under-resolved, ranking only" means the budget forced less than two voxels across `wall_mm`.

## Reinforcing and slimming

The copies are drawn in CAD, part by part; the script generates no geometry.

1. List what the part must keep doing: what it fits, mates with or slides onto, what it holds, what must stay clear around it. Turn each surface that must not move into a `keep` region and each space something else needs into a `keep_out` region. Requirements that are not surfaces (a capacity, an air path) are checked by hand.
2. Run `analyse` on the part and read the weak spots.
3. Before adding material, find the openings and channels that end on the surface to be changed, and ask what each is for: a chamfer at a corner can close a channel that something is threaded through, and no strength figure shows it. Strengthening one corner also does not make the part stronger when another place gives way first, so read where the copy gives way, not only the corner that was changed.
4. Draw copies in the part's own coordinates, leaving the source file untouched. For strength, a chamfer or rib at the weak spot (Strengthening fixes). For a saving, holes or thinner sections where the picture is dark. A small hole adds walls and can cost plastic. Export with the same tessellation as the source, or a re-segmented bore alone can exceed the `keep` tolerance.
5. `compare` all copies in one run, with `--pose FILE.stl` (an STL that `analyse` exported for the part) when it will not be printed as it lies in its file. Show the user `compare.png` and say per copy what changed, how much stronger or weaker, how many grams and how much support.
6. Judge a saving by sliced grams in the end: slice the part and the chosen copy with the same profile.

What `compare` does:

- Every file is solved in one pose, on one voxel grid, under one load case, falling back to coarser voxels and to solid as `analyse` does, and the report says so. `wall_mm` must be the thinnest loaded wall across **all** files.
- "Holds x times as much" is the part's demand divided by the copy's, under the layer rule below. Within 1.15 it is "no real difference", which still allows about 13 % less: when slimming, read the ratio too.
- A copy with another number of through openings than the source (from the mesh's Euler number) gets a warning in the log, in the comparison report (`<part>-compare/compare.md`) and in the footnote of `before-after.png` (from `picture`). It is a count: a channel closed while another is added leaves it unchanged.
- A copy that breaks `keep` or `keep_out` is reported with place and volume and is never called better.
- Clamps, loads and the zones left out around them are the part's own in every file: added material is neither clamped nor loaded, so added material cannot win by moving them. A change to a held or loaded surface is outside what this compares.
- Refused: a copy that is not watertight, is more than one body, or keeps under 90 % of the voxel nodes of a clamp or load region (a voxel-scale check).
- Grams are a data-sheet density (PLA 1.24, PETG 1.27, ABS 1.04, ASA 1.07, PC 1.2 g/cm³, own materials 1.24) times volume times the printed share from walls, skins and infill. They are an estimate, not sliced grams.

## Pictures and film

Both read finished `compare` folders (`compare.npz`) and solve nothing, so run `compare` first.

```
uv run scripts/print_strength_show.py picture DIR [DIR...] [--grams A B] [--minutes A B] [--labels A B] [--lang en|pl]
uv run scripts/print_strength_show.py film DIR [--case NAME] [--copy NAME] [--labels A B] [--up X Y Z] [--view ELEV AZIM] [--jobs 4] [--lang en|pl]
```

- `picture` writes `before-after.png` into the first folder: the parts with their held and loaded zones and weakest place, one vertical cut through the original's weak spot, grams, and one group of bars per folder and load case. A folder holds one way of holding a part, so two ways are two folders; folders whose part files differ (by hash) are refused. `--grams` and `--minutes` take one sliced value per file, the original first; without them the grams are the estimate and are labelled so.
- `film` writes `film.mp4` (10 s) for the original and at most one copy (`--copy` chooses when there are more) under one case (`--case`; default the one that governs the original). `--up` gives the source direction that points up where the part is used (default: as printed). Names and captions come from the files, the load case and `--lang`; write case names in the language of the viewer.
- Both need pyvista with off-screen rendering; on a machine without a display this needs a VTK build or system library that can render off-screen.
- `film DIR --check` writes `check.mp4` for the part alone, before anything is changed: what holds it, where the force acts and which way, and where it gives way, ending with the question whether that is what was meant. It opens on a view of the loaded and held surfaces and turns to the weak place after the break if that was hidden.
- `uv run scripts/print_strength_film.py DIR --preview`, then without `--preview`: `show.mp4`, a path-traced portrait film of the original and at most one copy, rendered with Blender from the `bpy` package. It takes `--case`, `--copy`, `--labels`, `--up` (a part whose printed Z axis lies sideways in use needs it), `--lang`, `--jobs`, and `--measured KG [KG]`: what a print test gave, the original first, which then decides the headline. It needs own `X_MPa` and `Z_MPa`. A graphics card is used when there is one; finished frames are kept, so an interrupted run goes on where it stopped. They stay in `show-work`, several gigabytes per film: delete it when the film is done. A run interrupted while `arrays.npz` is being written needs that job folder inside `show-work` deleted by hand. Its typeface is Inter ([a subset](../assets/fonts/Inter-film.ttf) under the [SIL Open Font License](../assets/fonts/OFL.txt)), with DejaVu when the file is missing.

Which film:

- **Check film**: minutes, for whoever set the task to confirm that the holds, the force and the failure are their case. Use it first: with a new load case, or when a part has already broken and the model has to reproduce where.
- **Show film**: a much longer render, for a mechanism or model that is finished and worth showing. Not a way to check an assumption.

Numbers, and what they need:

| Load case gives | Shown |
|---|---|
| `X_MPa` and `Z_MPa`, one load in the case | kilograms |
| `X_MPa` and `Z_MPa`, several loads in the case | multiples of the stated load |
| neither | only "holds N times what the original holds"; load bar and colours are scaled to the original's break. A single part gets no number at all |

What is computed and what is drawn:

- Computed: the deformation (drawn enlarged, the factor is in the frame; without own `X_MPa` and `Z_MPa` the real movement at the break is unknown and the frame says it is not to scale), the colours, the weak place and the load at which it is reached. One load state is filmed, the one worst for the original, and every file is shown under that same state on one load clock and one colour scale. A copy whose own worst state is another one gets a caption with that figure; the bars and ratios always use each file's own worst, as the comparison report does. With `around` loads the extra solve covers only the original's worst position, so a copy's own worst position may be missed in cases the fine pass did not cover; the comparison report (compare.md) stays the authority for ratios.
- Drawn: print layer lines at `print.layer_mm` (every n-th where they would merge, and the caption says so), arrows for the loads, and the parting. A part is drawn coming apart only when the weak spot is a layer pull, a level cut there leaves exactly two bodies, one with the whole clamp zone and one with the whole load zone, and the net force does not push the loaded half into the held one. The loaded half then moves along the force. Otherwise the film stops at that load and marks the place. The quick and check films have no gravity, swinging or invented crack. The show film stages the fall and turn of the loose half, and its closing card says that the parting is drawn.
- The cut shows walls and skins against infill as a shade of its density, not as a pattern, and is one vertical plane along the line from clamp to load. Where the weak spot sits in a side wall the plane is moved inward past it, and the caption says by how much.
- Grey is not scored: the points close to a clamp or load. The pictures draw that margin one and a half voxels wider than it is scored, so that a thin wall beside a clamp does not look striped. The ring at the weak place can therefore sit on grey: the point was scored, only the drawn margin is wider. The load is short and the figures are those of the simulation: everything under Reading the result and Load time holds for the pictures too.

## Print test

One comparison has been printed and broken: standing PLA brackets, 0.2 mm layers, screwed down, weight added over about a minute. Four plain ones broke at 1650, 1772, 1840 and 1920 g, three with a 3 x 6 mm chamfer at the inside corner at 2469, 2588 and 2727 g. Predicted 1.7 and 2.9 kg, a ratio of 1.69; measured medians 1.81 and 2.59 kg, a ratio of 1.43. All seven, and two more that were knocked, broke at the predicted place. One shape and one filament; the plain and chamfered pieces came partly from different plates.

So a predicted gain below about 1.2 from softening a corner is unproven even when `compare` says "stronger", and a larger one is probably overstated. The equal band stays 1.15: it is the sensitivity to the grid, not to this.

## Print structure

- The screen solves the part as solid and ranks all candidate poses. The offered poses and the file's pose are then solved again in their print frame: walls run along the layer outlines, skins under and over open space, so the field differs from pose to pose. The best other resting pose of the screen is solved too, so that walls and infill can overturn "keep as is". Resting poses that tie with the strongest resting pose of the screen (within 1.15) are solved too, because walls and infill can tell them apart: up to three more, best screen score first. A tied pose left out (beyond three, or over the budget at the voxel size of the others) gets a warning in the report. No other pose the screen ranked lower is rechecked. If one of the offered poses, the file's pose or that rival does not fit the budget (cells, elements, or load states times elements) once turned, nothing is checked and the report says so.
- Each voxel gets the share of it lying within the wall or skin depth, and stiffness `share + (1 - share) × infill^1.5`. Graded infill runs linearly with the distance to the nearest surface, top and bottom included, from `infill` there to `infill_interior` at the deepest point of the part. That is OrcaSlicer's Adaptive density with a linear gradient in its distance modes (Gyroid and TPMS patterns); its Lobes mode, which grades every part behind a narrower neck towards its own center, is only approximated. A thick boss anywhere sets the deepest point for the whole part, in the slicer too. The exponent is an **assumption** (no measurement behind it); the tests check that exponents 1 and 2 rank two variants the same way, not that the values are right.
- Only voxels that are at least half wall or skin are fitted and scored: a fit across a soft core reads stress wrong.
- Of the load positions of the screen, only the worst (at most three, within 90 % of the worst) are solved again.
- Skins need voxels of at most half their thickness (0.4 mm for four 0.2 mm layers). When the budget does not allow that, the report says so: the figures with structure then come from the screen's coarser voxels and are approximate, and the kind of a weak spot (between layers or within) may be wrong too.
- Slicers often fill narrow gaps solid, so thin features are closer to solid than modelled. Extra walls around slots or holes stiffen a part but also add plastic: judge a saving by sliced grams, not by removed volume.

## Method and budget

- Voxel grid of 8-node bricks with incompatible bending modes, one conjugate-gradient solve per load direction and position, smoothed-aggregation multigrid.
- Voxel size `wall_mm / 3` while that stays under 150,000 elements, otherwise `/ 2`, otherwise `/ 1` with the warning above; `--h` overrides.
- In both passes stress is fitted linearly over a 2 mm window around each voxel and read at the voxel corners, so bending reaches its surface value and single-voxel peaks are smoothed. Fixed and loaded zones, grown by 2 mm, are not scored.
- Each point is scored for a build direction n by the layer rule below; D(n) is the largest score. Candidates are the file's pose, stable resting faces and 306 directions on the sphere.
- When a long stretch of the part is held by the clamp and carries nothing (a long hub gripped for most of its height), analyse a copy cut a few millimetres into the clamped zone: that allows finer voxels and resolved skins. The cut must lie inside the fixed region. Take support, bed contact and the STL from the full part, and ignore a pose that rests on the cut face.
- Safeguards: voxels come from 2D sections, never point-in-mesh tests; cells and elements are estimated and refused before allocation (12 million cells, 300,000 elements), load states are capped, threads are 4 and process memory 12 GiB. The screen of a part with about 90,000 elements takes one to two minutes; the check with walls and infill, `any` loads and low symmetry multiply that, to several minutes.

## Layer rule

For a stress S and a build direction n: pull across layers is the tension part of n·S·n, shear is what remains of S·n, and in-layer tension is the largest principal tension of S projected into the layer plane (not below zero). A point's demand, in units of stress on a part printed lying, is

`sqrt((pull² + shear²) / (Z/X)² + in-layer²)`, and never less than the largest principal tension in any direction.

Compared with published tensile coupons of one PLA ([CNC Kitchen](https://www.cnckitchen.com/blog/stop-printing-flat-the-45-secret-for-stronger-parts)), MPa:

| Angle from lying flat | 0° | 30° | 45° | 60° | 90° |
|---|---|---|---|---|---|
| Measured | 63 | 44 | 40 | 36 | 31 |
| Rule, with X = 63 and Z = 31 | 63 | 50 | 41 | 35 | 31 |

The end values are the two inputs; the three between come out with no fitted number. Limits: one filament, one series of hobby tests, pull along one axis only, and the page does not say how the angle is measured (read here as from lying flat). At 30° the rule is still about 13 % optimistic. It is a way to choose between poses, not a promise of a load.

The weak-spot kind names the larger part of the demand: within the layers, or across and along them.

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

### Layer height

The default Z/X is taken to hold at 0.2 mm layers and is multiplied by a factor for `print.layer_mm` (also with `"solid": true`). Own `X_MPa` and `Z_MPa` are **not** scaled: they are taken as measured at your own layer height. The factor comes from the standing hooks in [CNC Kitchen's layer height test](https://www.cnckitchen.com/blog/the-influence-of-layer-height-on-the-strength-of-fdm-3d-prints), kg read off its bar chart:

| Layer height, mm | 0.05 | 0.1 | 0.15 | 0.2 | 0.3 | 0.4 |
|---|---|---|---|---|---|---|
| Measured, kg | 31.8 | 31.0 | 33.4 | 29.1 | 18.9 | 5.2 |
| Factor used | 1 | 1 | 1 | 1 | 0.65 | 0.18 |

Between points it is interpolated; outside 0.05-0.4 mm the end value is used and the report says so. No gain is counted below 0.2 mm: the error bars there overlap. Limits: one PLA, one 0.4 mm nozzle, one test rig; using it for other filaments is an assumption. The page suggests layer height over nozzle diameter as the general measure, but the tool is not told the nozzle, so it goes by plain layer height. Hooks printed lying also lost strength at 0.3 and 0.4 mm, with no figures on the page, so X is left alone and the drop in Z/X is probably somewhat overstated.

### Load time

Not modelled: every figure is for a short load. In [a test of moulded amorphous PLA](https://pmc.ncbi.nlm.nih.gov/articles/PMC2805790/) in compression at 23 °C, about two thirds of the short-term strength failed it after roughly two to three hours; the authors' fitted line, beyond the measured points, puts half at a little more than a day and a quarter at about three months. These are not printed layer bonds. For printed PETG no time to rupture was found, only that it [keeps creeping](https://pmc.ncbi.nlm.nih.gov/articles/PMC12349189/) at half its strength (the creep strain doubled from 5 to 20 hours). Give a load that hangs a clear margin.

## Strengthening fixes

The report names the kind of each weak spot. Change a named sibling, never the source, keep mating surfaces untouched, and measure it with `compare` (above).

| Kind of spot | Try |
|---|---|
| Layer pull at an inside corner | An offered pose that loads the corner less; a fillet or chamfer in the geometry, **tall** across the layers rather than wide (see below). More walls change nothing where the section already prints solid. |
| Layer pull across a thin wall | Another pose; a thicker wall or a rib; better layer adhesion (temperature, layer height); splitting the part so each piece lies well. |
| Bending or tension within layers | A thicker section; wider lines and more walls. |
| Shear along layers | Another pose; better layer adhesion. |

Measured process tips:

| Tip | Measured | Limits | Source |
|---|---|---|---|
| Lines up to about 150 % of nozzle width | PLA hooks: 2 walls at 100 % 20 kg, 4 walls at 100 % 33 kg, 2 walls at 200 % 39 kg; layer adhesion peaks near 150 % | overhang artefacts from about 160 %; needs hotend flow | [extrusion width](https://www.cnckitchen.com/blog/the-effect-of-extrusion-width-on-strength-and-quality-of-3d-prints) |
| Print hot enough | between layers, PLA: 190 °C 20 MPa, 200 37, 210 39, 230 40, 250 37, 270 32; PETG: 200 18, 215 22, 230 30, 245 32, 260 24 | stringing; other printer and filament | [temperature](https://www.cnckitchen.com/blog/the-influence-of-extrusion-temperature-on-layer-adhesion) |
| Layer height at most half the nozzle | 0.4 mm nozzle, standing hooks: 0.3 about 0.65 of 0.2, 0.4 under a fifth (table above) | thinner than that adds time, not strength | [layer height](https://www.cnckitchen.com/blog/the-influence-of-layer-height-on-the-strength-of-fdm-3d-prints) |
| Staggered ("brick") walls | layer adhesion PLA +14 %, PETG about +10 % at 0.25 mm layers | not significant at 0.2 and 0.3 mm | [brick layers](https://www.cnckitchen.com/blog/brick-layers-make-3d-prints-stronger) |
| Oven annealing of PLA | tensile +7.5 %, standing hooks unchanged | up to 10 % size change; does not help layer adhesion, do not use for that | [annealing](https://www.cnckitchen.com/blog/better-performing-3d-prints-with-annealing-but-part-1-pla) |
| PETG annealed in plaster | standing hooks 36 to 100 kg | hard to remove; PLA lost over 30 % | [plaster](https://www.cnckitchen.com/blog/annealing-3d-prints-in-plaster) |

No measurement was found in the pages read for part-cooling fan, walls against infill, screws or rods in compression, extra cut-outs or fillets.

A model comparison, not a print test (rim pull on one flanged hub, worst layer, solid and with walls and 15 % uniform infill alike): a 1.5 × 1.5 mm chamfer at the corner cut the pull across layers by about 45 %, one 1.5 mm out and 3 mm up by about 60-70 %; 5 mm up added little.
 See also `design-and-fit-gates.md`, section 1; slicer settings and material behaviour belong to the printing workflow.
