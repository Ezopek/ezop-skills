#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d", "pyvista", "pillow", "imageio-ffmpeg"]
# ///
"""A before/after picture and a film of finished print_strength.py compare runs. Nothing is solved here.

    uv run print_strength_show.py picture DIR [DIR...]   before-after.png in the first DIR
    uv run print_strength_show.py film DIR               film.mp4 in DIR: the load grows until the part gives way
    uv run print_strength_show.py film DIR --check       check.mp4: the same, first naming what holds and what loads

DIR is an output folder of compare; its compare.npz holds everything drawn. What is computed and what is only drawn
is in references/print-orientation-and-strength.md.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import multiprocessing
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import numpy as np
import shapely
import trimesh
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import print_strength as ps

FPS, SECONDS, LOAD_FROM, LOAD_TO, PART_S = 15, 10, 0.5, 7.0, 1.5  # film timeline, seconds
CHECK_TIMES = (11, 3.5, 8.0)  # the check film's: it names what holds and loads before the load grows
TURN_S = (0.5, 1.6)  # the check film turns to a weak place its first view cannot see: wait after the break, then turn
WIDTH = 1080  # of a film frame
STOPS = ["d9dce3", "8fc3ee", "38b6a8", "a6d64a", "ffd23a", "f97b22", "b80f0f"]  # no load ... gives way
STOPS = np.array([[int(s[i : i + 2], 16) for i in (0, 2, 4)] for s in STOPS], float)
UNSCORED, HELD, LOADED, PLAIN = (158, 160, 164), (40, 76, 140), (136, 60, 170), (176, 186, 158)
WEAKER = 1.02  # a file's own worst state this much above the filmed one is named in a caption

TEXT = {
    "en": {
        "picture": "Before and after", "film": "The same growing load", "single": "A growing load",
        "check": "This is how I understand it", "question": "Is this what you mean?", "held_here": "held here", "force_here": "the force acts here",
        "force": "The force ({way}) grows from zero until the part gives way.", "forces": "All {count} forces grow from zero until the part gives way; the arrows show their directions.",
        "mark": "Mark on the bar: the stated {n} N (about {kg} kg).", "stated_mark": "stated {n} N",
        "mark_several": "Mark on the bar: 1 × the stated loads.", "stated_mark_several": "1 × stated loads",
        "down": "downwards", "up": "upwards", "sideways": "sideways", "slant_down": "down at an angle", "slant_up": "up at an angle",
        "scale": "deflection drawn ×{ex}", "true_size": "deflection at true size", "not_to_scale": "deflection not to scale", "lines": "lines: print layers of {mm} mm", "lines_n": "lines: one in {n} print layers ({mm} mm each)",
        "stated": "{v} × the stated loads", "breaks": "gives way at about {v}", "gives": "gives way", "here": "gives way here", "rising": "load rising",
        "calm": "no stress", "limit": "gives way", "original": "the original",
        "verdict": "{name}: holds about {v} times what {source} holds",
        "other": "{name} is weaker in another load state than the one shown: there it {what}.",
        "other_opposite": "{name} is weaker in the opposite direction to the one shown: there it {what}.",
        "other_reading": "gives way at about {v}", "other_ratio": "holds about {v} times what the original holds",
        "overall": "But under “{case}”: {v} times the original.",
        "hidden": "{what}{side}: hidden {when}.", "when": ("here", "in the first view"),
        "hidden_held": "Where it is held", "hidden_force": "Where the force acts", "hidden_one": "Where one of the forces acts",
        "sides": {"under": ", underneath", "behind": ", at the back", "": ""},
        "broken": "{name} breaks a keep or keep-out rule: not a candidate.",
        "estimate": "Simulation estimate: the real figure can be off by a factor of two.",
        "short": "Short load only: a load left on gives way sooner.",
        "drawn": "The parting is drawn by hand, not simulated.",
        "legend": "Grey: not scored. Blue: held. Violet: the load.",
        "tick": "Mark on the load bar: where the original gives way.",
        "solid": "Computed as solid plastic, without walls and infill.",
        "coarse": "Coarse simulation grid for walls this thin: the figures and the kind of weak place are only approximate.",
        "equal": "{name}: no real difference from the original",
        "sliced": "{g} g", "estimated": "about {g} g (estimate)", "no_rule": "breaks a keep rule",
        "shown": "Shown for the case “{case}”. Blue: held. Violet: loaded. Ring: weakest place.",
        "cut": "Cut through the weak spot", "cut_text": "Dark: walls and skins. Light: infill, the shade is its density. Ring: weakest place.",
        "cut_solid": "Modelled as solid plastic.", "cut_shift": "The cut is moved {v} mm off the weak spot, to show the inside.",
        "cut_size": "Window {w} mm wide.",
        "no_ring": "A panel without a ring has its weakest place outside this cut: see the view above.",
        "bars": "Load it holds, as a multiple of the original", "bars_one": "Load it holds",
        "same": "Ratios within {v} are no real difference.", "grams": "Grams without a slicer figure are estimates.",
        "openings": "{name} has {n} through openings, the original {m}: check what the closed or new ones are for.",
    },
    "pl": {
        "picture": "Przed i po", "film": "Ta sama rosnąca siła", "single": "Rosnąca siła",
        "check": "Tak to rozumiem", "question": "Czy o to chodzi?", "held_here": "tu trzymane", "force_here": "tu działa siła",
        "force": "Siła ({way}) rośnie od zera, aż część puści.", "forces": "Siły ({count} naraz, kierunki pokazują strzałki) rosną od zera, aż część puści.",
        "mark": "Kreska na pasku: zadane {n} N (ok. {kg} kg).", "stated_mark": "zadane {n} N",
        "mark_several": "Kreska na pasku: 1 × zadane siły.", "stated_mark_several": "1 × zadane siły",
        "down": "w dół", "up": "w górę", "sideways": "w bok", "slant_down": "skośnie w dół", "slant_up": "skośnie w górę",
        "scale": "ugięcie powiększone ×{ex}", "true_size": "ugięcie w skali 1:1", "not_to_scale": "ugięcie nie w skali", "lines": "kreski: warstwy druku co {mm} mm", "lines_n": "kreski: co {n}. warstwa druku (warstwy {mm} mm)",
        "stated": "{v} × zadane siły", "breaks": "puszcza przy ok. {v}", "gives": "puszcza", "here": "tu puszcza", "rising": "siła rośnie",
        "calm": "spokój", "limit": "puszcza", "original": "oryginał",
        "verdict": "{name}: wytrzymuje około {v} raza tyle co {source}",
        "other": "{name}: w innym ułożeniu siły niż pokazane jest słabsze, tam {what}.",
        "other_opposite": "{name}: w przeciwnym kierunku siły niż pokazany jest słabsze, tam {what}.",
        "other_reading": "puszcza przy ok. {v}", "other_ratio": "wytrzymuje około {v} raza tyle co oryginał",
        "overall": "Ale w przypadku „{case}”: {v} raza tyle co oryginał.",
        "hidden": "{what}{side}: {when}.", "when": ("tu niewidoczne", "niewidoczne w pierwszym ujęciu"),
        "hidden_held": "Miejsce trzymania", "hidden_force": "Miejsce działania siły", "hidden_one": "Jedno z miejsc działania sił",
        "sides": {"under": " od spodu", "behind": " z tyłu", "": ""},
        "broken": "{name}: łamie zasadę zachowania kształtu, więc odpada.",
        "estimate": "Szacunek z symulacji: prawdziwy wynik może się różnić nawet 2 razy.",
        "short": "Obciążenie krótkie: przy długim puści wcześniej.",
        "drawn": "Samo rozejście się części jest dorysowane, nie policzone.",
        "legend": "Szary: bez oceny. Niebieski: trzymane. Fioletowy: obciążenie.",
        "tick": "Znacznik na pasku siły: tu puszcza oryginał.",
        "solid": "Policzone jak lity plastik, bez ścianek i wypełnienia.",
        "coarse": "Siatka symulacji za rzadka na tak cienkie ścianki: liczby i rodzaj słabego miejsca są tylko przybliżone.",
        "equal": "{name}: bez realnej różnicy wobec oryginału",
        "sliced": "{g} g", "estimated": "ok. {g} g (szacunek)", "no_rule": "łamie zasadę zachowania kształtu",
        "shown": "Pokazany przypadek „{case}”. Niebieski: trzymane. Fioletowy: obciążone. Kółko: najsłabsze miejsce.",
        "cut": "Przekrój przez najsłabsze miejsce", "cut_text": "Ciemne: ścianki i powłoki. Jasne: wypełnienie, odcień to jego gęstość. Kółko: najsłabsze miejsce.",
        "cut_solid": "Policzone jak lity plastik.", "cut_shift": "Przekrój przesunięty o {v} mm od najsłabszego miejsca, żeby było widać środek.",
        "cut_size": "Okno szerokości {w} mm.",
        "no_ring": "Panel bez kółka ma najsłabsze miejsce poza tym przekrojem: patrz widok wyżej.",
        "bars": "Ile siły zniesie, jako wielokrotność oryginału", "bars_one": "Ile siły zniesie",
        "same": "Różnice do {v} raza to żadna różnica.", "grams": "Gramy bez wyniku ze slicera to szacunek.",
        "openings": "{name}: liczba otworów na wylot to {n}, w oryginale {m}. Sprawdź, do czego służą te zamknięte lub nowe.",
    },
}


# ---------------------------------------------------------------- data and numbers


def load_run(folder):
    path = Path(folder) / "compare.npz"
    if not path.is_file():
        raise ps.Refused(f"{path} not found: run print_strength.py compare for this folder first")
    with np.load(path) as data:
        arrays = {key: data[key] for key in data.files}
    return json.loads(str(arrays.pop("meta"))), arrays


def state_of(arrays, c, i):
    """One file under one case's filmed state."""
    state = {key: arrays[f"{key}_{c}_{i}"] for key in ("nodes", "u", "held", "forces", "centres", "value")}
    state["loaded"] = [arrays[f"loaded_{c}_{i}_{j}"] for j in range(len(state["forces"]))]
    return state


def mesh_of(arrays, i):
    return trimesh.Trimesh(arrays[f"vertices_{i}"], arrays[f"faces_{i}"], process=False)


def number(value, digits, lang):
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if lang == "pl" else text


def figure(value, lang, of=None):
    """`value` to two significant digits, or with the decimals `of` would take (a running counter keeps its form)."""
    reference = abs(value if of is None else of) or 1.0
    places = 1 - math.floor(math.log10(float(f"{reference:.1e}")))
    return number(round(value, places), max(places, 0), lang)


def strength_of(meta, case):
    """The demand at which a file gives way: your X, or else what the original reaches under the stated loads."""
    return meta["X_MPa"] or case["files"][0]["D"]


def tier(meta, case):
    """1: kilograms. 2: times the stated load. 3: no own X and Z, so only comparisons with the original."""
    return 3 if not meta["X_MPa"] else 1 if len(case["force_N"]) == 1 else 2


def reading(meta, case, multiple, lang, of=None):
    """The load `multiple` times the stated one as text, or None when no absolute figure may be given. `of`: the
    multiple a running counter ends at."""
    level = tier(meta, case)
    end = multiple if of is None else of
    if level == 1:
        kg = case["force_N"][0] / 9.81
        return f"{figure(multiple * kg, lang, end * kg)} kg"
    if level == 2:
        return TEXT[lang]["stated"].format(v=figure(multiple, lang, end))
    return None


def verdict_colour(ratio):
    """Green for stronger than the source, red for weaker, near black inside the equal band."""
    return "#0b6b2e" if ratio > ps.EQUAL else "#b01010" if ratio < 1 / ps.EQUAL else "#222222"


def setup_of(meta):
    """What the folders of one picture must share besides the part files."""
    return {
        "pose": np.round(meta["rotation"], 6).tolist(),
        "print settings": (meta["print"], meta["layer_mm"]),
        "material strengths": (meta["X_MPa"], meta.get("k")),
    }


def coarse_grid(meta):
    """Whether the comparison warned that its voxels are too large for the walls or skins."""
    return any(w.startswith(("walls under-resolved", "skins not resolved")) for w in meta.get("warnings", []))


def default_labels(names):
    """File stems; when two files share one, with as many folders as it takes to tell them apart."""
    paths = [Path(name) for name in names]
    labels = [path.stem for path in paths]
    for parts in range(2, max(len(path.parts) for path in paths) + 1):
        if len(set(labels)) == len(labels):
            return labels
        labels = [str(Path(*path.parts[-parts:])) for path in paths]
    return labels


def duration(minutes):
    hours, rest = divmod(round(minutes), 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


# ---------------------------------------------------------------- geometry


def parting(mesh, state, kind, spot, h):
    """(held half, loaded half, cut height, direction of travel) if the loaded part comes off at the spot, else None.

    Only for a layer pull, only when the level cut leaves exactly two bodies, one with the whole clamp zone and one with
    the whole load zone, and only when the net force does not point from the loaded half into the held one.
    """
    if kind not in ("corner", "wall"):
        return None
    net = state["forces"].sum(0)
    if np.linalg.norm(net) <= 0.05 * np.linalg.norm(state["forces"], axis=1).sum():
        return None
    held = state["nodes"][state["held"], 2]
    loaded = state["nodes"][np.concatenate(state["loaded"]), 2]
    low, high = mesh.bounds
    for z in (spot[2], spot[2] + h / 2, spot[2] - h / 2):  # anywhere within the spot's voxel
        halves = []
        for start, end in ((low[2] - 1, z), (z, high[2] + 1)):
            slab = trimesh.creation.box(bounds=[[*(low[:2] - 1), start], [*(high[:2] + 1), end]])
            piece = trimesh.boolean.intersection([mesh, slab], engine="manifold")
            halves.append([body for body in piece.split(only_watertight=False) if body.volume > h**3])
        if [len(bodies) for bodies in halves] != [1, 1]:
            continue
        below, above = halves[0][0], halves[1][0]
        # a zone may reach one voxel past the cut: its nodes are voxel corners
        if held.max() <= z + h and loaded.min() >= z - h:
            keep, move, toward_held = below, above, -1
        elif held.min() >= z - h and loaded.max() <= z + h:
            keep, move, toward_held = above, below, 1
        else:
            continue
        direction = net / np.linalg.norm(net)
        return (keep, move, z, direction) if toward_held * direction[2] <= 0.01 else None
    return None


def visible(mesh, points, normals, toward, clear=0.05):
    """Which surface points face the direction `toward` with nothing in front of them."""
    facing = normals @ toward > 0.15
    if facing.any():
        at = np.flatnonzero(facing)
        facing[at] = ~mesh.ray.intersects_any(points[at] + clear * normals[at], np.tile(toward, (len(at), 1)))
    return facing


def zone_share(vertices, faces, inside, radius):
    """Per vertex, how much of the surface within `radius` that faces the same way is in a zone (`inside`: points to
    booleans). A zone's border then runs smooth: the voxels' steps and a CAD export's slivers do not show."""
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    count = int(np.clip(mesh.area / (radius / 5) ** 2, 2000, 300_000))
    points, face = trimesh.sample.sample_surface(mesh, count, seed=0)
    distance, index = cKDTree(points).query(vertices, k=48, distance_upper_bound=radius)
    found = np.isfinite(distance)
    index = np.where(found, index, 0)
    aligned = np.einsum("vkj,vj->vk", mesh.face_normals[face][index], mesh.vertex_normals) > 0.5
    weight = np.exp(-((np.where(found, distance, radius) / (0.6 * radius)) ** 2)) * found * aligned
    total = weight.sum(1)
    share = (weight * inside(points)[index]).sum(1) / np.maximum(total, 1e-12)
    return np.where(total > 1e-9, share, inside(vertices))


def surface(mesh, state, h, divided=None):
    """The part's surface finely divided (or `divided`: vertices and faces done by the caller): vertices, faces, demand
    (NaN: not scored), displacement and zones per vertex."""
    if divided is None:
        import pyvista as pv

        edge = max(h, (mesh.area / 60000) ** 0.5)
        # splits long edges only, so that the slivers of a CAD export do not multiply into millions of triangles
        fine = pv.PolyData(mesh.vertices, np.c_[np.full(len(mesh.faces), 3), mesh.faces].ravel()).subdivide_adaptive(max_edge_len=edge, max_n_passes=20)
        divided = np.asarray(fine.points, float), fine.faces.reshape(-1, 4)[:, 1:]
    vertices, faces = divided
    value = state["value"][cKDTree(state["centres"]).query(vertices)[1]].astype(float)
    # A wall about as thick as the unscored margin beside a zone comes out striped with its voxels: the margin is
    # drawn by distance, one and a half voxels wider than it was scored, so its border is even.
    zones = state["nodes"][np.concatenate([state["held"], *state["loaded"]])]
    unscored = (value == 0) | (cKDTree(zones).query(vertices)[0] <= ps.WINDOW_MM + 1.5 * h)
    value[unscored] = np.nan

    u = moved_by(state, vertices)
    nearest = state["tree"].query(vertices)[1]

    def in_zone(nodes):  # by the nearest solved node, so that a zone does not show through a thin wall
        zone = np.zeros(len(state["nodes"]), bool)
        zone[nodes] = True
        return zone[nearest]

    def held_at(points):
        zone = np.zeros(len(state["nodes"]), bool)
        zone[state["held"]] = True
        return zone[state["tree"].query(points)[1]]

    held = in_zone(state["held"])
    held_soft = zone_share(vertices, faces, held_at, 3 * h)
    loads = [in_zone(nodes) for nodes in state["loaded"]]
    return dict(v=vertices, f=faces, value=value, u=u, held=held, held_soft=held_soft, loaded=np.any(loads, 0), loads=loads)


def moved_by(state, points):
    """Displacement at any points, from the nearest solved nodes."""
    tree = state.setdefault("tree", cKDTree(state["nodes"]))
    distance, index = tree.query(points, k=4)
    weight = 1 / (distance + 1e-3)
    return (state["u"][index] * weight[..., None]).sum(1) / weight.sum(1)[:, None]


def load_point(mesh, points, direction, h, up=(0, 0, 1)):
    """(point, push, buried) of one load with the region nodes `points`: the surface point where its arrow touches the
    part, and whether it ends there (a push: the force goes in) or starts there. The region may be of any thickness, so
    the faces it reaches decide, not its middle. A region wholly inside the part has no surface of its own: its arrow
    then stands on the outer face straight behind the force (push) or ahead of it, on one where it does not stick out
    under the part (`up`), else on the nearer."""
    middle = points.mean(0)
    nearest = lambda spots: spots[np.linalg.norm(spots - middle, axis=1).argmin()]
    at = nearest(points)  # on the part, also around a hole
    # picked at random: every n-th of nodes in grid order can skip a whole layer of the region
    sample = points[np.random.default_rng(0).choice(len(points), 2000, replace=False)] if len(points) > 2000 else points
    closest, distance, face = trimesh.proximity.closest_point(mesh, sample)
    on = distance <= 0.6 * h  # the region's outermost voxel corners lie within half a voxel of a face
    if not on.any():
        faces = []
        for push in (True, False):
            hits = mesh.ray.intersects_location([at], [-direction if push else direction])[0]
            if len(hits):
                away = np.linalg.norm(hits - at, axis=1)
                under = np.dot(direction, up) * (1 if push else -1) > 0.1  # a camera looks from above
                faces.append((under, away.min(), not push, hits[away.argmin()]))
        if faces:
            _, _, pull, face = min(faces, key=lambda f: f[:3])
            return face, not pull, True
    lies = mesh.face_normals[face] @ direction
    entry, leave = on & (lies < -0.5), on & (lies > 0.5)
    if not (entry.any() or leave.any()):  # a force along the surface: push if most of the region has material ahead
        push = mesh.contains(sample + direction * (h + 0.2)).mean() > 0.5
        surface = trimesh.proximity.closest_point(mesh, [at])[1][0] <= 0.6 * h
        return at if surface or not on.any() else nearest(closest[on]), bool(push), False
    push = 2 * entry.sum() >= leave.sum()  # one that reaches both faces enters from behind
    reach = 2 * np.ptp(mesh.bounds, axis=0).max()
    hits, _, triangles = mesh.ray.intersects_location([at - direction * reach], [direction])  # the force's whole line
    hits = hits[(mesh.face_normals[triangles] @ direction < 0) == push]
    if len(hits):
        hit = hits[np.linalg.norm(hits - at, axis=1).argmin()]
        if np.linalg.norm(hit - at) <= np.ptp(points @ direction) + 4 * h:
            return hit, bool(push), False
    spot = nearest(closest[entry if push else leave])  # the line misses the face: it runs down a hole
    return at if abs((spot - at) @ direction) <= 0.6 * h else spot, bool(push), False  # `at` if it is as high as the face


def arrows(mesh, state, h, size, up=(0, 0, 1)):
    """(start, direction) of one arrow of length 0.18 x size per load: into the material for a push, away for a pull.
    `up` is the shown pose's up in the frame of `mesh`."""
    out = []
    for nodes, force in zip(state["loaded"], state["forces"]):
        direction = force / np.linalg.norm(force)
        at, push, _ = load_point(mesh, state["nodes"][nodes].astype(float), direction, h, up)
        out.append((at - direction * 0.18 * size if push else at, direction))
    return out


def layer_lines(mesh, layer_mm, step):
    """(height, points) of the outlines of every step-th print layer."""
    bottom, top = mesh.bounds[:, 2]
    spacing = max(0.8, (mesh.area / 60000) ** 0.5)
    lines = []
    for z in bottom + layer_mm * np.arange(step, (top - bottom) / layer_mm, step):
        section = mesh.section(plane_origin=[0, 0, z + 1e-4], plane_normal=[0, 0, 1])
        for path in section.discrete if section is not None else ():
            count = max(2, int(np.linalg.norm(np.diff(path, axis=0), axis=1).sum() / spacing))
            lines.append((z, trimesh.path.traversal.resample_path(path, count=count)))
    return lines


# ---------------------------------------------------------------- camera and drawing


def basis(elev, azim):
    """(towards the camera, right, up) of a view, degrees."""
    e, a = np.radians([elev, azim])
    toward = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
    right = np.cross([0, 0, 1], toward) if abs(toward[2]) < 0.999 else np.array([0.0, 1, 0])
    right = right / np.linalg.norm(right)
    return toward, right, np.cross(toward, right)


def default_view(meshes, spots, states, h, check=False):
    """A view that sees each file's weak place and the loaded zones, shows the part broad and the load sideways.

    `check`: (view, view after the break). The first shows what loads and what holds the part, before its weak place;
    the second shows the weak place, and is None when the first already does.
    """

    def sample(mesh, spot, state):
        centres, faces = trimesh.sample.sample_surface(mesh, 20000, seed=0)
        normals = mesh.face_normals[faces]
        distance = np.linalg.norm(centres - spot, axis=1)
        near = np.flatnonzero(distance <= max(distance.min() + 2.5, 2 * h))
        near = near[:: max(1, len(near) // 25)]
        demand = state["value"][cKDTree(state["centres"]).query(centres[near])[1]]
        weight = 0.02 + (demand / max(demand.max(), 1e-9)) ** 4  # the hot side of a thin wall, not its back
        picked = [(near, weight)]
        for nodes in (np.concatenate(state["loaded"]), state["held"]):
            zone = np.flatnonzero(cKDTree(state["nodes"][nodes]).query(centres)[0] <= h)
            zone = zone[:: max(1, len(zone) // 40)]
            picked.append((zone, np.ones(len(zone))))
        length = 0.18 * max(mesh.extents)
        arrow = [start + np.outer((0.1, 0.5, 0.9), length * direction) for start, direction in arrows(mesh, state, h, max(mesh.extents))]
        return mesh, centres, normals, picked, arrow

    samples = [sample(*item) for item in zip(meshes, spots, states)]
    net = states[0]["forces"].sum(0)
    net = net / np.linalg.norm(net) if np.linalg.norm(net) > 1e-9 else net

    def seen(mesh, centres, normals, picked, weight, toward):
        facing = visible(mesh, centres[picked], normals[picked], toward)
        return (facing * (normals[picked] @ toward) * weight).sum() / max(weight.sum(), 1e-9)

    views = [(elev, azim) for elev in (25, 50, -25) for azim in range(0, 360, 15)]
    areas = []
    for view in views:
        _, right, up = basis(*view)
        areas.append(np.ptp(meshes[0].vertices @ right) * np.ptp(meshes[0].vertices @ up))
    areas = np.array(areas) / max(areas)
    spot_seen, load_seen, held_seen, arrow_seen = np.zeros((4, len(views)))
    for k, view in enumerate(views):
        toward = basis(*view)[0]
        spot_seen[k], load_seen[k], held_seen[k] = (
            np.mean([seen(mesh, centres, normals, *parts[j], toward) for mesh, centres, normals, parts, _ in samples]) for j in range(3)
        )
        # by the worst seen arrow: of opposite forces, both have to be in the picture
        arrow_seen[k] = np.mean([min(1 - mesh.ray.intersects_any(one, np.tile(toward, (len(one), 1))).mean() for one in arrow) for mesh, *_, arrow in samples])
    toward = np.array([basis(*view)[0] for view in views])
    shown = 0.6 * (1 - np.abs(toward @ net)) + 0.6 * areas + 0.3 * np.array([elev > 0 for elev, _ in views])
    if not check:
        return views[int(np.argmax(2 * spot_seen + 0.5 * (load_seen + arrow_seen) + shown))]
    first = int(np.argmax(2.5 * load_seen + 1.5 * held_seen + 0.8 * arrow_seen + 0.4 * spot_seen + shown))
    if spot_seen[first] >= 0.5 * spot_seen.max():
        return views[first], None
    # the shortest turn that shows the weak place well
    turn = np.arccos(np.clip(toward @ toward[first], -1, 1))
    return views[first], views[int(np.argmax(spot_seen / max(spot_seen.max(), 1e-9) + 0.3 * areas - 0.15 * turn))]


def frame_camera(points, view, width, height):
    """A parallel camera that holds all points in a width x height picture."""
    toward, right, up = basis(*view)
    spans = [np.array([(points @ axis).min(), (points @ axis).max()]) for axis in (right, up, toward)]
    focal = sum(axis * span.mean() for axis, span in zip((right, up, toward), spans))
    scale = 0.54 * max(np.ptp(spans[1]), np.ptp(spans[0]) * height / width)
    return dict(view=view, focal=focal, scale=float(scale), width=width, height=height, size=float(np.ptp(points, axis=0).max()))


def project(camera, points):
    """Pixel positions of points in the camera's picture."""
    _, right, up = basis(*camera["view"])
    offset = np.asarray(points) - camera["focal"]
    per_unit = camera["height"] / 2 / camera["scale"]
    return np.stack([camera["width"] / 2 + offset @ right * per_unit, camera["height"] / 2 - offset @ up * per_unit], -1)


def plotter(camera):
    import pyvista as pv

    pl = pv.Plotter(off_screen=True, window_size=(camera["width"], camera["height"]))
    pl.set_background("white")
    pl.enable_anti_aliasing("ssaa")
    return pl


def shoot(pl, camera, parts, lines=(), loads=(), length=0):
    """One picture of [(vertices, faces, rgb)], layer outlines and load arrows of the `length` `arrows` placed them for."""
    import pyvista as pv
    from PIL import Image

    pl.clear_actors()
    for vertices, faces, colours in parts:
        mesh = pv.PolyData(vertices, np.c_[np.full(len(faces), 3), faces].ravel())
        mesh["rgb"] = colours.astype(np.uint8)
        # flat shading: smooth normals would be recomputed every frame, seconds for a finely tessellated export
        pl.add_mesh(mesh, scalars="rgb", rgb=True, ambient=0.38, diffuse=0.65, specular=0.04)
    if lines:
        cells, start = [], 0
        for points in lines:
            cells.append(np.r_[len(points), np.arange(start, start + len(points))])
            start += len(points)
        pl.add_mesh(pv.PolyData(np.vstack(lines), lines=np.concatenate(cells)), color="black", line_width=1, opacity=0.35)
    for start, direction in loads:
        pl.add_mesh(pv.Arrow(start=start, direction=direction, scale=length, tip_radius=0.13, shaft_radius=0.045), color=[c / 255 for c in LOADED])
    toward, _, up = basis(*camera["view"])
    pl.camera.parallel_projection = True
    pl.camera.position = camera["focal"] + toward * 10 * camera["size"]
    pl.camera.focal_point, pl.camera.up = camera["focal"], up
    pl.camera.parallel_scale = camera["scale"]
    pl.reset_camera_clipping_range()
    pl.render()
    return Image.fromarray(pl.screenshot(return_img=True))


def font(size, bold=False):
    from matplotlib import get_data_path
    from PIL import ImageFont

    return ImageFont.truetype(str(Path(get_data_path()) / "fonts" / "ttf" / f"DejaVuSans{'-Bold' if bold else ''}.ttf"), size)


def fitted(text, width, size, bold=False):
    """The font at `size`, or smaller until the one line fits."""
    while size > 12 and font(size, bold).getlength(text) > width:
        size -= 1
    return font(size, bold)


def break_lines(text, face, width):
    """`text` as lines no wider than `width` in this font, one word at least on each."""
    lines = [""]
    for word in text.split():
        joined = f"{lines[-1]} {word}".strip()
        if lines[-1] and face.getlength(joined) > width:
            lines.append(word)
        else:
            lines[-1] = joined
    return lines


def wrapped(draw, x, y, text, size, width, fill="#222222", bold=False, anchor="ma"):
    """Draw text broken to `width` from y down; returns the y below it."""
    for line in break_lines(text, font(size, bold), width):
        draw.text((x, y), line, font=fitted(line, width, size, bold), fill=fill, anchor=anchor)
        y += round(size * 1.3)
    return y


def ring(draw, at, radius=20):
    x, y = at
    draw.ellipse((x - radius - 3, y - radius - 3, x + radius + 3, y + radius + 3), outline="white", width=3)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="black", width=4)


def colours_of(part, level):
    """Vertex colours for demand/strength `level`, with the unscored and the two zones."""
    stop = np.clip(np.nan_to_num(level), 0, 1) * (len(STOPS) - 1)
    rgb = np.stack([np.interp(stop, np.arange(len(STOPS)), STOPS[:, k]) for k in range(3)], -1)
    rgb[np.isnan(level)] = UNSCORED
    rgb[part["held"]] = HELD
    rgb[part["loaded"]] = LOADED
    return rgb


# ---------------------------------------------------------------- picture


def cut_frame(mesh, state, spot, meta):
    """The vertical cut through `spot`: plane and window, taken from the original and used for every file."""
    spot = np.array(spot, float)
    structure = meta["print"]
    held = state["nodes"][state["held"]].mean(0)
    loaded = state["nodes"][np.concatenate(state["loaded"])].mean(0)
    for along in (loaded - held, spot - mesh.bounds.mean(0), np.array([1.0, 0, 0])):
        if np.linalg.norm(along[:2]) > 1:
            break
    t = np.array([*along[:2], 0]) / np.linalg.norm(along[:2])
    normal = np.array([-t[1], t[0], 0])
    # a spot in a side wall: a cut right there would show wall only, so move past it
    wall = structure["walls"] * structure["line_mm"] if structure else 0
    shift = 0.0
    hits, rays, _ = mesh.ray.intersects_location([spot, spot], [normal, -normal])
    if wall and set(rays) == {0, 1}:
        ahead, behind = (np.linalg.norm(hits[rays == k] - spot, axis=1).min() for k in (0, 1))
        if min(ahead, behind) < wall + 0.5:
            move = max(0, min(wall + 0.5 - min(ahead, behind), abs(ahead - behind) / 2))
            shift = move if ahead > behind else -move
    origin = spot + shift * normal

    every = np.vstack(cut_loops(mesh, origin, t, normal) or [np.zeros((1, 2))])
    low, high = every.min(0), every.max(0)
    window = min((high - low).max() * 1.08 or np.inf, max(24.0, 18 * wall))
    centre = np.where(high - low > window, np.clip(0, low + 0.47 * window, high - 0.47 * window), (low + high) / 2)
    return dict(origin=origin, t=t, normal=normal, shift=abs(shift), window=window, centre=centre)


def cut_loops(mesh, origin, t, normal):
    """The section's outlines in (along the plane, up) coordinates from `origin`."""
    section = mesh.section(plane_origin=origin, plane_normal=normal)
    paths = section.discrete if section is not None else []  # a copy may have no material in this plane
    return [np.stack([(path - origin) @ t, path[:, 2] - origin[2]], 1) for path in paths if len(path) > 2]


def cut_view(mesh, frame, mark, arrays, i, meta, pixels=600):
    """File i cut as `frame` says: walls and skins against infill, print layers over it, a ring at `mark` if it is there."""
    from PIL import Image, ImageDraw

    origin, t, window, centre = (frame[key] for key in ("origin", "t", "window", "centre"))
    h = meta["h"]
    loops = cut_loops(mesh, origin, t, frame["normal"])
    per_mm = pixels / window
    offsets = (np.arange(pixels) + 0.5) / per_mm - window / 2
    a, b = np.meshgrid(centre[0] + offsets, centre[1] - offsets)
    inside = np.zeros(a.shape, bool)
    for loop in loops:
        inside ^= shapely.contains_xy(shapely.Polygon(loop), a, b)  # even-odd: holes come out empty
    density = np.ones(a.shape)
    if f"density_{i}" in arrays:
        field = arrays[f"density_{i}"].astype(float)
        nearest = distance_transform_edt(np.isnan(field), return_distances=False, return_indices=True)
        field = field[tuple(nearest)]  # voxel stairs at the surface take the value of the solid beside them
        points = origin + a[..., None] * t + b[..., None] * np.array([0, 0, 1.0])
        index = np.clip(((points - arrays[f"lo_{i}"]) / h).astype(int), 0, np.array(field.shape) - 1)
        density = field[tuple(np.moveaxis(index, -1, 0))]
    light, dark = np.array([236, 239, 243]), np.array([66, 84, 110])
    image = np.full((*a.shape, 3), 255.0)
    image[inside] = (light + np.clip(density, 0, 1)[..., None] * (dark - light))[inside]
    step = max(1, int(np.ceil(5 / (meta["layer_mm"] * per_mm))))
    layer = np.floor((b + origin[2] - mesh.bounds[0][2]) / (meta["layer_mm"] * step))
    line = np.zeros(a.shape, bool)
    line[1:] = layer[1:] != layer[:-1]
    image[line & inside] *= 0.68
    picture = Image.fromarray(image.astype(np.uint8))
    draw = ImageDraw.Draw(picture)

    def pixel(p):
        return ((p[..., 0] - centre[0] + window / 2) * per_mm, (centre[1] + window / 2 - p[..., 1]) * per_mm)

    for loop in loops:
        draw.line(list(zip(*pixel(loop))), fill=(40, 40, 40), width=2)
    # a weak place off this plane or outside the window gets no ring: it would mark something else
    at = pixel(np.array([(mark - origin) @ t, mark[2] - origin[2]]))
    ringed = bool(abs((mark - origin) @ frame["normal"]) <= frame["shift"] + h and all(0 <= v < pixels for v in at))
    if ringed:
        ring(draw, at, 24)
    draw.rectangle((0, 0, pixels - 1, pixels - 1), outline="#c5c8cf", width=2)
    return picture, dict(window=window, shift=frame["shift"], step=step, ring=ringed)


def picture(folders, out=None, grams=None, minutes=None, labels=None, lang="en"):
    from PIL import Image, ImageDraw

    text = TEXT[lang]
    runs = [load_run(folder) for folder in folders]
    meta, arrays = runs[0]
    hashes, setup = [file["sha256"] for file in meta["files"]], setup_of(meta)
    for folder, (other, _) in zip(folders, runs):
        if [file["sha256"] for file in other["files"]] != hashes:
            raise ps.Refused(f"{folder} compares other part files than {folders[0]}: one picture needs the same files")
        differs = [what for what, value in setup_of(other).items() if value != setup[what]]
        if differs:
            raise ps.Refused(f"{folder} differs from {folders[0]} in {', '.join(differs)}: one picture needs the same")
    count = len(meta["files"])
    for name, values in (("--grams", grams), ("--minutes", minutes), ("--labels", labels)):
        if values is not None and len(values) != count:
            raise ps.Refused(f"{name} needs one value per file ({count})")
    labels = labels or default_labels([file["name"] for file in meta["files"]])
    broken = [any(other["files"][i]["broken"] for other, _ in runs) for i in range(count)]  # rules may differ per folder
    c = int(np.argmax([case["files"][0]["D"] for case in meta["cases"]]))  # the case that governs the original
    case, h = meta["cases"][c], meta["h"]
    meshes = [mesh_of(arrays, i) for i in range(count)]
    states = [state_of(arrays, c, i) for i in range(count)]
    spots = [np.array(file["spot"]) for file in case["files"]]
    view = default_view(meshes, spots, states, h)

    column = 600
    width = max(1200, column * count)
    left = (width - column * count) // 2
    size = max(np.ptp(mesh.bounds, axis=0).max() for mesh in meshes)
    lead = [arrows(mesh, state, h, size) for mesh, state in zip(meshes, states)]
    tips = [start + k * 0.18 * size * direction for items in lead for start, direction in items for k in (0, 1)]
    everything = np.vstack([*(mesh.vertices for mesh in meshes), tips])
    camera = frame_camera(everything, view, column, 560)

    canvas = Image.new("RGB", (width, 4000 + 200 * count * sum(len(m["cases"]) for m, _ in runs)), "white")
    draw = ImageDraw.Draw(canvas)
    y = wrapped(draw, width / 2, 30, text["picture"], 52, width - 40, bold=True) + 14
    for i, file in enumerate(meta["files"]):
        x = left + column * i + column / 2
        draw.text((x, y), labels[i], font=fitted(labels[i], column - 30, 42, True), fill="#111111", anchor="ma")
        weight = (text["sliced"].format(g=number(grams[i], 1, lang)) if grams
                  else text["estimated"].format(g=number(file["grams"], 1, lang)))
        if minutes:
            weight += f" · {duration(minutes[i])}"
        draw.text((x, y + 56), weight, font=fitted(weight, column - 30, 32), fill="#333333", anchor="ma")
        if broken[i]:
            draw.text((x, y + 100), text["no_rule"], font=fitted(text["no_rule"], column - 30, 30, True), fill="#b01010", anchor="ma")
    y += 100 + (44 if any(broken) else 0)

    pl = plotter(camera)
    for i, (mesh, state) in enumerate(zip(meshes, states)):
        part = surface(mesh, state, h)
        colours = colours_of(part, np.zeros(len(part["v"])))
        colours[~(part["held"] | part["loaded"])] = PLAIN
        shot = shoot(pl, camera, [(part["v"], part["f"], colours)], loads=lead[i], length=0.18 * size)
        ring(ImageDraw.Draw(shot), project(camera, spots[i]))
        canvas.paste(shot, (left + column * i, y))
    pl.close()
    y += 560 + 10
    y = wrapped(draw, width / 2, y, text["shown"].format(case=case["name"]), 31, width - 60, "#333333") + 30

    y = wrapped(draw, width / 2, y, text["cut"], 36, width - 40, bold=True) + 6
    notes = []
    # one plane and window for every file: through the original's weak spot
    frame = cut_frame(meshes[0], states[0], spots[0], meta)
    for i, mesh in enumerate(meshes):
        image, note = cut_view(mesh, frame, spots[i], arrays, i, meta, column - 20)
        canvas.paste(image, (left + column * i + 10, y))
        draw.text((left + column * i + column / 2, y + column - 14), labels[i], font=fitted(labels[i], column - 30, 30, True), fill="#222222", anchor="ma")
        notes.append(note)
    y += column + 30
    lines = text["lines"] if notes[0]["step"] == 1 else text["lines_n"]
    cut_text = [text["cut_text"] if f"density_0" in arrays else text["cut_solid"],
                lines.format(n=notes[0]["step"], mm=number(meta["layer_mm"], 2, lang).rstrip("0").rstrip(",.")) + ".",
                text["cut_size"].format(w=number(notes[0]["window"], 0, lang))]
    if notes[0]["shift"] > 0.05:
        cut_text.append(text["cut_shift"].format(v=number(notes[0]["shift"], 1, lang)))
    if not all(note["ring"] for note in notes):
        cut_text.append(text["no_ring"])
    cut_text = " ".join(part[0].upper() + part[1:] for part in cut_text)
    y = wrapped(draw, width / 2, y, cut_text, 31, width - 60, "#333333") + 34

    groups = [(run_meta, item) for run_meta, _ in runs for item in run_meta["cases"]]
    if count > 1 or any(tier(m, item) < 3 for m, item in groups):
        y = wrapped(draw, 40, y, text["bars" if count > 1 else "bars_one"], 36, width - 80, bold=True, anchor="la") + 10
        longest = max(file["ratio"] for _, item in groups for file in item["files"])
        for run_meta, item in groups:
            if count == 1 and tier(run_meta, item) == 3:
                continue
            y = wrapped(draw, 40, y, item["name"], 32, width - 80, anchor="la") + 4
            for i, file in enumerate(item["files"]):
                value = [number(file["ratio"], 2, lang)] if count > 1 else []
                absolute = reading(run_meta, item, strength_of(run_meta, item) / file["own"], lang)
                value = " · ".join(value + ([absolute] if absolute else []))
                long = (width - 600) * file["ratio"] / longest
                bad = run_meta["files"][i]["broken"]  # this folder's rules
                draw.rectangle((40, y, 40 + long, y + 44), fill="#8a8a8a" if i == 0 else "#b01010" if bad else verdict_colour(file["ratio"]))
                line = f"{value}   {labels[i]}"
                draw.text((40 + long + 16, y + 22), line, font=fitted(line, width - 80 - long - 16, 30), fill="#222222", anchor="lm")
                y += 52
                if bad:  # on its own line: beside the longest bar it would be too small to read
                    draw.text((40, y - 2), text["no_rule"], font=font(30, True), fill="#b01010")
                    y += 42
            y += 22
    footnotes = [text["estimate"], text["short"]]
    if count > 1:
        footnotes.append(text["same"].format(v=number(ps.EQUAL, 2, lang)))
    if grams is None:
        footnotes.append(text["grams"])
    if any(run_meta["solid"] and run_meta["print"] for run_meta, _ in runs):
        footnotes.append(text["solid"])
    if any(coarse_grid(run_meta) for run_meta, _ in runs):
        footnotes.append(text["coarse"])
    footnotes += [text["broken"].format(name=labels[i]) for i in range(count) if broken[i]]
    holes = next((other["openings"] for other, _ in runs if other.get("openings")), [0] * count)  # older runs lack them
    footnotes += [text["openings"].format(name=labels[i], n=holes[i], m=holes[0]) for i in range(1, count) if holes[i] != holes[0]]
    y += 10
    for note in footnotes:
        y = wrapped(draw, 40, y, note, 30, width - 80, "#444444", anchor="la")
    out = Path(out or Path(folders[0]) / "before-after.png")
    canvas.crop((0, 0, width, y + 30)).save(out)
    return out


# ---------------------------------------------------------------- film


def pick(names, wanted, what, among=None):
    """The one index in `among` whose name is `wanted`, or ends in it with or without the extension."""
    among = range(len(names)) if among is None else among
    parts = Path(wanted).parts

    def ends(path):
        return path.parts[-len(parts) :] == parts

    found = [i for i in among if names[i] == wanted] or [i for i in among if ends(Path(names[i])) or ends(Path(names[i]).with_suffix(""))]
    if len(found) == 1:
        return found[0]
    raise ps.Refused(f"{'more than one' if found else 'no'} {what} {wanted!r}: there are {', '.join(names[i] for i in among)}")


def named_force(forces, turn, lang):
    """The load in words: which way one force points in the pose shown; of several, only how many, because their sum
    names no direction of theirs (two opposite ones add up to nothing)."""
    text = TEXT[lang]
    if len(forces) > 1:
        return text["forces"].format(count=len(forces))
    net = turn @ forces[0]
    angle = np.degrees(np.arccos(np.clip(net[2] / max(np.linalg.norm(net), 1e-9), -1, 1)))
    way = text[("up", "slant_up", "sideways", "slant_down", "down")[int(np.searchsorted([25, 65, 115, 155], angle))]]
    return text["force"].format(way=way)


def stated_load(forces, lang):
    """The check film's mark at the stated load: (the caption's sentence, the label under the bar). Newtons and kilograms
    only for one force: several do not add up to one load (two opposite 20 N are not 40 N)."""
    text = TEXT[lang]
    if len(forces) > 1:
        return text["mark_several"], text["stated_mark_several"]
    total = np.linalg.norm(forces[0])
    return text["mark"].format(n=figure(total, lang), kg=figure(total / 9.81, lang)), text["stated_mark"].format(n=figure(total, lang))


def moving_text(meta, case, exaggeration, lang):
    """How the movement drawn relates to the real one; without X and Z that is unknown."""
    text = TEXT[lang]
    if tier(meta, case) == 3:
        return text["not_to_scale"]
    return text["scale"].format(ex=exaggeration) if exaggeration > 1 else text["true_size"]


def weaker_elsewhere(figures):
    """The file's own worst load state is not the filmed one: the break load shown for it is too high."""
    return figures["own"] > figures["D"] * WEAKER


def overall_otherwise(meta, c, files, lang):
    """compare's own verdict takes each file's worst load case. The line a film of case `c` adds when that verdict falls on
    another side of the equal band than the filmed case's; else None."""
    if len(files) < 2 or len(meta["cases"]) < 2 or meta["files"][files[1]]["broken"]:
        return None
    own = np.array([[case["files"][i]["own"] for i in files] for case in meta["cases"]])
    overall, filmed = own[:, 0].max() / own[:, 1].max(), meta["cases"][c]["files"][files[1]]["ratio"]
    side = [0 if 1 / ps.EQUAL <= ratio <= ps.EQUAL else np.sign(ratio - 1) for ratio in (overall, filmed)]
    if side[0] == side[1]:
        return None
    other = meta["cases"][int(np.argmax(own[:, 1 if overall < filmed else 0]))]  # the case that pulls the verdict away
    return TEXT[lang]["overall"].format(case=other["name"], v=figure(other["files"][files[1]]["ratio"], lang))


def file_notes(meta, case, files, labels, lang):
    """What a film must add about its files: a weaker load state than the one shown, and a broken shape rule."""
    text, notes = TEXT[lang], []
    for i, label in zip(files, labels):
        figures = case["files"][i]
        if weaker_elsewhere(figures):
            if tier(meta, case) == 3:
                what = text["other_ratio"].format(v=number(figures["ratio"], 2, lang))
            else:
                what = text["other_reading"].format(v=reading(meta, case, strength_of(meta, case) / figures["own"], lang))
            notes.append(text["other_opposite" if case.get("opposite") else "other"].format(name=label, what=what))
        if meta["files"][i]["broken"]:
            notes.append(text["broken"].format(name=label))
    return notes


def plan_film(folder, case=None, copy=None, labels=None, up=None, view=None, lang="en", check=False):
    """Everything the frames share: the files and state filmed, the break loads, partings, camera and layout."""
    text = TEXT[lang]
    meta, arrays = load_run(folder)
    names = [file["name"] for file in meta["files"]]
    cases = [item["name"] for item in meta["cases"]]
    c = pick(cases, case, "case") if case else int(np.argmax([item["files"][0]["D"] for item in meta["cases"]]))
    if check:  # how the load case was understood: the part itself, no copy
        files = [0]
    elif copy:
        files = [0, pick(names, copy, "copy", range(1, len(names)))]
    elif len(names) > 2:
        raise ps.Refused(f"the film takes the original and one copy: choose with --copy from {', '.join(names[1:])}")
    else:
        files = list(range(len(names)))
    if labels is not None and len(labels) != len(files):
        raise ps.Refused(f"--labels needs one label per filmed file ({len(files)})")
    labels = labels or [default_labels(names)[i] for i in files]
    case = meta["cases"][c]
    strength, h = strength_of(meta, case), meta["h"]
    breaks = [strength / case["files"][i]["D"] for i in files]  # multiples of the stated loads
    last = max(breaks)

    turn = np.eye(3)
    if up is not None:
        if not np.linalg.norm(up) > 0:
            raise ps.Refused("--up has zero length")
        turn = trimesh.geometry.align_vectors(np.array(meta["rotation"])[:3, :3] @ up, ps.UP)[:3, :3]
    meshes = [mesh_of(arrays, i) for i in files]
    states = [state_of(arrays, c, i) for i in files]
    size = max(np.ptp(mesh.bounds, axis=0).max() for mesh in meshes)
    # one exaggeration for both: the largest movement drawn is about a tenth of the part, never less than true size
    moved = max(np.linalg.norm(state["u"], axis=1).max() * at for state, at in zip(states, breaks))
    exaggeration = max([1] + [v for v in (1, 2, 3, 5, 10, 15, 20, 30, 50, 100, 200, 500, 1000) if v * moved <= 0.09 * size])
    splits = [parting(mesh, state, case["files"][i]["kind"], case["files"][i]["spot"], h) for mesh, state, i in zip(meshes, states, files)]
    travel = 0.16 * size

    points, spots = [], []
    for mesh, state, split, at, i in zip(meshes, states, splits, breaks, files):
        shift = exaggeration * at * moved_by(state, mesh.vertices)
        points += [mesh.vertices, mesh.vertices + shift]
        if split:
            keep, move, _, direction = split
            points.append(move.vertices + exaggeration * at * moved_by(state, move.vertices) + travel * direction)
        for start, direction in arrows(mesh, state, h, size, turn.T @ [0, 0, 1]):
            for moved in (0, at):  # an arrow is highest before the part gives under it
                points.append(start + exaggeration * moved * moved_by(state, [start]) + np.outer([0, 0.18 * size], direction))
        spots.append(np.array(case["files"][i]["spot"]))
    points = np.vstack(points) @ turn.T
    after = None  # the view a check film turns to after the break
    if view is None:
        shown = [trimesh.Trimesh(mesh.vertices @ turn.T, mesh.faces, process=False) for mesh in meshes]
        turned = [{**state, **{key: state[key] @ turn.T for key in ("nodes", "centres", "forces")}} for state in states]
        for state in turned:
            state.pop("tree", None)  # built on the unturned nodes
        view = default_view(shown, [spot @ turn.T for spot in spots], turned, h, check)
        if check:
            view, after = view
    _, right, above = basis(*view)
    aspect = np.ptp(points @ right) / max(np.ptp(points @ above), 1e-9)
    stacked = len(files) == 2 and aspect > 1.15
    panel = WIDTH if stacked or len(files) == 1 else WIDTH // 2
    low, high = {True: (420, 640), False: (600, 1000) if panel < WIDTH else (640, 1100)}[stacked]
    tall = int(np.clip(panel / aspect * 1.04, low, high)) // 2 * 2
    camera = frame_camera(points, tuple(view), panel, tall)
    if after:  # one scale for the whole turn
        start = camera
        camera["scale"] = max(frame_camera(points, between(start, after, k), panel, tall)["scale"] for k in np.linspace(0, 1, 9))
    layer = meta["layer_mm"]
    step = max(1, int(np.ceil(5 / (layer * tall / 2 / camera["scale"]))))
    lines = (text["lines"] if step == 1 else text["lines_n"]).format(n=step, mm=f"{layer:g}".replace(".", "," if lang == "pl" else "."))

    notes = file_notes(meta, case, files, labels, lang)
    other = overall_otherwise(meta, c, files, lang)
    captions = notes + ([other] if other else []) + [text["estimate"], text["short"]]
    if any(splits):
        captions.append(text["drawn"])
    captions.append(text["legend"])
    if len(files) == 2:
        captions.append(text["tick"])
    if meta["solid"] and meta["print"]:
        captions.append(text["solid"])
    if coarse_grid(meta):
        captions.append(text["coarse"])
    force, stated = None, None
    if check:
        force = named_force(states[0]["forces"], turn, lang)
        if tier(meta, case) < 3:  # without X and Z the original gives way at the stated load by definition: no mark
            sentence, stated = stated_load(states[0]["forces"], lang)
            force += " " + sentence
    moving = moving_text(meta, case, exaggeration, lang)
    times = (SECONDS, LOAD_FROM, LOAD_TO) if not check else (CHECK_TIMES[0] + (2 if after else 0), *CHECK_TIMES[1:])
    verdict = None
    if len(files) == 2:
        ratio = case["files"][files[1]]["ratio"]
        words = text["equal" if 1 / ps.EQUAL <= ratio <= ps.EQUAL else "verdict"]
        colour = "#b01010" if meta["files"][files[1]]["broken"] else verdict_colour(ratio)  # never green: not a candidate
        verdict = words.format(name=labels[1], v=number(ratio, 2, lang), source=text["original"]), colour
    return dict(
        folder=str(folder), c=c, files=files, labels=labels, lang=lang, turn=turn, camera=camera, stacked=stacked,
        check=check, force=force, stated=stated, after=after, times=times, notes=notes, moving=moving,
        breaks=breaks, last=last, exaggeration=exaggeration, travel=travel, step=step, captions=captions, verdict=verdict,
        subtitle=f"{case['name']} · {moving} · {lines}",
    )


def between(camera, after, k):
    """The view k of the way from the camera's to `after`, the shorter way round."""
    (elev, azim), (to_elev, to_azim) = camera["view"], after
    return elev + (to_elev - elev) * k, azim + ((to_azim - azim + 180) % 360 - 180) * k


def point_at(shot, camera, mesh, points, words, anchor_taken):
    """In a check film's first seconds: a name in free white space with a line to the nearest of `points` the camera sees.
    False when none is seen."""
    from PIL import ImageDraw

    if not len(points):  # a region wholly inside the part
        return False
    toward = basis(*camera["view"])[0]
    points = points[:: max(1, len(points) // 200)]
    nearby = trimesh.proximity.closest_point(mesh, points)[2]
    normals = mesh.face_normals[nearby]
    seen = points[visible(mesh, points, normals, toward, 0.1)]
    if not len(seen):
        return False
    at = project(camera, seen[np.linalg.norm(seen - seen.mean(0), axis=1).argmin()])
    face = font(30, True)
    wide, tall = face.getlength(words) + 16, 44
    white = np.asarray(shot.convert("L")) > 250
    for radius in range(50, 500, 15):
        for angle in np.linspace(0, 2 * np.pi, 32, endpoint=False):
            x, y = at + [np.cos(angle) * (radius + wide / 2), np.sin(angle) * radius]
            x0, y0, x1, y1 = int(x - wide / 2), int(y - tall / 2), int(x + wide / 2), int(y + tall / 2)
            if x0 < 0 or y0 < 0 or x1 >= shot.width or y1 >= shot.height or not white[y0:y1, x0:x1].all():
                continue
            if any(x0 < b[2] and x1 > b[0] and y0 < b[3] and y1 > b[1] for b in anchor_taken):
                continue
            anchor_taken.append((x0, y0, x1, y1))
            draw = ImageDraw.Draw(shot)
            edge = (float(np.clip(at[0], x0, x1)), float(np.clip(at[1], y0, y1)))
            draw.line([edge, tuple(at)], fill="#111111", width=3)
            draw.ellipse((at[0] - 7, at[1] - 7, at[0] + 7, at[1] + 7), fill="#111111")
            draw.text((x, y), words, font=face, fill="#111111", anchor="mm")
            return True
    return False


def hidden_side(camera, mesh, vertices, faces, zone):
    """None when the view sees the zone (a tenth of its area or more: a sliver round an edge does not count), else the
    side of the part it is certainly on: "under", "behind", or "" when that is not certain."""
    full = zone[faces].all(1)
    faces = faces[full if full.any() else zone[faces].any(1)]
    if not len(faces):  # a region wholly inside the part
        return ""
    cross = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
    area = np.linalg.norm(cross, axis=1)
    normal = cross / np.maximum(area, 1e-12)[:, None]
    toward = basis(*camera["view"])[0]
    some = np.random.default_rng(0).choice(len(faces), 400, p=area / area.sum())
    if visible(mesh, vertices[faces[some]].mean(1), normal[some], toward, 0.1).mean() >= 0.1:
        return None
    level = toward[:2] / max(np.linalg.norm(toward[:2]), 1e-9)
    for side, on in (("under", normal[:, 2] < -0.7), ("behind", normal[:, :2] @ level < -0.7)):
        if area[on].sum() >= 0.9 * area.sum():
            return side
    return ""


def check_zones(camera, mesh, turn, whole, lang, turns=False):
    """A check film's held and loaded zones: [(points, words)] to label in the opening view, and a header line for each
    zone that view cannot show, every load's own included. `whole`: the part's surface(); `mesh`: the part, turned;
    `turns`: the film turns to another view later."""
    text, vertices, zones, hidden = TEXT[lang], whole["v"] @ turn.T, [], []

    def line(what, side):
        return text["hidden"].format(what=text[what], side=text["sides"][side], when=text["when"][turns])

    side = hidden_side(camera, mesh, vertices, whole["f"], whole["held"])
    if side is None:
        zones.append((vertices[whole["held"]], text["held_here"]))
    else:
        hidden.append(line("hidden_held", side))
    sides = [hidden_side(camera, mesh, vertices, whole["f"], load) for load in whole["loads"]]
    shown = [load for load, side in zip(whole["loads"], sides) if side is None]
    if shown:
        zones.append((vertices[np.any(shown, 0)], text["force_here"]))
        hidden += dict.fromkeys(line("hidden_one", side) for side in sides if side is not None)
    else:
        hidden.append(line("hidden_force", sides[0] if len(set(sides)) == 1 else ""))
    return zones, hidden


def scene(plan):
    """A function from a time in seconds to the film frame."""
    from PIL import Image, ImageDraw

    lang, camera, turn = plan["lang"], plan["camera"], plan["turn"]
    text = TEXT[lang]
    meta, arrays = load_run(plan["folder"])
    c, files, h = plan["c"], plan["files"], meta["h"]
    _, load_from, load_to = plan["times"]
    case = meta["cases"][c]
    strength = strength_of(meta, case)
    panel, tall = camera["width"], camera["height"]
    bodies, hidden = [], []
    size = max(np.ptp(mesh_of(arrays, i).bounds, axis=0).max() for i in files)
    for i, breaks in zip(files, plan["breaks"]):
        mesh, state = mesh_of(arrays, i), state_of(arrays, c, i)
        split = parting(mesh, state, case["files"][i]["kind"], case["files"][i]["spot"], h)
        halves = [surface(part, state, h) for part in (split[:2] if split else [mesh])]
        lines = layer_lines(mesh, meta["layer_mm"], plan["step"])
        lines = [(points, moved_by(state, points), bool(split) and (z > split[2]) == (split[1].centroid[2] > split[2])) for z, points in lines]
        lead = [(start, direction, moved_by(state, [start])[0]) for start, direction in arrows(mesh, state, h, size, turn.T @ [0, 0, 1])]
        spot = np.array(case["files"][i]["spot"], float)
        bodies.append(dict(halves=halves, lines=lines, lead=lead, split=split, breaks=breaks, spot=spot, spot_u=moved_by(state, [spot])[0]))
        if plan["check"]:
            whole = surface(mesh, state, h)
            for half in halves:
                half["held"] = half["held_soft"] > 0.5  # the held zone's border without voxel teeth
            bodies[-1]["vertices"] = mesh.vertices
            bodies[-1]["mesh"] = trimesh.Trimesh(mesh.vertices @ turn.T, mesh.faces, process=False)
            bodies[-1]["zones"], hidden = check_zones(camera, bodies[-1]["mesh"], turn, whole, lang, bool(plan["after"]))

    # static layout
    canvas = Image.new("RGB", (WIDTH, 4000), "white")
    draw = ImageDraw.Draw(canvas)
    title = text["check" if plan["check"] else "film" if len(files) == 2 else "single"]
    y = wrapped(draw, WIDTH / 2, 24, title, 46, WIDTH - 40, bold=True) + 2
    y = wrapped(draw, WIDTH / 2, y, plan["subtitle"], 30, WIDTH - 50, "#444444") + 12
    if plan["check"]:
        y = wrapped(draw, WIDTH / 2, y, plan["force"], 34, WIDTH - 50, "#111111", bold=True) + 12
        for line in hidden:  # on every frame, so it stands beside the question too
            y = wrapped(draw, WIDTH / 2, y, line, 34, WIDTH - 50, "#111111") + 6
    under = 150 if plan["check"] else 116  # the reading and its bar, and in a check film the stated load's mark
    places = []  # (x of the panel, top of its label)
    for n, label in enumerate(plan["labels"]):
        x = 0 if panel == WIDTH else n * panel
        draw.text((x + panel / 2, y), label, font=fitted(label, panel - 24, 36, True), fill="#111111", anchor="ma")
        places.append((x, y))
        if plan["stacked"]:
            y += 48 + tall + under
    if not plan["stacked"]:
        y += 48 + tall + under
    y += 14
    bar = (260, WIDTH - 260)
    for x in range(*bar):
        stop = (x - bar[0]) / (bar[1] - bar[0]) * (len(STOPS) - 1)
        draw.line([(x, y), (x, y + 26)], fill=tuple(int(np.interp(stop, np.arange(len(STOPS)), STOPS[:, k])) for k in range(3)))
    draw.text((bar[0] - 14, y + 13), text["calm"], font=fitted(text["calm"], 230, 26), fill="#333333", anchor="rm")
    draw.text((bar[1] + 14, y + 13), text["limit"], font=fitted(text["limit"], 230, 26), fill="#333333", anchor="lm")
    y += 46
    verdict_at = y
    closing = (text["question"], "#111111") if plan["check"] else plan["verdict"]
    if closing:
        y = wrapped(ImageDraw.Draw(Image.new("RGB", (1, 1))), 0, y, closing[0], 36, WIDTH - 60, bold=True) + 8
    for note in plan["captions"]:
        y = wrapped(draw, WIDTH / 2, y, note, 29, WIDTH - 50, "#333333")
    canvas = canvas.crop((0, 0, WIDTH, (y + 24) // 2 * 2))
    pl = plotter(camera)
    points = np.vstack([mesh_of(arrays, i).vertices for i in files]) @ turn.T
    scale = max(plan["last"], 1.0) if plan["check"] else plan["last"]  # the bar's end, in multiples of the stated loads
    turning = plan["after"]

    def view_at(t):
        """(camera, whether it has arrived) at time t."""
        if not turning:
            return camera, True
        k = np.clip((t - load_to - TURN_S[0]) / TURN_S[1], 0, 1)
        if k == 0:
            return camera, False
        smooth = k * k * (3 - 2 * k)
        view = between(camera, turning, smooth)
        deformed = np.vstack([points, *((body["vertices"] + plan["exaggeration"] * body["breaks"] * moved_by(state_of(arrays, c, i), body["vertices"])) @ turn.T
                                        for body, i in zip(bodies, files))])
        return {**frame_camera(deformed, view, panel, tall), "scale": camera["scale"], "size": camera["size"]}, k == 1

    def frame(t):
        image = canvas.copy()
        camera_now, arrived = view_at(t)
        load = plan["last"] * np.clip((t - load_from) / (load_to - load_from), 0, 1)
        for n, body in enumerate(bodies):
            since = t - (load_from + (load_to - load_from) * body["breaks"] / plan["last"])
            broken = since >= -1e-9
            at = body["breaks"] if broken else load
            stretch = plan["exaggeration"] * at
            offset = np.zeros(3)
            if broken and body["split"]:
                k = np.clip(since / PART_S, 0, 1)
                offset = k * k * (3 - 2 * k) * plan["travel"] * body["split"][3]
            parts = [
                ((half["v"] + stretch * half["u"] + (offset if j else 0)) @ turn.T, half["f"], colours_of(half, half["value"] * at / strength))
                for j, half in enumerate(body["halves"])
            ]
            # a hair towards the camera (no change in a parallel view), or the surface cuts the lines into dashes
            nearer = basis(*camera_now["view"])[0] * 0.25
            lines = [(points + stretch * u + (offset if moves else 0)) @ turn.T + nearer for points, u, moves in body["lines"]]
            lead = [((start + stretch * u + offset) @ turn.T, turn @ direction) for start, direction, u in body["lead"]]
            shot = shoot(pl, camera_now, parts, lines, lead, 0.18 * size)
            over = ImageDraw.Draw(shot)
            if broken and arrived:  # never a ring over a weak place the view does not show yet
                px, py = project(camera_now, (body["spot"] + stretch * body["spot_u"]) @ turn.T)
                ring(over, (px, py))
                face = fitted(text["here"], panel - 20, 30, True)
                half_width = face.getlength(text["here"]) / 2
                where = (float(np.clip(px, half_width + 40, panel - half_width - 40)), py - 50 if py > 70 else py + 50)
                over.text(where, text["here"], font=face, fill="#111111", anchor="mm", stroke_width=4, stroke_fill="white")
            if plan["check"] and t < load_from:
                taken = []
                for zone, words in body["zones"]:
                    point_at(shot, camera, body["mesh"], zone, words, taken)
            x, top = places[n]
            image.paste(shot, (x, top + 48))
            paint = ImageDraw.Draw(image)
            below = top + 48 + tall + 4
            now = reading(meta, case, at, lang, body["breaks"])
            if broken:
                words = text["breaks"].format(v=now) if now else text["gives"]
            else:
                words = now or text["rising"]
            wrapped(paint, x + panel / 2, below, words, 36, panel - 24, "#b01010" if broken else "#111111", bold=True)
            left, right = x + 40, x + panel - 40
            paint.rectangle((left, below + 92, right, below + 106), fill="#e4e6ea")
            if at > 0:
                paint.rectangle((left, below + 92, left + (right - left) * at / scale, below + 106), fill="#b01010" if broken else "#555b66")
            if len(files) == 2:
                mark = left + (right - left) * bodies[0]["breaks"] / scale
                paint.rectangle((mark - 2, below + 86, mark + 2, below + 112), fill="black")
            if plan["stated"]:
                mark = left + (right - left) / scale
                paint.rectangle((mark - 2, below + 86, mark + 2, below + 112), fill="black")
                half_width = font(28).getlength(plan["stated"]) / 2
                paint.text((float(np.clip(mark, x + half_width + 40, x + panel - half_width - 40)), below + 116), plan["stated"], font=font(28), fill="#111111", anchor="ma")
            if plan["stacked"] or panel < WIDTH:
                paint.line([(x, top), (x + panel, top)], fill="#c5c8cf", width=2)
        if closing and t >= load_to + (sum(TURN_S) if turning else 0.5):
            words, colour = closing
            wrapped(ImageDraw.Draw(image), WIDTH / 2, verdict_at, words, 36, WIDTH - 60, colour, bold=True)
        return image

    return frame


def render_range(plan, start, stop, path):
    """Frames [start, stop) of the film into their own file."""
    import imageio_ffmpeg

    frame = scene(plan)
    image = frame(start / FPS)
    writer = imageio_ffmpeg.write_frames(
        str(path), image.size, fps=FPS, codec="libx264", pix_fmt_in="rgb24", pix_fmt_out="yuv420p",
        output_params=["-crf", "20"], macro_block_size=1, ffmpeg_log_level="error",
    )
    writer.send(None)
    writer.send(image.tobytes())
    for n in range(start + 1, stop):
        writer.send(frame(n / FPS).tobytes())
    writer.close()


def film(folder, case=None, copy=None, labels=None, up=None, view=None, lang="en", jobs=4, out=None, check=False):
    import imageio_ffmpeg

    plan = plan_film(folder, case, copy, labels, up, view, lang, check)
    out = Path(out or Path(folder) / ("check.mp4" if check else "film.mp4"))
    edges = np.linspace(0, FPS * plan["times"][0], max(1, jobs) + 1).round().astype(int)
    with tempfile.TemporaryDirectory() as temporary:
        pieces = [(plan, int(a), int(b), Path(temporary) / f"{n:02d}.mp4") for n, (a, b) in enumerate(zip(edges, edges[1:])) if b > a]
        # spawn: the graphics library does not survive a fork
        # an executor, not a Pool: a worker that dies with the renderer raises here instead of being waited for
        try:
            with ProcessPoolExecutor(len(pieces), mp_context=multiprocessing.get_context("spawn")) as pool:
                list(pool.map(render_range, *zip(*pieces)))
        except BrokenProcessPool as exc:
            raise ps.Refused("the renderer crashed: does this machine render off-screen?") from exc
        listing = Path(temporary) / "pieces.txt"
        listing.write_text("".join(f"file '{piece[3].name}'\n" for piece in pieces), encoding="utf8")
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)],
            check=True,
        )
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("picture", help="before-after.png from one or more compare folders of the same files")
    one.add_argument("folders", nargs="+", metavar="DIR")
    one.add_argument("--grams", nargs="+", type=float, help="sliced grams, one per file, the original first")
    one.add_argument("--minutes", nargs="+", type=float, help="sliced print minutes, one per file")
    two = commands.add_parser("film", help="film.mp4 of one compare folder: the original and at most one copy")
    two.add_argument("folder", metavar="DIR")
    two.add_argument("--case", help="load case name (default: the one that governs the original)")
    two.add_argument("--copy", help="which copy, when the folder holds more than one")
    two.add_argument("--up", nargs=3, type=float, metavar=("X", "Y", "Z"), help="source direction that points up in use (default: as printed)")
    two.add_argument("--view", nargs=2, type=float, metavar=("ELEV", "AZIM"), help="camera angles in degrees")
    two.add_argument("--jobs", type=int, default=4, help="parallel render processes")
    two.add_argument("--check", action="store_true", help="check.mp4: how the load case was understood, asked before any change")
    for command in (one, two):
        command.add_argument("--labels", nargs="+", help="names shown for the files, the original first")
        command.add_argument("--lang", choices=sorted(TEXT), default="en")
    args = parser.parse_args(argv)
    try:
        if args.command == "picture":
            out = picture(args.folders, None, args.grams, args.minutes, args.labels, args.lang)
        else:
            out = film(args.folder, args.case, args.copy, args.labels, args.up, args.view, args.lang, args.jobs, check=args.check)
    except (ps.Refused, ValueError, MemoryError, OSError, subprocess.CalledProcessError) as exc:
        print(f"REFUSED: {exc or type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
