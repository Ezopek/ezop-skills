#!/usr/bin/env python3
# /// script
# requires-python = "==3.13.*"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d", "pyvista", "pillow", "imageio-ffmpeg", "bpy==5.*"]
# ///
"""The show film of a finished print_strength.py compare run: path traced, portrait, with a moving camera.

    uv run print_strength_film.py DIR --preview     a few stills (preview.png): check the framing first
    uv run print_strength_film.py DIR               show.mp4 in DIR

DIR is an output folder of compare with the material's own X and Z; nothing is solved here. Break loads, weak places,
colours and movement come from its compare.npz. The weight or arrows, the parting's motion, the light and the camera are
staging and are named on screen. Blender comes from the bpy package. A graphics card is used when there is one. Finished
frames are kept, so an interrupted run goes on where it stopped.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import time
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import print_strength as ps
import print_strength_show as show

FPS, W, H = 30, 1080, 1920
LENS, SENSOR = 90.0, 36.0  # mm; the sensor is the frame's height
REGION = (270, 1880)  # rows of the frame that are path traced; the rest is background and text
WIDE = (50, 330, 1030, 1855)  # pixels that hold everything in a wide shot
CLOSE = (110, 470, 970, 1400)  # pixels that hold the weak place in a close shot
CLOSE_BOTTOM = 1600  # below this a close shot fades out, under the large counter
TOP = 340  # in a close shot the part stays below this, clear of the headline
LOW = 1400  # and the weak place may be framed no lower than this, above the large counter
STRIP = 190  # pixels under each part for its counter
CARD_S = 4.0
SAMPLES, THREADS = 12, 4  # per pixel, and per render process
FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-film.ttf"  # without it: DejaVu
DOWN = 0.9  # cosine: a load this close to straight down is staged as a weight

# display ramp of demand / strength, linear colour (the same for every file): plastic, amber, orange, red hot
PLASTIC = [0.150, 0.180, 0.240]
HELD_COLOUR = [0.012, 0.070, 0.30]
LEVELS = [0.0, 0.32, 0.48, 0.62, 0.74, 0.88, 1.0]
BASE = np.array([PLASTIC, PLASTIC, [0.22, 0.155, 0.11], [0.26, 0.10, 0.02], [0.22, 0.045, 0.005], [0.20, 0.012, 0.002], [0.45, 0.06, 0.01]])
GLOW = np.array([[0, 0, 0], [0, 0, 0], [0.035, 0.012, 0.0], [0.22, 0.062, 0.0], [0.60, 0.105, 0.0], [1.15, 0.070, 0.002], [2.2, 0.50, 0.09]])

WHITE, DIM, HOT, WARM, BLUE = (244, 246, 250), (156, 166, 184), (255, 118, 56), (255, 178, 120), (108, 160, 255)

TEXT = {
    "en": {
        "both": ["The same load", "on both."], "one": ["A growing load."], "gives": "{a}: gives way.", "holds": "{b}: still holds.",
        "holds_here": "{b}: still holds this way.", "broke_here": "GIVES WAY THIS WAY", "counting": "counting other load states", "counting_opposite": "counting the opposite direction",
        "case": "case “{case}”",
        "also": "{b}: gives way too.", "now": "Now: {b}.", "here": "Gives way here.", "at_hidden": "gives way here: hidden side", "broke": "GIVES WAY",
        "equal": ["No real difference."], "stronger": ["{b}:", "{v} times the original"], "weaker": ["{b}: weaker,", "{v} times the original"],
        "equal_plastic": ["No real difference in strength,", "{p} % {way} plastic."], "less": "less", "more": "more",
        "on_prints": "(measured)", "estimated": "(estimate)", "sim_ratio": "in the simulation: {v} times",
        "broken": ["{b}:", "breaks a shape rule."],
        "held": "blue: held", "weight": "weight: symbolic", "arrow": "arrow: the load",
        "footer": "simulation · {move}", "footer_drawn": "parting drawn by hand", "lines": "lines: every {n}. layer",
        "lines_one": "lines: print layers", "card_head": "IN THE SIMULATION IT GIVES WAY AT",
        "measured": "MEASURED ON PRINTS", "grams": "plastic (estimate)",
        "staged_weight": "The weight is symbolic: its size stands for no kilograms.", "staged_arrow": "The arrows only mark the loads.",
        "drawn_marker": "The part is not drawn breaking apart: only the place is marked.",
        "band": "Ratios within {v} are no real difference.",
    },
    "pl": {
        "both": ["Ta sama siła", "na obie wersje."], "one": ["Rosnąca siła."], "gives": "{a}: puszcza.", "holds": "{b}: trzyma dalej.",
        "holds_here": "{b}: w tę stronę trzyma dalej.", "broke_here": "PUSZCZA W TĘ STRONĘ", "counting": "licząc inne ułożenia siły", "counting_opposite": "licząc przeciwny kierunek",
        "case": "przypadek „{case}”",
        "also": "{b}: też puszcza.", "now": "Teraz: {b}.", "here": "Tu puszcza.", "at_hidden": "tu puszcza: strona niewidoczna", "broke": "PUSZCZA",
        "equal": ["Bez realnej różnicy."], "stronger": ["{b}:", "{v} raza tyle co oryginał"], "weaker": ["{b}: słabiej,", "{v} raza tyle co oryginał"],
        "equal_plastic": ["Siła bez realnej różnicy,", "plastiku o {p} % {way}."], "less": "mniej", "more": "więcej",
        "on_prints": "(zmierzone)", "estimated": "(szacunek)", "sim_ratio": "w symulacji: {v} raza",
        "broken": ["{b}:", "łamie zasadę kształtu."],
        "held": "niebieskie: trzymane", "weight": "ciężarek: umowny", "arrow": "strzałka: siła",
        "footer": "symulacja · {move}", "footer_drawn": "rozejście dorysowane", "lines": "kreski: co {n}. warstwa",
        "lines_one": "kreski: warstwy druku", "card_head": "W SYMULACJI PUSZCZA PRZY",
        "measured": "ZMIERZONE NA WYDRUKACH", "grams": "plastik (szacunek)",
        "staged_weight": "Ciężarek jest umowny: jego wielkość nie oznacza kilogramów.", "staged_arrow": "Strzałki tylko pokazują siły.",
        "drawn_marker": "Rozpadu nie dorysowano: zaznaczone jest tylko miejsce.",
        "band": "Różnice do {v} raza to żadna różnica.",
    },
}


def ease(x):
    x = np.clip(x, 0, 1)
    return float(x * x * x * (x * (x * 6 - 15) + 10))


def soft(x):
    x = np.clip(x, 0, 1)
    return float(x * x * (3 - 2 * x))


def unit(v):
    v = np.asarray(v, float)
    return v / max(np.linalg.norm(v), 1e-12)


def project(pose, points):
    """Pixels of scene points for a pose (target, az, el, height): height is what the frame shows at the target, mm."""
    target, az, el, height = pose
    toward, right, up = show.basis(el, az)
    d = np.asarray(points, float) - (target + toward * height * LENS / SENSOR)
    f = LENS / SENSOR * H / (d @ -toward)
    return np.stack([W / 2 + f * (d @ right), H / 2 - f * (d @ up)], -1)


def fit(points, az, el, rect):
    """The pose that holds `points` centred in the pixel rectangle."""
    _, right, up = show.basis(el, az)
    target, height = points.mean(0), float(np.ptp(points, axis=0).max()) * 3
    x0, y0, x1, y1 = rect
    for _ in range(8):
        px = project((target, az, el, height), points)
        low, high = px.min(0), px.max(0)
        size = max((high[0] - low[0]) / (x1 - x0), (high[1] - low[1]) / (y1 - y0))
        move = (low + high) / 2 - [(x0 + x1) / 2, (y0 + y1) / 2]
        target = target + (right * move[0] - up * move[1]) * height / H
        height *= size
    return target, az, el, height


# ---------------------------------------------------------------- planning: everything from compare.npz, no Blender


def film_view(meshes, states, spots, h):
    """(elevation, azimuth) for meshes already turned to how they are used: sees each weak place, shows the parts broad
    and the load sideways, low enough to look like a photo and never quite square on a side."""
    samples = []
    for mesh, state, spot in zip(meshes, states, spots):
        points, faces = trimesh.sample.sample_surface(mesh, 6000, seed=0)
        distance = np.linalg.norm(points - spot, axis=1)
        near = np.flatnonzero(distance <= max(distance.min() + 2.5, 2 * h))[::3]
        demand = state["value"][cKDTree(state["centres"]).query(points[near])[1]]
        samples.append((mesh, points[near], mesh.face_normals[faces][near], (demand / max(demand.max(), 1e-9)) ** 4 + 0.02))
    net = unit(states[0]["forces"].sum(0))
    views = [(el, az) for el in (18, 30) for az in range(0, 360, 15)]
    area = np.array([[np.ptp(m.vertices @ show.basis(el, az)[1]) * np.ptp(m.vertices @ show.basis(el, az)[2]) for m in meshes] for el, az in views])
    area = (area / area.max(0)).mean(1)
    scores = []
    for (el, az), broad in zip(views, area):
        toward = show.basis(el, az)[0]
        seen = np.mean([(show.visible(mesh, points, normals, toward) * (normals @ toward) * weight).sum() / weight.sum() for mesh, points, normals, weight in samples])
        square = min(az % 90, 90 - az % 90) < 10
        scores.append(1.6 * seen + 1.2 * broad + 0.4 * (1 - abs(net @ toward)) - 0.25 * square - 0.004 * el)
    return views[int(np.argmax(scores))]


def smoothed(part, state, h):
    """Display only: demand as a distance-weighted mean of the scored voxels around a vertex (no voxel blocks)."""
    centres, value = state["centres"], state["value"].astype(float)
    scored = value > 0
    k = min(24, int(scored.sum()))
    d, i = cKDTree(centres[scored]).query(part["v"], k=range(1, k + 1))  # a list of ranks: 2D also for one voxel
    w = np.exp(-((d / (1.1 * h)) ** 2)) + 1e-9
    out = (value[scored][i] * w).sum(1) / w.sum(1)
    out[np.isnan(part["value"])] = np.nan
    return out


def divide(mesh, edge):
    """Vertices and faces no longer than `edge`. A renderer moves them every frame, so as few as will do:
    Manifold's refinement keeps a CAD export's slivers from multiplying."""
    import manifold3d

    solid = manifold3d.Manifold(manifold3d.Mesh(np.asarray(mesh.vertices, np.float32), np.asarray(mesh.faces, np.uint32)))
    fine = solid.refine_to_length(edge).to_mesh()
    if not len(fine.tri_verts):  # not a solid to Manifold: the still picture's way
        return None
    return np.asarray(fine.vert_properties, float)[:, :3], np.asarray(fine.tri_verts, int)


def first_hit(mesh, origin, direction):
    """The nearest point of the mesh along a ray, or None."""
    hits = mesh.ray.intersects_location([origin], [direction])[0]
    return hits[np.linalg.norm(hits - origin, axis=1).argmin()] if len(hits) else None


def footing(mesh, at, down, radius):
    """Where a weight's foot goes: the load's point, moved or the weight made smaller so that the foot does not stick out
    over an edge, when that is possible. Returns at, r and `under`, the surface points the foot rests on."""
    side = unit(np.cross(down, [1.0, 0.3, 0.2]))
    other = np.cross(down, side)

    def around(centre, r, shares):
        rays = [first_hit(mesh, centre + r * k * (side * np.cos(a) + other * np.sin(a)) - down * 2 * r, down)
                for k in shares for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)]
        return [p for p in rays if p is not None and abs((p - at) @ down) < 0.3 * r]

    places = ((r, at + d * r * (side * np.cos(a) + other * np.sin(a))) for d in (0, 0.2, 0.4, 0.6, 0.8)
              for r in (radius, 0.85 * radius, 0.7 * radius) for a in np.linspace(0, 2 * np.pi, 16 if d else 1, endpoint=False))
    r, centre = next(((r, centre) for r, centre in places if len(around(centre, r, (1.0,))) == 16), (radius, at))
    under = around(centre, r, (0.35, 0.7, 1.0))
    return dict(at=centre, r=r, under=np.array(under or [at]))


def load_rig(mesh, state, h, size, turn):
    """What stands for the loads. One load that points down gets a weight: resting on the part for a push, hung under it
    for a pull. Anything else, or no free room for the weight, gets arrows."""
    down = -(turn.T @ [0, 0, 1.0])  # in the source frame
    found = []
    for nodes, force in zip(state["loaded"], state["forces"]):
        points, direction = state["nodes"][nodes].astype(float), unit(force)
        at, push, buried = show.load_point(mesh, points, direction, h, -down)  # where the load enters or leaves
        found.append(dict(at=at, dir=direction, push=push, buried=buried, zone=points))
    one = found[0]
    if len(found) == 1 and one["dir"] @ down > DOWN and not one["buried"]:  # no weight on a face that bears none
        spread = np.sort(np.ptp(one["zone"], axis=0))[1]  # the zone's second smallest width
        radius = float(np.clip(0.6 * spread, 0.11 * size, 0.14 * size))
        cord = 0.0 if one["push"] else 0.16 * size
        if one["push"]:
            free = first_hit(mesh, one["at"] - down * 0.3, -down) is None
        else:
            free = first_hit(mesh, one["at"] + down * 0.3, down) is None
        if free:
            if not one["push"]:
                return dict(kind="weight", at=one["at"], push=False, r=radius, cord=cord)
            return dict(kind="weight", push=True, cord=0.0, **footing(mesh, one["at"], down, radius))
    return dict(kind="arrows", items=[{k: f[k] for k in ("at", "dir", "push")} for f in found], length=0.22 * size)


def timeline(breaks, within):
    """Times of the breaks and the load as keys (t, multiple). Breaks within `within` of each other are one story beat:
    the camera goes from one to the next and the load barely moves; otherwise it pulls back and the load ramps again."""
    order = sorted(range(len(breaks)), key=lambda n: breaks[n])
    events, keys, t, load = [], [(0.0, 0.0)], 3.0, 0.0
    for k, n in enumerate(order):
        near = k > 0 and breaks[n] <= load * within
        ramp = 1.0 if near else 2.8
        keys += [(t, load), (t + ramp, breaks[n])]
        t += ramp
        events.append(dict(part=n, t=t, near=bool(near)))
        load = breaks[n]
        following = order[k + 1] if k + 1 < len(order) else None
        if following is None:
            t += 1.7  # hold on the break
        elif breaks[following] <= load * within:
            t += 1.2
        else:
            t += 2.9  # hold, pull back, say who still holds
    wide = t + 1.0
    card = wide + 1.6
    keys.append((card + CARD_S, load))
    return events, keys, wide, card


def verdict_of(meta, case, files, labels, lang, measured=None, qualifier=None):
    """(key of the caption, its lines). What printed pieces held decides over the simulation; a copy that breaks a keep
    rule is never called better; inside the equal band a difference in plastic is said too. `qualifier`: what the simulated ratio stands for (which case, which load states)."""
    text = TEXT[lang]
    if len(files) == 1:
        return None, None
    ratio = measured[1] / measured[0] if measured else case["files"][files[1]]["ratio"]
    key = ("broken" if meta["files"][files[1]]["broken"] else "equal" if 1 / ps.EQUAL <= ratio <= ps.EQUAL
           else "stronger" if ratio > 1 else "weaker")
    lines = [line.format(b=labels[1], v=show.figure(ratio, lang)) for line in text[key]]

    def noted(line, note):
        return f"{line.rstrip('.,')} {note}{line[-1] if line[-1] in '.,' else ''}"

    strength = -1  # the line that states the strength, which is what a print test measures
    less = 1 - meta["files"][files[1]]["grams"] / meta["files"][files[0]]["grams"]
    if key == "equal" and abs(less) > 0.05:
        way = text["less" if less > 0 else "more"]
        lines = [line.format(p=show.figure(100 * abs(less), lang), way=way) for line in text["equal_plastic"]]
        strength = 0
        if measured:
            lines[1] = noted(lines[1], text["estimated"])
    if measured and key != "broken":
        lines[strength] = noted(lines[strength], text["on_prints"])
    elif qualifier and key != "broken":  # beside the strength, not the plastic
        lines.insert(1 if strength == 0 else len(lines), qualifier)
    return key, lines


def plan(folder, case=None, copy=None, labels=None, up=None, lang="en", measured=None):
    """(info, arrays): everything the renderer and the compositor need, in plain numbers."""
    base = show.plan_film(folder, case, copy, labels, up, (20, 0), lang)  # its own view is replaced below
    meta, arrays = show.load_run(folder)
    c, files, h, turn = base["c"], base["files"], meta["h"], base["turn"]
    case = meta["cases"][c]
    labels, breaks, text = base["labels"], base["breaks"], TEXT[lang]
    if measured and len(measured) != len(files):
        raise ps.Refused(f"--measured needs one value in kg per filmed file ({len(files)})")
    if show.tier(meta, case) == 3:
        raise ps.Refused("the show film gives loads, which needs X and Z of your own material: use print_strength_show.py film")
    strength, exaggeration = show.strength_of(meta, case), base["exaggeration"]
    meshes = [show.mesh_of(arrays, i) for i in files]
    shown = [trimesh.Trimesh(mesh.vertices @ turn.T, mesh.faces, process=False) for mesh in meshes]
    turned = [{k: v @ turn.T if k in ("centres", "forces") else v for k, v in show.state_of(arrays, c, i).items()} for i in files]
    el, az = film_view(shown, turned, [turn @ case["files"][i]["spot"] for i in files], h)
    size = float(max(np.ptp(mesh.bounds, axis=0).max() for mesh in meshes))
    out, parts = {}, []
    for n, (i, mesh) in enumerate(zip(files, meshes)):
        state, figures = show.state_of(arrays, c, i), case["files"][i]
        split = show.parting(mesh, state, figures["kind"], figures["spot"], h)
        for j, piece in enumerate([mesh] + (list(split[:2]) if split else [])):
            # a lighter copy that still bends, for framing, occlusion and layout
            light = divide(piece, max(2 * h, size / 30)) or (piece.vertices, piece.faces)
            out[f"mv_{n}_{j}"], out[f"mf_{n}_{j}"], out[f"mu_{n}_{j}"] = *light, show.moved_by(state, light[0])
            surface = show.surface(piece, state, h, divide(piece, max(h, (piece.area / 60000) ** 0.5)))
            normals = trimesh.Trimesh(surface["v"], surface["f"], process=False).vertex_normals
            for key, array in (("v", surface["v"]), ("f", surface["f"]), ("u", surface["u"]), ("value", smoothed(surface, state, h)),
                               ("held", surface["held_soft"] > 0.5), ("tint", surface["held_soft"]),
                               ("normal", np.asarray(normals))):
                out[f"{key}_{n}_{j}"] = array
        rig = load_rig(mesh, state, h, size, turn)
        for item in [rig] if rig["kind"] == "weight" else rig["items"]:
            item["u"] = show.moved_by(state, [item["at"]])[0]
        if "under" in rig:
            rig["under_u"] = show.moved_by(state, rig["under"])
        spot = np.array(figures["spot"], float)
        part = dict(label=labels[n], multiple=breaks[n], ratio=figures["ratio"],
                    # the closing card's figure is the one the verdict comes from; the animation stays with the filmed state
                    reading=show.reading(meta, case, strength / figures["own"], lang), elsewhere=show.weaker_elsewhere(figures),
                    grams=meta["files"][i]["grams"], spot=spot, spot_u=show.moved_by(state, [spot])[0], rig=rig, split=None)
        if split:
            move, z, direction = split[1], split[2], split[3]
            section = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
            face = np.vstack(section.discrete).mean(0) if section is not None else spot
            loose_above = bool(move.centroid[2] > z)
            rigs = [rig["at"]] if rig["kind"] == "weight" else [item["at"] for item in rig["items"]]
            part["split"] = dict(direction=direction, z=z, face=face, centroid=move.centroid,
                                 carries=bool(all((at[2] > z) == loose_above for at in rigs)))
        parts.append(part)

    events, load_keys, wide_t, card_t = timeline(breaks, ps.EQUAL)
    named = text["case"].format(case=case["name"]) if len(meta["cases"]) > 1 else None  # else the ratio reads as overall
    counting = text["counting_opposite" if case.get("opposite") else "counting"] if any(p["elsewhere"] for p in parts) else None
    said = ", ".join(filter(None, (named, counting)))
    key, lines = verdict_of(meta, case, files, labels, lang, measured, f"({said})" if said else None)
    info = dict(
        lang=lang, size=size, turn=turn, az=float(az), el=float(el), exaggeration=exaggeration, strength=strength,
        layer_mm=meta["layer_mm"], h=h, tier=show.tier(meta, case), force_N=case["force_N"], case=case["name"],
        setup=dict(X_MPa=meta["X_MPa"]), travel=0.14 * size, parts=parts, events=events, load_keys=load_keys, wide_t=wide_t,
        card_t=card_t, end=card_t + CARD_S, verdict=key, verdict_lines=lines, move_text=base["moving"], notes=base["notes"],
        named=named, overall=show.overall_otherwise(meta, c, files, lang),
        measured=measured, coarse=show.coarse_grid(meta), solid=bool(meta["solid"] and meta["print"]),
    )
    arrange(info, out)
    return info, out


def scene_points(info, arrays, n, j, at, coarse=True):
    """Vertices of piece j of part n under `at` times the stated loads, in the scene frame, before its offset. Coarse: of
    the light copy (framing, occlusion, layout); else of the finely divided surface that carries the colours."""
    v, u = ("mv", "mu") if coarse else ("v", "u")
    return (arrays[f"{v}_{n}_{j}"] + info["exaggeration"] * at * arrays[f"{u}_{n}_{j}"]) @ np.asarray(info["turn"]).T


def rig_shapes(info, n, at, turn):
    """The load's staged solids at `at` times the stated loads, scene frame before the offset.

    ("cylinder" | "cone", centre, axis, radius, length, material)."""
    part = info["parts"][n]
    rig, shapes = part["rig"], []
    stretch = info["exaggeration"] * at
    if rig["kind"] == "weight":
        point = turn @ (np.array(rig["at"]) + stretch * np.array(rig["u"]))
        r, z = rig["r"], np.array([0, 0, 1.0])
        height = 1.5 * r
        if rig["push"]:  # the foot follows the bent surface: the plane through what lies under it, and no gap
            top = (np.array(rig["under"]) + stretch * np.array(rig["under_u"])) @ turn.T
            flat = np.c_[top[:, :2], np.ones(len(top))]
            plane = np.linalg.lstsq(flat, top[:, 2], rcond=None)[0] if len(top) >= 3 else np.array([0, 0, top[:, 2].mean()])
            z = unit([-plane[0], -plane[1], 1.0])
            sink = max(float((top[:, 2] - flat @ plane).min()), -0.12 * r) if len(top) >= 3 else 0.0
            base = np.array([point[0], point[1], point[:2] @ plane[:2] + plane[2] + sink])
        else:
            base = point - z * (rig["cord"] + height)
            shapes.append(("cylinder", point - z * rig["cord"] / 2, z, 0.09 * r, rig["cord"], "cord"))
            shapes.append(("cylinder", point, z, 0.3 * r, 0.18 * r, "steel"))
        shapes.append(("cylinder", base + z * height / 2, z, r, height, "steel"))
        shapes.append(("cylinder", base + z * (height + 0.14 * r), z, 0.34 * r, 0.3 * r, "steel"))
        return shapes
    top = max(p["multiple"] for p in info["parts"])
    for item in rig["items"]:
        point = turn @ (np.array(item["at"]) + stretch * np.array(item["u"]))
        direction = turn @ np.array(item["dir"])
        length = rig["length"] * (0.55 + 0.45 * at / top)
        tail = point - direction * (length + 0.02 * length) if item["push"] else point
        head = 0.34 * length
        shapes.append(("cylinder", tail + direction * (length - head) / 2, direction, 0.05 * rig["length"], length - head, "arrow"))
        shapes.append(("cone", tail + direction * (length - head / 2), direction, 0.14 * rig["length"], head, "arrow"))
    return shapes


def cover(mask, pose, points, faces, scale=4):
    """Paint what a surface (faces None: a convex solid) covers into a mask at 1/scale of the frame."""
    from PIL import ImageDraw
    from scipy.spatial import ConvexHull

    draw = ImageDraw.Draw(mask)
    px = project(pose, points) / scale
    for polygon in [px[ConvexHull(px).vertices]] if faces is None else px[faces]:
        draw.polygon([tuple(p) for p in polygon], fill=255, outline=255)


def free(mask, box, pad=14, scale=4):
    """Whether nothing covers the pixel box."""
    x0, y0, x1, y1 = box
    return not np.asarray(mask.crop((int((x0 - pad) / scale), int((y0 - pad) / scale), int((x1 + pad) / scale), int((y1 + pad) / scale)))).any()


def corners(info, arrays, pose, offsets):
    """A free place for each part's counter inside or beside its own picture, or None if one part has none."""
    from PIL import Image

    turn = np.array(info["turn"])
    mask = Image.new("L", (W // 4, H // 4), 0)
    for n, part in enumerate(info["parts"]):
        for at in (0, part["multiple"]):
            cover(mask, pose, scene_points(info, arrays, n, 0, at) + offsets[n], arrays[f"mf_{n}_0"])
            for shape in rig_shapes(info, n, at, turn):
                cover(mask, pose, outline_points([shape]) + offsets[n], None)
    found = []
    for n in range(len(info["parts"])):
        px = project(pose, envelope(info, arrays, n) + offsets[n])
        low, high = px.min(0), px.max(0)
        places = [
            (x, y)
            for x in np.arange(max(low[0], 250), min(high[0], W - 250) + 1, 20)
            for y in np.arange(max(low[1], 320), min(high[1], H - 260) + 1, 20)
            if free(mask, (x - 210, y, x + 210, y + 172), pad=24)
        ]
        if not places:
            return None
        middle = (low + high) / 2 - [0, 86]
        x, y = min(places, key=lambda p: np.hypot(*(p - middle)))
        found.append([float(x), float(y)])
        mask.paste(255, (int((x - 230) / 4), int((y - 20) / 4), int((x + 230) / 4), int((y + 190) / 4)))
    return found


def outline_points(shapes):
    """Points around the staged solids, for framing."""
    out = []
    for _, centre, axis, radius, length, _ in shapes:
        a = unit(np.cross(axis, [1.0, 0.3, 0.2]))
        b = np.cross(axis, a)
        for end in (-0.5, 0.5):
            for angle in np.linspace(0, 2 * np.pi, 8, endpoint=False):
                out.append(centre + axis * end * length + radius * (a * np.cos(angle) + b * np.sin(angle)))
    return np.array(out)


def envelope(info, arrays, n):
    """Every point part n and its load reach while it stays: unloaded, at its break, and after it."""
    turn = np.array(info["turn"])
    part, out = info["parts"][n], []
    for at in (0, part["multiple"]):
        out.append(scene_points(info, arrays, n, 0, at))
        out.append(outline_points(rig_shapes(info, n, at, turn)))
    return np.vstack(out)


def arrange(info, arrays):
    """Offsets of the parts, the wall behind them, the wide shot and the close shot of each part."""
    turn, az, el, size = np.array(info["turn"]), info["az"], info["el"], info["size"]
    count = len(info["parts"])

    # a flat held face on the part's side is a wall it is screwed to: then the shadows fall on that plane
    low = np.min([scene_points(info, arrays, n, 0, 0).min(0) for n in range(count)], axis=0)
    high = np.max([scene_points(info, arrays, n, 0, 0).max(0) for n in range(count)], axis=0)
    held = scene_points(info, arrays, 0, 0, 0, coarse=False)[arrays["held_0_0"]]
    wall = None
    for axis in (0, 1):
        for sign, edge in ((1, low[axis]), (-1, high[axis])):
            normal = np.eye(3)[axis] * sign
            if len(held) and np.abs(held[:, axis] - edge).max() <= max(4 * info["h"], 0.12 * (high[axis] - low[axis])):
                if normal @ show.basis(el, az)[0] > 0.3:
                    wall = normal
    normal = wall if wall is not None else unit([*show.basis(el, az)[0][:2], 0])
    info["wall_flat"] = wall is not None

    _, right, up = show.basis(el, az)
    boxes = []
    for n in range(count):
        points = envelope(info, arrays, n)
        boxes.append([(points @ axis).min() for axis in (right, up)] + [(points @ axis).max() for axis in (right, up)])
    boxes = np.array(boxes)
    wide, tall = boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]
    rect_w, rect_h = WIDE[2] - WIDE[0], WIDE[3] - WIDE[1]

    def layout(strip):
        """The parts one above the other, the first file on top, `strip` pixels free under each."""
        scale = min(rect_w / wide.max(), (rect_h - count * strip - 20) / tall.sum())  # pixels per mm
        offsets = [np.zeros(3)]
        if count == 2:
            offsets.append(np.array([0, 0, 1.0]) * (boxes[0, 1] - boxes[1, 3] - (strip + 20) / scale) / up[2])
        everything = np.vstack([envelope(info, arrays, n) + offsets[n] for n in range(count)])
        return offsets, everything, fit(everything, az, el, (WIDE[0], WIDE[1], WIDE[2], WIDE[3] - strip))

    # first without room under the parts, the counters in the empty corners of their pictures; else a strip for each
    offsets, everything, pose = layout(0)
    places = corners(info, arrays, pose, offsets)
    if places is None:
        offsets, everything, pose = layout(STRIP)
        places = []
        for n in range(count):
            px = project(pose, envelope(info, arrays, n) + offsets[n])
            places.append([float((px[:, 0].min() + px[:, 0].max()) / 2), float(px[:, 1].max() + 14)])
    info["wide"] = pose
    info["wall"] = dict(normal=normal, at=float((everything @ normal).min()) - (0.0 if wall is not None else 0.12 * size))
    for n, part in enumerate(info["parts"]):
        part["offset"], part["counter"] = offsets[n], places[n]
        mark(info, arrays, n)


def mark(info, arrays, n):
    """The point of part n that is ringed and looked at closely: the reported weak spot, never another warm place, and
    the close shot that sees it. The close camera may swing and dip from the wide one, when the spot is underneath."""
    turn, part, size = np.array(info["turn"]), info["parts"][n], info["size"]
    v = scene_points(info, arrays, n, 0, part["multiple"], coarse=False)
    value = np.nan_to_num(arrays[f"value_{n}_0"])
    normals = arrays[f"normal_{n}_0"] @ turn.T
    occluder = [trimesh.Trimesh(scene_points(info, arrays, n, 0, part["multiple"]), arrays[f"mf_{n}_0"], process=False)]
    for _, centre, axis, radius, length, _ in rig_shapes(info, n, part["multiple"], turn):  # the load hides things too
        transform = trimesh.geometry.align_vectors([0, 0, 1.0], axis)
        transform[:3, 3] = centre
        occluder.append(trimesh.creation.cylinder(radius=radius, height=length, sections=24, transform=transform))
    occluder = trimesh.util.concatenate(occluder)
    spot = turn @ (np.array(part["spot"]) + info["exaggeration"] * part["multiple"] * np.array(part["spot_u"]))
    distance = np.linalg.norm(v - spot, axis=1)
    hot = np.flatnonzero(distance <= max(distance.min() + 1e-6, 2.5 * info["h"]))  # the voxels around the spot
    hot = hot[:: max(1, len(hot) // 150)]
    weight = (value[hot] / max(value[hot].max(), 1e-9)) ** 4 / (1 + distance[hot] / info["h"]) + 1e-6
    el0 = info["el"] + 5
    clear = 0.25 * info["h"]  # past the small differences between the two copies of the surface
    best = None
    for el in (el0, 8, -14, -32):
        for delta in (0, 20, -20, 45, -45, 70, -70):
            toward = show.basis(el, info["az"] + delta)[0]
            seen = show.visible(occluder, v[hot], normals[hot], toward, clear)
            score = (weight * seen * np.clip(normals[hot] @ toward, 0, 1) ** 0.5).sum() / weight.sum()
            score -= 0.0012 * abs(delta) + 0.0025 * abs(el - el0)
            if best is None or score > best[0]:
                index = hot[np.argmax(weight * seen)] if seen.any() else int(distance.argmin())
                best = score, delta, el, int(index), bool(seen.any())
    _, delta, el, index, seen = best
    part["mark_index"], part["mark_unseen"] = index, not seen
    part["mark_hidden"] = not show.visible(occluder, v[[index]], normals[[index]], show.basis(info["el"], info["az"])[0], clear)[0]
    around = v[index]
    reach = 0.33 * size
    box = np.array([around + reach * np.array(d) for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))])
    pose = fit(box + np.array(part["offset"]), info["az"] + delta, el, CLOSE)
    # a load that stays on the part stays in the picture, above the counter
    carried = part["split"] and part["split"]["carries"]
    load = None if carried else outline_points(rig_shapes(info, n, part["multiple"], turn)) + np.array(part["offset"])
    part["close"] = list(below_headline(pose, around + np.array(part["offset"]), tall_points(info, arrays, n), load))


def tall_points(info, arrays, n):
    """Everything of part n and its load that a close shot can show, its loose piece on the way down included."""
    part = info["parts"][n]
    out = [envelope(info, arrays, n)]
    if part["split"]:
        points = scene_points(info, arrays, n, 2, part["multiple"])
        for since in (0.0, 0.3, 0.6, 0.9):
            rotation, pivot, shift, opacity = loose_motion(info, n, since)
            if opacity > 0.3:
                out.append((points - pivot) @ rotation.T + pivot + shift)
    return np.vstack(out) + np.array(part["offset"])


def below_headline(pose, spot, points, load):
    """A close pose moved, and if that is not enough pulled back, until `points` stay under the headline, both when the
    camera arrives and after it has drifted on, with `load` still above the counter."""
    target, az, el, height = pose
    target, spot = np.array(target), np.array(spot)
    for _ in range(40):
        top = TOP
        for pan, zoom in ((0, 1.0), (6, 0.93)):
            px = project((target, az + pan, el, height * zoom), points)
            px = px[(px[:, 0] > 0) & (px[:, 0] < W)]
            top = min(top, px[:, 1].min() if len(px) else TOP)
        if top >= TOP - 1:
            break
        room = LOW - project((target, az, el, height), spot)[1]
        if load is not None:
            room = min(room, LOW + 100 - project((target, az, el, height), load)[:, 1].max())
        if room > 4:  # slide the picture down
            target = target + show.basis(el, az)[2] * min(TOP - top, room) * height / H
        else:  # step back, the weak place staying where it is in the frame
            target = spot - (spot - target) * 1.07
            height *= 1.07
    return target, az, el, height


def loose_motion(info, n, since):
    """(rotation, pivot, shift, opacity) of what has come off part n, `since` seconds after it gave way."""
    part, split, turn = info["parts"][n], info["parts"][n]["split"], np.array(info["turn"])
    direction = turn @ np.array(split["direction"])
    face = turn @ np.array(split["face"])
    spot = turn @ np.array(part["spot"])
    arm = turn @ np.array(split["centroid"]) - face
    axis = np.cross(arm, direction)
    axis = unit(axis) if np.linalg.norm(axis) > 1e-6 * np.linalg.norm(arm) else np.zeros(3)
    angle = np.radians(11) * (1 - (1 - np.clip(since / 0.5, 0, 1)) ** 3) + np.radians(25) * ease((since - 0.4) / 1.1)
    if not axis.any():
        angle = 0.0
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    rotation = np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k
    pivot = 2 * face - spot
    fall = max(since - 0.45, 0)
    shift = direction * info["travel"] * 0.5 * soft(since / 0.6) + np.array([0, 0, -1.0]) * 1.6 * info["size"] * fall**2
    return rotation, pivot, shift, 1 - soft((since - 0.65) / 0.55)


# ---------------------------------------------------------------- staging in time: shared by the renderer and the composite


class Stage:
    def __init__(self, info, arrays):
        self.info, self.arrays = info, arrays
        self.turn = np.array(info["turn"])
        self.parts = info["parts"]
        self.breaks = {event["part"]: event["t"] for event in info["events"]}
        self.keys = self.camera_keys()

    def load(self, t):
        keys = self.info["load_keys"]
        for (a, x), (b, y) in zip(keys, keys[1:]):
            if a <= t <= b:
                return x + (y - x) * soft((t - a) / (b - a)) if b > a else y
        return keys[-1][1]

    def part_state(self, n, t):
        """(load multiple on part n, broken, seconds since). A broken part keeps the load it broke at."""
        since = t - self.breaks[n]
        broken = since >= -1e-9
        return (self.parts[n]["multiple"] if broken else min(self.load(t), self.parts[n]["multiple"])), broken, since

    def closeups(self):
        """Per break: (part, start of the push-in, arrived, leaves, gone). Two close shots that follow each other are a
        plain cut: one is gone and the next has arrived in the same instant, half a frame before a frame."""
        events, out = self.info["events"], []
        cut = lambda k: (round((events[k - 1]["t"] + 1.2) * FPS) - 0.5) / FPS
        for k, event in enumerate(events):
            t, n = event["t"], event["part"]
            into = cut(k) if event["near"] else None
            away = cut(k + 1) if k + 1 < len(events) and events[k + 1]["near"] else None
            start, arrive = (into, into) if into else (t - 1.5, t - 0.15)
            end, gone = (away, away) if away else (t + 1.5, t + 2.4)
            out.append((n, start, arrive, end, gone))
        return out

    def cuts(self):
        return [start for _, start, arrive, _, _ in self.closeups() if start == arrive]

    def closeness(self, n, t):
        def step(a, b):
            return soft((t - a) / max(b - a, 1e-6))

        return max([step(a, b) * (1 - step(c, d)) for m, a, b, c, d in self.closeups() if m == n] or [0])

    def alpha(self, n, t):
        """A part is out of the picture while the camera is closer on another one: it comes back only when the camera is
        nearly wide again, so it never shows cut off by the headline or under the counter."""
        other = max([self.closeness(m, t) for m in range(len(self.parts)) if m != n] or [0])
        return 1 - soft((other - self.closeness(n, t)) * 8)

    def camera_keys(self):
        info = self.info
        target, az, el, height = info["wide"]
        target = np.array(target)
        wide = [*target, az, el, np.log(height)]
        drift = lambda pose, daz, zoom: [*pose[:3], pose[3] + daz, pose[4], pose[5] + np.log(zoom)]
        keys = [(0.0, drift(wide, 9, 1.07)), (1.6, wide)]
        half = 0.0125  # s: the two keys of a cut lie between two frames
        for n, start, arrive, end, gone in self.closeups():
            tar, a, e, hh = self.parts[n]["close"]
            close = [*tar, a, e, np.log(hh)]
            if start > keys[-1][0] + 0.05:
                keys.append((start, wide if start < info["events"][0]["t"] else drift(wide, -3, 0.99)))
            keys += [(arrive + half * (start == arrive), close), (end - half * (end == gone), drift(close, 6, 0.93))]
            if end != gone:
                keys.append((gone, drift(wide, -3, 0.99)))
        keys += [(info["wide_t"] + 0.2, wide), (info["end"], drift(wide, -7, 1.0))]
        keys.sort(key=lambda k: k[0])
        clean = [keys[0]]
        for k in keys[1:]:
            if k[0] > clean[-1][0] + 0.02:
                clean.append(k)
        t = np.array([k[0] for k in clean])
        v = np.array([k[1] for k in clean])
        m = np.zeros_like(v)
        for j in range(1, len(v) - 1):  # monotone tangents: the camera never overshoots
            a, b = (v[j] - v[j - 1]) / (t[j] - t[j - 1]), (v[j + 1] - v[j]) / (t[j + 1] - t[j])
            m[j] = np.where(a * b > 0, 2 * a * b / np.where(a + b == 0, 1, a + b), 0) * 0.85
        return t, v, m

    def camera(self, t):
        """The pose (target, az, el, height) at time t."""
        times, v, m = self.keys
        j = int(np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 2))
        d = times[j + 1] - times[j]
        s = np.clip((t - times[j]) / d, 0, 1)
        s2, s3 = s * s, s * s * s
        p = (2 * s3 - 3 * s2 + 1) * v[j] + (s3 - 2 * s2 + s) * d * m[j] + (-2 * s3 + 3 * s2) * v[j + 1] + (s3 - s2) * d * m[j + 1]
        return p[:3], float(p[3]), float(p[4]), float(np.exp(p[5]))

    def loose(self, n, t):
        return loose_motion(self.info, n, max(t - self.breaks[n], 0))

    def pieces(self, n, t, coarse=True):
        """Which surfaces of part n show: [(j, vertices in the scene, opacity)]."""
        at, broken, _ = self.part_state(n, t)
        part, out = self.parts[n], []
        shown = self.alpha(n, t)
        if shown <= 0.002:
            return out
        offset = np.array(part["offset"])
        if not (broken and part["split"]):
            return [(0, scene_points(self.info, self.arrays, n, 0, at, coarse) + offset, shown)]
        rotation, pivot, shift, opacity = self.loose(n, t)
        held = scene_points(self.info, self.arrays, n, 1, at, coarse)
        out.append((1, held + offset, shown))
        if opacity * shown > 0.002:
            points = scene_points(self.info, self.arrays, n, 2, at, coarse)
            out.append((2, (points - pivot) @ rotation.T + pivot + shift + offset, shown * opacity))
        return out

    def rig(self, n, t):
        """The staged load of part n: [(shape, centre, axis, radius, length, material, opacity)]."""
        at, broken, _ = self.part_state(n, t)
        part = self.parts[n]
        shown = self.alpha(n, t)
        offset = np.array(part["offset"])
        move = None
        if broken and part["split"] and part["split"]["carries"]:
            move = self.loose(n, t)
        out = []
        for k, (shape, centre, axis, radius, length, material) in enumerate(rig_shapes(self.info, n, at, self.turn)):
            opacity = shown
            if move:
                rotation, pivot, shift, fade = move
                rig = part["rig"]
                if rig["kind"] == "weight" and rig["push"]:
                    centre, axis = rotation @ (centre - pivot) + pivot + shift, rotation @ axis
                else:
                    item = rig if rig["kind"] == "weight" else rig["items"][k // 2]
                    point = self.turn @ (np.array(item["at"]) + self.info["exaggeration"] * at * np.array(item["u"]))
                    centre = centre + rotation @ (point - pivot) + pivot + shift - point
                opacity *= fade
            out.append((shape, centre + offset, axis, radius, length, material, opacity))
        return out

    def marked(self, n, t):
        """The ringed point of part n, in the scene."""
        at, _, _ = self.part_state(n, t)
        part = self.parts[n]
        v = self.arrays[f"v_{n}_0"][part["mark_index"]] + self.info["exaggeration"] * at * self.arrays[f"u_{n}_0"][part["mark_index"]]
        return self.turn @ v + np.array(part["offset"])


# ---------------------------------------------------------------- render worker (Blender)


def render_worker(job, start, step, frames):
    import bpy
    from mathutils import Vector

    job = Path(job)
    info = json.loads((job / "info.json").read_text(encoding="utf8"))
    with np.load(job / "arrays.npz") as data:
        arrays = {k: data[k] for k in data.files}
    stage = Stage(info, arrays)
    size = info["size"]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    preferences = bpy.context.preferences.addons["cycles"].preferences
    scene.cycles.device = "CPU"
    for kind in ("CUDA", "OPTIX", "HIP", "METAL", "ONEAPI"):
        try:
            preferences.compute_device_type = kind
            preferences.get_devices()
        except (TypeError, RuntimeError):
            continue
        cards = [d for d in preferences.devices if d.type == kind]
        if cards:
            for d in preferences.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            scene.cycles.denoising_use_gpu = True
            break
    print("DEVICE", scene.cycles.device, getattr(preferences, "compute_device_type", ""), flush=True)
    scene.cycles.samples = SAMPLES
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.05
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.seed = 3
    scene.cycles.max_bounces = 3
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transparent_max_bounces = 16
    scene.cycles.filter_width = 1.4
    scene.render.threads_mode = "FIXED"
    scene.render.threads = THREADS
    scene.render.use_persistent_data = True
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = W, H
    scene.render.use_border, scene.render.use_crop_to_border = True, True
    scene.render.border_min_x, scene.render.border_max_x = 0, 1
    scene.render.border_min_y, scene.render.border_max_y = 1 - REGION[1] / H, 1 - REGION[0] / H
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.compression = 0
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"

    world = bpy.data.worlds.new("w")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.35, 0.42, 0.55, 1)
    background.inputs["Strength"].default_value = 0.55

    # the lights turn with the view and stay in front of the wall
    _, right, up = show.basis(info["el"], info["az"])
    normal = np.array(info["wall"]["normal"])
    for toward, strength, colour, angle in (
        (-0.60 * right + 0.62 * up + 0.62 * normal, 3.0, (1.0, 0.94, 0.86), 16),  # key: warm, above left
        (0.90 * right + 0.45 * up + 0.16 * normal, 2.4, (0.55, 0.72, 1.0), 6),  # rim: cool, grazing from the right
        (-0.90 * right + 0.05 * up + 0.15 * normal, 0.9, (0.45, 0.62, 1.0), 10),
        (0.20 * right - 0.15 * up + 0.95 * normal, 0.45, (0.85, 0.88, 1.0), 40),  # fill
    ):
        light = bpy.data.lights.new("s", "SUN")
        light.energy, light.color, light.angle = strength, colour, np.radians(angle)
        obj = bpy.data.objects.new("s", light)
        scene.collection.objects.link(obj)
        obj.rotation_euler = Vector(toward).normalized().to_track_quat("Z", "Y").to_euler()

    def material(name, colour, rough=0.5, metal=0.0, bevel=0.0, emission=None):
        """A principled material that can be faded per object (object property "shown")."""
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        nodes, links = m.node_tree.nodes, m.node_tree.links
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (*colour, 1)
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = metal
        if emission:
            bsdf.inputs["Emission Color"].default_value = (*emission, 1)
            bsdf.inputs["Emission Strength"].default_value = 1.0
        if bevel:
            edge = nodes.new("ShaderNodeBevel")
            edge.samples = 2
            edge.inputs["Radius"].default_value = bevel
            links.new(edge.outputs["Normal"], bsdf.inputs["Normal"])
        shown = nodes.new("ShaderNodeAttribute")
        shown.attribute_type, shown.attribute_name = "OBJECT", "shown"
        mix = nodes.new("ShaderNodeMixShader")
        clear = nodes.new("ShaderNodeBsdfTransparent")
        links.new(shown.outputs["Fac"], mix.inputs["Fac"])
        links.new(clear.outputs["BSDF"], mix.inputs[1])
        links.new(bsdf.outputs["BSDF"], mix.inputs[2])
        links.new(mix.outputs["Shader"], nodes["Material Output"].inputs["Surface"])
        return m

    def plastic():
        """Matte print: vertex colour and glow, layer lines along the print direction, softened edges."""
        m = material("plastic", PLASTIC, rough=0.46, bevel=0.006 * size)
        nodes, links = m.node_tree.nodes, m.node_tree.links
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Specular IOR Level"].default_value = 0.55

        def attribute(name, output):
            a = nodes.new("ShaderNodeAttribute")
            a.attribute_name = name
            return a.outputs[output]

        def math(op, a, b=None):
            n = nodes.new("ShaderNodeMath")
            n.operation = op
            for k, x in enumerate((a, b)):
                if x is None:
                    continue
                if isinstance(x, (int, float)):
                    n.inputs[k].default_value = x
                else:
                    links.new(x, n.inputs[k])
            return n.outputs[0]

        period = info["layer_mm"] * info["line_step"]
        bead = math("POWER", math("ABSOLUTE", math("SINE", math("MULTIPLY", attribute("zsrc", "Fac"), float(np.pi / period)))), 0.5)
        groove = math("ADD", math("MULTIPLY", bead, 0.36), 0.72)  # darker between two lines, seen from afar too
        def vector(op, a, b):
            n = nodes.new("ShaderNodeVectorMath")
            n.operation = op
            for k, x in ((0, a), ("Scale" if op == "SCALE" else 1, b)):
                if isinstance(x, (tuple, list)):
                    n.inputs[k].default_value = x
                else:
                    links.new(x, n.inputs[k])
            return n.outputs["Vector"]

        # the held zone: its share is interpolated and cut per pixel, so the border runs smooth over any mesh
        held = nodes.new("ShaderNodeMapRange")
        held.interpolation_type = "SMOOTHSTEP"
        held.inputs["From Min"].default_value, held.inputs["From Max"].default_value = 0.45, 0.55
        links.new(attribute("tint", "Fac"), held.inputs["Value"])

        def tinted(name, colour):
            a = attribute(name, "Color")
            return vector("ADD", a, vector("SCALE", vector("SUBTRACT", colour, a), held.outputs["Result"]))

        links.new(vector("SCALE", tinted("col", tuple(HELD_COLOUR)), groove), bsdf.inputs["Base Color"])
        links.new(tinted("glow", tuple(0.12 * x for x in HELD_COLOUR)), bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 1.0
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.55
        bump.inputs["Distance"].default_value = 0.15 * period
        links.new(bead, bump.inputs["Height"])
        edge = next(n for n in nodes if n.type == "BEVEL")
        links.new(edge.outputs["Normal"], bump.inputs["Normal"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        return m

    materials = {
        "plastic": plastic(),
        "steel": material("steel", (0.30, 0.32, 0.35), rough=0.32, metal=1.0, bevel=0.012 * size),
        "cord": material("cord", (0.55, 0.55, 0.52), rough=0.8),
        "arrow": material("arrow", (0.22, 0.05, 0.42), rough=0.35, emission=(0.07, 0.015, 0.15)),
    }

    def add(name, vertices, faces, mat, sharp=32):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(np.asarray(vertices).tolist(), [], np.asarray(faces).tolist())
        mesh.shade_smooth()
        mesh.set_sharp_from_angle(angle=np.radians(sharp))
        mesh.materials.append(materials[mat])
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
        obj["shown"] = 1.0
        return obj

    pieces, solids = {}, {}
    for n, part in enumerate(info["parts"]):
        for j in range(3 if part["split"] else 1):
            v = arrays[f"v_{n}_{j}"]
            obj = add(f"part{n}{j}", v, arrays[f"f_{n}_{j}"], "plastic")
            for name, kind in (("col", "FLOAT_COLOR"), ("glow", "FLOAT_COLOR"), ("zsrc", "FLOAT"), ("tint", "FLOAT")):
                obj.data.attributes.new(name, kind, "POINT")
            obj.data.attributes["zsrc"].data.foreach_set("value", v[:, 2].astype(np.float32))
            obj.data.attributes["tint"].data.foreach_set("value", arrays[f"tint_{n}_{j}"].astype(np.float32))
            pieces[n, j] = obj
        for k, (shape, _, axis, radius, length, mat, _) in enumerate(stage.rig(n, 0.0)):
            unit_shape = trimesh.creation.cylinder(radius=1, height=1, sections=64) if shape == "cylinder" else trimesh.creation.cone(radius=1, height=1, sections=64)
            vertices = unit_shape.vertices - (0 if shape == "cylinder" else [0, 0, 0.5])
            solids[n, k] = add(f"load{n}{k}", vertices, unit_shape.faces, mat)

    # the wall only catches shadows; the background behind it is painted in the composite
    bpy.ops.mesh.primitive_plane_add(size=size * 40)
    wall = bpy.context.object
    everything = np.vstack([arrays[f"v_{n}_0"] @ np.array(info["turn"]).T + np.array(p["offset"]) for n, p in enumerate(info["parts"])])
    middle = everything.mean(0)
    wall.location = middle + normal * (info["wall"]["at"] - middle @ normal - 0.002 * size)
    wall.rotation_euler = Vector(normal).to_track_quat("Z", "Y").to_euler()
    wall.is_shadow_catcher = True

    cam = bpy.data.cameras.new("cam")
    cam.lens, cam.sensor_fit, cam.sensor_height = LENS, "VERTICAL", SENSOR
    cam.clip_start, cam.clip_end = 0.02 * size, 400 * size
    camera = bpy.data.objects.new("cam", cam)
    scene.collection.objects.link(camera)
    scene.camera = camera

    def ramp(level):
        level = np.clip(np.nan_to_num(level), 0, 1)
        return [np.stack([np.interp(level, LEVELS, table[:, k]) for k in range(3)], -1) for table in (BASE, GLOW)]

    def hide(obj, hidden):
        obj.hide_render = obj.hide_viewport = hidden

    def pose(t):
        for obj in (*pieces.values(), *solids.values()):
            hide(obj, True)
        for n, part in enumerate(info["parts"]):
            at, _, _ = stage.part_state(n, t)
            for j, points, shown in stage.pieces(n, t, coarse=False):
                obj = pieces[n, j]
                hide(obj, False)
                obj["shown"] = float(shown)
                obj.data.vertices.foreach_set("co", points.astype(np.float32).ravel())
                base, glow = ramp(arrays[f"value_{n}_{j}"] * at / info["strength"])
                for name, rgb in (("col", base), ("glow", glow)):
                    obj.data.attributes[name].data.foreach_set("color", np.c_[rgb, np.ones(len(rgb))].astype(np.float32).ravel())
                obj.data.update()
                obj.update_tag()
            for k, (_, centre, axis, radius, length, _, shown) in enumerate(stage.rig(n, t)):
                obj = solids[n, k]
                hide(obj, shown <= 0.002)
                obj["shown"] = float(shown)
                obj.location = centre
                obj.scale = (radius, radius, length)
                obj.rotation_euler = Vector(axis).to_track_quat("Z", "Y").to_euler()
                obj.update_tag()
        target, az, el, height = stage.camera(t)
        toward = show.basis(el, az)[0]
        camera.location = target + toward * height * LENS / SENSOR
        camera.rotation_euler = Vector(-toward).to_track_quat("-Z", "Y").to_euler()

    for frame in frames[start::step]:
        path = job / f"f{frame:04d}.png"
        if path.exists():
            continue
        begin = time.time()
        pose(frame / FPS)
        scene.render.filepath = str(job / f"tmp{frame:04d}.png")
        bpy.ops.render.render(write_still=True)
        Path(scene.render.filepath).rename(path)
        print(f"FRAME {frame} {time.time() - begin:.2f}s", flush=True)


# ---------------------------------------------------------------- composite


class Art:
    """The frame's background, text and marks. One per process."""

    def __init__(self, job):
        job = Path(job)
        self.job = job
        self.info = json.loads((job / "info.json").read_text(encoding="utf8"))
        with np.load(job / "arrays.npz") as data:
            arrays = {k: data[k] for k in data.files}
        self.stage = Stage(self.info, arrays)
        self.text = TEXT[self.info["lang"]]
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        glow = np.exp(-(((x - 0.46 * W) / (0.78 * W)) ** 2 + ((y - 0.50 * H) / (0.46 * H)) ** 2))
        low, high = np.array([7, 9, 14], np.float32), np.array([44, 52, 70], np.float32)
        self.background = low + glow[..., None] * (high - low)
        self.grain = np.random.default_rng(1).normal(0, 1.0, (H, W, 1)).astype(np.float32)
        self.font = lru_cache(maxsize=None)(self.make_font)
        self.captions = self.make_captions()
        self.labels = self.make_labels()

    def make_font(self, size, weight="Regular"):
        from PIL import ImageFont

        if FONT.is_file():
            face = ImageFont.truetype(str(FONT), size)
            face.set_variation_by_axes([min(32, max(14, size)), {"Regular": 420, "Medium": 540, "Semi": 640, "Bold": 720, "Black": 820}[weight]])
            return face
        return show.font(size, weight in ("Semi", "Bold", "Black"))

    def width(self, words, size, weight):
        return self.font(size, weight).getlength(words)

    def shrunk(self, words, size, weight, width):
        while size > 18 and self.width(words, size, weight) > width:
            size -= 2
        return size

    # -------- what is said when

    def make_captions(self):
        """(start, stop, lines) over the top of the frame."""
        info, text, stage = self.info, self.text, self.stage
        events, parts = info["events"], info["parts"]
        first = events[0]["t"]
        pair = len(parts) == 2
        out = [(-0.4, first - 1.2, text["both"] if pair else [*text["one"], info["case"][:1].upper() + info["case"][1:]])]
        for k, event in enumerate(events):
            n, t = event["part"], event["t"]
            after = events[k + 1] if k + 1 < len(events) else None
            if not pair:
                lines = [text["here"]]
            elif after and not after["near"]:
                other = parts[after["part"]]
                holds = text["holds_here" if other.get("elsewhere") else "holds"]  # never a bare claim the verdict takes back
                lines = [text["gives"].format(a=parts[n]["label"]), holds.format(b=other["label"])]
            elif event["near"]:
                lines = [text["also"].format(b=parts[n]["label"])]
            else:
                lines = [text["gives"].format(a=parts[n]["label"])]
            end = info["wide_t"] - 0.3
            if after:
                end = stage.closeups()[k + 1][1] if after["near"] else after["t"] - 1.2
            if event["near"]:  # the cut changes the headline with the picture; no claim that the second part holds better
                out.append((stage.closeups()[k][1], t + 0.05, [text["now"].format(b=parts[n]["label"])]))
            out.append((t + 0.05, end, lines))
        if info["verdict_lines"]:
            out.append((info["wide_t"] - 0.2, info["card_t"], info["verdict_lines"]))
        return out

    def headline(self, t):
        """(lines, opacity, slide) of each headline at time t."""
        cuts = self.stage.cuts()
        return [(lines, *fade(t, start, stop, cuts=cuts)) for start, stop, lines in self.captions]

    def mask(self, t):
        """What the parts and loads cover at time t."""
        from PIL import Image

        image = Image.new("L", (W // 4, H // 4), 0)
        pose = self.stage.camera(t)
        for n in range(len(self.info["parts"])):
            for j, points, shown in self.stage.pieces(n, t):
                if shown >= 0.3:
                    cover(image, pose, points, self.stage.arrays[f"mf_{n}_{j}"])
            for shape in self.stage.rig(n, t):
                if shape[6] >= 0.3:
                    cover(image, pose, outline_points([shape[:6]]), None)
        return image

    def place(self, mask, anchor, words, weight, taken):
        """(box, lines) of the free place nearest to `anchor` whose leader crosses nothing already there, or None. Two lines
        are tried when one does not fit."""
        for lines in ([words], words.split(": ", 1)) if ": " in words else ([words],):
            if len(lines) == 2:
                lines = [lines[0] + ":", lines[1]]
            wide, tall = max(self.width(line, 40, weight) for line in lines) + 20, 58 + 50 * (len(lines) - 1)
            for radius in range(60, 620, 20):
                for angle in np.linspace(0, 2 * np.pi, 48, endpoint=False):
                    x = anchor[0] + np.cos(angle) * (radius + wide / 2 - 30)
                    y = anchor[1] + np.sin(angle) * (radius * 0.8 + tall / 2 - 20)
                    box = (x - wide / 2, y - tall / 2, x + wide / 2, y + tall / 2)
                    if box[0] < 30 or box[2] > W - 30 or box[1] < 320 or box[3] > H - 80 or not free(mask, box):
                        continue
                    edge = np.clip(anchor, box[:2], box[2:])
                    path = [box] + [(*p, *p) for p in edge + np.linspace(0, 1, 30)[:, None] * (anchor - edge)]
                    if any(a[0] < b[2] + 20 and a[2] > b[0] - 20 and a[1] < b[3] + 20 and a[3] > b[1] - 20 for a in path for b in taken):
                        continue
                    return box, lines
        return None

    def counter_box(self, n):
        x, y = self.info["parts"][n]["counter"]
        return (x - 210, y, x + 210, y + 172)

    def make_labels(self):
        """Names of the staged things, of the held zone and of a marked place, each in free space with a leader to what it
        names: (start, stop, lines, box, the part and kind of its anchor, colour)."""
        info, stage, text = self.info, self.stage, self.text
        parts = range(len(info["parts"]))
        out, taken = [], []
        first = info["events"][0]["t"]
        stop = first - 2.6  # the counters come then
        mask, pose = self.mask(2.0), stage.camera(2.0)
        stands = {n: info["parts"][n]["rig"]["kind"] for n in parts}  # one part may carry a weight, another arrows
        things = [("load", text["weight" if k == "weight" else "arrow"], WHITE, [n for n in parts if stands[n] == k])
                  for k in sorted(set(stands.values()), reverse=True)]
        for kind, words, colour, named in (*things, ("held", text["held"], BLUE, parts)):
            if kind == "held" and not any(stage.arrays[f"held_{n}_0"].any() for n in parts):
                continue  # held wholly inside: nothing is blue
            found = []
            for n in named:  # name the thing on whichever part gives the shortest leader
                anchor = self.anchor(kind, n, 2.0, pose)
                spot = self.place(mask, anchor, words, "Semi", taken) if anchor is not None else None
                if spot:
                    box = spot[0]
                    found.append((np.linalg.norm(np.clip(anchor, box[:2], box[2:]) - anchor), n, spot, self.held_point if kind == "held" else None))
            if found:
                _, n, (box, lines), point = min(found, key=lambda f: f[0])
                self.held_point = point if kind == "held" else getattr(self, "held_point", None)
                target = (kind, n)
            else:  # not to be seen from here: said without a pointer, in the lowest free place
                lines, target = [words], None
                wide = self.width(words, 40, "Semi") + 20
                for y in range(H - 140, 300, -20):
                    box = ((W - wide) / 2, y, (W + wide) / 2, y + 58)
                    if free(mask, box) and not any(box[1] < b[3] + 10 and box[3] > b[1] - 10 for b in taken):
                        break
            taken.append(box)
            out.append((1.2, stop, lines, box, target, colour))
        # a part that is not drawn coming apart: the ringed place is named in the wide shots
        t1 = info["wide_t"] + 0.6
        mask, pose = self.mask(t1), stage.camera(t1)
        taken = [self.counter_box(n) for n in parts]
        for n, part in enumerate(info["parts"]):
            if part["split"]:
                continue
            words = text["at_hidden"] if part["mark_hidden"] else show.TEXT[self.info["lang"]]["here"]
            spot = self.place(mask, project(pose, stage.marked(n, t1)), words, "Bold", taken)
            if spot:
                taken.append(spot[0])
                out.append((info["wide_t"] - 0.1, info["card_t"], spot[1], spot[0], ("mark", n), HOT))
        return out

    def anchor(self, kind, n, t, pose=None):
        stage = self.stage
        pose = pose or stage.camera(t)
        if kind == "mark":
            return project(pose, stage.marked(n, t))
        if kind == "load":
            shapes = stage.rig(n, t)
            body = max(shapes, key=lambda s: s[3] * s[4])
            return project(pose, body[1])
        # the held zone: a held surface point the camera sees, nearest to the middle of the seen ones
        j, points, _ = stage.pieces(n, t, coarse=False)[0]
        held = np.flatnonzero(stage.arrays[f"held_{n}_{j}"])
        if not len(held):
            return None
        held = held[:: max(1, len(held) // 150)]
        occluder = stage.pieces(n, t)[0][1]
        mesh = trimesh.Trimesh(occluder, stage.arrays[f"mf_{n}_{j}"], process=False)
        normals = stage.arrays[f"normal_{n}_{j}"] @ stage.turn.T
        seen = held[show.visible(mesh, points[held], normals[held], show.basis(pose[2], pose[1])[0])]
        if len(seen) < max(6, len(held) // 25):
            return None
        self.held_point = points[seen[np.linalg.norm(points[seen] - points[seen].mean(0), axis=1).argmin()]]
        return project(pose, self.held_point)

    # -------- drawing

    def raw(self, frame, t):
        """Background with the path-traced region over it, faded at its edges."""
        from PIL import Image

        image = Image.open(self.job / f"f{frame:04d}.png").convert("RGBA")
        a = np.asarray(image, np.float32)
        rgb = self.background.copy()
        near = max([self.stage.closeness(n, t) for n in range(len(self.info["parts"]))])
        rows = np.arange(REGION[0], REGION[0] + a.shape[0], dtype=np.float32)
        bottom = REGION[1] + (CLOSE_BOTTOM - REGION[1]) * near
        fade = np.clip((rows - REGION[0]) / 70, 0, 1) * np.clip((bottom - rows) / (10 + 150 * near), 0, 1)
        alpha = a[..., 3:] / 255 * fade[:, None, None]
        part = rgb[REGION[0] : REGION[0] + a.shape[0]]
        rgb[REGION[0] : REGION[0] + a.shape[0]] = part * (1 - alpha) + a[..., :3] * alpha
        return rgb

    def bloom(self, rgb, strength):
        """Light spill of the hot colours only."""
        from PIL import Image
        from scipy.ndimage import gaussian_filter

        small = rgb[::4, ::4]
        warm = np.clip((small[..., 0] - small[..., 2] - 70) / 110, 0, 1) * np.clip((small[..., 0] - 120) / 100, 0, 1)
        source = small * warm[..., None]
        spill = gaussian_filter(source, (3, 3, 0)) * 0.55 + gaussian_filter(source, (13, 13, 0)) * 0.85
        spill = np.asarray(Image.fromarray(np.clip(spill, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32)
        return 255 - (255 - rgb) * (1 - np.clip(spill * strength / 255, 0, 1))

    def flash(self, rgb, t, n):
        """A short soft burst at the ringed place when it gives way."""
        since = t - self.stage.breaks[n]
        if not 0 <= since < 0.6:
            return rgb
        x, y = project(self.stage.camera(t), self.stage.marked(n, t))
        yy, xx = np.mgrid[0:H:4, 0:W:4].astype(np.float32)
        d2 = (xx - x) ** 2 + (yy - y) ** 2
        burst = (np.exp(-d2 / 45**2) * 0.55 + np.exp(-d2 / 200**2) * 0.28 + np.exp(-(((yy - y) / 4.0) ** 2) - ((xx - x) / 330.0) ** 2) * 0.30)
        from PIL import Image

        burst = burst * np.exp(-since / 0.12) * self.stage.alpha(n, t)
        burst = np.asarray(Image.fromarray((np.clip(burst, 0, 1) * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32)[..., None] / 255
        return 255 - (255 - rgb) * (1 - burst * np.array([1.0, 0.72, 0.45], np.float32))

    def number(self, layer, x, y, words, size, colour, alpha):
        """Centred on x with the baseline at y, tabular figures."""
        width = self.font(size, "Black").getlength(words, features=["tnum"])
        layer.text((x - width / 2, y), words, size, "Black", colour, alpha, anchor="ls", features=["tnum"])

    def reading(self, n, t):
        """The counter's words for part n."""
        info = self.info
        at, final = self.stage.part_state(n, t)[0], info["parts"][n]["multiple"]
        if info["tier"] == 1:
            return show.reading(info["setup"], info, at, info["lang"], final)
        return f"{show.figure(at, info['lang'], final)} ×"

    def counters(self, layer, t):
        """A reading under each part in the wide shots; large at the bottom while the camera is close. They cross-fade."""
        info, stage = self.info, self.stage
        first = info["events"][0]["t"]
        appear = soft((t - (first - 2.75)) / 0.4) * (1 - soft((t - (info["card_t"] - 0.4)) / 0.4))
        near = [stage.closeness(n, t) for n in range(len(info["parts"]))]
        top = max(p["multiple"] for p in info["parts"])
        for n, part in enumerate(info["parts"]):
            at, broken, since = stage.part_state(n, t)
            colour = HOT if broken else WHITE
            pop = 1 + 0.16 * np.exp(-max(since, 0) / 0.18) if broken else 1
            words = self.reading(n, t)
            gives = self.text["broke_here" if part.get("elsewhere") else "broke"]
            x, y = part["counter"]
            wide = appear * (1 - soft(max(near) * 8))
            if wide > 0.004:
                size = self.shrunk(part["label"], 36, "Semi", 420)
                layer.text((x, y + 36), part["label"], size, "Semi", DIM, wide, anchor="ms")
                self.number(layer, x, y + 122, words, int(84 * pop), colour, wide)
                if broken:
                    layer.text((x, y + 138), gives, 32, "Bold", HOT, wide * soft(since / 0.25), anchor="ma")
                else:
                    self.bar(layer, x, y + 144, at, top, wide)
            close = appear * soft((near[n] - 0.5) / 0.35)  # nothing at half way: two names never print over each other
            if close > 0.004:
                size = self.shrunk(part["label"], 44, "Semi", W - 120)
                layer.text((W / 2, H - 266), part["label"], size, "Semi", DIM, close, anchor="ms")
                self.number(layer, W / 2, H - 138, words, int(140 * pop), colour, close)
                if broken:
                    layer.text((W / 2, H - 92), gives, 40, "Bold", HOT, close * soft(since / 0.25), anchor="ma")
                else:
                    self.bar(layer, W / 2, H - 86, at, top, close)

    def bar(self, layer, x, y, at, top, alpha):
        layer.draw.rounded_rectangle((x - 110, y, x + 110, y + 7), 3, fill=(255, 255, 255, int(36 * alpha)))
        if at > 0.02 * top:
            layer.draw.rounded_rectangle((x - 110, y, x - 110 + 220 * at / top, y + 7), 3, fill=(*WHITE, int(220 * alpha)))

    def marks(self, layer, t):
        """A ring at the weak place of a part that stays whole."""
        stage = self.stage
        for n, part in enumerate(self.info["parts"]):
            since = t - stage.breaks[n]
            if part["split"] or since < 0 or t >= self.info["card_t"]:
                continue
            alpha = soft(since / 0.3) * stage.alpha(n, t) * (1 - soft((t - self.info["card_t"] + 0.4) / 0.4))
            x, y = project(stage.camera(t), stage.marked(n, t))
            r = 34 + 26 * stage.closeness(n, t) + 40 * np.exp(-since / 0.2)
            dashed = part["mark_unseen"] or (part["mark_hidden"] and stage.closeness(n, t) < 0.5)
            for grow, width, fill in ((3, 3, (0, 0, 0, 140)), (0, 5, (255, 255, 255, 235))):
                box, colour = (x - r - grow, y - r - grow, x + r + grow, y + r + grow), (*fill[:3], int(fill[3] * alpha))
                for start in range(0, 360, 30 if dashed else 360):
                    layer.draw.arc(box, start, start + (17 if dashed else 360), fill=colour, width=width)

    def names(self, layer, t):
        for start, stop, lines, box, anchor, colour in self.labels:
            alpha = soft((t - start) / 0.4) * (1 - soft((t - stop + 0.4) / 0.4))
            if alpha <= 0.004:
                continue
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            if anchor:
                at = self.anchor(anchor[0], anchor[1], t) if anchor[0] != "held" else project(self.stage.camera(t), self.held_point)
                if at is not None:
                    edge = (float(np.clip(at[0], box[0], box[2])), float(np.clip(at[1], box[1], box[3])))
                    layer.draw.line([edge, (float(at[0]), float(at[1]))], fill=(*colour, int(190 * alpha)), width=3)
                    layer.draw.ellipse((at[0] - 7, at[1] - 7, at[0] + 7, at[1] + 7), fill=(*colour, int(255 * alpha)))
            for j, line in enumerate(lines):
                weight = "Bold" if anchor and anchor[0] == "mark" else "Semi"
                layer.text((cx, cy + 50 * (j - (len(lines) - 1) / 2)), line, 40, weight, colour, alpha, anchor="mm")

    def footer(self, layer, t):
        info, text = self.info, self.text
        alpha = 1 - soft((t - info["card_t"]) / 0.4)
        alpha *= 1 - soft(max([self.stage.closeness(n, t) for n in range(len(info["parts"]))]) / 0.35)
        words = [text["footer"].format(move=info["move_text"])]
        if any(p["split"] for p in info["parts"]):
            words.append(text["footer_drawn"])
        words.append(text["lines_one"] if info["line_step"] == 1 else text["lines"].format(n=info["line_step"]))
        line = " · ".join(words)
        layer.text((W / 2, H - 30), line, self.shrunk(line, 30, "Medium", W - 60), "Medium", (190, 198, 214), alpha, anchor="ms")

    def card(self, layer, t):
        """The closing card: verdict, figures, what was measured, and what is only drawn. Laid out top to bottom, then
        centred; smaller when the notes are many."""
        info, text, lang = self.info, self.text, self.info["lang"]
        parts = info["parts"]
        notes = [show.TEXT[lang]["estimate"]]
        small = [show.TEXT[lang]["short"]]
        rigs = {p["rig"]["kind"] for p in parts}
        small += [text["staged_" + ("weight" if kind == "weight" else "arrow")] for kind in sorted(rigs, reverse=True)]
        small.append(show.TEXT[lang]["drawn"] if any(p["split"] for p in parts) else text["drawn_marker"])
        if len(parts) == 2 and info["verdict"] == "equal":
            small.append(text["band"].format(v=show.number(ps.EQUAL, 2, lang)))
        if info["coarse"]:
            small.append(show.TEXT[lang]["coarse"])
        if info["solid"]:
            small.append(show.TEXT[lang]["solid"])
        small += info["notes"]

        def build(k):
            rows = []  # (height, draw(y, alpha, slide))
            def words_row(words, size, weight, colour, gap=0.28, width=W - 110):
                for line in show.break_lines(words, self.font(int(size * k), weight), width):
                    rows.append((size * k * (1 + gap), lambda y, a, s, line=line, z=int(size * k): layer.text(
                        (W / 2, y + s), line, self.shrunk(line, z, weight, width), weight, colour, a)))

            def space(height):
                rows.append((height * k, None))

            def columns(values, size, colours, weight="Black"):
                size = int(size * k)
                step = (W - 80) / len(values)
                z = min(self.shrunk(v, size, weight, step - 70) for v in values)
                xs = [40 + step * (i + 0.5) for i in range(len(values))]
                rows.append((size * 1.2, lambda y, a, s: [layer.text((x, y + s + size), v, z, weight, c, a, anchor="ms") for x, v, c in zip(xs, values, colours)]))

            colours = [WHITE] if len(parts) == 1 else [WHITE, HOT if info["verdict"] == "stronger" else WHITE]
            for line in info["verdict_lines"] or [parts[0]["label"]]:
                words_row(line, 78, "Black", WHITE, gap=0.22)
            if info["overall"] and not info["measured"]:  # beside measured pieces it goes under the simulation's ratio
                space(20)
                words_row(info["overall"], 44, "Semi", WARM)
            space(70)
            words_row(text["card_head"], 34, "Semi", DIM)
            space(16)
            if len(parts) == 2:
                columns([p["label"] for p in parts], 40, [DIM] * 2, "Semi")
            columns([p["reading"] for p in parts], 140 if info["tier"] == 1 else 60, colours)
            if info["measured"]:
                if len(parts) == 2 and info["verdict"] != "broken":  # the headline's ratio is the measured one
                    space(14)
                    said = text["sim_ratio"].format(v=show.figure(parts[1]["ratio"], lang))
                    words_row(said + (f" ({info['named']})" if info["named"] else ""), 30, "Regular", DIM)
                    if info["overall"]:
                        words_row(info["overall"], 30, "Regular", DIM)
                space(36)
                words_row(text["measured"], 34, "Semi", DIM)
                columns([(f"{v:g}".replace(".", ",") if lang == "pl" else f"{v:g}") + " kg" for v in info["measured"]], 96, colours, "Bold")
            if len(parts) == 2:
                space(36)
                words_row(text["grams"], 30, "Regular", DIM)
                columns([show.figure(p["grams"], lang) + " g" for p in parts], 56, colours, "Bold")
            space(60)
            for note in notes:
                words_row(note, 40, "Medium", WHITE)
            space(28)
            for note in small:
                words_row(note, 30, "Regular", DIM)
            return rows

        k = 1.0
        rows = build(k)
        while sum(r[0] for r in rows) > H - 160 and k > 0.6:
            k -= 0.05
            rows = build(k)
        y = max((H - sum(r[0] for r in rows)) / 2, 60)
        for index, (height, draw) in enumerate(rows):
            start = 0.05 + 0.04 * index
            since = t - info["card_t"] - start
            if draw:
                draw(y, soft(since / 0.45), (1 - ease(since / 0.7)) * 40)
            y += height

    def frame(self, n, source=None):
        """Film frame n. `source` is the rendered frame to use (the card stands on a settled one)."""
        from PIL import Image, ImageFilter

        info = self.info
        t = n / FPS
        rendered = n if source is None else source
        card_t = info["card_t"]
        rgb = self.raw(rendered, min(t, card_t + 0.5))
        rgb = self.bloom(rgb, 0.85 + 0.5 * sum(np.exp(-(t - b) / 0.3) for b in self.stage.breaks.values() if t >= b))
        for k in range(len(info["parts"])):
            rgb = self.flash(rgb, t, k)
        layer = Layer(self)
        for lines, alpha, slide in self.headline(t):
            if alpha <= 0.004:
                continue
            y = 74
            for j, line in enumerate(lines):
                size = self.shrunk(line, 74, "Black", W - 70)
                layer.text((W / 2, y + slide), line, size, "Black", WHITE if j == 0 else WARM, alpha)
                y += int(size * 1.24)
        self.marks(layer, t)
        self.counters(layer, t)
        self.names(layer, t)
        self.footer(layer, t)
        if t >= card_t - 0.1:
            k = soft((t - card_t + 0.1) / 0.6)
            blurred = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).resize((W // 4, H // 4), Image.BILINEAR)
            blurred = np.asarray(blurred.filter(ImageFilter.GaussianBlur(7 * k)).resize((W, H), Image.BICUBIC), np.float32)
            rgb = rgb * (1 - min(1, 2 * k)) + blurred * min(1, 2 * k)
            rgb *= 1 - 0.76 * k
            self.card(layer, t)
        rgb = layer.onto(rgb)
        rgb = rgb * (0.7 + 0.3 * soft(t / 0.35))
        # grain that stays put: no banding in the dark gradient, and nothing for the encoder to chase
        return Image.fromarray(np.clip(rgb + self.grain + 0.5, 0, 255).astype(np.uint8))


class Layer:
    """Text and shapes with their own opacity, laid over the picture."""

    def __init__(self, art):
        from PIL import Image, ImageDraw

        self.art = art
        self.image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)

    def text(self, xy, words, size, weight="Regular", colour=WHITE, alpha=1.0, anchor="ma", features=None):
        from PIL import Image, ImageDraw, ImageFilter

        if alpha <= 0.004:
            return
        face = self.art.font(size, weight)
        box = self.draw.textbbox(xy, words, font=face, anchor=anchor, features=features)
        pad = 24
        tile = Image.new("RGBA", (int(box[2] - box[0]) + 2 * pad, int(box[3] - box[1]) + 2 * pad), (0, 0, 0, 0))
        at = (xy[0] - box[0] + pad, xy[1] - box[1] + pad)
        under = Image.new("L", tile.size, 0)
        ImageDraw.Draw(under).text((at[0], at[1] + 3), words, font=face, fill=int(200 * alpha), anchor=anchor, features=features)
        tile.paste((0, 0, 0, 255), (0, 0), under.filter(ImageFilter.GaussianBlur(8)))
        over = Image.new("RGBA", tile.size, (0, 0, 0, 0))
        ImageDraw.Draw(over).text(at, words, font=face, fill=(*colour, int(255 * alpha)), anchor=anchor, features=features)
        tile.alpha_composite(over)
        self.image.alpha_composite(tile, (max(int(box[0]) - pad, 0), max(int(box[1]) - pad, 0)))

    def onto(self, rgb):
        a = np.asarray(self.image, np.float32)
        alpha = a[..., 3:] / 255
        return rgb * (1 - alpha) + a[..., :3] * alpha


def fade(t, start, stop, rise=0.35, cuts=()):
    """(opacity, upward slide in px) of something shown from start to stop. An end that is a cut comes or goes at once."""
    up, down = (1e-6 if edge in cuts else rise for edge in (start, stop))
    a = soft((t - start) / up) * (1 - soft((t - (stop - down)) / down))
    return a, (1 - ease((t - start) / (up * 1.6))) * 34


ART = None


def composite_start(job):
    global ART
    ART = Art(job)


def composite_one(task):
    n, source, path = task
    ART.frame(n, source).save(path, compress_level=1)


# ---------------------------------------------------------------- run


def jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value))


def prepare(folder, work, **options):
    """Plan and bake into a job folder named after its contents, so finished frames are never stale."""
    info, arrays = plan(folder, **options)
    wide = info["wide"]
    pixels_per_mm = H / wide[3]
    info["line_step"] = max(1, int(np.ceil(7 / (info["layer_mm"] * pixels_per_mm))))
    words = json.dumps(info, default=jsonable, sort_keys=True)
    code = b"".join(Path(module).read_bytes() for module in (__file__, show.__file__, ps.__file__))
    digest = hashlib.sha256(words.encode() + code + (Path(folder) / "compare.npz").read_bytes()).hexdigest()[:12]
    job = Path(work) / digest
    if not (job / "arrays.npz").is_file():
        job.mkdir(parents=True, exist_ok=True)
        np.savez(job / "arrays.npz", **arrays)
    (job / "info.json").write_text(words, encoding="utf8")
    return job


def render(job, frames, jobs):
    """Path trace the frames that are missing, several processes side by side."""
    missing = [f for f in frames if not (job / f"f{f:04d}.png").exists()]
    if not missing:
        return
    (job / "frames.json").write_text(json.dumps(missing))
    count = max(1, min(jobs, len(missing)))
    workers = []
    for k in range(count):
        log = open(job / f"render{k}.log", "w", encoding="utf8")
        command = [sys.executable, str(Path(__file__).resolve()), str(job), "--worker", str(k), str(count)]
        workers.append((subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "OMP_NUM_THREADS": str(THREADS)}), log))
    try:
        codes = [worker.wait() for worker, _ in workers]
    finally:
        for worker, log in workers:
            if worker.poll() is None:
                worker.terminate()
            log.close()
    left = [f for f in missing if not (job / f"f{f:04d}.png").exists()]
    if any(codes) or left:
        raise ps.Refused(f"the renderer failed, see {job}/render0.log")


def composite(job, tasks, jobs):
    with get_context("spawn").Pool(max(1, min(jobs, len(tasks))), composite_start, (str(job),)) as pool:
        pool.map(composite_one, tasks)


def moments(info):
    """Opening, growing load, the last break, the closing card."""
    events = info["events"]
    return [2.2, events[0]["t"] - 1.6, events[-1]["t"] + 0.5, info["end"] - 1.0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", metavar="DIR")
    parser.add_argument("--case", help="load case name (default: the one that governs the original)")
    parser.add_argument("--copy", help="which copy, when the folder holds more than one")
    parser.add_argument("--labels", nargs="+", help="names shown for the files, the original first")
    parser.add_argument("--up", nargs=3, type=float, metavar=("X", "Y", "Z"), help="source direction that points up in use (default: as printed)")
    parser.add_argument("--lang", choices=sorted(TEXT), default="en")
    parser.add_argument("--measured", nargs="+", type=float, metavar="KG", help="what printed pieces held, one per filmed file, for the closing card")
    parser.add_argument("--preview", action="store_true", help="a few stills instead of the film")
    parser.add_argument("--jobs", type=int, default=3, help="parallel render processes")
    parser.add_argument("-o", "--out", help="show.mp4 (preview: preview.png) path")
    parser.add_argument("--worker", nargs=2, type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        job = Path(args.folder)
        render_worker(job, args.worker[0], args.worker[1], json.loads((job / "frames.json").read_text()))
        return 0
    try:
        folder = Path(args.folder)
        work = folder / "show-work"
        job = prepare(folder, work, case=args.case, copy=args.copy, labels=args.labels, up=args.up, lang=args.lang, measured=args.measured)
        info = json.loads((job / "info.json").read_text(encoding="utf8"))
        art = Art(job)
        settled = int(round((info["card_t"] + 0.5) * FPS))
        if args.preview:
            out = Path(args.out or folder / "preview.png")
            numbers = [int(round(t * FPS)) for t in moments(info)]
            sources = [min(n, settled) for n in numbers]
            render(job, sorted(set(sources)), args.jobs)
            stills = [job / f"preview-{i + 1}.png" for i in range(len(numbers))]  # with the frames: of this comparison only
            composite(job, list(zip(numbers, sources, map(str, stills))), args.jobs)
            from PIL import Image

            sheet = Image.new("RGB", (W * len(stills) // 2 + 6 * (len(stills) - 1), H // 2), "white")
            for i, still in enumerate(stills):
                sheet.paste(Image.open(still).resize((W // 2, H // 2), Image.LANCZOS), (i * (W // 2 + 6), 0))
            sheet.save(out)
        else:
            import imageio_ffmpeg

            out = Path(args.out or folder / "show.mp4")
            total = int(round(info["end"] * FPS))
            render(job, list(range(min(total, settled + 1))), args.jobs)
            final = job / "final"
            shutil.rmtree(final, ignore_errors=True)
            final.mkdir()
            composite(job, [(n, min(n, settled), str(final / f"c{n:04d}.png")) for n in range(total)], args.jobs * 2)
            subprocess.run(
                [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(final / "c%04d.png"),
                 "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-threads", "12",
                 "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                 "-movflags", "+faststart", str(out)],
                check=True,
            )
            shutil.rmtree(final)
    except (ps.Refused, ValueError, MemoryError, OSError, subprocess.CalledProcessError) as exc:
        print(f"REFUSED: {exc or type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
