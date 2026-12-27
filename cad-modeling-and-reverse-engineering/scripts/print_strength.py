#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml"]
# ///
"""Which print pose of a part is stronger under one load case, where the layers would part, and an STL turned to it.

    uv run print_strength.py mark PART LOAD.json      picture of the fixed and loaded zones, to confirm the load case
    uv run print_strength.py analyse PART LOAD.json   report.md, weak-spots.png, result.npz, one STL per offered pose

Linear, isotropic, solid: it compares poses and finds weak spots; it does not guarantee a breaking load.
The load-case format and the method are in references/print-orientation-and-strength.md.
"""
import os
import sys

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_var] = "4"  # before numpy: the host may be shared
sys.dont_write_bytecode = True

import argparse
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
TILT_GAIN, TILT_DEG = 1.25, 22  # a tilted pose must beat every resting face this close by this much
TURNS = 12  # load positions of an "around" case
THIRD_ELEMENTS = 150_000  # wall / 3 only while it stays this small (minutes matter); else wall / 2
OVERHANG = np.sin(np.radians(50))
# Strength between layers / within layers, per filament type: published hobby tests, sources in the reference.
Z_OVER_X = {"PLA": 0.5, "PLA+": 0.55, "PETG": 0.5, "ABS": 0.4, "ABS-chamber": 0.7, "PC": 0.5, "ASA": 0.3}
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
            if any(b"paint_color" in z.read(n) for n in z.namelist() if n.endswith(".model")):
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
        return {"name": given.get("type", "own values"), "k": z / x, "X_MPa": x}
    kind = given.get("type", "PLA")
    if kind not in Z_OVER_X:
        raise Refused(f"no default for filament type {kind!r}: use one of {', '.join(Z_OVER_X)}, or give X_MPa and Z_MPa")
    return {"name": kind, "k": Z_OVER_X[kind], "X_MPa": None}


def read_case(path):
    spec = json.loads(Path(path).read_text(encoding="utf8"))
    try:
        spec["material"] = read_material(spec.get("material", {}))
        regions = list(spec["fixed"])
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


def turn(degrees, around):
    return trimesh.transformations.rotation_matrix(np.radians(degrees), around["axis"], around.get("center", [0, 0, 0]))


def symmetry(mesh, around, fixed):
    """Largest divisor m of TURNS with part and clamps unchanged by a turn of 360/m about the axis."""
    points = trimesh.sample.sample_surface(mesh, 3000, seed=1)[0]
    held = fixed(points)
    for m in (12, 6, 4, 3, 2):
        moved = trimesh.transform_points(points, turn(360 / m, around))
        if (fixed(moved) != held).mean() > 0.005:
            continue
        if (trimesh.proximity.closest_point(mesh, moved)[1] > 0.1).mean() <= 0.005:
            return m
    return 1


class Solution:
    """Unit solves of every load (at every load position), linearised once; states are superposed on demand."""

    def __init__(self, mesh, spec, h, log=print):
        self.spec, self.h, self.mesh = spec, h, mesh
        tolerance = 0.6 * h
        plan = []  # (case, rotations for the print direction, positions of the load)
        total = 0
        for case in spec["cases"]:
            turns, positions = [np.eye(3)], [np.eye(4)]
            if "around" in case:
                # The load at any angle = a few load positions within one symmetry sector, times the symmetry turns.
                m = symmetry(mesh, case["around"], fixed_test(spec, tolerance))
                positions = [turn(i * 360 / TURNS, case["around"]) for i in range(TURNS // m)]
                turns = [turn(j * 360 / m, case["around"])[:3, :3] for j in range(m)]
                log(f"{case['name']}: {m}-fold symmetry, {len(positions)} load position(s)")
            total += len(positions) * int(np.prod([len(combos(load)) for load in case["loads"]]))
            plan.append((case, turns, positions))
        _, elements = fem.estimate(mesh, h)
        if total * elements > MAX_STATE_ELEMENTS:
            raise Refused(f"{total} load states x {elements:,} elements is over budget: use fewer 'any' loads or cases")

        grid, lo = fem.voxelise(mesh, h)
        self.model = model = fem.Model(grid, lo, h, fixed_test(spec, tolerance))
        self.grid, self.lo = grid, lo
        if model.dropped:
            log(f"warning: kept the largest solid body, dropped {model.dropped}")
        self.centres = lo + (model.el + 0.5) * h
        log(f"h {h:.3g} mm, {len(model.el):,} elements, {int(model.fixed.sum()):,} held nodes")
        window = fem.Window(model.el, h, WINDOW_MM)
        near_fixed = cKDTree(model.nodes[model.fixed]).query(self.centres)[0] <= WINDOW_MM
        self.blocks, self.arrays = [], {}  # arrays: unit displacements and stresses for result.npz
        for c, (case, turns, positions) in enumerate(plan):
            for p, position in enumerate(positions):
                unit, loaded = [], np.zeros(len(model.nodes), bool)
                for i, load in enumerate(case["loads"]):
                    home = trimesh.transform_points(model.nodes, np.linalg.inv(position))
                    nodes = inside(load["region"], home, tolerance) & ~model.fixed
                    if nodes.sum() <= 3:
                        raise Refused(f"{case['name']}: a load region selects {int(nodes.sum())} free voxel nodes; enlarge it")
                    loaded |= nodes
                    base = np.eye(3) if load["set"] == "any" else [np.array(load["direction"], float) / np.linalg.norm(load["direction"])]
                    fits = []
                    for j, direction in enumerate(base):
                        force = np.zeros_like(model.nodes)
                        force[nodes] = position[:3, :3] @ direction / nodes.sum()
                        u, stress = model.solve(force)
                        self.arrays[f"u_{c}_{p}_{i}_{j}"] = u.astype(np.float32)
                        self.arrays[f"s_{c}_{p}_{i}_{j}"] = stress.astype(np.float32)
                        fits.append(window.fit(stress).astype(np.float32))
                        log(f"  solved {case['name']}: position {p}, load {i}, direction {j}")
                    unit.append(np.array(fits))
                scored = ~near_fixed & (cKDTree(model.nodes[loaded]).query(self.centres)[0] > WINDOW_MM)
                if not scored.any():
                    raise Refused(f"{case['name']}: nothing is left to score outside the fixed and loaded zones")
                self.blocks.append((case, turns, unit, scored))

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


def demand(stress, n):
    """Tension across layers and shear along them for build directions n (3, r) on stresses (p, 3, 3): each (p, r)."""
    traction = stress @ n
    normal = (traction * n).sum(1)
    shear = np.sqrt(np.maximum((traction**2).sum(1) - normal**2, 0))
    return np.maximum(normal, 0), shear


class Scorer:
    """D(n) = the largest of layer demand / (Z/X) and in-layer principal tension over all scored points and states."""

    def __init__(self, solution):
        k = self.k = solution.spec["material"]["k"]
        self.bulk = 0.0
        pools = {}
        for _, turns, _, corners in solution.states():
            t = tensor(corners.reshape(-1, 6))
            values = np.linalg.eigvalsh(t)
            self.bulk = max(self.bulk, float(values[:, -1].max()))
            rho = np.abs(values).max(1)
            keep = rho / min(k, 1) > self.bulk  # no other point can ever exceed the in-layer maximum
            pool = pools.setdefault(len(turns), [turns, [], []])
            pool[1].append(t[keep])
            pool[2].append(rho[keep])
        self.groups = []
        for turns, stresses, rhos in pools.values():
            stress, rho = np.concatenate(stresses), np.concatenate(rhos)
            keep = np.flatnonzero(rho / min(k, 1) > self.bulk)
            order = keep[np.argsort(-rho[keep])]
            self.groups.append((turns, stress[order], rho[order]))

    def __call__(self, n):
        best = self.bulk
        for turns, stress, rho in self.groups:
            turned = np.array([r.T @ n for r in turns], np.float32).T
            for start in range(0, len(rho), 4096):  # sorted by spectral norm, which bounds pull and shear: stop early
                if rho[start] / self.k <= best:
                    break
                pull, shear = demand(stress[start : start + 4096], turned)
                best = max(best, float(np.sqrt((pull**2 + shear**2).max())) / self.k)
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

    Returns (keep, [(label, pose)]); the first entry is the recommendation.
    """
    low = min(p["D"] for p in pool)
    strongest = min((p for p in pool if p["D"] <= low * EQUAL), key=lambda p: (p["support"], p["D"]))
    least = min(p["support"] for p in pool)
    fewest = min((p for p in pool if p["support"] <= least + 0.5), key=lambda p: (p["D"], p["support"]))
    keep = own is not None and own["D"] <= low * EQUAL and own["support"] <= strongest["support"] + 0.5
    if keep:
        offered = [("keep as is", own)]
        if fewest["support"] < own["support"] - 0.5:
            offered.append(("fewest supports", fewest))
        return keep, offered
    offered = [("strongest", strongest)]
    if fewest is not strongest:
        offered.append(("fewest supports", fewest))
        span_d, span_s = fewest["D"] - strongest["D"], strongest["support"] - fewest["support"]
        if span_d > 0 and span_s > 0:

            def cost(p):
                return (p["D"] - strongest["D"]) / span_d + (p["support"] - fewest["support"]) / span_s

            middle = [p for p in pool if p["D"] < fewest["D"] / EQUAL and p["support"] < strongest["support"] - 0.5]
            if middle and cost(best := min(middle, key=cost)) < 1:
                offered.append(("in between", best))
    return keep, offered


def describe(p):
    up = ", ".join(f"{v:.2f}" for v in np.round(p["n"], 2) + 0.0)
    kind = {"file": "as in the file", "face": "resting on a face", "tilted": "tilted, needs feet or fins"}[p["kind"]]
    return f"{kind} (source [{up}] points up)"


# ---------------------------------------------------------------- weak spots


def voxel_demand(solution, n):
    """Per voxel for build direction n: the governing demand with its pull, shear, in-layer tension and block."""
    k = solution.spec["material"]["k"]
    value, layer, pull, shear, bulk = np.zeros((5, len(solution.model.el)))
    block = np.zeros(len(solution.model.el), int)
    for b, turns, scored, corners in solution.states():
        t = tensor(corners)  # (voxels, 8, 3, 3)
        turned = np.array([r.T @ n for r in turns], np.float32).T
        pulls, shears = (a.reshape(len(t), 8, -1) for a in demand(t.reshape(-1, 3, 3), turned))
        both = np.sqrt(pulls**2 + shears**2)
        best = both.argmax(2)[..., None]  # worst turn per corner
        both, pulls, shears = (np.take_along_axis(a, best, 2)[..., 0] for a in (both, pulls, shears))
        tension = np.maximum(np.linalg.eigvalsh(t)[..., -1], 0)
        total = np.maximum(both / k, tension)
        corner = total.argmax(1)
        rows = np.arange(len(t))
        where = np.flatnonzero(scored)
        better = total[rows, corner] > value[where]
        w, at = where[better], (rows[better], corner[better])
        value[w], pull[w], shear[w], bulk[w], block[w] = total[at], pulls[at], shears[at], tension[at], b
        layer[where] = np.maximum(layer[where], both.max(1))
    return dict(value=value, layer=layer, pull=pull, shear=shear, bulk=bulk, block=block)


def inside_corners(mesh, step):
    """Points along the sharp re-entrant edges of the mesh."""
    sharp = (mesh.face_adjacency_angles > np.radians(30)) & ~mesh.face_adjacency_convex
    points = [np.empty((0, 3))]
    for a, b in mesh.vertices[mesh.face_adjacency_edges[sharp]]:
        points.append(a + np.linspace(0, 1, int(np.linalg.norm(b - a) / step) + 2)[:, None] * (b - a))
    return np.vstack(points)


def weak_spots(solution, field, most=3):
    """Up to `most` separate places, worst first, down to 60 % of the worst demand."""
    corners = inside_corners(solution.mesh, solution.h)
    tree = cKDTree(corners) if len(corners) else None
    apart = max(2 * WINDOW_MM, 5)
    spots = []
    order = np.argsort(-field["value"])
    for i in order:
        if field["value"][i] < 0.6 * field["value"][order[0]] or len(spots) == most:
            break
        case, turns = solution.blocks[field["block"][i]][:2]
        where = solution.centres[i]

        def same(point):
            if len(turns) == 1:
                return np.linalg.norm(where - point) < apart
            axis = np.array(case["around"]["axis"], float) / np.linalg.norm(case["around"]["axis"])
            center = np.array(case["around"].get("center", [0, 0, 0]), float)
            a, b = where - center, point - center
            radial = np.linalg.norm(a - (a @ axis) * axis) - np.linalg.norm(b - (b @ axis) * axis)
            return np.hypot(radial, (a - b) @ axis) < apart  # every turned copy of a spot is the same spot

        if any(same(s["at"]) for s in spots):
            continue
        pull, shear = field["pull"][i], field["shear"][i]
        if field["bulk"][i] >= np.hypot(pull, shear) / solution.spec["material"]["k"]:
            kind, stress = "bulk", field["bulk"][i]
        elif shear > pull:
            kind, stress = "shear", np.hypot(pull, shear)
        else:
            kind, stress = "corner" if tree and tree.query(where)[0] <= WINDOW_MM else "wall", np.hypot(pull, shear)
        spots.append(dict(at=where, demand=field["value"][i], stress=stress, kind=kind, case=case["name"]))
    return spots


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


def draw(ax, triangles, colours, elev, azim):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None] + 1e-12
    light = 0.62 + 0.38 * np.clip(normals @ [0.35, -0.5, 0.79], 0, 1)
    e, a = np.radians([elev, azim])
    front = normals @ [np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)] > 0  # else thin walls look see-through
    ax.set_proj_type("ortho")
    shaded = (colours * light[:, None])[front]  # edges in the same colour close the seams between triangles
    ax.add_collection3d(Poly3DCollection(triangles[front], facecolors=shaded, edgecolors=shaded, linewidths=0.3, rasterized=True))
    low, high = triangles.min((0, 1)), triangles.max((0, 1))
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


def spot_picture(solution, columns, path):
    """columns: (title, pose, voxel demand, spots); one shared colour scale of pull and shear across layers."""
    plt = pyplot()
    triangles = fine_triangles(solution.mesh)
    nearest = cKDTree(solution.centres).query(triangles.mean(1))[1]
    top = max(max(field["layer"].max() for _, _, field, _ in columns), 1e-9)
    figure = plt.figure(figsize=(6 * len(columns), 11))
    for c, (title, pose, field, spots) in enumerate(columns):
        moved = trimesh.transform_points(triangles.reshape(-1, 3), pose["rotation"]).reshape(-1, 3, 3)
        colours = plt.cm.turbo(np.clip(field["layer"][nearest] / top, 0, 1))[:, :3]
        colours[field["value"][nearest] == 0] = 0.75  # not scored
        for row, elev in enumerate((28, -28)):
            ax = figure.add_subplot(2, len(columns), row * len(columns) + c + 1, projection="3d", computed_zorder=False)
            draw(ax, moved, colours, elev, -60)
            for number, spot in enumerate(spots, 1):
                at = trimesh.transform_points([spot["at"]], pose["rotation"])[0]
                ax.text(*at, str(number), fontsize=14, fontweight="bold", zorder=10, bbox=dict(boxstyle="circle", fc="white", alpha=0.85))
            ax.set_title(f"{title}, seen from {'above' if elev > 0 else 'below'}")
    scale = plt.cm.ScalarMappable(plt.Normalize(0, top), "turbo")
    figure.colorbar(scale, ax=figure.axes, orientation="horizontal", fraction=0.03, pad=0.02, label="pull or shear across layers, MPa (estimate)")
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


def report_text(name, spec, verdict, notes, rows, names, spots):
    material = spec["material"]
    strength = material["X_MPa"]
    applied = max(load["force_N"] for c in spec["cases"] for load in c["loads"])
    reference = min(p["D"] for label, p in rows if label != "file pose, for comparison")
    lines = [f"# Print pose: {name}", "", verdict, ""]
    header = ["Choice", "Pose", "Times weaker than the strongest", "Support (cm3)", "Bed contact (mm2)", "Height (mm)", "STL"]
    if strength:
        header.insert(3, "Holds about (N, estimate)")
    lines += ["| " + " | ".join(header) + " |", "|---" * len(header) + "|"]
    for label, p in rows:
        cells = [label, describe(p), f"{p['D'] / reference:.2f}", f"{p['support']:.1f}", f"{p['contact']:.0f}", f"{p['height']:.0f}", names.get(label, "-")]
        if strength:
            cells.insert(3, f"{applied * strength / p['D']:.0f}")
        lines.append("| " + " | ".join(cells) + " |")
    lines += [""]
    if strength:
        lines.append(
            f"The load is the {applied:g} N case scaled up to your X and Z; solid-part model, trust it within a factor of two at best."
        )
    else:
        lines.append("No breaking load is given: that needs your own measured X_MPa and Z_MPa in the load case.")
    lines += [
        f"Poses within {EQUAL} of each other count as equally strong. Support figures compare poses; they are not the slicer's number.",
        "",
        f"- Use: {spec.get('use', 'not stated')}",
        f"- Material: {material['name']}, strength between layers / within layers = {material['k']:.2f}",
        *notes,
    ]
    for label, p in rows:
        lines += ["", f"## Weak spots, {label}", ""]
        for number, s in enumerate(spots[label], 1):
            at = ", ".join(f"{v:.1f}" for v in s["at"])
            lines.append(
                f"{number}. {KINDS[s['kind']]} at source [{at}] mm: {s['stress']:.1f} MPa under {s['case']!r}"
                + (f", breaks first at about {applied * strength / s['demand']:.0f} N" if strength else "")
            )
    lines += ["", 'For each kind of spot see "Strengthening fixes" in references/print-orientation-and-strength.md.']
    lines += ["", "## STL rotations (source to print frame, before centring)", ""]
    lines += [f"- {names[label]}: {np.round(p['rotation'][:3, :3], 4).tolist()}" for label, p in rows if label in names]
    return "\n".join(lines) + "\n"


def analyse(part, case, out, h=None, bed=270.0, log=print):
    start = time.time()
    mesh, spec = read_mesh(part), read_case(case)
    h, warning = choose_h(mesh, spec.get("wall_mm"), h)
    solution = Solution(mesh, spec, h, log)
    log("scoring poses")
    own, pool = candidates(mesh, Scorer(solution), Supports(mesh, bed))
    keep, offered = select(own, pool)
    best = offered[0][1]

    if keep:
        verdict = "Keep the pose you have: no other pose is meaningfully stronger without costing more support."
    elif own is None:
        verdict = f"Print it {describe(best)}; the file's own pose does not fit the bed."
    else:
        ratio = own["D"] / best["D"]
        gain = f"about {ratio:.1f} times stronger than" if ratio > EQUAL else "as strong as, and needs less support than,"
        verdict = f"Print it {describe(best)}: {gain} the file's pose."
        if best["support"] > own["support"] + 0.5:  # so that keeping the pose stays an informed choice
            verdict += f" It costs about {best['support']:.0f} cm3 of support (file pose: {own['support']:.0f})."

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
    if own is not None and not any(p is own for _, p in rows):
        rows.append(("file pose, for comparison", own))
    fields = {label: voxel_demand(solution, p["n"]) for label, p in rows}
    spots = {label: weak_spots(solution, field) for label, field in fields.items()}
    spot_picture(solution, [(label, p, fields[label], spots[label]) for label, p in rows], out / "weak-spots.png")

    notes = [f"- Voxels {h:.3g} mm, {len(solution.model.el):,} elements, window {WINDOW_MM:g} mm, {time.time() - start:.0f} s"]
    if warning:
        notes.append(f"- **Warning: {warning}.**")
    if solution.model.dropped:
        notes.append(f"- **Warning: only the largest solid body was analysed, {solution.model.dropped} dropped.**")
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
        pose_demand=np.array([p["D"] for p in pool]),
        pose_support_cm3=np.array([p["support"] for p in pool]),
        **solution.arrays,
    )
    log(f"{verdict}\nwrote {out / 'report.md'} in {time.time() - start:.0f} s")
    return dict(verdict=verdict, keep=keep, offered=offered, pool=pool, spots=spots, warning=warning)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["mark", "analyse"])
    parser.add_argument("part", help="STL or single-object 3MF, millimetres")
    parser.add_argument("load_case", help="load case JSON")
    parser.add_argument("-o", "--out", help="output directory (default: <part>-strength next to the part)")
    parser.add_argument("--h", type=float, help="voxel size in mm (default: wall_mm / 3, else / 2)")
    parser.add_argument("--bed", type=float, default=270.0, help="side of the square print bed in mm")
    args = parser.parse_args(argv)
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, resource.getrlimit(resource.RLIMIT_AS)[1]))
    except (ImportError, ValueError, OSError):
        print("warning: no memory limit on this system")
    out = Path(args.out or Path(args.part).with_name(Path(args.part).stem + "-strength"))

    def log(text):
        print(text, flush=True)

    try:
        if args.command == "mark":
            mesh, spec = read_mesh(args.part), read_case(args.load_case)
            out.mkdir(parents=True, exist_ok=True)
            mark_picture(mesh, spec, args.h or spec.get("wall_mm", 1.5) / 2, out / "mark.png")
            log(f"wrote {out / 'mark.png'}")
        else:
            analyse(args.part, args.load_case, out, args.h, args.bed, log)
    except (Refused, ValueError, MemoryError, OSError) as exc:
        print(f"REFUSED: {exc or type(exc).__name__}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
