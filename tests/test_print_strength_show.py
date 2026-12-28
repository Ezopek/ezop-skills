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
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_print_strength import BRACKET_CASE, box, bracket, compare, np, prism, trimesh  # skips as that module does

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

    def test_the_caption_names_a_weaker_other_state(self):
        plan = show.plan_film(self.out)
        self.assertIn("weaker in another load state", " ".join(plan["captions"]))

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
        self.assertEqual(show.reading({"X_MPa": 60}, two, 1.7, "en"), "1.7 × the stated load")
        self.assertIsNone(show.reading({"X_MPa": None}, one, 1.7, "en"))
        self.assertEqual([show.tier({"X_MPa": x}, c) for x, c in ((60, one), (60, two), (None, one))], [1, 2, 3])
        case = {"files": [{"D": 8.0}, {"D": 4.0}]}
        self.assertEqual(show.strength_of({"X_MPa": None}, case), 8.0)  # without X and Z: scaled to the original's break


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
