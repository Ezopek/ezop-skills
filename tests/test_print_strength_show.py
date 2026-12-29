# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d", "pyvista", "pillow", "imageio-ffmpeg"]
# ///
"""print_strength_show.py and the compare.npz it draws from, on geometry generated here. Skips without the packages.

Run for real: uv run tests/test_print_strength_show.py
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_print_strength import BRACKET_CASE, box, bracket, compare, np, prism, trimesh  # skips as that module does

import print_strength_film as film  # Blender is only imported by its render processes
import print_strength_show as show

try:
    import imageio_ffmpeg, PIL, pyvista  # noqa: F401,E401
except ImportError:
    pyvista = None

# pushed either way: the original gives way at its inside corner, the chamfered copy under the other sign
CASE = {
    **BRACKET_CASE,
    "material": {"X_MPa": 60, "Z_MPa": 31},
    "cases": [{"name": "push the upright", "loads": [{**BRACKET_CASE["cases"][0]["loads"][0], "set": "either_sign"}]}],
}


def crash(*_):
    os._exit(1)  # a renderer that takes its process with it


class Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        code, output = compare(cls.folder, {"chamfer": bracket(prism([(3.5, 3.5), (10, 3.5), (3.5, 10)], 0, 12))}, CASE)
        assert code == 0, output
        cls.out = cls.folder / "out"
        cls.meta, cls.arrays = show.load_run(cls.out)

    def test_every_file_is_under_the_state_that_is_worst_for_the_original(self):
        source, copy = self.meta["cases"][0]["files"]
        np.testing.assert_allclose(self.arrays["forces_0_0"], self.arrays["forces_0_1"])
        self.assertAlmostEqual(source["D"] / source["own"], 1, places=3)
        self.assertGreater(copy["own"], copy["D"] * show.WEAKER, "the copy's worst state is the other sign")
        report = (self.out / "compare.md").read_text()
        self.assertIn(f"holds about {copy['ratio']:.2f} times what the source holds", report)
        self.assertAlmostEqual(copy["ratio"], source["own"] / copy["own"], places=3)
        for i in (0, 1):
            self.assertEqual(len(self.arrays[f"u_0_{i}"]), len(self.arrays[f"nodes_0_{i}"]))
            self.assertEqual(len(self.arrays[f"value_0_{i}"]), len(self.arrays[f"centres_0_{i}"]))
            self.assertIn(f"density_{i}", self.arrays)

    def test_with_two_cases_the_verdict_names_its_case_and_says_when_compare_judges_otherwise(self):
        def run(twist):  # the pull: the copy holds 1.7 times; the twist: (original's demand, the copy's)
            meta = json.loads(json.dumps(self.meta))
            [case] = meta["cases"]
            case["name"], other = "end pull", json.loads(json.dumps(case))
            other["name"] = "twist"
            meta["cases"].append(other)
            for item, (source, copy) in zip(meta["cases"], ((1.7, 1.0), twist)):
                for figures, demand in zip(item["files"], (source, copy)):
                    figures.update(D=demand, own=demand, ratio=source / demand)
            with mock.patch.object(show, "load_run", return_value=(meta, self.arrays)):
                info, _ = film.plan(self.out, labels=["Alpha", "Bravo"])
                quick = show.plan_film(self.out, lang="en")
                measured, _ = film.plan(self.out, measured=[2.0, 2.8])
            return info, " ".join(quick["captions"]), measured

        line = "But under “twist”: 0.67 times the original."
        info, quick, measured = run((1.4, 2.1))  # worst case first the copy is weaker: 1.7 / 2.1
        self.assertEqual(info["verdict_lines"][-1], "(case “end pull”)")
        self.assertEqual((info["overall"], measured["overall"], measured["named"]), (line, line, "case “end pull”"))
        self.assertNotIn("end pull", " ".join(measured["verdict_lines"]), "the prints' verdict is not one case's")
        self.assertIn(line, quick)
        info, quick, _ = run((1.0, 1.3))  # here the copy is stronger worst case first too: 1.7 / 1.3
        self.assertEqual((info["overall"], info["verdict_lines"][-1]), (None, "(case “end pull”)"))
        self.assertNotIn("twist", quick)
        with mock.patch.object(show, "load_run", return_value=(self.meta, self.arrays)):
            alone, _ = film.plan(self.out)
        self.assertEqual((alone["named"], alone["overall"]), (None, None))
        self.assertNotIn("case", " ".join(alone["verdict_lines"]))

    def test_the_check_film_says_which_zone_its_first_view_cannot_show(self):
        plan = show.plan_film(self.out, check=True)  # clamped under its base, pushed on the upright
        mesh, state = show.mesh_of(self.arrays, 0), show.state_of(self.arrays, 0, 0)
        turned = trimesh.Trimesh(mesh.vertices @ plan["turn"].T, mesh.faces, process=False)
        fine = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, self.meta["h"])
        whole = show.surface(mesh, state, self.meta["h"], fine)
        zones, hidden = show.check_zones(plan["camera"], turned, plan["turn"], whole, "en")
        self.assertEqual(([words for _, words in zones], hidden), (["the force acts here"], ["Where it is held, underneath: hidden here."]))
        below = {**plan["camera"], "view": (-60, plan["camera"]["view"][1])}
        zones, hidden = show.check_zones(below, turned, plan["turn"], whole, "pl")
        self.assertIn("tu trzymane", [words for _, words in zones])
        self.assertNotIn("Miejsce trzymania", " ".join(hidden))
        from PIL import Image

        full = Image.new("RGB", (plan["camera"]["width"], plan["camera"]["height"]), "black")  # no free space for a label
        points = next(points for points, words in show.check_zones(plan["camera"], turned, plan["turn"], whole, "en")[0])
        self.assertFalse(show.point_at(full, plan["camera"], turned, points, "the force acts here", []))

    def test_one_case_gets_no_line_about_an_overall_verdict(self):
        meta = json.loads(json.dumps(self.meta))
        source, copy = meta["cases"][0]["files"]
        source.update(own=1.0)
        copy.update(own=1.0, ratio=1.4)  # compare.md's ratio and the own demands on different sides of the band
        self.assertIsNone(show.overall_otherwise(meta, 0, [0, 1], "en"))

    def test_the_caption_names_a_weaker_other_state(self):
        plan = show.plan_film(self.out)
        self.assertIn("weaker in the opposite direction", " ".join(plan["captions"]))

    def test_the_show_film_ends_on_the_figures_its_verdict_comes_from(self):
        self.assertTrue(self.meta["cases"][0]["opposite"])

        def planned(filmed, governed, opposite=True, grams=None):  # break loads in kg; the original gives way at 2
            meta = json.loads(json.dumps(self.meta))
            case = meta["cases"][0]
            meta["X_MPa"], case["force_N"], case["opposite"] = 60, [9.81], opposite
            meta["files"][1]["grams"] = grams or meta["files"][0]["grams"]
            source, copy = case["files"]
            source.update(D=30, own=30)
            copy.update(D=60 / filmed, own=60 / governed, ratio=governed / 2)
            with mock.patch.object(show, "load_run", return_value=(meta, self.arrays)):
                info, arrays = film.plan(self.out, labels=["Alpha", "Bravo"])
            art = SimpleNamespace(
                info=info, stage=film.Stage(info, arrays), text=film.TEXT["en"], reading=lambda *_: "", shrunk=lambda *_: 40,
                number=lambda *_: None, bar=lambda *_: None,
            )
            said = [" ".join(lines) for _, _, lines in film.Art.make_captions(art)]
            layer = SimpleNamespace(text=lambda xy, words, *_, **__: said.append(words))
            film.Art.counters(art, layer, info["wide_t"] + 0.5)  # what stands under the parts beside the verdict
            self.assertEqual(info["parts"][1]["multiple"], filmed, "the animation stays with the filmed state")
            return [part["reading"] for part in info["parts"]], info, " | ".join(said)

        for governed, verdict, figure in ((1.5, "weaker", "1.5 kg"), (2.0, "equal", "2.0 kg")):
            readings, info, said = planned(4.0, governed)
            self.assertEqual((readings, info["verdict"]), (["2.0 kg", figure], verdict))
            self.assertIn("Bravo: still holds this way.", said)
            self.assertNotIn("still holds.", said)
            self.assertIn(film.TEXT["en"]["broke_here"], said)
            self.assertEqual(info["verdict_lines"][-1], f"({film.TEXT['en']['counting_opposite']})")
            self.assertIn(f"weaker in the opposite direction to the one shown: there it gives way at about {figure}", " ".join(info["notes"]))
        readings, info, said = planned(4.0, 1.5, opposite=False)  # any direction, or a load that travels: not "opposite"
        self.assertEqual(info["verdict_lines"][-1], f"({film.TEXT['en']['counting']})")
        self.assertIn("another load state", " ".join(info["notes"]))
        readings, info, said = planned(4.0, 2.0, grams=0.7 * self.meta["files"][0]["grams"])
        self.assertEqual(info["verdict_lines"][1], f"({film.TEXT['en']['counting_opposite']})", "beside the strength, not the plastic")
        self.assertIn("30 % less", info["verdict_lines"][2])
        readings, info, said = planned(4.0, 4.0)
        self.assertEqual((readings, info["verdict"], info["notes"]), (["2.0 kg", "4.0 kg"], "stronger", []))
        self.assertIn("Bravo: still holds.", said)
        self.assertNotIn("counting", said)
        self.assertNotIn(film.TEXT["en"]["broke_here"], said)

    def test_a_part_alone_can_be_compared(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            out.mkdir()
            for name in ("before-after.png", "film.mp4", "notes.txt"):
                (out / name).write_text("from an earlier run")
            code, output = compare(Path(temporary), {}, {**CASE, "solid": True})
            self.assertEqual(code, 0, output)
            self.assertEqual([(out / name).exists() for name in ("before-after.png", "film.mp4", "notes.txt")], [False, False, True])
            meta, arrays = show.load_run(out)
        self.assertEqual(len(meta["files"]), 1)
        self.assertNotIn("density_0", arrays)

    def test_folders_of_other_files_are_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            code, output = compare(Path(temporary), {"rib": bracket(prism([(3.5, 3.5), (16, 3.5), (3.5, 16)], 4, 8))}, {**CASE, "solid": True})
            self.assertEqual(code, 0, output)
            with self.assertRaisesRegex(show.ps.Refused, "other part files"):
                show.picture([self.out, Path(temporary) / "out"])

    def altered(self, change):
        """A copy of the run's folder with compare.npz changed by `change(meta, arrays)`."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        meta, arrays = show.load_run(self.out)
        change(meta, arrays)
        np.savez_compressed(Path(temporary.name) / "compare.npz", meta=json.dumps(meta), **arrays)
        return Path(temporary.name)

    def test_copy_is_looked_for_among_the_copies_only(self):
        def rename(*names):
            def change(meta, arrays):
                meta["files"] = [{**meta["files"][min(i, 1)], "name": name} for i, name in enumerate(names)]

            return self.altered(change)

        folder = rename("original/part.stl", "rib/part.stl")
        for wanted in ("part", "part.stl", "rib/part", "rib/part.stl"):
            self.assertEqual(show.plan_film(folder, copy=wanted)["files"], [0, 1], wanted)
        self.assertEqual(show.plan_film(folder)["labels"], ["original/part.stl", "rib/part.stl"])
        deep = ["before/out/part.stl", "after/out/part.stl"]
        self.assertEqual(show.default_labels(deep), deep)
        with self.assertRaisesRegex(show.ps.Refused, "more than one copy 'part': there are rib/part.stl, slot/part.stl"):
            show.plan_film(rename("original/part.stl", "rib/part.stl", "slot/part.stl"), copy="part")

    def test_the_film_says_when_there_is_no_real_difference_and_when_the_grid_is_coarse(self):
        def change(meta, arrays):
            meta["cases"][0]["files"][1]["ratio"] = 1.05
            meta["warnings"] = ["skins not resolved: that needs voxels of 0.2 mm"]

        plan = show.plan_film(self.altered(change))
        self.assertIn("no real difference", plan["verdict"][0])
        self.assertIn(show.TEXT["en"]["coarse"], plan["captions"])
        plain = show.plan_film(self.out)
        self.assertIn("holds about", plain["verdict"][0])
        self.assertNotIn(show.TEXT["en"]["coarse"], plain["captions"])

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_a_rule_broken_in_the_second_folder_colours_its_bar(self):
        from PIL import ImageDraw

        def folder(broken):
            def change(meta, arrays):
                meta["files"][1]["broken"] = broken
                meta["cases"][0]["files"][1]["ratio"] = 2.0

            return self.altered(change)

        drawn = {"rectangle": [], "text": []}

        def record(name):
            real = getattr(ImageDraw.ImageDraw, name)

            def call(self, *args, **kwargs):
                drawn[name].append((args, kwargs))
                return real(self, *args, **kwargs)

            return mock.patch.object(ImageDraw.ImageDraw, name, call)

        with record("rectangle"), record("text"):
            show.picture([folder(False), folder(True)], self.folder / "two.png")
        fills = [kwargs.get("fill") for _, kwargs in drawn["rectangle"]]
        self.assertEqual((fills.count(show.verdict_colour(2.0)), fills.count(show.verdict_colour(0.5))), (1, 1))
        words = " ".join(args[1] for args, _ in drawn["text"])
        self.assertIn(show.TEXT["en"]["no_rule"], words)
        self.assertIn("not a candidate", words)
        self.assertEqual(show.plan_film(folder(True))["verdict"][1], show.verdict_colour(0.5))  # red, whatever the ratio

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_every_file_is_cut_in_the_plane_and_window_of_the_original(self):
        def shrink(meta, arrays):
            arrays["vertices_1"] = arrays["vertices_1"] * 0.3  # another outline, and another wall beside the spot

        folder, notes, real = self.altered(shrink), [], show.cut_view

        def cut(*args, **kwargs):
            image, note = real(*args, **kwargs)
            notes.append((note["window"], note["shift"], note["step"]))
            return image, note

        with mock.patch.object(show, "cut_view", cut):
            show.picture([folder], self.folder / "cut.png")
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0], notes[1])

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_a_weak_place_off_the_cut_gets_no_ring_but_a_sentence(self):
        from PIL import ImageDraw

        def folder(along_the_width):  # the copy's weak place, this far from the original's
            def change(meta, arrays):
                source, copy = meta["cases"][0]["files"]
                copy["spot"] = [source["spot"][0], source["spot"][1] + along_the_width, source["spot"][2]]

            return self.altered(change)

        real_cut, real_text, rings, words = show.cut_view, ImageDraw.ImageDraw.text, [], []

        def cut(*args, **kwargs):
            image, note = real_cut(*args, **kwargs)
            rings.append(note["ring"])
            return image, note

        def write(draw, at, line, *args, **kwargs):
            words.append(line)
            return real_text(draw, at, line, *args, **kwargs)

        with mock.patch.object(show, "cut_view", cut), mock.patch.object(ImageDraw.ImageDraw, "text", write):
            for distance, expected in ((8, [True, False]), (0, [True, True])):
                rings.clear(), words.clear()
                show.picture([folder(distance)], self.folder / "ring.png")
                self.assertEqual(rings, expected)
                self.assertEqual("without a ring" in " ".join(words), not all(expected))

    def test_folders_that_differ_in_setup_are_refused(self):
        def change(meta, arrays):
            meta["X_MPa"], meta["layer_mm"], meta["rotation"] = 55, 0.3, np.diag([-1.0, -1, 1, 1]).tolist()

        with self.assertRaisesRegex(show.ps.Refused, "in pose, print settings, material strengths"):
            show.picture([self.out, self.altered(change)])

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_a_renderer_that_dies_is_refused_not_waited_for(self):
        with mock.patch.object(show, "render_range", crash), self.assertRaisesRegex(show.ps.Refused, "renderer crashed"):
            show.film(self.out, out=self.folder / "crash.mp4", jobs=2)

    def test_a_voxel_outside_the_part_is_marked_not_given_the_infill(self):
        self.assertTrue(np.isnan(self.arrays["density_0"]).any())
        self.assertGreater(np.nanmin(self.arrays["density_0"]), 0)

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_opening_counts_come_from_the_first_folder_that_has_them(self):
        meta, arrays = show.load_run(self.out)
        with tempfile.TemporaryDirectory() as temporary:
            old, new = Path(temporary) / "old", Path(temporary) / "new"
            for folder, counts in ((old, None), (new, [65, 61])):
                folder.mkdir()
                np.savez_compressed(folder / "compare.npz", meta=json.dumps({**meta, "openings": counts}), **arrays)
            warning = show.TEXT["en"]["openings"].format(name="other", n=61, m=65)
            for folders in ([old, new], [new, old]):
                with mock.patch.object(show, "wrapped", wraps=show.wrapped) as drawn:
                    show.picture(folders, Path(temporary) / "picture.png", labels=["source", "other"])
                self.assertIn(warning, [call.args[3] for call in drawn.call_args_list])

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_a_picture_and_two_film_frames_render(self):
        path = show.picture([self.out], self.folder / "picture.png", grams=[4, 4.2], minutes=[20, 75], lang="pl")
        self.assertGreater(path.stat().st_size, 20_000)
        frame = show.scene(show.plan_film(self.out, lang="pl"))
        first, last = np.array(frame(0)), np.array(frame(show.SECONDS - 1))
        self.assertEqual(first.shape, last.shape)
        self.assertEqual((first.shape[0] % 2, first.shape[1] % 2), (0, 0))
        self.assertGreater((first != last).any(-1).sum(), 1000)


class SecondCase(unittest.TestCase):
    def test_a_copy_is_judged_by_both_signs_of_a_case_that_gets_no_full_check(self):
        push = CASE["cases"][0]["loads"][0]
        heavy = {"name": "heavy", "loads": [{**push, "set": "fixed", "force_N": 10 * push["force_N"]}]}
        with tempfile.TemporaryDirectory() as temporary:
            code, output = compare(Path(temporary), {"chamfer": bracket(prism([(3.5, 3.5), (10, 3.5), (3.5, 10)], 0, 12))}, {**CASE, "cases": [heavy, *CASE["cases"]]})
            self.assertEqual(code, 0, output)
            meta, _ = show.load_run(Path(temporary) / "out")
            report = (Path(temporary) / "out" / "compare.md").read_text()
        worst = [max(case["files"][i]["own"] for case in meta["cases"]) for i in (0, 1)]  # what overall_otherwise judges by
        self.assertIn(f"holds about {worst[0] / worst[1]:.2f} times what the source holds", report)
        source, copy = meta["cases"][1]["files"]
        self.assertGreater(copy["own"], copy["D"] * show.WEAKER, "the other sign, which only the extra solve saw")
        self.assertAlmostEqual(copy["ratio"], source["own"] / copy["own"], places=3)


class Plain(unittest.TestCase):
    """No own X and Z, one part: no load and no factor may be printed."""

    def test_a_single_part_gets_no_number(self):
        with tempfile.TemporaryDirectory() as temporary:
            code, output = compare(Path(temporary), {}, BRACKET_CASE)
            self.assertEqual(code, 0, output)
            plan = show.plan_film(Path(temporary) / "out")
        self.assertIn("deflection not to scale", plan["subtitle"])
        self.assertIsNone(plan["verdict"])


class Tiers(unittest.TestCase):
    def test_kilograms_multiples_or_nothing(self):
        one, two = {"force_N": [10]}, {"force_N": [10, 10]}
        self.assertEqual(show.reading({"X_MPa": 60}, one, 1.7, "en"), "1.7 kg")
        self.assertEqual(show.reading({"X_MPa": 60}, one, 1.7, "pl"), "1,7 kg")
        self.assertEqual(show.reading({"X_MPa": 60}, two, 1.7, "en"), "1.7 × the stated loads")
        self.assertIsNone(show.reading({"X_MPa": None}, one, 1.7, "en"))
        self.assertEqual([show.tier({"X_MPa": x}, c) for x, c in ((60, one), (60, two), (None, one))], [1, 2, 3])
        case = {"files": [{"D": 8.0}, {"D": 4.0}]}
        self.assertEqual(show.strength_of({"X_MPa": None}, case), 8.0)  # without X and Z: scaled to the original's break


class ShowFilm(unittest.TestCase):
    """The parts of the two films that need no renderer."""

    def test_measured_pieces_decide_the_headline_and_an_equal_result_names_the_plastic_saved(self):
        def verdict(simulated, grams, measured=None):
            meta = {"files": [{"grams": 42.0, "broken": False}, {"grams": grams, "broken": False}]}
            case = {"files": [{"ratio": 1.0}, {"ratio": simulated}]}
            key, lines = film.verdict_of(meta, case, [0, 1], ["old", "new"], "en", measured)
            return key, " ".join(lines)

        key, words = verdict(1.69, 42.0, [1.81, 2.59])
        self.assertEqual(key, "stronger")
        self.assertIn("1.4", words)
        self.assertNotIn("1.7", words)
        self.assertIn(film.TEXT["en"]["on_prints"], words)
        self.assertEqual(verdict(1.69, 42.0, [2.0, 2.1])[0], "equal", "the prints, not the simulation, say equal")
        key, words = verdict(1.02, 30.2)
        self.assertEqual(key, "equal")
        self.assertIn("28 % less", words)

    def test_a_measured_equal_result_marks_the_strength_as_measured_and_the_plastic_as_an_estimate(self):
        meta = {"files": [{"grams": 42.0, "broken": False}, {"grams": 30.2, "broken": False}]}
        case = {"files": [{"ratio": 1.0}, {"ratio": 1.0}]}
        for lang, expected in (
            ("en", ["No real difference in strength (measured),", "28 % less plastic (estimate)."]),
            ("pl", ["Siła bez realnej różnicy (zmierzone),", "plastiku o 28 % mniej (szacunek)."]),
        ):
            self.assertEqual(film.verdict_of(meta, case, [0, 1], ["old", "new"], lang, [2.0, 2.1]), ("equal", expected))

    def test_figures_have_two_significant_digits(self):
        self.assertEqual([show.figure(v, "pl") for v in (26.04, 3.94, 1.0, 0.0512)], ["26", "3,9", "1,0", "0,051"])

    def test_a_resting_weight_stays_in_the_part_and_on_its_bent_surface(self):
        plate, down = box([0, 0, 0], [40, 12, 4]), np.array([0, 0, -1.0])
        foot = film.footing(plate, np.array([39.0, 6, 4]), down, 3.0)
        self.assertLessEqual(foot["at"][0] + foot["r"], 40 + 1e-6, "the foot does not stick out over the edge")
        under = foot["under"]
        slope = np.c_[np.zeros((len(under), 2)), -0.1 * under[:, 0]]  # the plate bends down along x
        rig = dict(kind="weight", push=True, cord=0.0, u=np.array([0, 0, -0.1 * foot["at"][0]]), under_u=slope, **foot)
        info = {"parts": [{"rig": rig}], "exaggeration": 1.0}
        _, centre, axis, _, length, _ = film.rig_shapes(info, 0, 1.0, np.eye(3))[0]
        base = centre - axis * length / 2
        self.assertAlmostEqual(base[2], 4 - 0.1 * base[0], places=6)
        np.testing.assert_allclose(axis, np.array([0.1, 0, 1]) / np.hypot(0.1, 1), atol=1e-9)

    def test_a_close_shot_keeps_the_part_under_the_headline(self):
        points = box([-10, -10, 0], [10, 10, 60]).vertices
        pose = film.fit(points, 40.0, 20.0, (0, 0, film.W, film.H))
        self.assertLess(film.project(pose, points)[:, 1].min(), film.TOP - 1)
        moved = film.below_headline(pose, points.mean(0), points, None)
        self.assertGreaterEqual(film.project(moved, points)[:, 1].min(), film.TOP - 1)

    def test_the_check_film_shows_the_loaded_face_first_and_turns_to_a_weak_place_under_the_part(self):
        plate, h = box([0, 0, 0], [40, 20, 4]), 1.0
        nodes = np.array([[x, y, z] for x in range(41) for y in range(21) for z in range(5)], float)
        state = dict(
            nodes=nodes, centres=nodes, value=np.ones(len(nodes)), forces=np.array([[0, 0, -10.0]]),
            loaded=[np.flatnonzero((nodes[:, 2] == 4) & (nodes[:, 0] >= 30))], held=np.flatnonzero(nodes[:, 0] == 0),
        )
        first, after = show.default_view([plate], [np.array([20.0, 10, 0])], [state], h, check=True)
        self.assertGreater(first[0], 0)
        self.assertLess(after[0], 0)


    def test_the_headline_and_the_counter_never_name_different_parts(self):
        labels = ["Alpha", "Bravo"]
        together = [{"part": 1, "t": 5.8, "near": False}, {"part": 0, "t": 8.0, "near": True}]
        apart = [{"part": 0, "t": 5.8, "near": False}, {"part": 1, "t": 11.5, "near": False}]
        for events in (together, apart):
            last = events[-1]["t"]
            parts = [dict(label=label, multiple=1.0, counter=[0, 0], close=[[0, 0, 50 * n], 0, 0, 100]) for n, label in enumerate(labels)]
            info = dict(
                events=events, parts=parts, turn=np.eye(3), wide=[[0, 0, 25], 0, 0, 200], load_keys=[(0, 0), (last, 1)], wide_t=last + 2.7,
                card_t=last + 4.3, end=last + 8, verdict_lines=None, case="pull",
            )
            stage = film.Stage(info, {})
            art = SimpleNamespace(
                info=info, stage=stage, text=film.TEXT["en"], reading=lambda *_: "", shrunk=lambda *_: 40,
                number=lambda *_: None, bar=lambda *_: None,
            )
            art.captions = film.Art.make_captions(art)
            drawn, named = [], set()
            layer = SimpleNamespace(text=lambda xy, words, *_, **__: drawn.append((xy, words)))
            for frame in range(int(info["wide_t"] * film.FPS)):
                t = frame / film.FPS
                drawn.clear()
                film.Art.counters(art, layer, t)
                counters = [words for xy, words in drawn if xy == (film.W / 2, film.H - 266)]  # the close shot's
                self.assertLessEqual(len(counters), 1, f"{t:.2f} s")
                named.update(counters)
                for lines, opacity, _ in film.Art.headline(art, t):
                    words = " ".join(lines)
                    if opacity > 0.004 and any(label in words for label in labels):
                        for name in counters:
                            self.assertIn(name, words, f"{t:.2f} s")
                if events is together and events[0]["t"] - 0.15 < t < last + 1.5:  # a cut: never between the two shots
                    self.assertIn(round(float(stage.camera(t)[0][2]), 6), (0, 50), f"{t:.2f} s")
            self.assertEqual(named, set(labels))
            if events is together:  # headline and counter are both whole on either side of the cut
                [cut] = stage.cuts()
                for t, label in ((cut - 0.5 / film.FPS, "Bravo"), (cut + 0.5 / film.FPS, "Alpha")):
                    drawn.clear()
                    film.Art.counters(art, layer, t)
                    self.assertIn((film.W / 2, film.H - 266), [xy for xy, words in drawn if words == label], label)
                    [words] = [" ".join(lines) for lines, opacity, _ in film.Art.headline(art, t) if opacity > 0.99]
                    self.assertIn(label, words)


    def test_several_forces_are_counted_not_given_the_direction_of_their_sum(self):
        opposite = np.array([[-20.0, 0, 0], [20, 0, 0]])
        caption = show.named_force(opposite, np.eye(3), "en")
        self.assertIn("All 2 forces", caption)
        self.assertNotIn("sideways", caption)
        self.assertIn("downwards", show.named_force(np.array([[0.0, 0, -20]]), np.eye(3), "en"))

    def test_newtons_and_kilograms_are_named_for_one_force_only(self):
        sentence, label = show.stated_load(np.array([[0.0, 0, -20]]), "en")
        self.assertEqual((sentence, label), ("Mark on the bar: the stated 20 N (about 2.0 kg).", "stated 20 N"))
        for lang, once in (("en", "1 × the stated loads"), ("pl", "1 × zadane siły")):
            sentence, label = show.stated_load(np.array([[-20.0, 0, 0], [20, 0, 0]]), lang)
            self.assertIn(once, sentence)
            self.assertNotRegex(sentence + label, r"\b(N|kg)\b")

    def test_a_load_region_wholly_inside_has_its_arrow_on_a_face_and_no_label(self):
        mesh = box([0, 0, 0], [40, 20, 20])
        nodes = np.array([[x, y, z] for x in range(29, 34) for y in range(8, 13) for z in range(8, 13)], float)
        for force, push in (([0, 0, -50.0], True), ([0, 0, 50.0], False)):  # on top either way: in sight from above
            state = dict(nodes=nodes, loaded=[np.arange(len(nodes))], forces=np.array([force]))
            [(start, direction)] = show.arrows(mesh, state, 1.0, 40)
            np.testing.assert_allclose(start + (0.18 * 40 * direction if push else 0), [31, 10, 20], atol=1e-6)
            rig = film.load_rig(mesh, state, 1.0, 40, np.eye(3))
            self.assertEqual((rig["kind"], rig["items"][0]["push"]), ("arrows", push))
            np.testing.assert_allclose(rig["items"][0]["at"], [31, 10, 20], atol=1e-6)
        turn = np.diag([1.0, -1, -1])  # shown upside down: the same face as when the part itself is turned
        state = dict(nodes=nodes, loaded=[np.arange(len(nodes))], forces=np.array([[0, 0, -50.0]]))
        [(start, direction)] = show.arrows(mesh, state, 1.0, 40, turn.T @ [0, 0, 1])
        turned = trimesh.Trimesh(mesh.vertices @ turn.T, mesh.faces, process=False)
        [(shown, _)] = show.arrows(turned, {**state, "nodes": nodes @ turn.T, "forces": state["forces"] @ turn.T}, 1.0, 40)
        np.testing.assert_allclose(start @ turn.T, shown, atol=1e-6)
        self.assertFalse(show.point_at(None, dict(view=(25, 0)), mesh, np.empty((0, 3)), "held here", []))

    def test_each_of_two_opposite_loads_is_looked_for_on_its_own(self):
        mesh = box([0, 0, 0], [40, 20, 20])
        fine = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, 2.0)
        ends = [fine[0][:, 0] < 0.1, fine[0][:, 0] > 39.9]
        whole = dict(v=fine[0], f=fine[1], held=fine[0][:, 2] > 19.9, loads=ends)
        zones, hidden = show.check_zones(dict(view=(25, 30)), mesh, np.eye(3), whole, "en")
        self.assertEqual([words for _, words in zones], ["held here", "the force acts here"])
        self.assertEqual(float(zones[1][0][:, 0].min()), 40.0, "the label looks for the end in sight only")
        self.assertEqual(hidden, ["Where one of the forces acts, at the back: hidden here."])
        _, hidden = show.check_zones(dict(view=(25, 60)), mesh, np.eye(3), whole, "en", turns=True)
        self.assertEqual(hidden, ["Where one of the forces acts: hidden in the first view."], "a side only when certain")

    def test_a_load_buried_in_one_jaw_of_a_c_has_its_arrow_on_that_jaw(self):
        jaws = [box([0, 0, 0], [40, 20, 10]), box([0, 0, 0], [10, 20, 40]), box([0, 0, 30], [40, 20, 40])]
        mesh = trimesh.boolean.union(jaws, engine="manifold")
        nodes = np.array([[x, y, z] for x in range(29, 34) for y in range(8, 13) for z in range(4, 9)], float)
        for force, push in (([0, 0, -50.0], True), ([0, 0, 50.0], False)):
            state = dict(nodes=nodes, loaded=[np.arange(len(nodes))], forces=np.array([force]))
            [(start, direction)] = show.arrows(mesh, state, 1.0, 40)
            np.testing.assert_allclose(start + (0.18 * 40 * direction if push else 0), [31, 10, 10], atol=1e-6)
            rig = film.load_rig(mesh, state, 1.0, 40, np.eye(3))
            np.testing.assert_allclose(rig["items"][0]["at"], [31, 10, 10], atol=1e-6)

    @unittest.skipIf(pyvista is None, "needs pyvista")
    def test_an_arrow_is_drawn_at_the_length_it_was_placed_for_so_its_head_stays_outside(self):
        plotter = mock.MagicMock()
        plotter.screenshot.return_value = np.zeros((2, 2, 3), np.uint8)
        camera = dict(view=(0, 0), focal=np.zeros(3), scale=1.0, size=100.0)  # a wider scene than the part
        show.shoot(plotter, camera, [], loads=[(np.zeros(3), np.array([1.0, 0, 0]))], length=7.0)
        self.assertAlmostEqual(plotter.add_mesh.call_args.args[0].bounds[1], 7.0, places=4)

    def test_a_thick_load_region_stands_on_the_face_its_force_goes_through(self):
        def placed(height, low, high, down):
            mesh = box([0, -10, 0], [40, 10, height])
            nodes = np.array([[x, y, z] for x in range(34, 41) for y in range(-4, 5) for z in np.arange(low, high + 1)], float)
            state = dict(nodes=nodes, loaded=[np.arange(len(nodes))], forces=np.array([[0, 0, -20.0 if down else 20.0]]))
            [(start, direction)] = show.arrows(mesh, state, 1.0, 40)
            rig = film.load_rig(mesh, state, 1.0, 40, np.eye(3))
            tip = start + 0.18 * 40 * direction
            return rig, start, tip

        for height, low, high, down, face, push in (
            (5, 2, 5, True, 5, True),  # the middle of the region is nearer the underside's reach than the top
            (5, 0, 3, True, 0, False),  # its mirror: pulled off the underside
            (5, 1, 5, False, 5, False),  # a thick region that lifts the top face
            (5, 0, 5, True, 5, True),  # through the whole plate: from above
            (1.5, 1.5, 1.5, False, 1.5, False),  # thinner than the ray used to start behind the point
        ):
            with self.subTest(height=height, low=low, high=high, down=down):
                rig, start, tip = placed(height, low, high, down)
                self.assertAlmostEqual((tip if push else start)[2], face, places=5)
                at = rig["at"] if rig["kind"] == "weight" else rig["items"][0]["at"]
                self.assertAlmostEqual(at[2], face, places=5)
                self.assertEqual(rig["push"] if rig["kind"] == "weight" else rig["items"][0]["push"], push)
        self.assertEqual(placed(5, 2, 5, True)[0]["kind"], "weight")

    def test_a_large_thick_region_is_read_from_all_its_layers(self):
        mesh = box([0, -30, 0], [60, 30, 5])
        for low in (0, 2):  # in grid order, the height varying fastest: every second node is every second layer
            nodes = np.array([[x, y, z] for x in range(15, 45) for y in range(-15, 15) for z in range(low, 6)], float)
            at, push, buried = show.load_point(mesh, nodes, np.array([0, 0, -1.0]), 1.0)
            self.assertEqual((push, buried), (True, False))
            self.assertAlmostEqual(at[2], 5, places=5)

    def test_a_thick_load_region_around_a_hole_stands_on_the_part_not_in_the_hole(self):
        hole = trimesh.creation.cylinder(radius=3, height=20, sections=64)
        hole.apply_translation([37, 0, 0])
        for height, top in ((5, 5), (3, 3)):  # the thinner plate has the middle of the region one voxel down
            mesh = trimesh.boolean.difference([box([0, -10, 0], [40, 10, height]), hole], engine="manifold")
            nodes = np.array([[x, y, z] for x in range(31, 41) for y in range(-6, 7) for z in range(1, top + 1) if 3 <= np.hypot(x - 37, y) <= 6], float)
            at, push, buried = show.load_point(mesh, nodes, np.array([0, 0, -1.0]), 1.0)
            self.assertEqual((push, buried), (True, False))
            self.assertAlmostEqual(at[2], height, places=5)
            self.assertGreaterEqual(np.hypot(at[0] - 37, at[1]), 2.9)

    def test_a_weight_on_one_part_and_arrows_on_the_other_are_both_named(self):
        parts = [dict(rig=dict(kind=kind), split=True) for kind in ("weight", "arrows")]
        stage = SimpleNamespace(camera=lambda t: None, arrays={f"held_{n}_0": np.array([False]) for n in (0, 1)})
        art = SimpleNamespace(
            info=dict(events=[dict(t=5.8)], wide_t=8.0, card_t=10.0, parts=parts), stage=stage, text=film.TEXT["en"], mask=lambda t: None,
            anchor=lambda kind, n, t, pose=None: np.array([100.0 + 100 * n, 500.0]), counter_box=lambda n: (0, 0, 1, 1),
            place=lambda mask, at, words, weight, taken: ((at[0], 600, at[0] + 50, 650), [words]),
        )
        named = [(lines, target) for _, _, lines, _, target, _ in film.Art.make_labels(art)]
        self.assertEqual(named, [([film.TEXT["en"]["weight"]], ("load", 0)), ([film.TEXT["en"]["arrow"]], ("load", 1))])

    def test_one_scored_voxel_is_enough_to_smooth(self):
        part = dict(v=np.array([[0.0, 0, 0], [3, 0, 0]]), value=np.array([1.0, np.nan]))
        state = dict(centres=np.array([[1.0, 0, 0], [2, 0, 0]]), value=np.array([0.0, 0.7]))
        np.testing.assert_allclose(film.smoothed(part, state, 1.0), [0.7, np.nan])


class Parting(unittest.TestCase):
    """An upright on a base, held at the bottom of the base and loaded at the top of the upright."""

    mesh = trimesh.boolean.union([box([0, 0, 0], [30, 10, 4]), box([0, 0, 0], [4, 10, 30])], engine="manifold")

    def part(self, *forces, kind="corner", load_at=30.0):
        nodes = np.array([[x, y, z] for x in (0.0, 30.0) for y in (0.0, 10.0) for z in (0.0,)] + [[0.0, 0, load_at], [4.0, 10, load_at]])
        state = dict(nodes=nodes, held=np.arange(4), loaded=[np.array([4, 5]) for _ in forces], forces=np.array(forces, float))
        return show.parting(self.mesh, state, kind, [2.0, 5.0, 4.5], 0.5)

    def test_a_layer_pull_with_a_sideways_load_parts_at_the_spot(self):
        held, loaded, z, direction = self.part([-10, 0, 0])
        self.assertLess(held.centroid[2], z)
        self.assertGreater(loaded.centroid[2], z)
        np.testing.assert_allclose(direction, [-1, 0, 0])
        self.assertAlmostEqual(held.volume + loaded.volume, self.mesh.volume, delta=0.01)

    def test_no_parting_without_a_layer_pull_or_into_the_held_half_or_without_a_net_force(self):
        self.assertIsNone(self.part([-10, 0, 0], kind="bulk"))
        self.assertIsNone(self.part([-10, 0, 0], kind="shear"))
        self.assertIsNone(self.part([0, 0, -10]))
        self.assertIsNone(self.part([10, 0, 0], [-10, 0, 0]))
        self.assertIsNone(self.part([-10, 0, 0], load_at=2.0), "clamp and load on one side of the cut")


if __name__ == "__main__":
    unittest.main(verbosity=2)
