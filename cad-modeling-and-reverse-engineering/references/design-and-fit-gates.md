# Printable design, tolerance and deliverable gates

Scale the gates to the deliverable. A one-dimension STL tweak needs the "Print-ready mesh" row only; do not impose the whole table.

## 1. Design for the process (starting points, not standards)

- Orient for the load path: layer interfaces are the weak direction, so avoid critical tensile or bending load across layers when another orientation is feasible.
- Design supports away before adding them: orientation, splitting, or a 45°-class chamfer. Validate any more aggressive overhang or bridge with the actual material and printer.
- At a base that touches the plate, a chamfer gives a predictable printable slope where a bottom fillet would start with a difficult overhang.
- FDM favours simple, blocky functional forms. Decorative "weight-saving" cut-outs can reduce stiffness and add slow perimeters without saving meaningful material once infill is counted.
- Print the edited mating region or critical feature as a coupon before a large assembly. Calibrate tolerance, hole size and clearance in the **target material and orientation**. A quoted clearance (for example a roughly 0.2 mm moving-fit starting heuristic) is a hypothesis, not a reusable standard.
- Horizontal round holes have an unsupported upper arc. For a larger precise hole use a teardrop or roofed profile where function permits, or deliberately designed thin sacrificial bridges. For a precision hole consider undersizing and reaming, then verify tolerance and surface.
- Prefer ordinary hardware where it makes the part simpler and more reliable (bolts, nuts, dowels, heat-set inserts). Design nut pockets for the actual nut and insertion direction. Print-in-place flexures and captured mechanisms need their own clearance, fatigue and material test, not visual plausibility.
- Multicolour and text: put a colour boundary at few layer transitions when possible (side-wall colour or text can cost many swaps, time and purge waste). For small high-contrast text, test the inverse construction (printed field, glyph as gap), and confirm the actual line-width result in the slicer preview.

These heuristics come from practitioner material, for example the public video "Everything I know about 3D Printing" (<https://www.youtube.com/watch?v=gPW_mitgosw>). They do not replace fit coupons, strength calculations or slicer preview; printer, material and a controlled test override them.

Receiving-object geometry: `fit-clearance-and-retention.md`. Threaded or sealing parts, gears: `physical-reverse-engineering.md`. Slicer settings, materials, supports and printer behaviour belong to a printing workflow; hand over orientation and support expectations explicitly.

### 1.1 Candidate: removable CAD support fins

When a deliberately chosen build orientation leaves a part poorly seated or free to sway or twist, consider sacrificial fins after simpler orientation or splitting alternatives. This is a **candidate design pattern**, not a physically validated recipe or a requirement for every model.

- Keep the finished-part source unchanged; create a named manufacturing sibling with separately parameterised fins, broad feet and breakaway contacts. A bed-contact chamfer changes the finished part: do not add it to a mating, sealing or cosmetic surface without an explicit design decision.
- Design in the **final build frame**. Prefer short attachment tines lying in the build-layer plane over tiny slanted towers. A nominal one-layer height or one-extrusion width is a target to inspect, not a fixed dimension: actual extrusion width, minimum feature handling, first/adaptive layer heights and the contacts' Z placement matter.
- A disconnected prop only resists motion towards it; it does not retain the part against moving away. Where attachment is needed, give contacts finite overlap into both bodies rather than tangent-only contact. Consider the fin's own bed footprint and stability during early growth, not only the completed shape.
- Put contacts on explicitly allowed edges or hidden surfaces, never assume every edge tolerates a scar. Preserve mating/sealing lands; provide removal access and a direction that will not damage the part. Long parts may need separated fins to resist twisting rather than a thicker central prop.
- Keep stand-off, contact section and spacing, foot size and placement explicit. Scaling or reorienting the combined model, or changing the intended material/nozzle/layer schedule, invalidates its previous qualification: reassess or regenerate the sacrificial geometry rather than blindly scaling fragile contacts. A single STL does not make the result process-independent or automatically stronger.
- Re-open the export: check intended solid/component count, real connections, no unintended fused surfaces and unchanged functional geometry outside authorised contacts. Then inspect the actual slice for surviving contacts, clearances and layer placement. Horizontal tines alone do not guarantee a continuous extrusion path or no retractions.
- Before relying on clean removal or stability, compare a small coupon with a baseline in the target material and orientation, varying one contact parameter at a time. Geometry checks, slicer acceptance, holding through a print and removal damage are separate results. Printer actions retain the printing workflow's authorisation boundary.

Inspiration: Slant 3D, [How to Design Better Support Fins for 3D Printing](https://www.youtube.com/watch?v=vnn4XeKQobs). Do not inherit its all-machine/material/scaling guarantees; [Arachne's feature-size and variable-width behaviour](https://help.prusa3d.com/article/arachne-perimeter-generator_352769) is one documented reason to verify the actual slice.

### 1.1.1 Breakaway walls under a flat, raised underside

For a flat underside high above the bed that must stay flat and free, when orientation, a 45° chamfer or splitting (section 1) does not remove the need for support. The sibling-file, export and slice checks of 1.1 apply. With PETG and PLA at hand, first make the choice in the `3d-printing-workflows` skill (support reference, two-material support tops). The slicer must bridge straight across the walls: its settings are there too. Without that skill, hand over at least this: extra perimeters on overhangs off, bridge angle across the walls as they lie on the plate (bed frame, with any relative or align-to-model angle option off).

Walls run front to back. The shape that worked:

- One extrusion wide (0.45 mm), joined alternately at front and back into one snake, so below the flare each layer is one stroke.
- Wall axes about 9.5 mm apart, leaving up to about 8 mm of clear bridge at the top. Wider spans with the front edge supported were not tried; about 18 mm between only two side fins sagged 0.82 mm.
- Just under the part each wall flares at 45° to a top 1.26 mm wide (middle wall and links) or 2.1 mm (side walls, outer face flush with the part edge), with 0.4 mm of vertical lip.
- The top stops 0.2 mm (one layer) below the part. Teeth fill that gap and overlap both bodies: 0.8 mm long, 0.6 mm wide, about every 9 mm; the front tooth is 1.2 mm long, so it reaches all three perimeters of the front edge.
- Foot 0.4 mm high, 3 mm wide (2 mm under the links).

Why:

- **Bridge ends.** The slicer ends bridge lines at the inner side of the part's own perimeters. A side fin sized as three of them (3 × 0.42 = 1.26 mm) stopped 0.08 mm short of the ends, and a loop hung down in both prints that had it. Make the side wall's top reach at least about 0.8 mm further in than the perimeters.
- **Front edge.** It sags most, because its perimeters bridge with nothing under them: with two side fins, 0.82 mm there against 0.40 mm at mid depth. Carry a wall or a link right up to that edge.
- **Teeth** should give before the wall does (reasoned from one observation). A separate one-line wall with teeth every 4.4 mm, gripped low, snapped a few layers under the part and left a sliver to remove. The joined walls came off by fingers in one piece at the first try. Tooth spacing, foot width and joining changed together, so which of them helped is not known. Teeth leave small marks.

**Measured**, one print of each variant: a shelf 21 mm wide and 2.4 mm thick, held at the back by a sleeve, front edge free, underside 18 mm above the bed; PLA, 0.2 mm layers, 0.4 mm nozzle, one toolchanger printer, three plates. Sag is thickness minus 2.4 mm at the front edge (at its centre, or 5 mm beside it where a wall stood in the middle).

| Under the shelf | Sag, mm |
|---|---|
| Slicer's normal supports | 0.22 |
| Two side fins, three lines (1.26 mm) wide | 0.82 |
| Three thick fins (side fins 2.1 mm wide over their full height) | 0.17 |
| Four thick fins (same sides) | 0.12 |
| Three separate one-line walls | 0.19-0.20 |
| Joined one-line walls (the shape above) | 0.20-0.23 |

**Slicer estimates** (OrcaSlicer 2.5.4, each part sliced alone), not print times; the larger shelf was not printed.

| Support | Shelf above | 60 × 50 mm shelf, 30 mm up |
|---|---|---|
| Slicer, normal | 21 min 37 s, 8.4 g | 1 h 20 min, 35 g |
| Slicer, tree | not re-sliced with these settings | 2 h 7 min, 27 g |
| Three-line fins | 21 min 32 s, 7.5 g | 1 h 20 min, 29 g |
| Separate one-line walls | 18 min 58 s, 5.9 g | not compared |
| Joined one-line walls | 18 min 4 s, 6.0 g | 1 h, 19 g |

Separate paths cost the time, more than grams do. Each travel between them retracts and z-hops, roughly 0.4 s each (a crude estimate from slicer total minus motion time, 0.8 mm z-hop). A three-line wall slices into several paths per layer, a one-line wall into one, joined walls into one altogether.

**Two-material top (PETG and PLA): a closed plate, no teeth.** The same joined walls, 9.87 mm apart, flare at about 45° towards 4.2 mm into a plate under the whole underside: 3 layers in the wall's material, then 4 in the other one, touching the part (no gap). The plate bridges about 6 mm between flares, reaches 1.47 mm past the free edges and stops 1 mm short of the wall the shelf is attached to. That 1 mm left a groove in the underside and, in one print, caught a strand.

**Also printed at 0.3 mm layers** (one print, PETG part, PLA top: a frame with two side ears, underside 7.8 mm up, about 1260 mm² of contact per side with margins): 3 + 3 layers, blunt plate ends, all PLA at 30 mm/s (why that speed: the `3d-printing-workflows` support reference, section 2). The PLA lay flat and came off by hand without tools; no PLA seen on the part, no visible sag, round holes. Part lines were slightly wavy near their ends, with narrow gaps.

**The snake must follow curved part edges.** In that print the plate followed a concave arc, but the snake below turned a square corner. The plate's inside corner hung up to 4.1 mm from the nearest support (calculated), and its two lowest PETG layers dropped loose strands there; the PLA above still came out flat. Run the outer snake wall parallel to every part edge, arcs included, so the plate never overhangs further there than elsewhere. Before export, compute plate minus flare and check the largest distance.

Why closed (one print, PETG part, PLA top, shelf underside 8 mm up): with only 4.2 mm caps along the walls, open between them, the shelf measured at the front edge 2.35 mm thick over a cap and 2.70 and 2.58 mm between them; over the closed plate 2.38 mm at the centre and visibly even, against 2.4 mm nominal. The part had been turned 35° without correcting the bridge angle, so lines crossed the gaps over about 7 mm and the sag between caps is probably somewhat overstated. Both came off with a little levering, harder than one-material walls, and left no PLA behind. To remove, lever one edge free first and the rest follows; pulling the whole support at once was the hard way. Removal from delicate undersides may be harder (untested).

**Limits:** two shapes: the shelf, and a frame printed once with the closed plate. Printed in PLA alone up to 18 mm tall and in PETG with PLA up to 8 mm tall, the closed plate also at 0.3 mm layers and about 1260 mm² per side. Two materials taller than 8 mm, larger one-material walls and PETG alone are untested. With one material the gain over slicer supports is in slicer-estimated time and material, at about the same measured sag; for the two-material plate, OrcaSlicer's estimates for two PETG-part slices (underside 8 and 30 mm up) show it slower than slicer supports with a PLA top, but lighter.

### 1.2 Printed flexures: snap-fits and living hinges

Both fail the same three ways: too much strain, flex across layer interfaces, a brittle material. Orient so the bend runs along the layers (see "Orient for the load path" above).

- **Size a cantilever snap by strain, not by eye.** For a constant rectangular section, strain at the root is about 1.5 · t · y / L² (t root thickness, y deflection, L length; BASF Snap-Fit Design Manual, which adds a chart-based correction factor Q in the denominator, so this is a first estimate). Keep it below the allowable strain of the material, which is lower for a clip that opens repeatedly than for one that closes once.
- **Levers that lower strain:** a longer arm, a thinner arm, a shallower catch (smaller y), an arm that tapers towards the tip (Bayer/Covestro "Snap-Fit Joints for Plastics"), and a generous fillet at the root, since a sharp root concentrates stress.
- **Material:** brittle PLA tolerates the least strain; PETG or nylon suit clips that open repeatedly. Published allowable strains are for moulded plastics, not printed parts: take no number from them, and validate with a coupon in the target material and orientation.
- **Living hinge:** the material decides most of the life (PLA fails after few cycles; PP, and to a lesser degree PETG, nylon or TPU, last far longer), so validate with a cycle coupon. Print it flat so the extrusion lines run across the fold, continuous from leaf to leaf. Make the web thin and wide, with generous transitions into the leaves and no sharp step at either side.

### 1.3 Compliant press-fits: crush ribs and flex fins

When a rigid part (bearing, magnet, pin, dowel) is pressed into a print, a plain round bore with tuned interference depends on the exact hole size, which shifts with printer, spool, material and orientation. A **candidate** alternative: make the bore a clearance fit and carry the grip on compliant features, then validate with a coupon.

- **Two forms:** crush ribs (small axial ribs at the bore wall that deform as the part goes in) or thin cantilevered fins with a relief slot behind each, which flex outward. Both absorb hole-size variation, so the same model may fit more consistently across machines. That is not a guarantee.
- **Orientation and parameters:** run ribs and fins along the bore axis with the axis vertical (along Z), so each prints as a continuous wall layer by layer. Keep count, tip interference, thickness, fin length and relief-slot width as explicit named parameters, and space them evenly so the part is centred.
- **Thin features:** check the slicer layer preview that they survive; variable-width perimeter generators can drop or merge them (section 3, item 3).
- **Validate:** print a coupon in the target material and orientation, changing one parameter at a time. Insertion force, holding grip and centring are separate results. Printed plastic relaxes and creeps, PLA especially, so grip after removing and reseating the part, after time or under heat is its own test. For axial load or heat, add a positive retention feature or adhesive rather than relying on the fins.

Inspiration: Sovynx, [compliant fins for press-fit bearings](https://www.instagram.com/reel/DhLGLQ8gwiM/) (short video). Do not inherit its every-machine fit claim.

## 2. Tolerance and physical measurement

- Measure the real object with the right instrument (calipers, not a ruler, for fits), repeat, note flexible or worn surfaces and record uncertainty next to each value. Prefer several samples.
- The CAD number is nominal. **Compensation for the print process is a separate, measured quantity** (hole shrink, elephant foot, material, nozzle). Do not bake a remembered offset into the geometry without a coupon that supports it.
- Start unknown fits with a coupon family (for example nominal, loose, extra loose) covering only the critical interface. Change one dimension per iteration and log which printed revision each observation refers to.
- A successful PLA fit coupon is not a service qualification: heat, creep, water, pressure and load need their own tests and material choice.

## 3. Functional correctness is not manifoldness

A watertight, positive-volume mesh of the intended components can still be useless (for a part meant to be one solid, that means one component). For anything that inserts, snaps, threads, seals or retains, additionally prove:

1. **Insertion path:** clear width, height and depth along the whole path, including every lip, latch and shelf, against the *exact target mesh or object*, not its bounding box.
2. **Seated state and retention:** the object is held in every orientation it will see; a guide or a gravity shelf is not retention. State any deliberately open direction as a limit.
3. **Printability of the feature itself:** thin features may be manifold yet slice into ribbons; check the slicer layer preview.
4. **Declared support-free or orientation requirements** as an explicit geometry gate.

## 4. Gates by deliverable

| Deliverable | Independent readback (re-open the exported file from disk, ideally with a different reader than the producer) | Slicer gate | Other |
|---|---|---|---|
| Print-ready STL or 3MF (single material) | Units, scale and bounds as intended; intended component count (one for a single part), each printed part a closed volume; watertight; consistent winding; positive volume; requested dimension re-measured on the *export* | Imports and slices without repair prompts; layer preview shows thin features solid | Hash source and output |
| Parametric source plus exports | Re-run the generator from its parameters and compare; effective parameters recorded | As above for each exported mesh | Package source, parameters and tests or validator with the deliverable |
| STEP (exact geometry for another CAD) | Re-import and verify: solids closed with no free edges and the expected solid count (one for a single part; the specified count and per-solid validity for assemblies and multi-body; intentionally open reference surfaces are checked as surfaces, not rejected); volume and bounds against source | n/a | History is not included |
| Painted or multi-part project 3MF | Paint-token counts, part count, transforms and metadata values: `painted-3mf-editing.md` | Embedded-settings slice; tool commands in G-code checked | Never claim colour-preserving without these |
| Fit prototype for a physical interface | Dimensions of the exported coupon | Layer preview of the critical feature | Physical result recorded separately from CAD assumptions |
| Public release | Export-readback tests, preview cleanup | Slicer or CI check as needed | Licence, attribution, disclosure: `parametric-prototyping-and-release.md` |

Status words: *structurally validated* when only file and mesh checks ran; *slicer-accepted* only after a real import and slice; *fit-verified* only after a physical test.

## 5. Safe analysis

Use sparse sections, sampled surface queries and bounded-resolution previews. Estimate grid or voxel counts before any dense containment, voxel or Boolean workload and stay inside the resource safeguards in `SKILL.md`.
