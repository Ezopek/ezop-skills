# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d", "pyvista", "pillow", "imageio-ffmpeg"]
# ///
"""print_strength_show.py and the compare.npz it draws from, on geometry generated here. Skips without the packages.

Run for real: uv run tests/test_print_strength_show.py
"""
import sys
import tempfile
import unittest
from pathlib import Path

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
            code, output = compare(Path(temporary), {}, {**CASE, "solid": True})
            self.assertEqual(code, 0, output)
            meta, arrays = show.load_run(Path(temporary) / "out")
        self.assertEqual(len(meta["files"]), 1)
        self.assertNotIn("density_0", arrays)

    def test_folders_of_other_files_are_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            code, output = compare(Path(temporary), {"rib": bracket(prism([(3.5, 3.5), (16, 3.5), (3.5, 16)], 4, 8))}, {**CASE, "solid": True})
            self.assertEqual(code, 0, output)
            with self.assertRaisesRegex(show.ps.Refused, "other part files"):
                show.picture([self.out, Path(temporary) / "out"])

    @unittest.skipIf(pyvista is None, "needs pyvista, pillow and imageio-ffmpeg")
    def test_a_picture_and_two_film_frames_render(self):
        path = show.picture([self.out], self.folder / "picture.png", grams=[4, 4.2], minutes=[20, 75], lang="pl")
        self.assertGreater(path.stat().st_size, 20_000)
        frame = show.scene(show.plan_film(self.out, lang="pl"))
        first, last = np.array(frame(0)), np.array(frame(show.SECONDS - 1))
        self.assertEqual(first.shape, last.shape)
        self.assertEqual((first.shape[0] % 2, first.shape[1] % 2), (0, 0))
        self.assertGreater((first != last).any(-1).sum(), 1000)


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
