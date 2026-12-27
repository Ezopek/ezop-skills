"""Voxel finite elements behind print_strength.py: 8-node bricks with incompatible bending modes, isotropic, linear, with a relative stiffness per voxel.

Voigt order of every stress array: xx, yy, zz, xy, yz, xz. Import only; the caller caps the BLAS threads and the grid size.
"""
import numpy as np
import pyamg
import scipy.sparse as sp
import shapely
from scipy.ndimage import correlate1d, distance_transform_edt, label

E_MPA, NU = 3000.0, 0.35  # stresses under given forces do not depend on E; displacements do
CORNERS = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]])


def estimate(mesh, h, pose=None):
    """(grid cells, elements) a voxel size would need, for the part as turned by `pose`; allocates nothing."""
    extents = mesh.extents if pose is None else np.ptp(mesh.vertices @ pose[:3, :3].T, axis=0)
    cells = np.prod(np.maximum(1, np.round(extents / h)))
    return int(cells), int(mesh.volume / h**3)


def voxelise(mesh, h, origin=None):
    """Occupancy grid from one 2D section per layer (never point-in-mesh tests).

    `origin` puts the grid on the lattice through that point, so that meshes compared with each other share voxels.
    """
    lo = mesh.bounds[0]
    if origin is not None:
        lo = origin + np.floor((lo - origin) / h + 1e-6) * h
    n = np.maximum(1, np.round((mesh.bounds[1] - lo) / h).astype(int))
    grid = np.zeros(n, bool)
    xy = np.stack(np.meshgrid(lo[0] + (np.arange(n[0]) + 0.5) * h, lo[1] + (np.arange(n[1]) + 0.5) * h, indexing="ij"), -1)
    heights = lo[2] + (np.arange(n[2]) + 0.5) * h
    for k, section in enumerate(mesh.section_multiplane([0, 0, 0], [0, 0, 1], heights)):
        if section is None:
            continue
        to_3d = section.metadata.get("to_3D", np.eye(4))
        local = (xy - to_3d[:2, 3]) @ to_3d[:2, :2]
        for polygon in section.polygons_full:
            grid[:, :, k] |= shapely.contains_xy(polygon, local[..., 0], local[..., 1])
    return grid, lo


def wall_share(grid, h, wall, top, bottom):
    """Share of each voxel inside the printed walls or skins, for a grid whose third axis is the build direction.

    Walls are `wall` mm in from the outline of each layer, skins `top` / `bottom` mm under / over open space. A voxel
    cut by that depth counts by the share inside, so a coarse grid keeps the right amount of solid material.
    """
    reach = int(np.ceil(max(top, bottom) / h)) + 1
    padded = np.pad(grid, reach)
    share = np.zeros(padded.shape)

    def inside(thickness, depth):
        return np.clip((thickness - depth) / h + 0.5, 0, 1)

    for k in range(padded.shape[2]):
        if padded[:, :, k].any():
            share[:, :, k] = inside(wall, (distance_transform_edt(padded[:, :, k]) - 0.5) * h)
    for thickness, way in ((top, -1), (bottom, 1)):
        for i in range(1, reach + 1):
            share = np.maximum(share, ~np.roll(padded, way * i, axis=2) * inside(thickness, (i - 0.5) * h))
    return np.where(grid, share[reach:-reach, reach:-reach, reach:-reach], 0)


def infill_density(grid, h, surface, interior):
    """Infill density of each voxel: `surface` at the part's surface, `interior` at its deepest point, linear in the
    distance to the nearest surface in between (top and bottom included)."""
    if surface == interior:
        return np.full(grid.shape, float(surface))
    depth = np.where(grid, distance_transform_edt(np.pad(grid, 1))[1:-1, 1:-1, 1:-1] - 0.5, 0)
    return surface + (interior - surface) * depth / max(depth.max(), 1e-9)


def _element(h):
    """Stiffness of one cube (incompatible modes condensed out) and its centre-stress matrix."""
    lam, mu = E_MPA * NU / ((1 + NU) * (1 - 2 * NU)), E_MPA / (2 * (1 + NU))
    c = np.zeros((6, 6))
    c[:3, :3] = lam
    c[range(3), range(3)] += 2 * mu
    c[range(3, 6), range(3, 6)] = mu
    signs = CORNERS * 2 - 1

    def strain(d):
        b = np.zeros((6, 3 * len(d)))
        for a, (p, q, r) in enumerate(d):
            b[:, 3 * a : 3 * a + 3] = [[p, 0, 0], [0, q, 0], [0, 0, r], [q, p, 0], [0, r, q], [r, 0, p]]
        return b

    def b_matrices(x):
        d = np.array([[s[i] * np.prod([1 + s[j] * x[j] for j in range(3) if j != i]) / 8 for i in range(3)] for s in signs]) * 2 / h
        return strain(d), strain(np.diag(-2 * x) * 2 / h)  # compatible and incompatible (Wilson) modes

    gauss = [b_matrices(x) for x in signs / np.sqrt(3)]
    w = (h / 2) ** 3
    k = sum(b.T @ c @ b for b, _ in gauss) * w
    kc = sum(bi.T @ c @ b for b, bi in gauss) * w
    ki = sum(bi.T @ c @ bi for _, bi in gauss) * w
    condense = -np.linalg.solve(ki, kc)
    stress = sum(c @ (b + bi @ condense) for b, bi in gauss) / 8
    return k + kc.T @ condense, stress


class Model:
    """Assembled and preconditioned once; every load is then one conjugate-gradient solve."""

    def __init__(self, grid, lo, h, fixed, stiffness_share=None):
        """stiffness_share: per grid voxel, stiffness relative to solid plastic (infill); None means solid."""
        parts, count = label(grid)
        self.dropped = 0
        if count > 1:
            keep = np.bincount(parts.ravel())[1:].argmax() + 1
            self.dropped, grid = int(grid.sum() - (parts == keep).sum()), parts == keep  # voxels left out
        self.h, self.lo = h, lo
        self.el = np.argwhere(grid)
        if not len(self.el):
            raise ValueError("no solid voxel: the part is thinner than one voxel")
        m = np.array(grid.shape) + 1
        corner = self.el[:, None, :] + CORNERS
        ids, inverse = np.unique(corner @ np.array([m[1] * m[2], m[2], 1]), return_inverse=True)
        self.nodes = np.stack([ids // (m[1] * m[2]), ids // m[2] % m[1], ids % m[2]], 1) * h + lo
        self.dof = (inverse.reshape(-1, 8)[..., None] * 3 + np.arange(3)).reshape(-1, 24).astype(np.int32)
        stiffness, self.stress_matrix = _element(h)
        self.share = np.ones(len(self.el)) if stiffness_share is None else stiffness_share[tuple(self.el.T)]
        nd = 3 * len(ids)
        a = sp.csr_matrix((nd, nd))
        for start in range(0, len(self.el), 20000):  # in pieces, to keep the assembly peak low
            d = self.dof[start : start + 20000]
            values = (self.share[start : start + 20000, None] * stiffness.ravel()).ravel()
            a += sp.csr_matrix((values, (np.repeat(d, 24, 1).ravel(), np.tile(d, (1, 24)).ravel())), shape=(nd, nd))
        self.fixed = fixed(self.nodes)
        if self.fixed.sum() <= 10:
            raise ValueError(f"the fixed regions hold only {int(self.fixed.sum())} voxel nodes; enlarge them")
        self.free = ~np.repeat(self.fixed, 3)
        rigid = np.zeros((nd, 6))
        c = self.nodes - self.nodes.mean(0)
        for i in range(3):
            rigid[i::3, i] = 1
        rigid[1::3, 3], rigid[2::3, 3] = -c[:, 2], c[:, 1]
        rigid[0::3, 4], rigid[2::3, 4] = c[:, 2], -c[:, 0]
        rigid[0::3, 5], rigid[1::3, 5] = -c[:, 1], c[:, 0]
        self.ml = pyamg.smoothed_aggregation_solver(a[self.free][:, self.free].tobsr((3, 3)), B=rigid[self.free], max_coarse=500)

    def solve(self, force):
        """force: (nodes, 3) in N. Returns displacement (nodes, 3) in mm and voxel-centre stress (elements, 6) in MPa."""
        x = np.zeros(self.free.size)
        residuals = []
        x[self.free] = self.ml.solve(force.ravel()[self.free], tol=1e-7, accel="cg", maxiter=400, residuals=residuals)
        if not residuals[-1] <= 1e-6 * residuals[0]:
            raise ValueError(f"solver did not converge (relative residual {residuals[-1] / residuals[0]:.1e}); is every solid region held?")
        return x.reshape(-1, 3), self.share[:, None] * (x[self.dof] @ self.stress_matrix.T)


class Window:
    """First-order least-squares fit of a voxel field over the solid voxels of a cube of side `size` mm around each voxel.

    `use` limits the fit to some voxels (the printed walls and skins: a fit across a soft core reads wrong).

    A voxel cut by the window edge counts by the share inside, so the window has the same physical size at every h
    (never fewer than three voxels). The fit keeps membrane and bending stress and removes the corner peak.
    """

    def __init__(self, el, h, size, use=None):
        reach = max(1, int(np.ceil(size / 2 / h - 0.5 - 1e-9)))
        self.offset = np.arange(-reach, reach + 1) * h
        self.weight = np.clip(size / 2 / h - np.abs(np.arange(-reach, reach + 1)) + 0.5, 0.25, 1)
        self.index = tuple((el - el.min(0)).T)
        self.shape = tuple(el.max(0) - el.min(0) + 1)
        self.use = np.ones(len(el)) if use is None else use.astype(float)
        mask = np.zeros(self.shape)
        mask[self.index] = self.use
        powers = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
        m = np.zeros((len(el), 4, 4))
        cache = {}
        for i in range(4):
            for j in range(4):
                p = tuple(powers[i] + powers[j])
                if p not in cache:
                    cache[p] = self._moment(mask, p)
                m[:, i, j] = cache[p]
        for i in range(1, 4):  # a wall one voxel thick has no slope across it: ridge instead of a singular system
            m[:, i, i] += 1e-3 * h * h * m[:, 0, 0] + 1e-12
        m[:, 0, 0] += 1e-12
        self.inverse = np.linalg.inv(m)
        self.powers = powers

    def _moment(self, field, p):
        for axis in range(3):
            field = correlate1d(field, self.weight * self.offset ** p[axis], axis=axis, mode="constant")
        return field[self.index]

    def fit(self, values):
        """values (elements, c) -> coefficients (elements, 4, c): value, d/dx, d/dy, d/dz at each voxel centre."""
        rhs = np.zeros((len(values), 4, values.shape[1]))
        dense = np.zeros(self.shape)
        for c in range(values.shape[1]):
            dense[self.index] = values[:, c] * self.use
            for i, p in enumerate(self.powers):
                rhs[:, i, c] = self._moment(dense, p)
        return self.inverse @ rhs
