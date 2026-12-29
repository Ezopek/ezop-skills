# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "trimesh", "shapely", "pyamg", "matplotlib", "networkx", "rtree", "lxml", "manifold3d"]
# ///
"""print_strength.py on geometry generated here. Needs packages the standard-library suite lacks, so it skips there.

Run for real: uv run tests/test_print_strength.py
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cad-modeling-and-reverse-engineering" / "scripts"))
try:
    import print_strength as ps  # first: it caps the BLAS threads before numpy loads
    import numpy as np
    import trimesh
    import manifold3d, matplotlib, networkx, rtree  # noqa: F401,E401
except ImportError as exc:
    raise unittest.SkipTest(f"print_strength not tested ({exc}); run: uv run tests/test_print_strength.py")

FLAT, ALONG_X, ALONG_Y = np.eye(3)[2], np.eye(3)[0], np.eye(3)[1]


def quiet(*_):
    pass


def box(low, high):
    mesh = trimesh.creation.box(np.subtract(high, low))
    mesh.apply_translation(np.add(low, high) / 2)
    return mesh


def cantilever():
    return box([0, 0, 0], [40, 6, 4])


def plate():
    return box([0, -10, 0], [40, 10, 3])


def l_bracket():
    return trimesh.boolean.union([box([0, 0, 0], [30, 20, 4]), box([0, 0, 0], [4, 20, 30])], engine="manifold")


def flanged_hub():
    """Tube r 8..10, flange out to r 20, 2 mm thick, sharp inside corner between them."""
    return trimesh.creation.revolve(np.array([[8, 0], [20, 0], [20, 2], [10, 2], [10, 10], [8, 10], [8, 0]], float), sections=96)


def spec(fixed, loads, around=False, material=None, wall=2.0):
    case = {"name": "load", "loads": loads}
    if around:
        case["around"] = {"axis": [0, 0, 1]}
    return {"wall_mm": wall, "material": ps.read_material(material or {}), "fixed": fixed, "cases": [case]}


def load(region, direction, force=20.0, kind="fixed"):
    return {"region": region, "force_N": force, "direction": direction, "set": kind}


def bore(radius=8.0):
    return [{"cylinder": {"axis": [0, 0, 1], "r": [0, radius], "along": [3, 10]}}]


RIM = {"box": [[17, -4, 0], [21, 4, 0]]}


def solve(mesh, case, h):
    solution = ps.Solution(mesh, case, h, quiet)
    return solution, ps.Scorer(solution)


class Beam(unittest.TestCase):
    def test_1_cantilever_matches_beam_theory(self):
        case = spec([{"box": [[0, 0, 0], [0, 6, 4]]}], [load({"box": [[40, 0, 0], [40, 6, 4]]}, [0, 0, -1], 10.0)])
        for h in (1.0, 0.5):
            solution = ps.Solution(cantilever(), case, h, quiet)
            nodes, u = solution.model.nodes, solution.arrays["u_0_0_0"] * 10
            deflection = -u[nodes[:, 0] > 40 - 1e-6, 2].mean()
            _, _, scored, corners = next(solution.states())
            centres = solution.centres[scored]
            top = (np.abs(centres[:, 0] - 20) <= h / 2 + 1e-9) & (centres[:, 2] > 4 - h)
            stress = corners[top][:, [4, 5, 6, 7], 0].mean()  # the four corners on the top face
            theory_deflection = 10 * 40**3 / (3 * 3000 * 6 * 4**3 / 12)
            theory_stress = 6 * 10 * 20 / (6 * 4**2)
            print(f"\n  h={h}: deflection {deflection:.4f} mm (theory {theory_deflection:.4f}), stress {stress:.3f} MPa (theory {theory_stress})")
            self.assertAlmostEqual(deflection / theory_deflection, 1, delta=0.05)
            self.assertAlmostEqual(stress / theory_stress, 1, delta=0.05)


class Hub(unittest.TestCase):
    def test_2_score_is_steady_between_h_and_half_h_while_the_raw_peak_is_not(self):
        case = spec(bore(), [load(RIM, [0, 0, -1])])
        results = {}
        for h in (1.0, 0.5):
            solution, score = solve(flanged_hub(), case, h)
            scored = solution.blocks[0][3]
            raw = ps.tensor(solution.arrays["s_0_0_0"][scored] * 20)
            poses = {"flat": FLAT, "x": ALONG_X, "y": ALONG_Y, "45": np.array([0.7071, 0, 0.7071])}
            raw_peak = float(np.hypot(*ps.demand(raw, np.array([FLAT], np.float32).T, 0.5)[:2]).max())
            layer_peak = float(ps.voxel_demand(solution, FLAT)["layer"].max())  # the flat score is in-layer tension
            results[h] = ({name: score(n) for name, n in poses.items()}, raw_peak, layer_peak)
        (coarse, raw_coarse, layer_coarse), (fine, raw_fine, layer_fine) = results[1.0], results[0.5]
        print(f"\n  linearised layer pull at the corner (flat): {layer_coarse:.2f} -> {layer_fine:.2f} ({layer_fine / layer_coarse - 1:+.1%})", end="")
        self.assertLess(abs(layer_fine / layer_coarse - 1), 0.15, "layer pull, flat")
        for name in coarse:
            print(f"\n  D({name}): {coarse[name]:.2f} -> {fine[name]:.2f} ({fine[name] / coarse[name] - 1:+.1%})", end="")
        print(f"\n  raw peak (flat): {raw_coarse:.2f} -> {raw_fine:.2f} ({raw_fine / raw_coarse - 1:+.1%})")
        for name in coarse:
            self.assertLess(abs(fine[name] / coarse[name] - 1), 0.15, name)
        self.assertGreater(abs(raw_fine / raw_coarse - 1), 0.30)

    def test_3_around_load_ranks_standing_poses_equal_and_below_flat(self):
        standing = [np.array([np.cos(a), np.sin(a), 0]) for a in np.radians([0, 15, 45, 90, 200])]
        values = {}
        for radius in (8.0, 8.5):  # the second clamp holds one voxel ring more
            solution, score = solve(flanged_hub(), spec(bore(radius), [load(RIM, [0, 0, -1])], around=True), 0.5)
            self.assertEqual(len(solution.blocks), 1, "the hub is 12-fold symmetric: one load position")
            values[radius] = [score(n) for n in [FLAT, *standing]]
        flat, *sides = values[8.0]
        print(f"\n  flat {flat:.2f}, standing {[round(v, 2) for v in sides]}, wider clamp {values[8.5][0]:.2f}, {values[8.5][1]:.2f}")
        self.assertLess(max(sides) / min(sides), ps.EQUAL)
        self.assertGreater(min(sides), flat * ps.EQUAL)
        for before, after in zip(values[8.0], values[8.5]):
            self.assertAlmostEqual(after / before, 1, delta=0.02)

    def test_two_around_cases_about_different_axes_keep_their_own_turns(self):
        cube, clamp = box([-8, -8, -8], [8, 8, 8]), [{"box": [[-2, -2, -2], [2, 2, 2]]}]

        def around(axis, face, direction, force):
            return {"name": str(axis), "around": {"axis": axis}, "loads": [load({"box": face}, direction, force)]}

        cases = [
            around([0, 0, 1], [[8, -4, -4], [8, 4, 4]], [0, 0, -1], 10.0),
            around([1, 0, 0], [[-4, 8, -4], [4, 8, 4]], [-1, 0, 0], 40.0),
        ]
        scores = []
        for chosen in (cases, cases[:1], cases[1:]):
            solution, score = solve(cube, {**spec(clamp, []), "cases": chosen}, 2.0)
            self.assertEqual({len(turns) for _, turns, _, _ in solution.blocks}, {4})
            scores.append(score)
        both, first, second = scores
        for n in ([0, 0, 1], [1, 0, 0], [0, 1, 0], [0.5, 0.3, 0.81]):
            n = np.array(n, float) / np.linalg.norm(n)
            self.assertAlmostEqual(both(n) / max(first(n), second(n)), 1, delta=1e-4, msg=str(n))

    def test_around_on_a_4_fold_part_equals_every_load_position_solved_one_by_one(self):
        mesh = trimesh.boolean.union([box([-20, -20, 0], [20, 20, 2]), flanged_hub()], engine="manifold")
        clamp = bore()

        def disc(angle):
            return {"cylinder": {"axis": [0, 0, 1], "center": [16 * np.cos(angle), 16 * np.sin(angle), 0], "r": [0, 3], "along": [0, 0]}}

        def direction(angle):  # sideways and down, so that a turn in the wrong sense shows
            return [-np.sin(angle), np.cos(angle), -1]

        short, short_score = solve(mesh, spec(clamp, [load(disc(0), direction(0))], around=True), 1.0)
        self.assertEqual(len(short.blocks), 3)
        explicit = spec(clamp, [])
        explicit["cases"] = [{"name": str(i), "loads": [load(disc(a), direction(a))]} for i, a in enumerate(np.radians(np.arange(12) * 30))]
        _, long_score = solve(mesh, explicit, 1.0)
        for n in ([0, 0, 1], [1, 0, 0], [0.5, 0.3, 0.81], [-0.4, 0.8, 0.45]):
            n = np.array(n, float) / np.linalg.norm(n)
            self.assertAlmostEqual(short_score(n) / long_score(n), 1, delta=0.03, msg=str(n))


def stresses(corners, k, turns=(np.eye(3),)):
    """A solution holding only these corner stresses (p, 8, Voigt 6): what scoring reads, no solve."""
    scored = np.ones(len(corners), bool)
    return SimpleNamespace(
        spec={"material": {"k": k}},
        model=SimpleNamespace(el=np.zeros((len(corners), 3))),
        states=lambda: iter([(0, list(turns), scored, corners.astype(np.float32))]),
    )


class Rule(unittest.TestCase):
    def test_tilted_coupons_come_out_close_to_the_published_ones(self):
        # CNC Kitchen PLA, MPa by angle from lying flat; X 63 and Z 31 are the two inputs
        published = {0: 63, 30: 44, 45: 40, 60: 36, 90: 31}
        for degrees, measured in published.items():
            a = np.array([np.cos(np.radians(degrees)), 0, np.sin(np.radians(degrees))])  # the pull in the print frame
            voigt = [a[0] ** 2, a[1] ** 2, a[2] ** 2, a[0] * a[1], a[1] * a[2], a[0] * a[2]]
            strength = 63 / ps.Scorer(stresses(np.tile(voigt, (1, 8, 1)), 31 / 63))(ps.UP)
            print(f"\n  {degrees} deg: {strength:.1f} MPa (published {measured})", end="")
            self.assertAlmostEqual(strength / measured, 1, delta=0.001 if degrees in (0, 90) else 0.15, msg=f"{degrees} deg")

    def test_pruned_and_unpruned_scores_agree_and_voxels_use_the_same_rule(self):
        random = np.random.default_rng(1)
        corners = random.normal(size=(3000, 8, 6)) * random.lognormal(0, 1, size=(3000, 1, 1))
        directions = ps.sphere(20)
        turns = [ps.turn(angle, {"axis": [1, 2, 3]})[:3, :3] for angle in (0, 90, 200)]
        for k in (0.3, 0.5, 1.2):
            solution = stresses(corners, k, turns)
            scorer = ps.Scorer(solution)
            self.assertLess(len(scorer.groups[0][2]), corners.size // 6, "nothing was pruned")
            t = ps.tensor(corners.astype(np.float32).reshape(-1, 6))
            floor = float(np.linalg.eigvalsh(t)[:, -1].max())
            for n in directions:
                turned = np.array([r.T @ n for r in turns], np.float32).T
                everything = max(floor, float(ps.demand(t, turned, k)[3].max()))
                self.assertAlmostEqual(scorer(n) / everything, 1, delta=1e-5)
            self.assertAlmostEqual(ps.voxel_demand(solution, directions[3])["value"].max() / scorer(directions[3]), 1, delta=1e-5)


class Structure(unittest.TestCase):
    def test_graded_infill_runs_from_the_surface_to_the_deepest_point(self):
        grid = np.ones((41, 41, 41), bool)
        density = ps.fem.infill_density(grid, 0.5, 0.2, 0.08)
        self.assertAlmostEqual(density[0, 20, 20], 0.2 - 0.12 * 0.5 / 20.5, delta=1e-9)  # half a voxel deep
        self.assertAlmostEqual(density[20, 20, 20], 0.08, delta=1e-9)
        self.assertAlmostEqual(density.mean(), 0.2 - 0.12 / 4, delta=0.004)  # mean depth of a cube is a quarter
        self.assertTrue((ps.fem.infill_density(grid, 0.5, 0.15, 0.15) == 0.15).all())
        self.assertEqual(ps.read_print({"print": {"infill": 0.4}})["infill_interior"], 0.4)
        self.assertEqual(ps.read_print({})["infill_interior"], 0.08)

    def test_walls_and_skins_take_their_share_of_a_box_at_any_voxel_size(self):
        expected = 10 * 10 * 4 - (10 - 2 * 1.0) ** 2 * (4 - 2 * 0.8)  # all but the infill core
        for h in (0.4, 0.5):
            grid, _ = ps.fem.voxelise(box([0, 0, 0], [10, 10, 4]), h)
            share = ps.fem.wall_share(grid, h, 1.0, 0.8, 0.8)
            print(f"\n  h={h}: {share.sum() * h**3:.1f} mm3 printed solid, expected {expected:.1f}")
            self.assertAlmostEqual(share.sum() * h**3 / expected, 1, delta=0.03)

    def test_the_check_is_sized_on_the_turned_part_before_allocating(self):
        plate_ = box([0, 0, 0], [130, 130, 1])
        case, one = {**spec([], [load(RIM, [0, 0, -1])]), "print": ps.PRINT}, [[(0, np.eye(4))]]
        tilted = [{"rotation": trimesh.transformations.rotation_matrix(np.pi / 4, [1, 0, 0])}]
        flat = [{"rotation": np.eye(4)}]
        with mock.patch.object(ps.fem, "voxelise", side_effect=AssertionError("allocated")):
            self.assertEqual(ps.structure_h([(plate_, flat[0]["rotation"])], case, one, 0.5), (0.4, ""))
            h, warning = ps.structure_h([(plate_, tilted[0]["rotation"])], case, one, 0.5)  # 17 million cells at 0.4 once tilted
            self.assertEqual(h, 0.5)
            self.assertIn("skins not resolved", warning)
            h, warning = ps.structure_h([(plate_, tilted[0]["rotation"])], case, one, 0.4)
            self.assertIsNone(h)
            self.assertIn("not checked", warning)

    def test_ranking_of_two_variants_does_not_depend_on_the_infill_law(self):
        gusset = trimesh.PointCloud([[x, y, z] for y in (0, 20) for x, z in ((3.5, 3.5), (12, 3.5), (3.5, 12))]).convex_hull
        variants = {"plain": l_bracket(), "gusset": trimesh.boolean.union([l_bracket(), gusset], engine="manifold")}
        case = spec(L_CASE["fixed"], L_CASE["cases"][0]["loads"], wall=4)
        case["cases"][0]["loads"][0].setdefault("set", "fixed")
        values = {}
        for exponent in (1, 2):
            structure = {**ps.PRINT, "infill_exponent": exponent}
            for name, mesh in variants.items():
                solution = ps.Solution(mesh, case, 0.5, quiet, structure=structure)
                self.assertGreater(solution.core_share, 0.1, "the arms must hold some infill")
                values[name, exponent] = ps.Scorer(solution)(ps.UP)
            print(f"\n  exponent {exponent}: plain {values['plain', exponent]:.2f}, gusset {values['gusset', exponent]:.2f}")
            self.assertLess(values["gusset", exponent] * 1.15, values["plain", exponent])


def run(command, mesh, case, folder, *extra):
    part, load_case = folder / "part.stl", folder / "load.json"
    mesh.export(part)
    load_case.write_text(json.dumps(case))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ps.main([command, str(part), str(load_case), "-o", str(folder / "out"), *extra])
    return code, out.getvalue() + err.getvalue()


PLATE_CASE = {
    "use": "a shelf bracket",
    "wall_mm": 3,
    "fixed": [{"box": [[0, -10, 0], [6, 10, 3]]}],
    "cases": [{"name": "push down at the tip", "loads": [{"region": {"box": [[40, -10, 0], [40, 10, 3]]}, "force_N": 10, "direction": [0, 0, -1]}]}],
}
L_CASE = {
    "wall_mm": 4,
    "material": {"type": "PETG"},
    "fixed": [{"box": [[10, 0, 0], [30, 20, 0]]}],
    "cases": [{"name": "push the upright", "loads": [{"region": {"box": [[0, 0, 30], [4, 20, 30]]}, "force_N": 20, "direction": [-1, 0, 0]}]}],
}


class Poses(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_4_a_plate_already_in_its_best_pose_is_kept(self):
        code, output = run("analyse", plate(), PLATE_CASE, self.folder)
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "report.md").read_text()
        self.assertIn("Keep the pose you have", report)
        self.assertIn("No breaking load is given", report)
        self.assertIn("Times weaker, with walls and infill", report)
        self.assertIn("Modelled as: 3 walls", report)
        self.assertIn("graded from 20% at the surface to 8% at the deepest point", report)
        self.assertIn("best other resting pose, for comparison", report)
        self.assertIn("never named as the weak spot", report)
        self.assertNotIn("Holds about", report)
        for name in ("part-keep-as-is.stl", "weak-spots.png", "result.npz"):
            self.assertTrue((self.folder / "out" / name).is_file(), name)

    def test_4_own_x_and_z_add_the_load_estimate(self):
        code, output = run("analyse", plate(), {**PLATE_CASE, "material": {"X_MPa": 55, "Z_MPa": 30}, "solid": True}, self.folder)
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "report.md").read_text()
        self.assertIn("Holds about (times the stated load, estimate)", report)
        self.assertIn("Modelled as: solid plastic", report)
        self.assertNotIn("walls and infill", report)

    def test_the_load_estimate_is_a_multiple_when_cases_differ_in_force(self):
        def push(name, force, x):
            region = {"box": [[x, -10, 0], [x, 10, 3]]}
            return {"name": name, "loads": [{"region": region, "force_N": force, "direction": [0, 0, -1]}]}

        cases = [push("hard near the clamp", 100, 14), push("light at the tip", 10, 40)]
        case = {**PLATE_CASE, "cases": cases, "material": {"X_MPa": 55, "Z_MPa": 30}, "solid": True}
        part = self.folder / "part.stl"
        plate().export(part)
        (self.folder / "load.json").write_text(json.dumps(case))
        result = ps.analyse(part, self.folder / "load.json", self.folder / "out", log=quiet)
        report = (self.folder / "out" / "report.md").read_text()
        label, pose = result["offered"][0]
        row = next(line for line in report.splitlines() if line.startswith(f"| {label} |")).split("|")
        self.assertEqual(row[4].strip(), f"{55 / pose['D']:.1f}")  # not multiplied by the other case's force
        self.assertIn(f"about {55 / result['spots'][label][0]['demand']:.1f} times this load", report)

    def test_the_state_budget_coarsens_the_structure_check_instead_of_refusing(self):
        case = json.loads(json.dumps(PLATE_CASE))
        case["cases"][0]["loads"][0] = {"region": case["cases"][0]["loads"][0]["region"], "force_N": 10, "set": "any"}
        with mock.patch.object(ps, "MAX_STATE_ELEMENTS", 500_000):  # 26 states x 37,500 elements at 0.4 mm
            code, output = run("analyse", plate(), case, self.folder)
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "report.md").read_text()
        self.assertIn("skins not resolved", report)
        self.assertIn("load states x elements, limit 500,000", report)
        self.assertIn("may be wrong too", report)
        self.assertNotIn("grid cells", report)

    def test_a_pose_no_clearly_stronger_than_the_files_does_not_cost_support(self):
        def pose(n, kind, d, support):
            rotation = trimesh.geometry.align_vectors(n, [0, 0, 1])
            return dict(n=np.array(n, float), kind=kind, D=d, support=support, contact=100.0, height=10.0, rotation=rotation)

        own = pose([0, 0, 1], "file", 1.2, 5.0)
        pool = [own, pose([1, 0, 0], "face", 1.0, 100.0), pose([0, 1, 0], "face", 1.1, 30.0)]
        part = self.folder / "part.stl"
        plate().export(part)
        (self.folder / "load.json").write_text(json.dumps({**PLATE_CASE, "solid": True}))
        with mock.patch.object(ps, "candidates", return_value=(own, pool)):
            verdict = ps.analyse(part, self.folder / "load.json", self.folder / "out", log=quiet)["verdict"]
        self.assertTrue(verdict.startswith("Keep the pose you have"), verdict)
        self.assertIn("about 1.2 times, with about 100 cm3 of support (file pose: 5)", verdict)  # the bands stack

    def test_resting_poses_tied_in_the_screen_are_all_checked_with_walls_and_infill(self):
        def pose(n, d, support, kind="face"):
            rotation = trimesh.geometry.align_vectors(n, [0, 0, 1])
            return dict(n=np.array(n, float), kind=kind, D=d, support=support, contact=100.0, height=10.0, rotation=rotation)

        own = pose([0, 0, 1], 2.0, 0.0, "file")
        back, side = pose([1, 0, 0], 1.00, 0.0), pose([0, 1, 0], 1.01, 1.0)  # a tie: the screen passes the side over
        mirrors = [pose([-1, 0, 0], 1.02, 1.0), pose([0, -1, 0], 1.03, 1.0), pose([0, 0, -1], 1.04, 1.0)]
        diagonal = pose([1, 1, 0], 1.005, 1.0)  # turned, its voxel grid has more than twice the cells
        part = self.folder / "part.stl"
        plate().export(part)
        (self.folder / "load.json").write_text(json.dumps(PLATE_CASE))
        real = ps.check_structure

        def walls_favour_the_side(mesh, spec, poses, chosen, h, log):
            checked = real(mesh, spec, poses, chosen, 1.0, log)  # coarse: only the figures set here matter
            for value, _ in checked.values():
                value["D"] = 0.8 if np.array_equal(value["n"], side["n"]) else value["solid_D"]
            return checked

        for name, pool, limit, solved, left_out in (
            ("cap", [own, mirrors[2], side, back, *mirrors[:2]], ps.MAX_CELLS, [back, own, side, *mirrors[:2]], 1),
            ("budget", [own, back, diagonal, side], 60_000, [back, own, side], 1),
        ):
            with self.subTest(name), mock.patch.object(ps, "candidates", return_value=(own, pool)), \
                    mock.patch.object(ps, "check_structure", side_effect=walls_favour_the_side) as check, \
                    mock.patch.object(ps, "MAX_CELLS", limit):
                result = ps.analyse(part, self.folder / "load.json", self.folder / name, log=quiet)
                self.assertEqual([p["n"].tolist() for p in check.call_args.args[2]], [p["n"].tolist() for p in solved])
                self.assertIn("Print it resting on a face (source [0.00, 1.00, 0.00] points up)", result["verdict"])
                height = trimesh.load_mesh(self.folder / name / "part-strongest.stl").extents[2]
                self.assertAlmostEqual(height, 20, places=4)  # the plate stands on its side
                self.assertIn(f"{left_out} more resting pose(s)", (self.folder / name / "report.md").read_text())

    def test_the_rival_row_follows_the_figures_with_walls_and_infill(self):
        def pose(n, d, support, kind="face"):
            rotation = trimesh.geometry.align_vectors(n, [0, 0, 1])
            return dict(n=np.array(n, float), kind=kind, D=d, support=support, contact=100.0, height=10.0, rotation=rotation)

        own = pose([0, 0, 1], 1.10, 5.0, "file")
        screen_rival, tied = pose([1, 0, 0], 1.00, 30.0), pose([0, 1, 0], 1.05, 100.0)
        part = self.folder / "part.stl"
        plate().export(part)
        (self.folder / "load.json").write_text(json.dumps(PLATE_CASE))
        real = ps.check_structure

        def walls_favour_the_tied_pose(mesh, spec, poses, chosen, h, log):
            checked = real(mesh, spec, poses, chosen, 1.0, log)
            for value, _ in checked.values():
                value["D"] = 0.90 if np.array_equal(value["n"], tied["n"]) else value["solid_D"]
            return checked

        with mock.patch.object(ps, "candidates", return_value=(own, [own, screen_rival, tied])), \
                mock.patch.object(ps, "check_structure", side_effect=walls_favour_the_tied_pose):
            result = ps.analyse(part, self.folder / "load.json", self.folder / "out", log=quiet)
        self.assertIn("if the support is worth it: resting on a face (source [0.00, 1.00, 0.00]", result["verdict"])
        rival = dict(result["rows"])["best other resting pose, for comparison"]
        self.assertEqual(rival["n"].tolist(), [0, 1, 0])

    def test_the_report_names_the_symmetry_and_a_refused_screen_names_a_larger_h(self):
        case = json.loads(json.dumps(PLATE_CASE))
        case["solid"] = True
        case["cases"][0]["around"] = {"axis": [1, 0, 0]}
        code, output = run("analyse", plate(), case, self.folder)
        self.assertEqual(code, 0, output)
        self.assertIn("-fold symmetry used; a turn counts when at most 0.5% of sampled", (self.folder / "out" / "report.md").read_text())
        case["cases"][0]["loads"][0] = {"region": case["cases"][0]["loads"][0]["region"], "force_N": 10, "set": "any"}
        with mock.patch.object(ps, "MAX_STATE_ELEMENTS", 50_000):
            code, output = run("analyse", plate(), case, self.folder)
        self.assertEqual(code, 2, output)
        larger = output.split("or --h ")[1].split()[0]
        with mock.patch.object(ps, "MAX_STATE_ELEMENTS", 50_000):
            code, output = run("analyse", plate(), case, self.folder, "--h", larger)
        self.assertNotIn("over budget", output)

    def read(self, **case):
        path = self.folder / "load.json"
        path.write_text(json.dumps({**PLATE_CASE, **case}))
        return ps.read_case(path)["material"]

    def test_thicker_layers_weaken_the_default_between_layers(self):
        at = {mm: self.read(print={"layer_mm": mm})["k"] for mm in (0.1, 0.2, 0.25, 0.3, 0.4, 0.5)}
        self.assertEqual((at[0.1], at[0.2]), (0.5, 0.5))
        self.assertAlmostEqual(at[0.3], 0.5 * 18.9 / 29.1)
        self.assertAlmostEqual(at[0.25], (at[0.2] + at[0.3]) / 2)
        self.assertEqual(at[0.5], at[0.4])
        self.assertIn("outside the measured", self.read(print={"layer_mm": 0.5})["why"])
        self.assertNotIn("outside", self.read(print={"layer_mm": 0.4})["why"])
        self.assertEqual(self.read(solid=True, print={"layer_mm": 0.3})["k"], at[0.3])
        code, output = run("analyse", plate(), {**PLATE_CASE, "solid": True, "print": {"layer_mm": 0.3}}, self.folder)
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "report.md").read_text()
        self.assertIn("= 0.32 (PLA default 0.50 x 0.65 for 0.3 mm layers", report)
        self.assertIn("Load time is not modelled", report)

    def test_own_x_and_z_are_not_scaled_by_layer_height(self):
        own = {"type": "PLA", "X_MPa": 55, "Z_MPa": 30}
        self.assertEqual(self.read(material=own, print={"layer_mm": 0.3})["k"], 30 / 55)

    def test_fewest_supports_is_offered_only_when_it_saves_support(self):
        def pose(d, support):
            return dict(n=np.array([1.0, 0, 0]), kind="face", D=d, support=support)

        own = dict(pose(3.0, 20.0), kind="file")
        for twin, labels in ((pose(1.000001, 1.999999), []), (pose(1.01, 1.6), []), (pose(1.3, 1.0), ["fewest supports"])):
            offered = ps.select(own, [own, pose(1.0, 2.0), twin])[1]
            self.assertEqual([label for label, _ in offered], ["strongest", *labels], (twin["D"], twin["support"]))

    def test_a_painted_3mf_is_refused(self):
        plain = self.folder / "plain.3mf"
        trimesh.Scene(plate()).export(plain)
        for attribute in (b"paint_color", b"slic3rpe:mmu_segmentation"):
            painted = self.folder / "painted.3mf"
            with zipfile.ZipFile(plain) as source, zipfile.ZipFile(painted, "w") as target:
                for item in source.infolist():
                    data = source.read(item)
                    if item.filename.endswith(".model"):
                        data = data.replace(b"<model ", b'<model xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06" ', 1)
                        data = data.replace(b"<triangle ", b"<triangle " + attribute + b'="4" ', 1)
                    target.writestr(item, data)
            with self.assertRaisesRegex(ps.Refused, "painted 3MF", msg=attribute):
                ps.read_mesh(painted)

    def test_4_and_6_l_bracket_lies_on_its_side_and_the_stl_is_turned_that_way(self):
        part = self.folder / "part.stl"
        l_bracket().export(part)
        (self.folder / "load.json").write_text(json.dumps(L_CASE))
        result = ps.analyse(part, self.folder / "load.json", self.folder / "out", log=quiet)
        label, best = result["offered"][0]
        upright = dict(result["rows"])["file pose, for comparison"]
        print(f"\n  solid screen: upright {upright['solid_D']:.2f}, best {best['solid_D']:.2f}; "
              f"walls and infill: {upright['D']:.2f}, {best['D']:.2f}; up {np.round(best['n'], 2)}")
        self.assertFalse(result["keep"])
        self.assertGreater(upright["solid_D"] / best["solid_D"], 1.25)
        self.assertGreater(upright["D"] / best["D"], 1.25)
        self.assertGreater(abs(best["n"][1]), 0.99, "lying on a side face")
        self.assertIn("layer pull", " ".join(ps.KINDS[s["kind"]] for s in result["spots"]["file pose, for comparison"]))

        for name, direction in ((label, best["n"]), ("x", ALONG_X)):
            path = self.folder / f"turned-{name}.stl"
            ps.export_stl(l_bracket(), ps.Supports(l_bracket(), 270).rotation(direction), path)
            turned, source = trimesh.load_mesh(path), l_bracket()
            self.assertTrue(turned.is_watertight)
            self.assertAlmostEqual(turned.volume, source.volume, delta=0.01)
            self.assertAlmostEqual(turned.bounds[0][2], 0, places=4)
            # every vertex sits as high as it lay along the build direction: an inverted matrix fails this
            heights = source.vertices @ direction
            np.testing.assert_allclose(np.sort(turned.vertices[:, 2]), np.sort(heights - heights.min()), atol=1e-4)
        self.assertTrue((self.folder / "out" / f"part-{label.replace(' ', '-')}.stl").is_file())

    def test_a_tilted_pose_that_wins_on_score_does_not_take_the_headline(self):
        ends = [(24, 6, 6), (6, 24, 6), (6, 6, 24)]  # three arms at right angles, each pulled along itself
        part = self.folder / "part.stl"
        trimesh.boolean.union([box([0, 0, 0], end) for end in ends], engine="manifold").export(part)
        cases = []
        for axis in range(3):
            face = [[0, 0, 0], list(ends[axis])]
            face[0][axis] = face[1][axis]
            cases.append({"name": f"arm {axis}", "loads": [{"region": {"box": face}, "force_N": 20, "direction": np.eye(3)[axis].tolist()}]})
        (self.folder / "load.json").write_text(json.dumps({"wall_mm": 4, "fixed": [{"box": [[0, 0, 0], [6, 6, 6]]}], "cases": cases}))
        result = ps.analyse(part, self.folder / "load.json", self.folder / "out", log=quiet)
        offered = dict(result["offered"])
        tilted, own = offered["stronger if tilted"], offered["keep as is"]
        print(f"\n  resting {own['D']:.2f}, tilted {tilted['D']:.2f}")
        self.assertGreater(own["D"] / tilted["D"], ps.EQUAL)
        self.assertEqual(result["offered"][0], ("keep as is", own))
        self.assertTrue(result["verdict"].startswith("Keep the pose you have"), result["verdict"])
        self.assertIn("consider it only if the corner cannot be reinforced", result["verdict"])
        self.assertTrue((self.folder / "out" / "part-stronger-if-tilted.stl").is_file())

    def test_5_an_oversized_request_is_refused_before_allocation(self):
        with mock.patch.object(ps.fem, "voxelise", side_effect=AssertionError("allocated")):
            code, output = run("analyse", box([0, 0, 0], [200, 200, 50]), PLATE_CASE, self.folder, "--h", "0.5")
        self.assertEqual(code, 2, output)
        self.assertIn("16,000,000 grid cells", output)
        self.assertIn("16,000,000 elements", output)

    def test_budget_coarsens_and_says_so(self):
        self.assertEqual(ps.choose_h(box([0, 0, 0], [20, 20, 20]), 1.5), (0.5, ""))  # 64,000 elements: wall / 3
        self.assertEqual(ps.choose_h(box([0, 0, 0], [40, 40, 20]), 1.5), (0.75, ""))  # wall / 3 would be 256,000
        h, warning = ps.choose_h(box([0, 0, 0], [100, 100, 10]), 0.9)  # only one voxel per wall fits
        self.assertEqual((h, warning), (0.9, "walls under-resolved, ranking only"))

    def test_mark_draws_the_load_case(self):
        code, output = run("mark", plate(), PLATE_CASE, self.folder)
        self.assertEqual(code, 0, output)
        self.assertTrue((self.folder / "out" / "mark.png").is_file())

    def test_refusals_name_the_reason(self):
        open_box = box([0, 0, 0], [10, 10, 10])
        open_box.faces = open_box.faces[:-1]
        code, output = run("analyse", open_box, PLATE_CASE, self.folder)
        self.assertIn("not a closed solid", output)
        code, output = run("analyse", plate(), {**PLATE_CASE, "material": {"type": "TPU"}}, self.folder)
        self.assertEqual(code, 2)
        self.assertIn("no default for filament type", output)


def bracket(*added, removed=None):
    """An L with a free tab at the far end of its base, plus what a changed copy adds or removes."""
    mesh = trimesh.boolean.union([box([0, 0, 0], [40, 12, 4]), box([0, 0, 0], [4, 12, 20]), *added], engine="manifold")
    return mesh if removed is None else trimesh.boolean.difference([mesh, removed], engine="manifold")


def prism(points, start, end):
    return trimesh.PointCloud([[x, y, z] for y in (start, end) for x, z in points]).convex_hull


BRACKET_CASE = {
    "wall_mm": 4,
    "print": {"layer_mm": 0.25},
    "fixed": [{"box": [[8, 0, 0], [20, 12, 0]]}],
    "cases": [{"name": "push the upright", "loads": [{"region": {"box": [[0, 0, 20], [4, 12, 20]]}, "force_N": 20, "direction": [-1, 0, 0]}]}],
    "keep": [{"box": [[0, 0, 0], [0, 12, 18]]}],  # the upright's outer face mates with something
    "keep_out": [{"box": [[10, 0, 11], [18, 12, 18]]}],
}


def compare(folder, copies, case=BRACKET_CASE, *extra):
    for name, mesh in {"plain": bracket(), **copies}.items():
        mesh.export(folder / f"{name}.stl")
    (folder / "load.json").write_text(json.dumps(case))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        arguments = ["compare", folder / "plain.stl", folder / "load.json", *(folder / f"{name}.stl" for name in copies)]
        code = ps.main([str(a) for a in [*arguments, "-o", folder / "out", *extra]])
    return code, out.getvalue() + err.getvalue()


class Compare(unittest.TestCase):
    """One run with walls and infill, shared by the assertions on it."""

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        copies = {
            "chamfer": bracket(prism([(3.5, 3.5), (10, 3.5), (3.5, 10)], 0, 12)),
            "rib": bracket(prism([(3.5, 3.5), (16, 3.5), (3.5, 16)], 4, 8)),
            "slot": bracket(removed=box([23, 3, -1], [37, 9, 5])),
            "same": bracket(),
        }
        run_compare, results = ps.compare, {}

        def keep_result(*args, **kwargs):
            results.update(run_compare(*args, **kwargs))

        with mock.patch.object(ps, "compare", keep_result):
            code, cls.output = compare(folder, copies)
        assert code == 0, cls.output
        cls.rows = {row["name"].removesuffix(".stl"): row for row in results["rows"]}
        cls.report = (folder / "out" / "compare.md").read_text()
        cls.picture = (folder / "out" / "compare.png").stat().st_size

    def test_a_copy_with_another_number_of_through_openings_is_pointed_at(self):
        warning = "slot.stl has 1 through openings, the original 0"
        self.assertIn(warning, self.output)
        self.assertIn(warning, self.report)
        for name in ("chamfer", "rib", "same"):
            self.assertNotIn(f"{name}.stl has", self.report)

    def test_a_chamfer_and_a_rib_at_the_root_beat_the_plain_bracket(self):
        for name in ("chamfer", "rib"):
            row = self.rows[name]
            print(f"\n  {name}: {row['ratio']:.2f} times, {row['grams_change']:+.1f} g", end="")
            self.assertEqual(row["verdict"], "stronger", self.report)
            self.assertGreater(row["ratio"], ps.EQUAL)
            self.assertGreater(row["added"], 100)
        self.assertTrue(self.rows["chamfer"]["where"].startswith("moved: "), self.rows["chamfer"]["where"])

    def test_a_slot_in_a_free_tab_is_no_real_difference_and_lighter(self):
        row = self.rows["slot"]
        self.assertEqual(row["verdict"], "no real difference")
        self.assertLess(row["grams"], self.rows["plain"]["grams"])
        self.assertAlmostEqual(row["removed"], 14 * 6 * 4, delta=1)
        self.assertTrue(row["where"].startswith("same place: layer pull at an inside corner at ["), row["where"])

    def test_an_identical_copy_gives_one_and_nothing(self):
        row = self.rows["same"]
        self.assertAlmostEqual(row["ratio"], 1, places=6)
        self.assertEqual((row["grams_change"], row["support_change"], row["added"], row["removed"]), (0, 0, 0, 0))

    def test_the_report_and_picture_say_how_it_was_modelled(self):
        self.assertIn("graded from 20% at the surface to 8% at the deepest point", self.report)
        self.assertIn("an estimate, not sliced grams", self.report)
        self.assertIn("Checked: 1 keep and 1 keep_out regions", self.report)
        self.assertIn("## Weak spots, rib.stl", self.report)
        self.assertGreater(self.picture, 10_000)


class CompareRules(unittest.TestCase):
    """Solid plastic or coarse voxels: what is refused, broken or fallen back does not need a fine solve."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_material_in_keep_out_and_a_moved_kept_face_are_reported_as_breaking(self):
        copies = {"block": bracket(box([3.5, 0, 3.5], [12, 12, 13])), "shifted": bracket(box([-0.5, 0, 0], [1, 12, 18]))}
        code, output = compare(self.folder, copies, {**BRACKET_CASE, "solid": True})
        self.assertEqual(code, 0, output)
        self.assertIn("block.stl: breaks keep_out 1: 48.0 mm3 added around [11.0, 6.0, 12.0]; not a candidate", output)
        self.assertIn("shifted.stl: breaks keep 1: 21.6 mm3 added", output)
        self.assertNotIn("stronger", output)

    def test_added_material_is_not_clamped_and_does_not_move_what_is_scored(self):
        # the clamp box reaches past the part's side, so a wider base would be clamped there if it counted
        push = {**BRACKET_CASE["cases"][0]["loads"][0], "set": "fixed"}
        case = spec([{"box": [[8, 0, 0], [20, 18, 0]]}], [push], wall=4)
        source = ps.Solution(bracket(), case, 2.0, quiet)
        wider = bracket(box([0, 0, 0], [40, 18, 4]))  # more base over the clamp plane
        alone = ps.Solution(wider, case, 2.0, quiet)
        compared = ps.Solution(wider, case, 2.0, quiet, origin=source.lo, base=source.model.nodes)
        self.assertGreater(alone.model.fixed.sum(), source.model.fixed.sum())
        self.assertEqual(compared.model.fixed.sum(), source.model.fixed.sum())

        def voxels(solution, pick):
            return {tuple(c) for c in np.round(solution.centres[pick], 3)}

        everywhere = voxels(source, slice(None))
        self.assertEqual(voxels(compared, compared.blocks[0][3]) & everywhere, voxels(source, source.blocks[0][3]))

    def test_a_tie_in_the_source_is_not_a_move(self):
        def result(*places):
            spots = [dict(at=np.array(at, float), demand=16.0, kind="corner", case="push") for at in places]
            return dict(D=16.0, grams=2.0, support=0.0, spots=spots, cases={"push": {"name": "push"}})

        source = result([4, 12, 5], [4, 0, 5])
        rows = ps.compare_rows(["part", "twin", "other"], [source, result([4, 0, 5]), result([20, 0, 5])], [(trimesh.Trimesh(), trimesh.Trimesh(), [])] * 2)
        self.assertEqual(rows[1]["where"], "same place: layer pull at an inside corner at [4.0, 0.0, 5.0]")
        self.assertTrue(rows[2]["where"].startswith("moved: "), rows[2]["where"])

    def test_without_room_for_walls_and_infill_the_report_says_solid_and_still_counts_them_in_the_grams(self):
        with mock.patch.object(ps, "structure_h", return_value=(None, "walls and infill were not checked: no room")):
            code, output = compare(self.folder, {"same": bracket()})
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "compare.md").read_text()
        self.assertIn("Modelled as: solid plastic", report)
        self.assertIn("no room; the grams still count walls and infill", report)
        grams = float(report.split("| plain.stl |")[1].split("|")[2])
        solid = 1.24 * bracket().volume / 1000
        self.assertGreater(grams, 0.5 * solid)
        self.assertLess(grams, 0.85 * solid)

    def test_the_budget_falls_back_for_the_largest_copy(self):
        with mock.patch.object(ps, "MAX_ELEMENTS", 1200):  # the plain part fits the first voxel size, the block does not
            code, output = compare(self.folder, {"block": bracket(box([3.5, 0, 3.5], [12, 12, 13]))})
        self.assertEqual(code, 0, output)
        report = (self.folder / "out" / "compare.md").read_text()
        self.assertIn("Voxels 2 mm solid, 2 mm with walls and infill, the same for every file", report)
        self.assertIn("skins not resolved", report)

    def test_the_pose_of_an_exported_stl_is_used_for_every_file(self):
        turned = self.folder / "turned.stl"
        ps.export_stl(bracket(), ps.Supports(bracket(), 270).rotation(ALONG_X), turned)
        code, output = compare(self.folder, {"same": bracket()}, {**BRACKET_CASE, "solid": True}, "--pose", turned)
        self.assertEqual(code, 0, output)
        self.assertIn("from turned.stl (source [1.00, 0.00, 0.00] points up)", (self.folder / "out" / "compare.md").read_text())
        box([0, 0, 0], [5, 5, 5]).export(turned)
        code, output = compare(self.folder, {"same": bracket()}, {**BRACKET_CASE, "solid": True}, "--pose", turned)
        self.assertIn("not a turned copy of the part", output)

    def test_a_copy_that_is_two_bodies_or_lost_a_load_surface_is_refused(self):
        loose = bracket(box([50, 0, 0], [55, 5, 4]))
        code, output = compare(self.folder, {"loose": loose})
        self.assertEqual(code, 2, output)
        self.assertIn("loose.stl is 2 separate bodies", output)
        cut = bracket(removed=box([-1, -1, 16], [5, 13, 21]))
        code, output = compare(self.folder, {"cut": cut})
        self.assertEqual(code, 2, output)
        self.assertIn("no longer has that clamp or load surface", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
