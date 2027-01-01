# Orca first-layer colour, support interfaces, support roots and painted-top opacity

OrcaSlicer 2.4.x-class behaviour; verify against your version. Numeric values come from specific projects and are starting hypotheses, not presets. Apply the artifact identity gate and slice-from-embedded-settings procedure in `slicer-semantics-and-evidence.md` before any of this.

## 1. First-layer colour inheritance in a painted project

A painted 3MF combines two assignments: an object or part base `extruder` in `Metadata/model_settings.config`, and per-triangle `paint_color` attributes in the object model. Unpainted triangles inherit the base extruder. If a whole first layer uses one filament:

1. Hash the original; treat the 3MF as a ZIP.
2. Read the object or part `extruder` assignment and the plate `filament_maps`.
3. Stream-parse the referenced object model: vertex Z values and triangle `paint_color` tokens.
4. Find the transformed geometric minimum Z and classify triangles touching or within the initial-layer height.
5. Report painted labels and unpainted counts separately. A bottom with one explicit label plus unpainted faces inherits the base extruder, which explains a monochrome first layer.
6. Remedy: changing the base extruder swaps the one inherited colour; a genuinely multicolour underside must be painted with the intended colours and enough paint depth, then sliced and checked in Preview by filament or tool.

Do not infer first-layer labels from a plate thumbnail (it usually cannot show the underside). Do not export STL, which discards triangle painting.

Scope: painting colours or supports in a slicer UI is print-side tool assignment and stays in the printing workflow, including the repaint in step 6. Editing the 3MF file's mesh or paint data outside a slicer is standalone archive work for the geometry workflow.

## 2. Two-material support tops (PETG and PLA)

Using the other material (PETG under PLA, or PLA under PETG) only for the interface works because the two adhere weakly; zero top and bottom Z distance can then give a well-supported surface that still separates. Treat it as a high-value **top-interface technique** for broad, well-anchored flat overhangs and dedicated multi-head printers, not a universal default. The deliberately weak bond is a failure mode for wet or stringy PETG and organic geometry, and a risk for tiny islands and tall support feet that begin on the model (small ones held in one print each, below).

Keep these distinct: **top interface** (under overhangs), **bottom interface** (where support lands on the model), **support body**, and **lateral XY proximity** (`support_object_xy_distance`; not automatically an interface, so need not use PETG). The top and bottom interface layer counts are separate controls, and zero is allowed for either (Orca's documentation of these settings describes them independently; verify the exact version and the printed paths, because it gives semantics, not a PETG physical validation: https://github.com/OrcaSlicer/OrcaSlicer/wiki/support_settings_advanced). Set both nonzero when the intent is dual-sided isolation of a DIFFERENT material at both zero-gap model-facing contacts, that is under overhangs and where support stands on the model. Merely allowing supports to start on the model does not force both. On a 45° slope the other material underneath was not worth it (below). The top-only technique (bottom interface layers 0) stays a deliberate, qualified alternative, provided the bottom contact then keeps a normal detachable gap as described below. Assign the other material to `support_interface_filament` and the model's material to `support_filament`, each explicitly, and set zero Z distances only after validating the material pair.

### Flat raised underside: which support

- **Default: slicer supports with the top in the other material** (settings below), for a PETG part, or a PLA part whose underside must be flat.
- **Alternative: an own drawn support**, a snake wall with a closed plate of 3 body-material layers and 4 top-material layers, for shapes the slicer handles badly or when its single base layer shows (a soluble-marked interface filament gives the slicer two, below). Geometry: `cad-modeling-and-reverse-engineering` skill (design and fit gates, breakaway walls); slicing it: section 3.1.
- **No support**, lines laid in the air as arcs or waves: only where a support cannot be reached or removed and 1-1.5 mm of error at the edge is acceptable (one trial, "Overhangs printed in the air" below).
- **PETG part with a PLA top** came out clean. **PLA part with a PETG top** works and releases too, but was dirtier in the one print made: for a PLA part use a PETG top only when the underside must be flat, otherwise plain PLA breakaway support.

**Printed**, both supports side by side:

| | Slicer supports | Own closed-plate support |
|---|---|---|
| PETG part, PLA top | No visible sag, slightly wavy, uneven by the wall | No visible sag, smoother; a groove about 1 mm wide by the wall, where the plate stops |
| PLA part, PETG top | Mostly flat; a long dent about 7 mm from the wall and a small one by it | Mostly flat; a PETG strand trapped in the 1 mm gap by the wall |

All came off. Lever one edge free first and the rest follows; pulling the whole support at once was the hard way. Within each direction the two supports released about equally easily (a judgement by hand); the two directions were not compared with each other. The cause of the dent is an **inference** from its angle: probably one lifted line of the single base layer (a PETG layer above it ran the same way and is the other candidate).

**Slicer estimates** (OrcaSlicer 2.5.4, PETG part, each sliced alone, part and support together), not print times:

| Support | Underside 8 mm up | Underside 30 mm up |
|---|---|---|
| Slicer: PETG body, PLA top | 12 min 53 s, 3.26 g, 4 changes | 30 min 7 s, 7.34 g, 4 changes |
| Own: PETG body, PLA top | 16 min 25 s, 3.17 g, 4 changes | 33 min 9 s, 5.37 g, 4 changes |
| Slicer: whole support in PLA | 16 min 7 s, 3.23 g, 40 changes | 39 min 37 s, 7.25 g, 150 changes |

### Settings that printed well (slicer supports)

On the part object:

- Normal (auto) supports, threshold 30°; body and interface filament set separately, as above.
- `support_top_z_distance=0`, `support_bottom_z_distance=0.2`, bottom interface layers 0.
- `support_interface_top_layers=4`, `support_interface_spacing=0`, Rectilinear Interlaced, `support_interface_speed` 40 mm/s at 0.2 mm layers (thicker layers: see the large interface below).
- `bridge_no_support=0`. With 1 the slicer treats the middle of a shelf as a bridge and leaves it unsupported.
- `extra_perimeters_on_overhangs` off and an explicit `bridge_angle` (section 3.1).

For the whole plate: `independent_support_layer_height=0` (left on, the contact layers sliced 0.32 mm thick) and no prime tower (printed on a toolchanger). On a plate where PLA is printed first and no PETG part touches the bed, set the printer profile's `bed_temperature_formula=by_first_filament`.

In the preview, check by filament which layers got which material, and follow the interface material's **travel moves**. With several objects on one plate its nozzle may cross the gap between a support and a wall and leave a strand that the part then traps (seen once; the cause is inferred from the single crossing in the G-code).

**Speed of solid layers that lie on the other material** (checked by slicing in 2.5.4). Orca can type these as "Bottom surface": in a drawn support the first top-material layer on the body, with slicer supports the first part layer over them. Their infill speed then comes from `initial_layer_infill_speed`. It is plate-wide (an object override is ignored) and also slows the real first layer on the bed. `bridge_speed`, `internal_solid_infill_speed` and `initial_layer_speed` do not change it. So check the speed by feature type in the G-code. In the 0.3 mm closed-plate print below, the first part layer was typed "Bridge" instead and ran at `bridge_speed`.

### Which layers get which material

Read in the [2.5.4 source](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.4/src/libslic3r/Support/SupportParameters.hpp) and sliced. Printed: 1 + 3 (body + interface, the shelf above), and with the soluble mark 2 + 2 and, in a failed attempt, 2 + 4 (below); other counts not printed.

- With different body and interface filaments and at least two interface layers, exactly **one** layer, the one furthest from the model, is in the body material; it takes the interface density, so it is solid with `support_interface_spacing=0`, as here. A higher `support_interface_top_layers` only adds interface material. With one layer there is no body-material layer. Some PLA inside a three-layer dense interface is therefore not proof that PETG was skipped.
- Exception: the interface filament is marked **Soluble material** (`filament_soluble`, filament settings, advanced mode), the body filament is not, and the top Z distance is 0. The body-material count is then min(layers / 2, 2), rounded down: 4 = 2 + 2, 5 = 2 + 3, 8 = 2 + 6 (body + interface). Use a separate copy of the filament profile for this. Three body-material layers are not reachable this way.
- In a generated 3MF the per-filament value must be a list and be named in `different_settings_to_system` for the filament entries, otherwise the parent profile's value is used.

### More printed results

One toolchanger printer, 0.4 mm nozzle, PETG part, PLA top, one print each.

**Slicer supports, 2 body + 2 top layers** (soluble mark, top Z 0, `support_interface_top_layers=4`, 0.2 mm layers; confirmed in the printed G-code): an arch over a passage (radius 8 mm), a horizontal half-cylinder belly, hanging square islands of 3, 5 and 8 mm, thin tips of 1.2, 2 and 3 mm.

- All tips survived, and the photos show no PLA on the part. The sides of the arch and the belly are stepped; the top of the arch is more even.
- Islands: clean outline, pits inside (small at 3 mm, clear at 5 mm, at 8 mm where the infill lines turn at the outline). The first PETG infill on the PLA ran at 50 mm/s. A later 5 mm island at 15 mm/s showed no clear pits (photos not sharp, one print): slower is reasonable, not proven.
- Orca builds a support collar around a thin tip up to where the tip is about 6.5 mm wide (read from the sliced paths). It cost 24 of the 32 filament changes and about 7 min, and makes removal harder. A support blocker above the tip's contact avoids it (sliced, not printed).

**Large interface at 0.3 mm layers**, the same part twice: a frame with two side ears, underside 7.8 mm up, about 1260 mm² of contact per side with margins.

- Failed: slicer supports tapering to a sharp tip, 2 PETG + 4 PLA, PLA at 80 mm/s. The first PLA layers tore off the PETG and the print was stopped. The PETG body layers were fine.
- Worked: own snake with a closed plate (section 3.1), 3 PETG + 3 PLA, blunt plate ends, all PLA at 30 mm/s (about the volume per second of the earlier good prints). The PLA lay flat and came off by hand without tools; no PLA seen on the part, no visible sag, round holes. Part lines were slightly wavy near their ends, with narrow gaps.
- Speed and support shape changed together, so speed is the likely cause, not a proven one. With thicker layers, hold the interface material's **volume per second**, not its mm/s: at a similar line width, 40 mm/s at 0.2 mm is about 27 mm/s at 0.3 mm.

**Supports that start on a 45° slope of the model**, three variants at 0.2 mm layers, supports 5-8 mm tall, all stood:

| Under the support | Removal | Result |
|---|---|---|
| PETG, `support_bottom_z_distance=0.2`, `support_object_xy_distance=0.35` | Whole, by hand, about 5 s | Faint marks where the support began. Recommended |
| PLA, 2 bottom interface layers, zero gaps | By hand, about 45 s | Residue to sand; 80 filament changes on that plate, nearly all from this variant. Not worth it |
| PETG, bottom Z 0, XY 0.2 | Pliers, about 3 min, a skin to peel | Afterwards the cleanest slope. Only when its look matters |

- On a slope the XY gap adds to the Z gap. Straight down from support to slope, measured in the G-code for Z + XY: 0.2 + 0.35 gave 0.8 mm, 0 + 0.35 gave 0.6, 0.2 + 0.2 gave 0.4, 0 + 0.2 gave 0.2 (of these, only the first and last were printed).
- Short PETG hairs sat on one corner edge of the slope. The aligned seam was there, and there the nozzle entered the part from the support every time (64 of 64 on the sample measured, with retraction). Inference: strings from the support to the seam corner. Moving the seam to another face is the suggested cure, not printed.

**Limits** of the printed results: one toolchanger printer, one PETG/PLA pair, 0.4 mm nozzle. The shelf: 0.2 mm layers, 21 × 23 mm, underside 8 mm above the bed. Each cell of its printed table is one judged print (the PETG-part plate ran twice, both completed, and the closed plate had also done well on an earlier one). Larger areas, arches, small islands and supports standing on the model have now been printed, but each only once. The one large interface on slicer supports failed; the large success is the drawn closed plate. Two materials with the underside 12 mm up were printed once (the comparison shelf of the trial below); higher is untested. The operator recalls an earlier PETG-body, PLA-top setup that did not hold, settings unknown.

### Overhangs printed in the air (no support), one trial

Tool: the OrcaSlicer plugin `AnteDfff5/Non-Planar-OrcaSlicer-Plugin` 0.1.6 (needs OrcaSlicer 2.5.1 or newer, per its README), mode "Overhangs". Despite the name, the unsupported layer is an ordinary flat layer, laid line against line at about 2 mm/s. Read third-party plugin code before running it.

Printed: three PETG shelves (24 mm wide, 12 mm overhang, 3 mm thick, underside 12 mm up; 0.2 mm layers, 0.4 mm nozzle, fan 100 % on the lines in the air): arcs, waves and, for comparison, a two-material support (2 PETG + 2 PLA layers, PLA at 40 mm/s).

- Both unsupported shelves completed, with no holes or fallen lines. The first layer in the air was straight; the free edge curled upward once 3-4 layers lay on it, then stayed stable on the camera pictures. The nozzle levels the top, so the error is missing thickness on the underside.
- Missing thickness from side photos (about ±0.3 mm): arcs about 1 mm at the corner and little at mid-edge; waves about 1.5 mm at the corner and 1 mm at mid-edge.
- Look: arcs have clear ridges, fan patterns with seams where they meet, small blobs on the free edge and one loose strand; waves have more even, nearly straight lines. The supported shelf was flat, with no visible curl or PLA.
- By hand: both unsupported shelves, held in pliers, neither broke nor gave under hard finger pressure, up or down (no load measured). The comparison shelf's support came off by hand: a little force, then it popped off.

From slicing only (PLA profile, a 50 × 12 mm shelf); it saves material and support removal, not time:

| Underside height | Arcs | With a support |
|---|---|---|
| 8 mm | 62 min, 4.2 g | 19 min, 6.1 g |
| 60 mm | 87 min, 14.3 g | 53 min, 23.5 g |

**Pitfall of plugin 0.1.6:** it appends a `G1 Z...` line (comment `non-planar: final height`) at the very end of the file, after the end macro. On the U1 `PRINT_END` turns the motors off, so the printer raises "Must home Z axis first" and records a finished print as `cancelled`; the part is fine. Remove that last line from the sliced file before printing.

Not tested: measured strength, longer overhangs, curved (truly non-planar) layers, which need the real clearance of the print head.

### Other controls

`support_interface_not_for_body` (**Avoid interface filament for base**) affects the support body only; it does not repair a missing model-facing interface or an explicitly wrong body tool. Prove the emitted role and tool mapping in G-code. `flush_into_support` can make the body appear in assorted colours; disable it temporarily during diagnosis and inspect Preview by Filament or Tool with the layer slider.

If a PETG bottom interface acts as a slip plane, a controlled alternative is `Bottom interface layers = 0` with the body in model material and `Bottom Z distance` restored to a normal detachable gap (one layer, commonly 0.2 mm; 0.1 mm only if extra anchoring is worth the scarring). Never disable the bottom interface while leaving same-material support at zero bottom gap, because PLA on PLA at zero gap can weld. The PETG-on-PETG slope variant above came off at bottom Z 0, but its XY 0.2 still left 0.2 mm straight down, and it needed pliers. Prefer routing support to the bed, or larger painted contacts, when the model-facing top surface must stay pristine.

Keep `On build plate only` off when trees must reach internal overhangs (enabling it can silently remove critical internal supports); verify before using it. Do not enable interface loops, enlarge tips or add global expansion reflexively when the corrected baseline already slices without branch warnings; make those later physical A/B tests.

## 3. Manual contact enlargement (what Orca does and does not offer)

Orca 2.4.2 has no per-island interface brush. The mechanisms and scopes:
1. **Support Painting** marks enforcer or blocker facets on the model. A brush or Smart Fill can mark a larger contiguous underside patch (disable `On overhangs only` only when adjacent sloped facets must be included). It can merge nearby islands but cannot paint empty air.
2. **Support enforcer primitives** select the model facets they intersect; they do not create a solid tower or arbitrary pad.
3. **Normal Support expansion** (`support_expansion`) changes the horizontal span of all normal supports, not one island; a small positive test such as 0.5 mm may stabilise micro-islands but can worsen removal. It made negligible difference under Tree Hybrid in a tested project.

For fragile micro-interfaces prefer: paint a larger contiguous underside contact where geometry permits, reduce interface speed, slice, inspect the `Support interface` toolpaths; use global expansion only if painting cannot enlarge enough; if no adjacent facets exist use controlled expansion or purpose-built sacrificial geometry.

### 3.1 Bridging onto breakaway walls drawn in the model

For supports that are part of the mesh, not slicer supports; their geometry is in the `cad-modeling-and-reverse-engineering` skill (design and fit gates). Tried with OrcaSlicer 2.5.4, PLA and the PETG/PLA pair, 0.2 mm layers (the closed plate also 0.3 mm), 0.4 mm nozzle. Set on that object only:

- Supports off.
- `extra_perimeters_on_overhangs` off. On, it drew closed loops hanging in the air instead of straight bridges. Keep it per object: off for the whole plate, a neighbouring part lost the middle of its slicer support, in a profile that did not support bridges (`bridge_no_support=1`).
- `bridge_angle` explicit, so lines run across the walls. Left automatic (0), they ran along the walls, in the air: under the part the slicer saw only the tiny teeth. With `align_infill_direction_to_model` and `relative_bridge_angle` off, as in these prints, the angle is measured against the bed: walls front to back take 180° (exactly horizontal), after turning the part 35° it needs 35°. With the first on, Orca adds that turn itself (read in the source, not tried).
- `thick_bridges` off with a 0.2 mm gap, because a 0.4 mm strand would fill it (reasoned, not printed).
- In the preview, check two layers: in the gap layer every tooth needs a path, and the first part layer above it must be straight lines from wall to wall.

A closed two-material plate has no teeth and no gap. Make the support a separate object from the part, its body and top each with their own filament, with `interface_shells=1` so that the floor under the top material is solid (without it, sparse infill and a hole in a slice), outer walls before inner, and walls, solid infill and top surface at 40 mm/s at 0.2 mm layers (top material at 30 mm/s in the 0.3 mm print). These speeds may miss the first top-material layer: check by feature type (section 2). `extra_perimeters_on_overhangs` off and `bridge_angle` go on the part. No prime tower on a toolchanger; under a PLA part the bed rule and the travel check of section 2 apply.

Bridge flow 0.9 reduced sag by only 0.10 mm in one print (0.40 to 0.30 mm at mid depth): not adopted.

## 4. Tree-support diagnostic pattern

With `On build plate only` disabled, branches may start on the model or run close to its sides. A branch-side region is controlled by XY clearance, not interface logic, so it may legitimately use the body material. If it appears to fuse:
1. Reproduce from a sibling saved with the failing setting (a project saved with `On build plate only` enabled does not preserve the failure).
2. Inspect layers by Filament or Tool and by feature type: top interface, bottom interface, body or lateral proximity.
3. Confirm top and bottom interface counts and Z distances independently; temporarily disable `flush_into_support`.
4. Check or cautiously increase `support_object_xy_distance` (about 0.40–0.50 mm is a practical diagnostic range for a 0.4 mm nozzle).
5. Compare Tree Hybrid with Normal/Snug (often more predictable when supports must start on the model, though it may use more material). On highly organic geometry Normal/Snug may produce thin contacts on hundreds of layers and many isolated material starts while Tree Hybrid consolidates them into fewer caps; compare generated toolpaths, not style names. Tree Strong can keep the same interface topology with an unnecessarily dense body; Tree Organic can stay solver-fragile.
6. Treat repeated `Potentially lost branch!, critical: 1` messages as topology warnings even if export succeeds.
7. Require a real sliced-preview comparison before calling it a slicer bug.

**Threshold angle:** support generates for overhangs whose slope angle is **below** the threshold. Lower means fewer supported slopes, fewer tiny PETG islands and fewer tool changes, but may leave decorative surfaces unsupported. Run isolated A/B slices (for example 30°, 25°, 20°) and choose by the user's quality-versus-cleanup priority. In one validated organic project 30° was the quality-first baseline, 25° a credible compromise that dropped some 25–30° slopes, and 20° removed too much decorative support; time, material and tool changes fell steadily.

## 5. Support roots that appear to start in the air

Orca does not simulate molten filament. It builds layer masks from model and support clearances and assumes a first support path can bridge or sag onto the model across the contact gap; this is intentional (zero gap with same-material support can weld). Distinguish `support_bottom_z_distance` (vertical release gap), `support_object_xy_distance` (lateral mask), `support_interface_bottom_layers` (fine interface paths at the root) and `support_object_first_layer_gap` (in 2.4.2 it affects the object's first layer at the plate, not a root born high on the model). On a sloped wall the combined masks can leave a tiny root island whose nearest model extrusion is lateral on the current layer but directly below only two or more layer centres later: valid to the slicer, physically fragile.

Layer-local birth test (aggregate projections are insufficient): parse extrusion paths per `;LAYER_CHANGE`/`;Z:` and rasterise `Support`, `Support interface` and model paths separately. For each support component on layer N compare with support on N-1 (tolerance covering line radius plus allowed tree motion), require overlap with support on N+1..N+3, classify the birth as body or bottom-interface dominated, search model paths on N through about N-6 and report nearest XY distance and Z delta, and render locally. A component with no support below, future continuity and a model overlap 0.4 mm lower at 0.2 mm layers is an intentional one-layer release bridge, not a physically anchored path. Raster area is a diagnostic proxy.

Safe A/B order (isolated changes before combinations): bottom interface layers to 0 keeping normal Z and XY; smaller bottom Z; smaller XY gap; zero bottom interface plus smaller XY; branch-diameter changes last. Rules: a same-material bottom interface can turn a tree root into fine rectilinear micro-islands and zeroing it often yields a wider closed body loop that still detaches; a smaller requested Z gap may quantise to the same layer separation (verify emitted Z values, not the GUI decimal); smaller XY clearance may barely reduce births and worsen removal; `Bottom Z = 0` is not a generic fix for same-material support; a larger branch diameter can crash the Tree solver on tight organic geometry (a nonzero return or missing G-code rejects the variant); `On build plate only` can delete internal supports that cannot route from the bed.

Selection: choose on birth counts and small-birth area distribution, local geometry at failing coordinates, interface components and weak or critical coverage heuristics, tool changes, time, material, lost-branch warnings and removal access. Prefer the least invasive variant that turns fragile interface strings into coherent body feet. Install only a sibling: re-hash the live source, verify all ZIP members except `Metadata/project_settings.config` are byte-identical, require an exact declared settings diff, copy without clobbering, read back CRC and SHA-256. A small physical test remains the final proof of adhesion, removal and marking.

## 6. Local opacity underlay below a painted top surface

Use when a light painted surface is one sliced layer thick over a dark base. Prove the real per-layer stack at a world XY first: freeze the input identity, slice that exact copy retaining G-code, map display layers to `;LAYER_CHANGE`/`;Z:` (do not assume zero- or one-based numbering), decode tool colours from `filament_colour` or the G-code config (Preview hue and tooltip colour can disagree), parse positive-extrusion segments per layer including `G2/G3` at the target XY, and confirm the stack (for example `T0,T0,T1`).

Version-specific pitfalls seen in 2.4.2: `interface_shells=1` may add shells without changing the material stack at a painted boundary; a global `internal_solid_filament_id` can lose to painted-region segmentation; `Metadata/layer_config_ranges.xml` with `internal_solid_filament_id` segfaulted in one project (gate with an actual slice); a parameter modifier can keep selector metadata and still fail to override painted segmentation; a fully enclosed overlapping part may be merged into the main solid; a closed nested cavity can be repaired back into the main solid, so a local material part must reach the external surface; raising global top-shell layers adds time and material without changing assignment.

Local surface-open material part: building, aligning and positioning the closed solid is geometry work, so do it in the geometry workflow (or a qualified geometry backend), not as a slicer setting. Printing decides opacity and material intent and verifies the resulting slice. Steps: build a small closed part assigned to the desired filament for all roles, align to the local normal, extend inward to the desired opacity depth, let its top reach the existing surface by a controlled amount, keep its maximum Z below the plane that would create the next display layer, slice and require consecutive desired-tool coverage at the exact XY with no overlap by the other tool, and inspect local per-layer renders to confirm it connects to the painted area. What printing proves is the slice, not the solid: prove quantisation in G-code. Without a geometry workflow or qualified backend that can really build and position the solid, this is not a finished geometry repair; report it as provisional or NOT DONE, not as a settings change. Canonicalise with the same slicer version, slice the canonical file again (do not reuse pre-round-trip G-code), and verify the exact stack and roles, no added material on the next layer, unchanged layer count and maximum Z, no solver crash and ZERO validation failures (`FAIL: 0` when the validator reports that field), an empty settings diff unless intended, identical original paint-token counts, the added part still `normal_part` with correct extruder IDs, and ZIP CRC and SHA-256 after installation under a new filename. Increasing purge or flush cannot create colour depth; Preview hue alone does not prove tool assignment; a parser-successful file is not enough.

## 7. Experimental minimum-interface-path feature (if developing a slicer change)

Plugin check first (as of 2026-12-13): OrcaSlicer 2.5.0 (stable, 2026-11-07; latest stable seen 2.5.3, 2026-11-28, per the [GitHub releases](https://github.com/OrcaSlicer/OrcaSlicer/releases)) has a Python plugin system with script, pages and slicing-pipeline plugins ([docs](https://www.orcaslicer.com/wiki/developer_reference/plugin_development/plugin_development.html)). The docs call `orca.host` (analysis, reporting, export) "read-only access to the running slicer", while pipeline plugins "can mutate the live slicing graph and affect generated output" ([slicing API](https://www.orcaslicer.com/wiki/developer_reference/plugin_development/api_reference/slicing.html)). A `posSlice` plugin can edit object slices before support generation, which changes support geometry only indirectly. In [`PluginHostSlicing.cpp` at tag v2.5.3](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/slic3r/plugin/host/PluginHostSlicing.cpp) `PrintObject.support_layers()` returns plain `Layer`s ("support-specific fields are not exposed") and `ExtrusionEntity.role` is read-only; that file has no binding to add or edit support layers or support extrusions, or to reassign interface filament (a [third-party issue of 2026-11-17](https://github.com/gittrahan/support-fins/issues/477) reaches the same conclusion). So a plugin cannot enforce a minimum interface size, and a slicer change is still needed. Upstream as of 2026-12-13: [#9688](https://github.com/OrcaSlicer/OrcaSlicer/issues/9688) (minimum-size threshold for interface filament) was closed as not planned and [PR #14232](https://github.com/OrcaSlicer/OrcaSlicer/pull/14232) was closed unmerged, both as stale. Re-check when a newer 2.5.x or 2.6 appears.

The controlling criterion for tiny dissimilar-material interface starts is the **layer-local printable toolpath**, not aggregate 3D island area. Implement by changing legal contact geometry before final path generation, never by G-code post-processing, and never silently fall back from PETG to PLA at zero gap. Keep top and bottom controls separate, `0` preserving present behaviour exactly, and do not delete an unsatisfied contact as a hidden fallback. Work on a personal fork with an `upstream` remote and a dedicated branch; do not open an upstream PR before a reproducible fixture, deterministic slice evidence and physical A/B evidence exist.

Fixtures: (A) a PLA sphere of 30 mm diameter with its lowest point at Z=35 mm, Tree Hybrid, support from the plate only, PLA body, PETG interface, zero top gap, two top interface layers (baseline: one 2.74 mm PETG path of 0.925 mm² on the first interface layer); (B) a bowl plus floating sphere for bottom interface, classified from support geometry and contact surfaces, not merely the interface role or PETG selection (a flat inner floor reliably roots a PETG bottom contact; keep it as a control). A genuine PETG bottom root can form on a shallow external ramp (about 11° at 0.2 mm layers with Tree Hybrid, `support_on_build_plate_only=0`, zero Z gaps, 2 bottom layers) but not at 12.5°, not at 0.3 mm layers in the tested case, not with Tree Organic, and not on an equivalent inner bowl wall; do not claim every sloped wall yields one.

Plan-audit and falsification gates: inspect all positional and index consumers before mutating a polygon vector (in Tree Hybrid `roof_areas` is partitioned by `first_base_roof_area`); prove a legal non-empty donor exists at that exact layer; audit `gap_support_object` and `gap_object_support` separately and reuse existing collision helpers; any pre-fill length estimate must use that layer's flow and the same density and spacing clamping as the filler. With independent support-layer height, the live filler pitch is `resolved_spacing / resolved_density`, not a sum; capture actual inputs at the seam that feeds the filler. Assert the actual `contact_fill_pattern` (a human-facing `rectilinear` label may resolve to the support-base filler; `rectilinear_interlaced` resolved to genuine rectilinear in the tested path) and require `path_count > 0`. A finite synthetic sweep is measurement evidence, not an eligibility proof; no counterexample in a finite family is not a bound. Baseline full tests before edits; test disabled settings against an unset baseline for unchanged G-code; then install a separately named experimental slicer on the printer host (never replacing the stable one) and request same-material A/B prints with close photos and a one-word outcome (held, blobbed, detached, nozzle caught it).

Two further guards. A nonzero same-material gap does not make a micro-path printable, so any fallback needs explicit side-aware material and gap semantics. Use strict TDD with a negative control: a deliberately nominal control carrier must FAIL the live-vs-retired pitch sensitivity assertion before the live off-nominal case is restored; keep the actual-fill, non-empty carrier, pattern and parity checks. Disabled compatibility means unchanged geometry, extrusion and tool order (or a G-code comparison excluding config metadata); a config-metadata-only delta is allowed when new default-0 keys exist, so it is not byte identity against a build that lacks the keys. For a rectilinear test family obtain the actual even and odd interface-ID parities from the same slice, derive their live angles through `SupportParameters`, and include controlled translations perpendicular to the hatch axis. The plan audit also inspects the downstream hole and roof consumers of any polygon vector and has them regression-tested before an early mutation; a geometry-growth feature does not ship without a proven legal expansion path. Before any merge or expand mutation of geometry, require BOTH a defensible per-island decision contract and an attribution boundary; a chained or reordered extrusion path order is not island identity. Stage the work: the first vertical slice is settings and plumbing plus measurement, and a merge-only change follows only once the merge case is reproduced and those two preconditions hold. Behaviour for Normal and Organic contact layers is unproven and needs its own discovery step; do not assume that what holds for the Tree Hybrid seams generalises to it.

Reproducible falsification sweep (diagnostic only): keep top and bottom records separate. Each FFF test slices its own fixture, reads its own live carrier and invokes synthetic `Fill` locally; no shared state across binaries, files, environment, caches or test order. Capture spacing, density, source area, perimeter and hole count at the same filler-input seam. Attack a declared candidate such as `A / pitch + P` with valid thin scanline strips, sub-spacing zero-emission regions, narrow-neck dumbbells, holes/annuli, high-aspect slabs and phase-sensitive/comb forms. Log non-empty results with area, full perimeter including holes, live fill inputs, angle/parity, phase, path count, emitted polyline length and candidate ratio. A real `L > candidate` is an observed falsification. A deliberately sub-spacing region emitting zero paths is a separate overestimate witness, not an accepted positive carrier or a vacuous empty family member. Finding no counterexample in a finite family is not a proof, a bound, a product eligibility rule or permission to mutate geometry. Keep these diagnostics in explicitly selected FFF tests, not normal-suite output.

Before requesting physical A/B prints, run focused FFF tests in random order with multiple seeds and obtain local sliced-preview proof of the intended interface paths and tool/material mapping. This validates the sliced output only; it does not replace the decision/attribution gate or authorise a physical printer operation.

External source and test starting pointers (version- and revision-dependent; verify the actual checkout rather than assuming they are current upstream locations; paths and basenames are as originally noted, not completed here). Normal and Organic interface generation: `src/libslic3r/Support/SupportCommon.cpp`, `SupportMaterial.cpp`, `TreeSupport3D.cpp`. Hybrid, Slim and Strong: `src/libslic3r/Support/TreeSupport.cpp`; mutate the final interface regions in the final trimming, before the area-group code captures raw `ExPolygon*` pointers. Config, UI and invalidation: `PrintConfig.hpp/.cpp`, `Preset.cpp`, `PrintObject.cpp`, `src/slic3r/GUI/Tab.cpp`, `ConfigManipulation.cpp`. Pure geometry property tests belong in `tests/libslic3r`; slicing and G-code properties in `tests/fff_print/test_support_material.cpp` using the existing helpers. Existing interface regularisation is a geometric idiom only: it does not cover contact layers and may clip expansion back to the current footprint.
