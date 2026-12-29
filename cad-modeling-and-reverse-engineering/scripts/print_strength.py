#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d"]
# ///
"""Which print pose of a part is stronger under one load case, where the layers would part, and an STL turned to it.

    uv run print_strength.py mark PART LOAD.json      picture of the fixed and loaded zones, to confirm the load case
    uv run print_strength.py analyse PART LOAD.json   report.md, weak-spots.png, result.npz, one STL per offered pose
    uv run print_strength.py compare PART LOAD.json [COPY...]   compare.md, compare.png, compare.npz: changed copies
                                                               against the part (print_strength_show.py draws them)

Linear and isotropic, with walls, top and bottom layers and infill: it compares poses and finds weak spots; it does not
guarantee a breaking load.
The load-case format and the method are in references/print-orientation-and-strength.md.
"""
import os
import sys

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_var] = "4"  # before numpy: the host may be shared
sys.dont_write_bytecode = True

import argparse
import hashlib
import itertools
import json
import time
from pathlib import Path

import numpy as np
import shapely
import trimesh
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import print_strength_fem as fem

MAX_CELLS, MAX_ELEMENTS, MAX_STATE_ELEMENTS, MAX_MEMORY = 12_000_000, 300_000, 6_000_000, 12 * 2**30
WINDOW_MM = 2.0  # linearisation window, also the margin around fixed and loaded zones that is not scored
EQUAL = 1.15  # poses whose demand is within this factor count as equally strong (grid sensitivity, see the reference)
TIED_EXTRA = 3  # further resting poses tied with the strongest in the screen that are also checked with structure
TILT_GAIN, TILT_DEG = 1.25, 22  # a tilted pose must beat every resting face this close by this much
TURNS = 12  # load positions of an "around" case
SYMMETRY_MISS, SYMMETRY_MM = 0.005, 0.1  # share of surface points a symmetry turn may move off the part, and by how far
THIRD_ELEMENTS = 150_000  # wall / 3 only while it stays this small (minutes matter); else wall / 2
OVERHANG = np.sin(np.radians(50))
# Strength between layers / within layers, per filament type: published hobby tests, sources in the reference.
Z_OVER_X = {"PLA": 0.5, "PLA+": 0.55, "PETG": 0.5, "ABS": 0.4, "ABS-chamber": 0.7, "PC": 0.5, "ASA": 0.3}
# What thicker layers leave of it: standing PLA test hooks, 0.4 mm nozzle, kg over kg at 0.2 mm (source in the reference).
# Thinner than 0.2 mm counts as 1: the small gains measured there are within the scatter.
LAYER_MM, LAYER_Z = (0.2, 0.3, 0.4), (1.0, 18.9 / 29.1, 5.2 / 29.1)
LAYER_MEASURED = (0.05, 0.4)
UNSCORED = "Only voxels at least half wall or skin are scored, so infill and the shell over it are never named as the weak spot."
# How the part is printed; the load case's "print" overrides, "solid": true switches the structure off.
PRINT = {
    "walls": 3, "line_mm": 0.42, "top_layers": 4, "bottom_layers": 4, "layer_mm": 0.2,
    "infill": 0.20, "infill_interior": 0.08, "infill_exponent": 1.5,  # infill at the surface and at the deepest point
}
# Typical data-sheet densities, g/cm3, for the plastic estimate of compare.
DENSITY = {"PLA": 1.24, "PLA+": 1.24, "PETG": 1.27, "ABS": 1.04, "ABS-chamber": 1.04, "PC": 1.2, "ASA": 1.07}
# compare: material added or removed in a keep / keep_out region up to KEEP_MM3 is export noise; a region of no
# thickness (a face) is padded by KEEP_PAD; a copy must keep LOST of the voxel nodes of every clamp and load region.
KEEP_MM3, KEEP_PAD, LOST = 0.5, 0.1, 0.9
RESOLVE_ANGLES, RESOLVE_WITHIN = 3, 0.9  # load positions solved again with structure: the worst few of the solid screen
UP = np.array([0.0, 0.0, 1.0])
KINDS = {
    "bulk": "bending or tension within layers",
    "shear": "shear along layers",
    "corner": "layer pull at an inside corner",
    "wall": "layer pull across a thin wall",
}


class Refused(Exception):
    pass


# ---------------------------------------------------------------- inputs


def read_mesh(path):
    path = Path(path)
    if path.suffix.lower() == ".3mf":
        import zipfile

        with zipfile.ZipFile(path) as z:
            models = (z.read(n) for n in z.namelist() if n.endswith(".model"))
            if any(b"paint_color" in data or b"mmu_segmentation" in data for data in models):  # Bambu/Orca, PrusaSlicer
                raise Refused("NOT DONE: painted 3MF; an STL would drop the colours (rotate its build item instead)")
        scene = trimesh.load_scene(path)
        if len(scene.graph.nodes_geometry) != 1:
            raise Refused("NOT DONE: the 3MF holds several objects; export the one part as STL")
        mesh = scene.to_mesh()
    elif path.suffix.lower() == ".stl":
        mesh = trimesh.load_mesh(path)
    else:
        raise Refused("the part must be an STL or a single-object 3MF, in millimetres")
    if not mesh.is_watertight or mesh.volume <= 0:
        raise Refused("the mesh is not a closed solid with outward faces; repair a sibling copy first")
    return mesh


def read_material(given):
    """Z/X from the filament type, or from the user's own X and Z (only those allow a breaking-load estimate)."""
    if "X_MPa" in given or "Z_MPa" in given:
        x, z = given.get("X_MPa", 0), given.get("Z_MPa", 0)
        if not (x > 0 and z > 0):
            raise Refused("own material values need both X_MPa and Z_MPa, positive")
        why = "your own X and Z, taken as measured at your layer height"
        return {"name": given.get("type", "own values"), "k": z / x, "X_MPa": x, "why": why}
    kind = given.get("type", "PLA")
    if kind not in Z_OVER_X:
        raise Refused(f"no default for filament type {kind!r}: use one of {', '.join(Z_OVER_X)}, or give X_MPa and Z_MPa")
    return {"name": kind, "k": Z_OVER_X[kind], "X_MPa": None, "why": f"{kind} default"}


def for_layer_height(material, layer_mm):
    """Scale a filament type's default Z/X to the layer height; the user's own X and Z stay as measured."""
    if material["X_MPa"] is not None:
        return material
    factor = float(np.interp(layer_mm, LAYER_MM, LAYER_Z))
    why = f"{material['why']} {material['k']:.2f} x {factor:.2f} for {layer_mm:g} mm layers, measured on PLA"
    low, high = LAYER_MEASURED
    if not low <= layer_mm <= high:
        why += f"; outside the measured {low:g}-{high:g} mm, so the value at the nearer end"
    return {**material, "k": material["k"] * factor, "why": why}


def read_print(spec):
    """The print structure of a load case, or None for plain solid plastic."""
    if spec.get("solid"):
        return None
    given = spec.get("print", {})
    if set(given) - set(PRINT):
        raise Refused(f'unknown "print" key {sorted(set(given) - set(PRINT))}: use {", ".join(PRINT)}')
    values = {**PRINT, **given}
    if "infill" in given and "infill_interior" not in given:
        values["infill_interior"] = values["infill"]  # a lone "infill" means that density everywhere
    if min(values.values()) < 0 or max(values["infill"], values["infill_interior"]) > 1 or not values["line_mm"] * values["layer_mm"] > 0:
        raise Refused('"print" values must be positive and infill at most 1')
    return values


def read_case(path):
    spec = json.loads(Path(path).read_text(encoding="utf8"))
    try:
        layer_mm = spec.get("print", {}).get("layer_mm", PRINT["layer_mm"])  # solid plastic has layers too
        spec["print"] = read_print(spec)
        spec["material"] = for_layer_height(read_material(spec.get("material", {})), layer_mm)
        regions = [*spec["fixed"], *spec.get("keep", []), *spec.get("keep_out", [])]
        for case in spec["cases"]:
            case["name"]
            for load in case["loads"]:
                regions.append(load["region"])
                kind = load.setdefault("set", "fixed")
                if kind not in ("fixed", "either_sign", "any"):
                    raise Refused(f"unknown load set {kind!r}: use fixed, either_sign or any")
                if kind != "any" and not np.linalg.norm(load["direction"]) > 0:
                    raise Refused("a load direction has zero length")
                if not load["force_N"] > 0:
                    raise Refused("force_N must be positive; the direction carries the sign")
        for region in regions:
            if not {"box", "cylinder"} & set(region):
                raise Refused('a region needs "box" and/or "cylinder"')
            inside(region, np.zeros((1, 3)), 0)  # a mistyped region fails here, not after the voxels
        for case in spec["cases"]:
            if "around" in case:
                turn(0, case["around"])
        if not spec["cases"] or not spec["fixed"]:
            raise Refused("the load case needs at least one fixed region and one case")
    except (KeyError, TypeError) as exc:
        raise Refused(f"load case is missing or mistypes {exc}") from exc
    return spec


def inside(region, points, tolerance):
    """Points in a box and/or cylinder (both given: their intersection), grown by `tolerance` for the voxel stairs."""
    hit = np.ones(len(points), bool)
    if "box" in region:
        low, high = np.array(region["box"], float)
        hit &= ((points >= low - tolerance) & (points <= high + tolerance)).all(1)
    if "cylinder" in region:
        c = region["cylinder"]
        axis = np.array(c["axis"], float) / np.linalg.norm(c["axis"])
        rel = points - np.array(c.get("center", [0, 0, 0]), float)
        along = rel @ axis
        radius = np.linalg.norm(rel - np.outer(along, axis), axis=1)
        for value, key in ((radius, "r"), (along, "along")):
            if key in c:
                hit &= (value >= c[key][0] - tolerance) & (value <= c[key][1] + tolerance)
    return hit


def fixed_test(spec, tolerance):
    return lambda p: np.logical_or.reduce([inside(r, p, tolerance) for r in spec["fixed"]])


def choose_h(mesh, wall, h=None):
    """Voxel size and a warning. Refuses before anything is allocated."""

    def fits(size):
        cells, elements = fem.estimate(mesh, size)
        return cells <= MAX_CELLS and elements <= MAX_ELEMENTS

    def refuse(size):
        cells, elements = fem.estimate(mesh, size)
        raise Refused(
            f"over budget before allocation: h = {size:.3g} mm needs about {cells:,} grid cells (limit {MAX_CELLS:,}) "
            f"and {elements:,} elements (limit {MAX_ELEMENTS:,})"
        )

    if h:
        if not fits(h):
            refuse(h)
    elif wall:
        if fits(wall / 3) and fem.estimate(mesh, wall / 3)[1] <= THIRD_ELEMENTS:
            h = wall / 3
        else:
            h = next((wall / n for n in (2, 1) if fits(wall / n)), None) or refuse(wall)
    else:
        raise Refused('give "wall_mm" (thinnest loaded wall) in the load case, or --h')
    under = bool(wall) and h > wall / 2 + 1e-9
    return h, "walls under-resolved, ranking only" if under else ""


# ---------------------------------------------------------------- solve


def directions_26():
    d = np.array([v for v in itertools.product((-1, 0, 1), repeat=3) if any(v)], float)
    return d / np.linalg.norm(d, axis=1)[:, None]


def combos(load):
    """Weights on the load's unit solves (x, y, z for "any", else its one direction), one row per sampled direction."""
    if load["set"] == "any":
        return load["force_N"] * directions_26()
    signs = [1.0] if load["set"] == "fixed" else [1.0, -1.0]
    return load["force_N"] * np.array(signs)[:, None]


def lattice(nodes, origin, h):
    """One integer per node of the voxel lattice through `origin`."""
    i = np.round((nodes - origin) / h).astype(np.int64) + 100_000
    return (i[:, 0] * 1_000_000 + i[:, 1]) * 1_000_000 + i[:, 2]


def print_field(grid, h, structure):
    """Per voxel: the share inside walls and skins, and the infill density of the rest."""
    share = fem.wall_share(
        grid, h, structure["walls"] * structure["line_mm"],
        structure["top_layers"] * structure["layer_mm"], structure["bottom_layers"] * structure["layer_mm"],
    )
    return share, fem.infill_density(grid, h, structure["infill"], structure["infill_interior"])


def load_states(spec, cases):
    """Load states superposed for load positions of these case indices; times the elements, MAX_STATE_ELEMENTS limits it."""
    return sum(int(np.prod([len(combos(load)) for load in spec["cases"][c]["loads"]])) for c in cases)


def turn(degrees, around):
    return trimesh.transformations.rotation_matrix(np.radians(degrees), around["axis"], around.get("center", [0, 0, 0]))


def symmetry(mesh, around, fixed):
    """Largest divisor m of TURNS with part and clamps unchanged by a turn of 360/m about the axis."""
    points = trimesh.sample.sample_surface(mesh, 3000, seed=1)[0]
    held = fixed(points)
    for m in (12, 6, 4, 3, 2):
        moved = trimesh.transform_points(points, turn(360 / m, around))
        if (fixed(moved) != held).mean() > SYMMETRY_MISS:
            continue
        if (trimesh.proximity.closest_point(mesh, moved)[1] > SYMMETRY_MM).mean() <= SYMMETRY_MISS:
            return m
    return 1


class Solution:
    """Unit solves of every load (at every load position), linearised once; states are superposed on demand.

    As the screen: solid plastic in the source frame. As the check of one pose: voxels in that pose's print frame
    (`pose`, source to print), walls, skins and infill from `structure`, and only the given load positions
    (`chosen`: (case index, rotation of the load) pairs). Loads, regions and `centres` stay in source coordinates.

    To compare a changed copy: `origin` is the source's grid corner and `base` the source's voxel nodes, both in the
    frame solved in. The copy is then held and loaded only at nodes the source has, and the zones left out around
    them are the source's, so added material neither joins a clamp nor moves what is scored.
    """

    def __init__(self, mesh, spec, h, log=print, pose=None, structure=None, chosen=None, origin=None, base=None):
        self.spec, self.h, self.mesh = spec, h, mesh
        pose = np.eye(4) if pose is None else pose
        source = np.linalg.inv(pose)
        tolerance = 0.6 * h
        plan = []  # (case index, load position, turns of the symmetric part that go with it)
        self.symmetry = []  # (case name, m) of the "around" cases
        if chosen is None:
            for c, case in enumerate(spec["cases"]):
                turns, positions = [np.eye(4)], [np.eye(4)]
                if "around" in case:
                    # The load at any angle = a few load positions within one symmetry sector, times the symmetry turns.
                    m = symmetry(mesh, case["around"], fixed_test(spec, tolerance))
                    positions = [turn(i * 360 / TURNS, case["around"]) for i in range(TURNS // m)]
                    turns = [turn(j * 360 / m, case["around"]) for j in range(m)]
                    log(f"{case['name']}: {m}-fold symmetry, {len(positions)} load position(s)")
                    self.symmetry.append((case["name"], m))
                plan += [(c, position, turns) for position in positions]
        else:
            plan = [(c, position, [np.eye(4)]) for c, position in chosen]
        _, elements = fem.estimate(mesh, h)
        total = load_states(spec, [c for c, _, _ in plan])
        if total * elements > MAX_STATE_ELEMENTS:
            larger = np.ceil(10 * (mesh.volume * total / MAX_STATE_ELEMENTS) ** (1 / 3)) / 10
            raise Refused(f"{total} load states x {elements:,} elements is over budget: use fewer 'any' loads or cases, or --h {larger:g}")

        turned = mesh.copy()
        turned.apply_transform(pose)
        grid, lo = fem.voxelise(turned, h, origin)
        softness, self.density = None, None
        if structure:
            share, infill = print_field(grid, h, structure)
            self.density = share + (1 - share) * infill  # plastic per volume of each voxel
            softness = np.maximum(share + (1 - share) * infill ** structure["infill_exponent"], 1e-3)
        held = fixed_test(spec, tolerance)
        known = None if base is None else lattice(base, origin, h)

        def on_source(p):
            return np.ones(len(p), bool) if known is None else np.isin(lattice(p, origin, h), known)

        self.model = model = fem.Model(grid, lo, h, lambda p: held(trimesh.transform_points(p, source)) & on_source(p), softness)
        self.grid, self.lo = grid, lo
        if model.dropped > 0.001 * len(model.el):
            log(f"warning: kept the largest solid body, left out {model.dropped} voxels")
        centres = lo + (model.el + 0.5) * h
        self.centres = trimesh.transform_points(centres, source)
        solid = share[tuple(model.el.T)] >= 0.5 if structure else np.ones(len(model.el), bool)
        self.core_share = 1 - (share[tuple(model.el.T)].mean() if structure else 1)
        self.printed = self.density[tuple(model.el.T)].mean() if structure else 1.0  # plastic per volume
        log(f"h {h:.3g} mm, {len(model.el):,} elements, {int(model.fixed.sum()):,} held nodes")
        window = fem.Window(model.el, h, WINDOW_MM, solid)
        reference = model.nodes if base is None else base  # where the zones that are not scored lie
        reference_source = trimesh.transform_points(reference, source)
        reference_held = held(reference_source)
        near_fixed = cKDTree(reference[reference_held]).query(centres)[0] <= WINDOW_MM
        nodes_source = trimesh.transform_points(model.nodes, source)
        usable = on_source(model.nodes) & ~model.fixed
        self.blocks, self.arrays = [], {}  # arrays: unit displacements and stresses for result.npz
        self.positions = []  # per block: (case index, load position)
        self.zones = []  # per block: the loaded nodes of each load
        for p, (c, position, turns) in enumerate(plan):
            case = spec["cases"][c]
            unit, loaded, zones = [], np.zeros(len(reference), bool), []
            for i, load in enumerate(case["loads"]):
                home = trimesh.transform_points(nodes_source, np.linalg.inv(position))
                nodes = inside(load["region"], home, tolerance) & usable
                if nodes.sum() <= 3:
                    raise Refused(f"{case['name']}: a load region selects {int(nodes.sum())} free voxel nodes; enlarge it")
                loaded |= inside(load["region"], trimesh.transform_points(reference_source, np.linalg.inv(position)), tolerance) & ~reference_held
                zones.append(nodes)
                base = np.eye(3) if load["set"] == "any" else [np.array(load["direction"], float) / np.linalg.norm(load["direction"])]
                fits = []
                for j, direction in enumerate(base):
                    force = np.zeros_like(model.nodes)
                    force[nodes] = pose[:3, :3] @ position[:3, :3] @ direction / nodes.sum()
                    u, stress = model.solve(force)
                    self.arrays[f"u_{p}_{i}_{j}"] = u.astype(np.float32)
                    self.arrays[f"s_{p}_{i}_{j}"] = stress.astype(np.float32)
                    fits.append(window.fit(stress).astype(np.float32))
                    log(f"  solved {case['name']}: position {p}, load {i}, direction {j}")
                unit.append(np.array(fits))
            scored = solid & ~near_fixed & (cKDTree(reference[loaded]).query(centres)[0] > WINDOW_MM)
            if not scored.any():
                raise Refused(f"{case['name']}: nothing is left to score outside the fixed and loaded zones")
            self.blocks.append((case, [t[:3, :3] for t in turns], unit, scored))
            self.positions.append((c, position, turns))
            self.zones.append(zones)

    def states(self):
        """Yield (block index, turns, scored, corner stresses (scored, 8, 6)) for every load state."""
        # evaluated at the voxel corners: voxel centres sit h/2 under the surface and read bending low
        half = np.array([[1, *(s * self.h / 2)] for s in fem.CORNERS * 2 - 1], np.float32)
        for b, (case, turns, unit, scored) in enumerate(self.blocks):
            for weights in itertools.product(*[combos(load) for load in case["loads"]]):
                fit = sum(np.tensordot(w.astype(np.float32), u[:, scored], 1) for w, u in zip(weights, unit))
                yield b, turns, scored, half @ fit


# ---------------------------------------------------------------- scoring


def tensor(voigt):
    return voigt[..., [[0, 3, 5], [3, 1, 4], [5, 4, 2]]]


def demand(stress, n, k):
    """For build directions n (3, r) on stresses (p, 3, 3), each (p, r): tension across layers, shear along them,
    tension within them, and the demand on the layers in units of stress printed lying (k = Z/X).

    The demand is the root of the sum of squares of (across and along) / k and within; the reference compares it with
    published tilted coupons. Within is the largest principal tension of the stress projected into the layer plane.
    """
    traction = stress @ n
    normal = (traction * n).sum(1)
    squared = (traction**2).sum(1)
    shear = np.sqrt(np.maximum(squared - normal**2, 0))
    pull = np.maximum(normal, 0)
    trace = np.trace(stress, axis1=1, axis2=2)[:, None] - normal  # of the projected stress: its two principal values
    norm = (stress**2).sum((1, 2))[:, None] - 2 * squared + normal**2  # add up to this, their squares to this
    within = np.maximum(trace + np.sqrt(np.maximum(2 * norm - trace**2, 0)), 0) / 2
    return pull, shear, within, np.sqrt((pull**2 + shear**2) / k**2 + within**2)


class Scorer:
    """D(n) = the largest, over all scored points and states, of the demand on the layers (see `demand`) and of the
    principal tension whatever its direction."""

    def __init__(self, solution):
        k = self.k = solution.spec["material"]["k"]
        self.bound = np.sqrt(1 + 1 / k**2)  # no demand exceeds this times the spectral norm: across <= norm, within <= norm
        self.bulk = 0.0
        pools = {}
        for _, turns, _, corners in solution.states():
            t = tensor(corners.reshape(-1, 6))
            values = np.linalg.eigvalsh(t)
            self.bulk = max(self.bulk, float(values[:, -1].max()))
            rho = np.abs(values).max(1)
            keep = rho * self.bound > self.bulk  # no other point can ever exceed the floor
            pool = pools.setdefault((np.round(turns, 6) + 0.0).tobytes(), [turns, [], []])
            pool[1].append(t[keep])
            pool[2].append(rho[keep])
        self.groups = []
        for turns, stresses, rhos in pools.values():
            stress, rho = np.concatenate(stresses), np.concatenate(rhos)
            keep = np.flatnonzero(rho * self.bound > self.bulk)
            order = keep[np.argsort(-rho[keep])]
            self.groups.append((turns, stress[order], rho[order]))

    def __call__(self, n):
        best = self.bulk
        for turns, stress, rho in self.groups:
            turned = np.array([r.T @ n for r in turns], np.float32).T
            for start in range(0, len(rho), 4096):  # sorted by spectral norm, which bounds the demand: stop early
                if rho[start] * self.bound <= best:
                    break
                best = max(best, float(demand(stress[start : start + 4096], turned, self.k)[3].max()))
        return best


# ---------------------------------------------------------------- poses


def sphere(count=300):
    z = 1 - (2 * np.arange(count) + 1) / count
    a = np.arange(count) * np.pi * (3 - 5**0.5)
    points = np.stack([np.sqrt(1 - z**2) * np.cos(a), np.sqrt(1 - z**2) * np.sin(a), z], 1)
    return np.vstack([points, np.eye(3), -np.eye(3)])


def resting_faces(mesh, minimum=10.0):
    """Build directions that put a stable convex-hull face with real contact on the plate."""
    hull = mesh.convex_hull
    com = mesh.center_mass
    found = []
    for i in np.argsort(-hull.area_faces):
        out = hull.face_normals[i]
        if any(out @ other > np.cos(np.radians(1)) for other, _ in found):
            continue
        level = (hull.vertices @ out).max()
        contact = mesh.area_faces[(mesh.face_normals @ out > 0.999) & (mesh.triangles_center @ out > level - 0.05)].sum()
        if contact < minimum:
            continue
        u = np.cross(out, [1, 0, 0] if abs(out[0]) < 0.9 else [0, 1, 0])
        u /= np.linalg.norm(u)
        plane = np.stack([u, np.cross(out, u)])
        base = shapely.MultiPoint(hull.vertices[hull.vertices @ out > level - 0.05] @ plane.T).convex_hull
        if base.area >= minimum and base.contains(shapely.Point(plane @ com)):
            found.append((out, contact))
    return [-out for out, _ in sorted(found, key=lambda f: -f[1])[:40]]


class Supports:
    """Support envelope (cm3, sampled), bed contact (mm2), height and footprint of a build direction."""

    def __init__(self, mesh, bed):
        self.mesh, self.bed = mesh, bed
        self.points, faces = trimesh.sample.sample_surface(mesh, 60000, seed=0)
        self.normals = mesh.face_normals[faces]
        self.area = mesh.area / len(self.points)

    def __call__(self, n, cell=2.0):
        floor = (self.mesh.vertices @ n).min()
        u = np.cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0])
        u /= np.linalg.norm(u)
        z = self.points @ n - floor
        facing = self.normals @ n
        ij = np.floor(self.points @ np.stack([u, np.cross(n, u)]).T / cell).astype(np.int64)
        _, column = np.unique(ij[:, 0] * 100_000 + ij[:, 1], return_inverse=True)
        order = np.lexsort((z, column))
        offset = column[order] * (z.max() + 1)  # one running maximum per column of the up-facing surface below
        below = np.maximum.accumulate(np.where(facing[order] > 0.1, z[order], 0) + offset) - offset
        over = (facing[order] < -OVERHANG) & (z[order] > 0.3)
        volume = ((z[order] - below) * np.abs(facing[order]))[over].sum() * self.area
        bottom = (self.mesh.face_normals @ n < -0.999) & (self.mesh.triangles_center @ n - floor < 0.05)
        return volume / 1000, self.mesh.area_faces[bottom].sum(), z.max()

    def rotation(self, n):
        """A transform that points n up and fits the bed, or None."""
        base = trimesh.geometry.align_vectors(n, UP)
        vertices = trimesh.transform_points(self.mesh.vertices, base)
        for degrees in range(0, 180, 5):
            spin = trimesh.transformations.rotation_matrix(np.radians(degrees), UP)
            moved = trimesh.transform_points(vertices, spin)
            if (np.ptp(moved[:, :2], axis=0) <= self.bed + 1e-6).all():
                return spin @ base
        return None


def candidates(mesh, score, supports):
    """(the file's own pose or None, the poses that may be offered)."""
    cache = {}

    def pose(n, kind):
        key = tuple(np.round(n, 4))
        if key not in cache:
            rotation = supports.rotation(n)
            support, contact, height = supports(n)
            cache[key] = dict(n=n, kind=kind, D=score(n), support=support, contact=contact, height=height, rotation=rotation)
        return cache[key]

    own = pose(UP, "file")
    rest = [own] + [pose(n, "face") for n in resting_faces(mesh) if n @ UP < 0.999]
    rest = [p for p in rest if p["rotation"] is not None]
    faces = [(p["n"], p["D"]) for p in rest]
    tilted = []
    for n in sphere():
        if any(face @ n > 0.999 for face, _ in faces):
            continue
        value = score(n)
        near = [d for face, d in faces if face @ n > np.cos(np.radians(TILT_DEG))]
        if all(d >= TILT_GAIN * value for d in near) and supports.rotation(n) is not None:
            tilted.append((value, n))
    pool = list(rest)
    lowest = min((v for v, _ in tilted), default=np.inf)
    if lowest * EQUAL < min((p["D"] for p in rest), default=np.inf):
        close = [pose(n, "tilted") for v, n in tilted if v <= lowest * 1.03]
        pool.append(min(close, key=lambda p: (p["support"], p["D"])))
    if not pool:
        raise Refused("no pose of this part fits the bed")
    return own if own["rotation"] is not None else None, pool


def select(own, pool):
    """Strongest, fewest supports and in between; "keep" when the file's pose is as strong and needs no more support.

    Returns (keep, [(label, pose)]); the first entry is the recommendation. A tilted pose has no face on the bed and
    never leads: one clearly stronger than every resting pose is an extra last entry.
    """
    tilted = [p for p in pool if p["kind"] == "tilted"]
    pool = [p for p in pool if p["kind"] != "tilted"] or tilted  # or: nothing rests on a face within the bed
    low = min(p["D"] for p in pool)
    strongest = min((p for p in pool if p["D"] <= low * EQUAL), key=lambda p: (p["support"], p["D"]))
    least = min(p["support"] for p in pool)
    fewest = min((p for p in pool if p["support"] <= least + 0.5), key=lambda p: (p["D"], p["support"]))
    # against the pose that would be advised, not the lowest D: within EQUAL of it, more support buys nothing
    keep = own is not None and own["D"] <= strongest["D"] * EQUAL and own["support"] <= strongest["support"] + 0.5
    extra = [("stronger if tilted", p) for p in tilted if p["D"] * EQUAL < low]
    if keep:
        offered = [("keep as is", own)]
        if fewest["support"] < own["support"] - 0.5:
            offered.append(("fewest supports", fewest))
        return keep, offered + extra
    offered = [("strongest resting" if extra else "strongest", strongest)]
    if strongest["support"] - fewest["support"] > 0.5:  # a mirror twin of the strongest saves nothing
        offered.append(("fewest supports", fewest))
        span_d, span_s = fewest["D"] - strongest["D"], strongest["support"] - fewest["support"]
        if span_d > 0 and span_s > 0:

            def cost(p):
                return (p["D"] - strongest["D"]) / span_d + (p["support"] - fewest["support"]) / span_s

            middle = [p for p in pool if p["D"] < fewest["D"] / EQUAL and p["support"] < strongest["support"] - 0.5]
            if middle and cost(best := min(middle, key=cost)) < 1:
                offered.append(("in between", best))
    return keep, offered + extra


def describe(p):
    up = ", ".join(f"{v:.2f}" for v in np.round(p["n"], 2) + 0.0)
    kind = {"file": "as in the file", "face": "resting on a face", "tilted": "tilted, needs feet or fins"}[p["kind"]]
    return f"{kind} (source [{up}] points up)"


def worst_positions(solution, n):
    """The load positions that decide D(n) in the screen: [(case index, rotation of the load)], worst first."""
    k = solution.spec["material"]["k"]
    values = {}
    for b, turns, _, corners in solution.states():
        c, position, spins = solution.positions[b]
        case = solution.spec["cases"][c]
        t = tensor(corners.reshape(-1, 6))
        layers = demand(t, np.array([r.T @ n for r in turns], np.float32).T, k)[3].max(0)
        tension = np.linalg.eigvalsh(t)[:, -1].max()
        axis = np.array(case["around"]["axis"], float) if "around" in case else None
        along = axis is not None and abs(axis @ n) / np.linalg.norm(axis) > 0.999
        for j, value in enumerate(layers[:1] if along else layers):  # turns about n itself are all the same print
            score = (max(float(value), float(tension)), float(value))  # the floor ties positions: layers decide
            values[b, j] = max(values.get((b, j), (0, 0)), score)
    ranked = sorted(values, key=values.get, reverse=True)[:RESOLVE_ANGLES]
    chosen = []
    for b, j in ranked:
        if values[b, j][0] >= RESOLVE_WITHIN * values[ranked[0]][0]:
            c, position, spins = solution.positions[b]
            chosen.append((c, spins[j] @ position))
    return chosen


def over_budget(parts, states, size):
    """The limits a voxel size would exceed for any of these (mesh, pose) parts, as text; empty when all fit."""
    cells, elements = np.max([fem.estimate(mesh, size, pose) for mesh, pose in parts], axis=0)
    budget = ((cells, MAX_CELLS, "grid cells"), (elements, MAX_ELEMENTS, "elements"), (states * elements, MAX_STATE_ELEMENTS, "load states x elements"))
    return "; ".join(f"{value:,} {name}, limit {limit:,}" for value, limit, name in budget if value > limit)


def structure_h(parts, spec, chosen, h):
    """(voxel size, warning) for the check of these (mesh, pose) parts, sized on each as turned, before allocating.

    `chosen` holds the load positions solved again for each part. Fine enough for the thinnest skin if the budget
    allows, else h, else (None, why): then nothing is checked.
    """
    structure = spec["print"]
    skins = [structure["walls"] * structure["line_mm"], structure["top_layers"] * structure["layer_mm"], structure["bottom_layers"] * structure["layer_mm"]]
    wanted = min([h] + [skin / 2 for skin in skins if skin > 0])
    states = max(load_states(spec, [c for c, _ in positions]) for positions in chosen)
    if not over_budget(parts, states, wanted):
        return wanted, ""
    if wanted < h and not over_budget(parts, states, h):
        return h, (
            f"skins not resolved: that needs voxels of {wanted:.2g} mm ({over_budget(parts, states, wanted)}), "
            f"so the figures with structure use {h:.3g} mm and are only approximate, "
            "and the kind of a weak spot (between layers or within) may be wrong too"
        )
    return None, f"walls and infill were not checked: at {h:.2g} mm voxels a turned part needs {over_budget(parts, states, h)}; all figures are for solid plastic"


# ---------------------------------------------------------------- weak spots


def voxel_demand(solution, n, states=None):
    """Per voxel for build direction n: the governing demand with its pull, shear, in-layer tension and block.

    `states` limits it to these, as `solution.states()` yields them.
    """
    k = solution.spec["material"]["k"]
    value, layer, pull, shear, within, bulk = np.zeros((6, len(solution.model.el)))
    block = np.zeros(len(solution.model.el), int)
    for b, turns, scored, corners in states or solution.states():
        t = tensor(corners)  # (voxels, 8, 3, 3)
        turned = np.array([r.T @ n for r in turns], np.float32).T
        pulls, shears, withins, total = (a.reshape(len(t), 8, -1) for a in demand(t.reshape(-1, 3, 3), turned, k))
        across = np.hypot(pulls, shears).max((1, 2))  # what the picture shows: the worst of any turn and corner
        best = total.argmax(2)[..., None]  # worst turn per corner
        pulls, shears, withins, total = (np.take_along_axis(a, best, 2)[..., 0] for a in (pulls, shears, withins, total))
        tension = np.maximum(np.linalg.eigvalsh(t)[..., -1], 0)
        total = np.maximum(total, tension)
        corner = total.argmax(1)
        rows = np.arange(len(t))
        where = np.flatnonzero(scored)
        better = total[rows, corner] > value[where]
        w, at = where[better], (rows[better], corner[better])
        value[w], pull[w], shear[w], within[w], bulk[w], block[w] = total[at], pulls[at], shears[at], withins[at], tension[at], b
        layer[where] = np.maximum(layer[where], across)
    return dict(value=value, layer=layer, pull=pull, shear=shear, within=within, bulk=bulk, block=block)


def inside_corners(mesh, step):
    """Points along the sharp re-entrant edges of the mesh."""
    sharp = (mesh.face_adjacency_angles > np.radians(30)) & ~mesh.face_adjacency_convex
    points = [np.empty((0, 3))]
    for a, b in mesh.vertices[mesh.face_adjacency_edges[sharp]]:
        points.append(a + np.linspace(0, 1, int(np.linalg.norm(b - a) / step) + 2)[:, None] * (b - a))
    return np.vstack(points)


def same_place(case, a, b):
    """Whether two weak spots are one place; under a load at any angle around an axis every turned copy is."""
    apart = max(2 * WINDOW_MM, 5)
    if "around" not in case:
        return np.linalg.norm(a - b) < apart
    axis = np.array(case["around"]["axis"], float) / np.linalg.norm(case["around"]["axis"])
    center = np.array(case["around"].get("center", [0, 0, 0]), float)
    a, b = a - center, b - center
    radial = np.linalg.norm(a - (a @ axis) * axis) - np.linalg.norm(b - (b @ axis) * axis)
    return np.hypot(radial, (a - b) @ axis) < apart


def weak_spots(solution, field, most=3):
    """Up to `most` separate places, worst first, down to 60 % of the worst demand."""
    corners = inside_corners(solution.mesh, solution.h)
    tree = cKDTree(corners) if len(corners) else None
    spots = []
    order = np.argsort(-field["value"])
    for i in order:
        if field["value"][i] < 0.6 * field["value"][order[0]] or len(spots) == most:
            break
        case = solution.blocks[field["block"][i]][0]
        where = solution.centres[i]
        if any(same_place(case, where, s["at"]) for s in spots):
            continue
        pull, shear, within = field["pull"][i], field["shear"][i], field["within"][i]
        layers = np.hypot(pull, shear) / solution.spec["material"]["k"]
        if within >= layers or field["bulk"][i] >= np.hypot(layers, within):  # the larger part names the spot
            kind, stress = "bulk", field["bulk"][i]
        elif shear > pull:
            kind, stress = "shear", np.hypot(pull, shear)
        else:
            kind, stress = "corner" if tree and tree.query(where)[0] <= WINDOW_MM else "wall", np.hypot(pull, shear)
        spots.append(dict(at=where, demand=field["value"][i], stress=stress, within=within, kind=kind, case=case["name"]))
    return spots


# ---------------------------------------------------------------- single states, for print_strength_show.py


def weighted_states(solution):
    """solution.states() with the weights of each load: (block, turns, scored, corner stresses, weights)."""
    states = solution.states()
    for case, *_ in solution.blocks:
        for weights in itertools.product(*[combos(load) for load in case["loads"]]):
            yield (*next(states), weights)


def worst_states(solution, n):
    """{case index: (demand, rotation of the load, weights)}: the worst single state of each case."""
    k = solution.spec["material"]["k"]
    worst = {}
    for b, turns, _, corners, weights in weighted_states(solution):
        c, position, spins = solution.positions[b]
        t = tensor(corners.reshape(-1, 6))
        layers = demand(t, np.array([r.T @ n for r in turns], np.float32).T, k)[3].max(0)
        tension = np.linalg.eigvalsh(t)[:, -1].max()
        for spin, value in zip(spins, layers):
            score = (max(float(value), float(tension)), float(value))
            if c not in worst or score > worst[c][0]:
                worst[c] = (score, spin @ position, weights)
    return {c: (score[0], rotation, weights) for c, (score, rotation, weights) in worst.items()}


def state_data(solution, n, c, rotation, weights, pose, turned):
    """One load state in the print frame (`pose`, source to print), or None if its load position was not solved.

    `turned`: the solution was solved in the print frame, not in the source frame. Displacement and demand are those
    under the stated loads.
    """
    for b, turns, scored, corners, found in weighted_states(solution):
        case_index, position, spins = solution.positions[b]
        if case_index != c or not all(np.array_equal(a, w) for a, w in zip(found, weights)):
            continue
        for turn_matrix, spin in zip(turns, spins):
            if not np.allclose(spin @ position, rotation, atol=1e-6):
                continue
            field = voxel_demand(solution, n, [(b, [turn_matrix], scored, corners)])
            spot = weak_spots(solution, field, most=1)[0]
            place = pose @ spin  # a symmetry turn carries the solved fields to the load position
            u = sum(w * solution.arrays[f"u_{b}_{i}_{j}"] for i, weight in enumerate(weights) for j, w in enumerate(weight))
            nodes = solution.model.nodes
            forces = [
                weight if load["set"] == "any" else weight[0] * np.array(load["direction"], float) / np.linalg.norm(load["direction"])
                for load, weight in zip(solution.spec["cases"][c]["loads"], weights)
            ]
            return dict(
                D=float(field["value"].max()), kind=spot["kind"], spot=trimesh.transform_points([spot["at"]], place)[0],
                nodes=(nodes if turned else trimesh.transform_points(nodes, place)).astype(np.float32),
                u=(u if turned else u @ place[:3, :3].T).astype(np.float32),
                held=np.flatnonzero(solution.model.fixed),
                loaded=[np.flatnonzero(zone) for zone in solution.zones[b]],
                forces=np.array(forces) @ (pose @ rotation)[:3, :3].T,
                centres=trimesh.transform_points(solution.centres, place).astype(np.float32),
                value=field["value"].astype(np.float32),
            )
    return None


def film_data(i, solution, extra, n, cases, shared, pose, turned):
    """Per case: the state that is worst for the source, as file i carries it, and the demand of the file's own worst.

    `shared` {case index: (demand, rotation, weights)} is filled by the source (i = 0); a case already in it names the
    load position to solve when the source's solution has none. `extra(c, rotation)` solves that one position.
    """
    own, solved = worst_states(solution, n), {}

    def one_position(c):  # solved at most once per case
        if c not in solved:
            solved[c] = extra(c, shared[c][1])
        return solved[c]

    data = []
    for c in range(cases):
        if i == 0:
            shared[c] = own[c] if c in own else worst_states(one_position(c), n)[c]
        _, rotation, weights = shared[c]
        state = state_data(solution, n, c, rotation, weights, pose, turned)
        state = state or state_data(one_position(c), n, c, rotation, weights, pose, turned)
        # every state the file was solved for counts, both signs of the extra position included, not only the filmed one
        found = [own[c][0]] if c in own else []
        found += [worst_states(solved[c], n)[c][0]] if c in solved else []
        state["own"] = max([state["D"], *found])
        data.append(state)
    return data


# ---------------------------------------------------------------- pictures


def pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def fine_triangles(mesh):
    edge = max(1.5, (mesh.area / 15000) ** 0.5)
    vertices, faces = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, edge, max_iter=20)
    return vertices[faces]


def draw(ax, triangles, colours, elev, azim, bounds=None):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None] + 1e-12
    light = 0.62 + 0.38 * np.clip(normals @ [0.35, -0.5, 0.79], 0, 1)
    e, a = np.radians([elev, azim])
    front = normals @ [np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)] > 0  # else thin walls look see-through
    ax.set_proj_type("ortho")
    shaded = (colours * light[:, None])[front]  # edges in the same colour close the seams between triangles
    ax.add_collection3d(Poly3DCollection(triangles[front], facecolors=shaded, edgecolors=shaded, linewidths=0.3, rasterized=True))
    low, high = bounds if bounds is not None else (triangles.min((0, 1)), triangles.max((0, 1)))
    middle, half = (low + high) / 2, (high - low).max() / 2
    for set_limit, m in zip((ax.set_xlim, ax.set_ylim, ax.set_zlim), middle):
        set_limit(m - half * 0.75, m + half * 0.75)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev, azim)
    ax.set_axis_off()


def mark_picture(mesh, spec, h, path):
    plt = pyplot()
    triangles = fine_triangles(mesh)
    centres = triangles.mean(1)
    colours = np.tile([0.80, 0.82, 0.86], (len(centres), 1))
    arrows, notes = [], []
    for case in spec["cases"]:
        for load in case["loads"]:
            hit = inside(load["region"], centres, 0.6 * h)
            colours[hit] = [0.9, 0.2, 0.15]
            sense = "any direction" if load["set"] == "any" else load["set"].replace("_", " ")
            notes.append(f"{case['name']}: {load['force_N']} N, {sense}" + (", at any angle around the axis" if "around" in case else ""))
            if load["set"] != "any" and hit.any():
                d = np.array(load["direction"], float) / np.linalg.norm(load["direction"])
                arrows.append((centres[hit].mean(0), d, load["set"]))
    colours[fixed_test(spec, 0.6 * h)(centres)] = [0.2, 0.45, 0.9]
    size = mesh.extents.max() * 0.2
    figure = plt.figure(figsize=(15, 6))
    for i, (elev, azim) in enumerate(((28, -60), (-28, -60), (90, -90))):
        ax = figure.add_subplot(1, 3, i + 1, projection="3d", computed_zorder=False)
        draw(ax, triangles, colours, elev, azim)
        for at, d, kind in arrows:
            for way in [d, -d] if kind == "either_sign" else [d]:
                ax.quiver(*(at - way * size), *(way * size), color="#c00", linewidth=2.5, zorder=10)
    figure.suptitle("blue: held   red: loaded\n" + "\n".join(notes), fontsize=12)
    figure.savefig(path, dpi=90, bbox_inches="tight")
    plt.close(figure)


def spot_picture(columns, path, key="layer", changes=None, label="pull or shear across layers, MPa (estimate)"):
    """columns: (title, mesh, pose, voxel centres, voxel demand, spots), coloured by demand[key] on one scale.

    Seen from above and below; or with `changes`, one (added, removed) mesh pair or None per column, from above with a
    second row that shows added material green and removed material red.
    """
    plt = pyplot()
    top = max(max(column[4][key].max() for column in columns), 1e-9)
    every = np.vstack([trimesh.transform_points(column[1].vertices, column[2]["rotation"]) for column in columns])
    bounds = every.min(0), every.max(0)
    rows = [(28, False), (28, True)] if changes else [(28, False), (-28, False)]
    figure = plt.figure(figsize=(6 * len(columns), 11))
    for c, (title, mesh, pose, centres, field, spots) in enumerate(columns):

        def turned(part):
            triangles = fine_triangles(part)
            return triangles, trimesh.transform_points(triangles.reshape(-1, 3), pose["rotation"]).reshape(-1, 3, 3)

        triangles, moved = turned(mesh)
        nearest = cKDTree(centres).query(triangles.mean(1))[1]
        colours = plt.cm.turbo(np.clip(field[key][nearest] / top, 0, 1))[:, :3]
        colours[field["value"][nearest] == 0] = 0.75  # not scored
        points = moved.reshape(-1, 3)
        size, middle = np.ptp(points, axis=0).max(), (points.min(0) + points.max(0)) / 2
        for row, (elev, change) in enumerate(rows):
            ax = figure.add_subplot(2, len(columns), row * len(columns) + c + 1, projection="3d", computed_zorder=False)
            if change:
                draw(ax, moved, np.full((len(moved), 3), 0.78), elev, -60, bounds)
                for part, colour in zip(changes[c] or (), ([0.1, 0.65, 0.2], [0.85, 0.1, 0.1])):
                    if len(part.faces):
                        extra = turned(part)[1]
                        draw(ax, extra, np.tile(colour, (len(extra), 1)), elev, -60, bounds)
                ax.set_title(f"{title}: added green, removed red")
                continue
            draw(ax, moved, colours, elev, -60, bounds)
            for number, spot in enumerate(spots, 1):
                at = trimesh.transform_points([spot["at"]], pose["rotation"])[0]
                out = (at - middle) * [1, 1, 0]
                tag = at + size * (0.18 * out / (np.linalg.norm(out) or 1) + [0, 0, 0.15 if elev > 0 else -0.15])
                ax.plot(*np.stack([at, tag], 1), color="black", linewidth=0.8, zorder=9)  # the number must not hide the spot
                ax.text(*tag, str(number), fontsize=14, fontweight="bold", zorder=10, bbox=dict(boxstyle="circle", fc="white", alpha=0.85))
            ax.set_title(f"{title}, seen from {'above' if elev > 0 else 'below'}")
    scale = plt.cm.ScalarMappable(plt.Normalize(0, top), "turbo")
    figure.colorbar(scale, ax=figure.axes, orientation="horizontal", fraction=0.03, pad=0.02, label=label)
    figure.savefig(path, dpi=80, bbox_inches="tight")
    plt.close(figure)


# ---------------------------------------------------------------- run


def export_stl(mesh, rotation, path):
    """Write the turned part (lowest point at z = 0, centred), re-read it and check it is the same solid."""
    turned = mesh.copy()
    turned.apply_transform(rotation)
    low, high = turned.bounds
    turned.apply_translation([-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2]])
    turned.export(path)
    back = trimesh.load_mesh(path)
    if not back.is_watertight or abs(back.volume - mesh.volume) > 1e-4 * mesh.volume or abs(back.bounds[0][2]) > 1e-3:
        raise Refused(f"{path.name} did not re-read as the same solid")


def print_text(structure):
    """How the part was modelled, for a report."""
    if not structure:
        return "solid plastic"
    infill = f"{structure['infill']:.0%} infill"
    if structure["infill_interior"] != structure["infill"]:
        infill = (
            f"infill graded from {structure['infill']:.0%} at the surface to {structure['infill_interior']:.0%} at the deepest point "
            "(linear in the distance to the surface, as OrcaSlicer's Adaptive density)"
        )
    return (
        f"{structure['walls']} walls of {structure['line_mm']:g} mm, {structure['top_layers']} top and {structure['bottom_layers']} bottom "
        f"layers of {structure['layer_mm']:g} mm, {infill}; stiffness of infill taken as density^{structure['infill_exponent']:g}, an assumption"
    )


def spot_lines(spots, strength):
    lines = []
    for number, s in enumerate(spots, 1):
        at = ", ".join(f"{v:.1f}" for v in s["at"])
        lines.append(
            f"{number}. {KINDS[s['kind']]} at source [{at}] mm: {s['stress']:.1f} MPa"
            + ("" if s["kind"] == "bulk" else f" with {s['within']:.1f} MPa of tension within the layers")
            + f" under {s['case']!r}"
            + (f", breaks first at about {strength / s['demand']:.1f} times this load" if strength else "")
        )
    return lines


def report_text(name, spec, verdict, notes, rows, names, spots):
    material, structure = spec["material"], spec["print"]
    strength = material["X_MPa"]
    listed = [p for _, p in rows]
    lines = [f"# Print pose: {name}", "", verdict, ""]
    header = ["Choice", "Pose", "Times weaker than the strongest", "Support (cm3)", "Bed contact (mm2)", "Height (mm)", "STL"]
    if structure:
        header[2] = "Times weaker, with walls and infill"
        header.insert(3, "Times weaker, solid screen")
    if strength:
        header.insert(3, "Holds about (times the stated load, estimate)")
    lines += ["| " + " | ".join(header) + " |", "|---" * len(header) + "|"]
    for label, p in rows:
        cells = [label, describe(p), f"{p['D'] / min(q['D'] for q in listed):.2f}", f"{p['support']:.1f}", f"{p['contact']:.0f}", f"{p['height']:.0f}", names.get(label, "-")]
        if structure:
            cells.insert(3, f"{p['solid_D'] / min(q['solid_D'] for q in listed):.2f}")
        if strength:
            cells.insert(3, f"{strength / p['D']:.1f}")
        lines.append("| " + " | ".join(cells) + " |")
    lines += [""]
    if strength:
        lines.append(
            "Holds about: the multiple of the stated loads, those of one case grown together, at which your X or Z is reached; "
            "a voxel model, trust it within a factor of two at best."
        )
    else:
        lines.append("No breaking load is given: that needs your own measured X_MPa and Z_MPa in the load case.")
    lines.append(
        "Load time is not modelled: moulded PLA held at two thirds of its short-term strength failed within hours (compression test), "
        "so a load that hangs needs a clear margin."
    )
    if structure:
        lines.append(
            "All candidate poses were screened as solid plastic; the poses listed here were solved again with their own "
            "walls, skins and infill at the worst load positions of that screen. The choice, the STLs and the weak spots "
            "follow the figures with walls and infill."
        )
        lines.append(UNSCORED)
    lines += [
        f"Poses within {EQUAL} of each other count as equally strong. Support figures compare poses; they are not the slicer's number.",
        "",
        f"- Use: {spec.get('use', 'not stated')}",
        f"- Modelled as: {print_text(structure)}",
        f"- Material: {material['name']}, strength between layers / within layers = {material['k']:.2f} ({material['why']})",
        *notes,
    ]
    for label, p in rows:
        lines += ["", f"## Weak spots, {label}", "", *spot_lines(spots[label], strength)]
    lines += ["", 'For each kind of spot see "Strengthening fixes" in references/print-orientation-and-strength.md.']
    lines += ["", "## STL rotations (source to print frame, before centring)", ""]
    lines += [f"- {names[label]}: {np.round(p['rotation'][:3, :3], 4).tolist()}" for label, p in rows if label in names]
    return "\n".join(lines) + "\n"


def check_structure(mesh, spec, poses, chosen, h, log):
    """Solve each pose again with its own walls, skins and infill: {pose direction: (pose with that D, solution)}."""
    checked = {}
    for p, positions in zip(poses, chosen):
        log(f"checking with walls and infill: {describe(p)}")
        solution = Solution(mesh, spec, h, log, p["rotation"], spec["print"], positions)
        d = Scorer(solution)(UP)
        solution.arrays, solution.model.ml = {}, None  # one multigrid hierarchy at a time
        checked[tuple(p["n"])] = ({**p, "D": d, "solid_D": p["D"]}, solution)
    return checked


def analyse(part, case, out, h=None, bed=270.0, log=print):
    start = time.time()
    mesh, spec = read_mesh(part), read_case(case)
    h, warning = choose_h(mesh, spec.get("wall_mm"), h)
    warnings = [warning] if warning else []
    solution = Solution(mesh, spec, h, log)
    log("scoring poses")
    own, pool = candidates(mesh, Scorer(solution), Supports(mesh, bed))
    keep, offered = select(own, pool)
    checked, rival = {}, None
    if spec["print"]:
        shortlist = [p for _, p in offered]
        if own is not None and not any(p is own for p in shortlist):
            shortlist.append(own)
        others = [p for p in pool if p is not own and p["kind"] != "tilted"]
        if others:  # without a rival, "keep the pose" could never be overturned by the walls and infill
            rival = min(others, key=lambda p: p["D"])
            if not any(p is rival for p in shortlist):
                shortlist.append(rival)
        # walls and infill can separate resting poses that the solid screen ties (see EQUAL)
        resting = [p for p in pool if p["kind"] != "tilted"]
        low = min((p["D"] for p in resting), default=0)
        tied = [p for p in resting if p["D"] <= low * EQUAL and not any(p is q for q in shortlist)]
        tied.sort(key=lambda p: p["D"])
        chosen = [worst_positions(solution, p["n"]) for p in shortlist]
        fine, warning = structure_h([(mesh, p["rotation"]) for p in shortlist], spec, chosen, h)
        warnings += [warning] if warning else []
        if fine is None:
            spec, rival = {**spec, "print": None}, None
        else:
            left = len(tied)
            for p in tied[:TIED_EXTRA]:
                positions = worst_positions(solution, p["n"])
                # only at the others' voxel size: an extra pose never coarsens or cancels their check
                if not over_budget([(mesh, p["rotation"])], load_states(spec, [c for c, _ in positions]), fine):
                    shortlist.append(p)
                    chosen.append(positions)
                    left -= 1
            if left:
                warnings.append(
                    f"{left} more resting pose(s) as strong as the strongest in the screen were not checked with walls and "
                    f"infill (at most {TIED_EXTRA} extra, and only within the budget): one of them may be stronger"
                )
            checked = check_structure(mesh, spec, shortlist, chosen, fine, log)
            printed = {key: value[0] for key, value in checked.items()}
            own = printed[tuple(own["n"])] if own is not None else None
            # the best other resting pose by the checked figures, which may not be the one the screen put there
            rival = min((p for p in printed.values() if p["kind"] != "tilted" and p is not own), key=lambda p: p["D"], default=None)
            keep, offered = select(own, [printed[tuple(p["n"])] for p in shortlist])
    best = offered[0][1]

    if keep:
        others = "pose resting on a face" if "stronger if tilted" in dict(offered) else "other pose"
        verdict = f"Keep the pose you have: no {others} is meaningfully stronger without costing more support."
        # the two equal bands can stack: name a resting pose that is stronger than the file's by more than one
        seen = [p for p, _ in checked.values()] if checked else pool
        stronger = [p for p in seen if p["kind"] != "tilted" and p["D"] * EQUAL < own["D"]]
        if stronger:
            p = min(stronger, key=lambda p: (p["D"], p["support"]))
            verdict += (
                f" Stronger, if the support is worth it: {describe(p)}, about {own['D'] / p['D']:.1f} times, with about "
                f"{p['support']:.0f} cm3 of support (file pose: {own['support']:.0f})."
            )
    elif own is None:
        verdict = f"Print it {describe(best)}; the file's own pose does not fit the bed."
    else:
        ratio = own["D"] / best["D"]
        gain = f"about {ratio:.1f} times stronger than the file's pose" if ratio > EQUAL else "as strong as the file's pose, and needs less support"
        verdict = f"Print it {describe(best)}: {gain}."
        if best["support"] > own["support"] + 0.5:  # so that keeping the pose stays an informed choice
            verdict += f" It costs about {best['support']:.0f} cm3 of support (file pose: {own['support']:.0f})."
    tilted = dict(offered).get("stronger if tilted")
    if tilted:
        bed_contact = "no bed contact" if tilted["contact"] < 1 else f"only {tilted['contact']:.0f} mm2 of bed contact"
        verdict += (
            f" Also possible: {describe(tilted)}, about {best['D'] / tilted['D']:.1f} times stronger than that, with about "
            f"{tilted['support']:.0f} cm3 of support and {bed_contact}; consider it only if the corner cannot be reinforced."
        )

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    names = {}
    for label, pose in offered:
        path = out / f"{Path(part).stem}-{label.replace(' ', '-')}.stl"
        if path.resolve() == Path(part).resolve():
            raise Refused("the output would overwrite the source part")
        export_stl(mesh, pose["rotation"], path)
        names[label] = path.name

    rows = list(offered)
    for label, p in (("file pose, for comparison", own), ("best other resting pose, for comparison", rival)):
        if p is not None and not any(p is q for _, q in rows):
            rows.append((label, p))
    solved = {label: checked[tuple(p["n"])][1] if checked else solution for label, p in rows}
    directions = {label: UP if checked else p["n"] for label, p in rows}
    fields = {label: voxel_demand(solved[label], directions[label]) for label, _ in rows}
    spots = {label: weak_spots(solved[label], fields[label]) for label, _ in rows}
    spot_picture([(label, mesh, p, solved[label].centres, fields[label], spots[label]) for label, p in rows], out / "weak-spots.png")

    notes = [f"- Voxels {h:.3g} mm, {len(solution.model.el):,} elements, window {WINDOW_MM:g} mm, {time.time() - start:.0f} s"]
    if checked:
        shares = ", ".join(f"{label} {solved[label].core_share:.0%}" for label, _ in rows)
        notes.append(f"- With walls and infill: voxels {solved[rows[0][0]].h:.3g} mm; share of the volume that is infill: {shares}")
    notes += [
        f"- Load around an axis, {name!r}: {m}-fold symmetry used; a turn counts when at most {SYMMETRY_MISS:.1%} of sampled "
        f"surface points move more than {SYMMETRY_MM:g} mm off the part or change between held and free"
        for name, m in solution.symmetry
    ]
    notes += [f"- **Warning: {w}.**" for w in warnings]
    if solution.model.dropped > 0.001 * len(solution.model.el):  # a few stray voxels of a stair step do not matter
        notes.append(f"- **Warning: only the largest solid body was analysed, {solution.model.dropped} voxels left out.**")
    (out / "report.md").write_text(report_text(Path(part).name, spec, verdict, notes, rows, names, spots), encoding="utf8")
    np.savez_compressed(
        out / "result.npz",
        grid=solution.grid,
        lo=solution.lo,
        h=h,
        elements=solution.model.el,
        nodes=solution.model.nodes,
        load_case=json.dumps(spec),
        pose_direction=np.array([p["n"] for p in pool]),
        pose_demand_solid=np.array([p["D"] for p in pool]),
        pose_support_cm3=np.array([p["support"] for p in pool]),
        checked_direction=np.array([p["n"] for _, p in rows]),
        checked_demand=np.array([p["D"] for _, p in rows]),
        **solution.arrays,
    )
    log(f"{verdict}\nwrote {out / 'report.md'} in {time.time() - start:.0f} s")
    return dict(verdict=verdict, keep=keep, offered=offered, pool=pool, rows=rows, spots=spots, warnings=warnings)


# ---------------------------------------------------------------- compare


def pose_of(path, source):
    """The rotation of a turned copy of the source, as analyse exports it: the same triangles in the same order."""
    turned = read_mesh(path)
    if len(turned.faces) == len(source.faces):
        a, b = (mesh.triangles.reshape(-1, 3) - mesh.triangles.reshape(-1, 3).mean(0) for mesh in (source, turned))
        u, _, vt = np.linalg.svd(a.T @ b)
        rotation = np.eye(4)
        rotation[:3, :3] = (vt.T * [1, 1, np.sign(np.linalg.det(vt.T @ u.T))]) @ u.T
        if np.abs(a @ rotation[:3, :3].T - b).max() < 0.01:
            return rotation
    raise Refused(f"{Path(path).name} is not a turned copy of the part: give an STL that analyse exported for it")


def grid_nodes(mesh, h, origin):
    """Voxel node positions of a mesh on the lattice through `origin`."""
    grid, lo = fem.voxelise(mesh, h, origin)
    nodes = np.zeros(np.array(grid.shape) + 1, bool)
    for x, y, z in fem.CORNERS:
        nodes[x : x + grid.shape[0], y : y + grid.shape[1], z : z + grid.shape[2]] |= grid
    return np.argwhere(nodes) * h + lo


def check_copy(name, mesh, source, spec, h):
    """Refuse a changed copy that is not one body or has lost part of a clamp or load region."""
    bodies = sum(part.volume > 0 for part in mesh.split(only_watertight=False))  # a cavity is not a second body
    if bodies != 1:
        raise Refused(f"{name} is {bodies} separate bodies, not one part")
    origin = source.bounds[0]
    had, has = grid_nodes(source, h, origin), lattice(grid_nodes(mesh, h, origin), origin, h)
    regions = [(f"fixed region {i}", region, [np.eye(4)]) for i, region in enumerate(spec["fixed"], 1)]
    for case in spec["cases"]:
        turns = [turn(i * 360 / TURNS, case["around"]) for i in range(TURNS)] if "around" in case else [np.eye(4)]
        regions += [(f"load {i} of {case['name']!r}", load["region"], turns) for i, load in enumerate(case["loads"], 1)]
    for what, region, turns in regions:
        picked = np.zeros(len(had), bool)
        for position in turns:
            picked |= inside(region, trimesh.transform_points(had, np.linalg.inv(position)), 0.6 * h)
        if picked.any():
            left = np.isin(lattice(had[picked], origin, h), has).mean()
            if left < LOST:
                raise Refused(f"{name} has only {left:.0%} of the voxel nodes of {what} left: it no longer has that clamp or load surface")


def region_solid(region, reach):
    """The region as a closed mesh; only a dimension of no thickness (a face, a ring) is padded."""
    solids = []
    if "box" in region:
        low, high = np.array(region["box"], float)
        pad = KEEP_PAD * (high - low < 1e-9)
        solids.append(trimesh.creation.box(bounds=[low - pad, high + pad]))
    if "cylinder" in region:
        c = region["cylinder"]
        axis = np.array(c["axis"], float) / np.linalg.norm(c["axis"])

        def span(key, default):
            low, high = c.get(key, default)
            pad = KEEP_PAD if high - low < 1e-9 else 0
            return low - pad, high + pad

        (inner, outer), (start, end) = span("r", (0, reach)), span("along", (-reach, reach))
        place = trimesh.geometry.align_vectors(UP, axis)
        place[:3, 3] = np.array(c.get("center", [0, 0, 0]), float) + axis * (start + end) / 2
        if inner > 0:
            solids.append(trimesh.creation.annulus(inner, outer, end - start, sections=128, transform=place))
        else:
            solids.append(trimesh.creation.cylinder(outer, end - start, sections=128, transform=place))
    return solids[0] if len(solids) == 1 else trimesh.boolean.intersection(solids, engine="manifold")


def changes_of(source, mesh, spec):
    """(added material, removed material, the keep and keep_out rules they break)."""
    added = trimesh.boolean.difference([mesh, source], engine="manifold")
    removed = trimesh.boolean.difference([source, mesh], engine="manifold")
    reach = 4 * np.abs(np.vstack([source.bounds, mesh.bounds])).max() + 10
    broken = []
    for key, watched in (("keep_out", [("added", added)]), ("keep", [("added", added), ("removed", removed)])):
        for number, region in enumerate(spec.get(key, []), 1):
            solid = region_solid(region, reach)
            for what, change in watched:
                if not len(change.faces):
                    continue
                hit = trimesh.boolean.intersection([change, solid], engine="manifold", check_volume=False)
                if len(hit.faces) and hit.volume > KEEP_MM3:
                    at = ", ".join(f"{v:.1f}" for v in hit.bounds.mean(0))
                    broken.append(f"{key} {number}: {hit.volume:.1f} mm3 {what} around [{at}]")
    return added, removed, broken


def openings(mesh):
    """Through openings of a closed mesh, from the Euler number of its shells."""
    return len(mesh.split(only_watertight=False)) - mesh.euler_number // 2


def compare(part, case, copies, out, pose=None, h=None, bed=270.0, log=print):
    """Solve the part and every changed copy under one load case, one pose and one voxel size."""
    start = time.time()
    spec = read_case(case)
    paths = [Path(part), *(Path(copy) for copy in copies)]
    names = [path.name for path in paths]
    if len(set(names)) < len(names):
        names = [str(path) for path in paths]
    meshes = []
    for name, path in zip(names, paths):
        try:
            meshes.append(read_mesh(path))
        except Refused as exc:
            raise Refused(f"{name}: {exc}") from exc
    source, structure, wall = meshes[0], spec["print"], spec.get("wall_mm")
    rotation = pose_of(pose, source) if pose else np.eye(4)
    direction = rotation[2, :3]  # the build direction in the source frame

    # one voxel size for all: each is solved as it lies in its file and again as printed
    parts = [(mesh, turned) for mesh in meshes for turned in (None, rotation)]
    first = choose_h(source, wall, h)[0]
    sizes = [first] if h else [first, *(wall / n for n in (2, 1) if wall / n > first)]
    coarse = next((size for size in sizes if not over_budget(parts, 1, size)), None)
    if coarse is None:
        raise Refused(f"over budget before allocation: at {sizes[-1]:.3g} mm a part needs {over_budget(parts, 1, sizes[-1])}")
    warnings = ["walls under-resolved, ranking only"] if wall and coarse > wall / 2 + 1e-9 else []

    for name, mesh in zip(names[1:], meshes[1:]):
        check_copy(name, mesh, source, spec, coarse)
    changes = [changes_of(source, mesh, spec) for mesh in meshes[1:]]
    holes = [openings(mesh) for mesh in meshes]
    for name, count in zip(names[1:], holes[1:]):
        if count != holes[0]:  # a closed channel no longer does what it was made for, and no strength figure shows it
            warnings.append(f"{name} has {count} through openings, the original {holes[0]}: check what the closed or new ones are for")
            log(f"warning: {warnings[-1]}")

    def solve(i, size, direction, **how):
        try:
            solution = Solution(meshes[i], spec, size, log, **how)
        except (Refused, ValueError) as exc:
            raise Refused(f"{names[i]}: {exc}") from exc
        field = voxel_demand(solution, direction)
        result = dict(
            D=Scorer(solution)(direction), field=field, centres=solution.centres, spots=weak_spots(solution, field, most=12),  # 3 shown, the rest for ties
            printed=solution.printed, symmetry=solution.symmetry, cases={c["name"]: c for c in spec["cases"]},
        )
        return result, solution

    films, shared, densities, lost = [], {}, {}, []  # for compare.npz, which must never cost the comparison

    def film(i, solution, n, turned, size, **how):
        def extra(c, position):
            return Solution(meshes[i], spec, size, log, chosen=[(c, position)], **how)

        if lost:
            return
        try:
            films.append(film_data(i, solution, extra, n, len(spec["cases"]), shared, rotation, turned))
        except (Refused, ValueError, MemoryError) as exc:
            lost.append(f"{names[i]}: {exc}")

    results, chosen, base = [], [], None
    for i in range(len(meshes)):  # the solid screen, each in its file's frame
        result, solution = solve(i, coarse, direction, origin=source.bounds[0], base=base)
        base = solution.model.nodes if base is None else base
        results.append(result)
        chosen.append(worst_positions(solution, direction))
        film(i, solution, direction, False, coarse, origin=source.bounds[0], base=base)
        del solution  # one stiffness matrix at a time

    fine = None
    if structure:
        fine, warning = structure_h([(mesh, rotation) for mesh in meshes], spec, chosen, coarse)
        if warning:
            warnings.append(warning if fine else f"{warning}; the grams still count walls and infill")
    if fine:
        corner, base = (source.vertices @ rotation[:3, :3].T).min(0), None
        films = []  # redone with structure; `shared` keeps the screen's load positions for unsolved cases
        for i in range(len(meshes)):
            symmetry = results[i]["symmetry"]
            results[i], solution = solve(i, fine, UP, pose=rotation, structure=structure, chosen=chosen[i], origin=corner, base=base)
            results[i]["symmetry"] = symmetry
            base = solution.model.nodes if base is None else base
            densities[i] = np.where(solution.grid, solution.density, np.nan), solution.lo  # NaN: no voxel there
            film(i, solution, UP, True, fine, pose=rotation, structure=structure, origin=corner, base=base)
            del solution
    elif structure:  # not solved with structure, but the plastic is still counted with it
        for i, mesh in enumerate(meshes):
            turned = mesh.copy()
            turned.apply_transform(rotation)
            grid, lo = fem.voxelise(turned, coarse)
            share, infill = print_field(grid, coarse, structure)
            densities[i] = np.where(grid, share + (1 - share) * infill, np.nan), lo
            results[i]["printed"] = densities[i][0][grid].mean()

    density = DENSITY.get(spec["material"]["name"], DENSITY["PLA"])
    supports = [Supports(mesh, bed)(direction)[0] for mesh in meshes]
    for mesh, result, support in zip(meshes, results, supports):
        result["grams"] = density * mesh.volume * result["printed"] / 1000
        result["support"] = support
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rows = compare_rows(names, results, changes)
    spot_picture(
        [(name, mesh, {"rotation": rotation}, r["centres"], r["field"], r["spots"][:3]) for name, mesh, r in zip(names, meshes, results)],
        out / "compare.png", key="value", changes=[None, *((added, removed) for added, removed, _ in changes)],
        label="demand, as MPa on a part printed lying (estimate)",
    )
    notes = [
        f"- Pose: {'from ' + Path(pose).name if pose else 'as in the file'} (source [{', '.join(f'{v:.2f}' for v in np.round(direction, 2) + 0.0)}] points up)",
        f"- Modelled as: {print_text(structure if fine else None)}",
        f"- Checked: {len(spec.get('keep', []))} keep and {len(spec.get('keep_out', []))} keep_out regions"
        + ("" if spec.get("keep") or spec.get("keep_out") else " (none given, so fits and clearances were not checked)"),
        f"- Voxels {coarse:.3g} mm solid" + (f", {fine:.3g} mm with walls and infill" if fine else "") + f", the same for every file; {time.time() - start:.0f} s",
        *(
            f"- Load around an axis, {case_name!r}, {name}: {m}-fold symmetry used"
            for name, r in zip(names, results) for case_name, m in r["symmetry"]
        ),
        *([f"- {UNSCORED}"] if fine else []),
        *(f"- **Warning: {w}.**" for w in warnings),
    ]
    (out / "compare.md").write_text(compare_text(names, spec, rows, results, notes, density), encoding="utf8")
    for stale in ("compare.npz", "before-after.png", "film.mp4", "check.mp4", "show.mp4", "preview.png"):  # drawn from an earlier run: not to be taken for this one
        (out / stale).unlink(missing_ok=True)
    if lost:
        log(f"warning: compare.npz not written, so no picture or film from this run: {lost[0]}")
    else:
        given = json.loads(Path(case).read_text(encoding="utf8"))
        meta = dict(h=fine or coarse, layer_mm=given.get("print", {}).get("layer_mm", PRINT["layer_mm"]), solid=fine is None, warnings=warnings, openings=holes)
        save_film_data(out / "compare.npz", paths, names, meshes, rotation, spec, rows, films, densities, meta)
    log("\n".join(row["summary"] for row in rows[1:]))
    log(f"wrote {out / 'compare.md'} in {time.time() - start:.0f} s")
    return dict(rows=rows, warnings=warnings, coarse=coarse, fine=fine)


def save_film_data(path, paths, names, meshes, rotation, spec, rows, films, densities, meta):
    """What print_strength_show.py draws from: everything in the print frame, the strings as one JSON field."""
    arrays, cases = {}, []
    for i, mesh in enumerate(meshes):
        arrays[f"vertices_{i}"] = trimesh.transform_points(mesh.vertices, rotation)
        arrays[f"faces_{i}"] = mesh.faces
        if i in densities:
            arrays[f"density_{i}"], arrays[f"lo_{i}"] = densities[i][0].astype(np.float16), densities[i][1]
    for c, case in enumerate(spec["cases"]):
        files = []
        for i in range(len(meshes)):
            state = films[i][c]
            for key in ("nodes", "u", "held", "forces", "centres", "value"):
                arrays[f"{key}_{c}_{i}"] = state[key]
            arrays.update({f"loaded_{c}_{i}_{j}": zone for j, zone in enumerate(state["loaded"])})
            # one case: compare.md's own ratio, to the last digit
            ratio = rows[i]["ratio"] if len(spec["cases"]) == 1 else films[0][c]["own"] / state["own"]
            files.append(dict(D=state["D"], own=state["own"], ratio=ratio, kind=state["kind"], spot=state["spot"].tolist()))
        # one force that may also act reversed: a file weaker than in the filmed state is then weaker the opposite way
        opposite = "around" not in case and [load["set"] for load in case["loads"]] == ["either_sign"]
        cases.append(dict(name=case["name"], force_N=[load["force_N"] for load in case["loads"]], files=files, opposite=opposite))
    meta = dict(
        files=[
            dict(name=name, sha256=hashlib.sha256(Path(p).read_bytes()).hexdigest(), grams=row["grams"], broken=bool(row["broken"]))
            for name, p, row in zip(names, paths, rows)
        ],
        cases=cases, X_MPa=spec["material"]["X_MPa"], k=spec["material"]["k"], print=spec["print"], rotation=rotation.tolist(), **meta,
    )
    np.savez_compressed(path, meta=json.dumps(meta), **arrays)


def compare_rows(names, results, changes):
    """One row per file, the source first; a copy that breaks a rule is never called stronger."""
    first = results[0]
    rows = []
    for name, result, change in zip(names, results, [None, *changes]):
        added, removed, broken = change or (None, None, [])
        ratio = first["D"] / result["D"]
        grams = round(result["grams"] - first["grams"], 1) + 0.0
        support = round(result["support"] - first["support"], 1) + 0.0
        if broken:
            verdict = "breaks " + "; ".join(broken)
        elif ratio > EQUAL:
            verdict = "stronger"
        elif ratio < 1 / EQUAL:
            verdict = "weaker"
        else:
            verdict = "no real difference"
        where = ""
        if result["spots"]:
            spot = result["spots"][0]
            where = f"{KINDS[spot['kind']]} at [{', '.join(f'{v:.1f}' for v in spot['at'])}]"
            if change and first["spots"]:
                # any source place as bad as its worst counts: mirror twins and other ties are not a move
                ties = [s for s in first["spots"] if s["demand"] * EQUAL >= first["spots"][0]["demand"]]
                same = any(s["case"] == spot["case"] and same_place(first["cases"][s["case"]], s["at"], spot["at"]) for s in ties)
                where = f"{'same place' if same else 'moved'}: {where}"
        summary = f"- {name}: " + (
            f"{verdict}; not a candidate" if broken
            else f"{verdict} (holds about {ratio:.2f} times what the source holds), {grams:+.1f} g, support {support:+.1f} cm3"
        )
        rows.append(dict(
            name=name, verdict=verdict if change else "source", ratio=ratio, grams=result["grams"], grams_change=grams,
            support=result["support"], support_change=support, broken=broken, where=where, summary=summary,
            added=added.volume if change and len(added.faces) else 0.0, removed=removed.volume if change and len(removed.faces) else 0.0,
        ))
    return rows


def compare_text(names, spec, rows, results, notes, density):
    lines = [f"# Changed copies of {names[0]}", "", *(row["summary"] for row in rows[1:]), ""]
    header = ["File", "Verdict", "Holds (times the source)", "Plastic (g, estimate)", "Change (g)", "Support (cm3)", "Change (cm3)", "Added (mm3)", "Removed (mm3)", "Worst spot"]
    lines += ["| " + " | ".join(header) + " |", "|---" * len(header) + "|"]
    for row in rows:
        cells = [
            row["name"], row["verdict"], f"{row['ratio']:.2f}", f"{row['grams']:.1f}", f"{row['grams_change']:+.1f}",
            f"{row['support']:.1f}", f"{row['support_change']:+.1f}", f"{row['added']:.1f}", f"{row['removed']:.1f}", row["where"],
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        f"Ratios within {EQUAL} of each other are no real difference. Grams are {density:g} g/cm3 times the volume times the printed share "
        "of the voxels: an estimate, not sliced grams. Clamps, loads and the zones left out around them are the source's in every file, "
        "so material added there is neither clamped nor loaded.",
        "",
        f"- Use: {spec.get('use', 'not stated')}",
        f"- Material: {spec['material']['name']}, strength between layers / within layers = {spec['material']['k']:.2f} ({spec['material']['why']})",
        *notes,
    ]
    for name, result in zip(names, results):
        lines += ["", f"## Weak spots, {name}", "", *spot_lines(result["spots"][:3], spec["material"]["X_MPa"])]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["mark", "analyse", "compare"])
    parser.add_argument("part", help="STL or single-object 3MF, millimetres")
    parser.add_argument("load_case", help="load case JSON")
    parser.add_argument("copies", nargs="*", help="compare: changed copies of the part, in its frame")
    parser.add_argument("--pose", help="compare: an STL that analyse exported for the part (default: the pose in its file)")
    parser.add_argument("-o", "--out", help="output directory (default: <part>-strength or <part>-compare next to the part)")
    parser.add_argument("--h", type=float, help="voxel size in mm (default: wall_mm / 3, else / 2)")
    parser.add_argument("--bed", type=float, default=270.0, help="side of the square print bed in mm")
    args = parser.parse_intermixed_args(argv)
    comparing = args.command == "compare"
    if (args.copies or args.pose) and not comparing:
        parser.error("only compare takes changed copies and --pose")
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, resource.getrlimit(resource.RLIMIT_AS)[1]))
    except (ImportError, ValueError, OSError):
        print("warning: no memory limit on this system")
    out = Path(args.out or Path(args.part).with_name(Path(args.part).stem + ("-compare" if comparing else "-strength")))

    def log(text):
        print(text, flush=True)

    try:
        if args.command == "mark":
            mesh, spec = read_mesh(args.part), read_case(args.load_case)
            out.mkdir(parents=True, exist_ok=True)
            mark_picture(mesh, spec, args.h or spec.get("wall_mm", 1.5) / 2, out / "mark.png")
            log(f"wrote {out / 'mark.png'}")
        elif comparing:
            compare(args.part, args.load_case, args.copies, out, args.pose, args.h, args.bed, log)
        else:
            analyse(args.part, args.load_case, out, args.h, args.bed, log)
    except (Refused, ValueError, MemoryError, OSError) as exc:
        print(f"REFUSED: {exc or type(exc).__name__}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
