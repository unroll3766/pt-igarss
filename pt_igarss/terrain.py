"""Terrain module: ground generation (flat plane + randomly generated DTM).

Samples ground points over the plot at a target density, either on a plane
at `plane_z` or draped on a generated DTM (diamond-square noise), with
optional horizontal/vertical jitter. User-provided DTM files are not yet
supported. The ground level used by placement is `plane_z` everywhere for a
plane, or the DTM elevation field for a generated DTM.

Plot geometry is expressed in LOCAL plot coordinates (origin at the
lower-left of the plot bounding box): a rectangular plot spans
[0, length] x [0, width]; a circular plot of radius R is the disc centred at
local (R, R).
"""

from __future__ import annotations

import numpy as np

from pt_igarss.generators.base import PointCloud
from pt_igarss.tree_list import PlotGeometry

SURFACE_GROUND = "ground"
DEFAULT_GROUND_DENSITY = 1.0  # points per square metre
DEFAULT_DTM_CELL_M = 0.25
DEFAULT_DTM_RELIEF_M = 5.0
DEFAULT_PATCH_SCALE_M = 10.0
DEFAULT_ROUGHNESS = 0.55


def _sample_xy(plot: PlotGeometry, density: float, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray, int]:
    """Uniform (x, y) over the plot footprint; returns (x, y, n)."""
    if plot.shape == "rectangular":
        area = float(plot.length) * float(plot.width)
        n = max(1, int(round(density * area)))
        x = rng.uniform(0.0, float(plot.length), size=n)
        y = rng.uniform(0.0, float(plot.width), size=n)
    else:
        radius = float(plot.radius)
        area = np.pi * radius**2
        n = max(1, int(round(density * area)))
        # uniform over the disc centred at local (R, R): r = R*sqrt(u)
        r = radius * np.sqrt(rng.uniform(size=n))
        theta = rng.uniform(0.0, 2.0 * np.pi, size=n)
        x = radius + r * np.cos(theta)
        y = radius + r * np.sin(theta)
    return x, y, n


def sample_plane(
    plot: PlotGeometry,
    density: float = DEFAULT_GROUND_DENSITY,
    plane_z: float = 0.0,
    horizontal_jitter: float = 0.0,
    vertical_jitter: float = 0.0,
    seed: int = 0,
) -> PointCloud:
    """Sample ground points on a flat plane covering the plot.

    Point count is round(density * plot area). Jitter is uniform in
    [-jitter, +jitter] per axis. Deterministic for a given seed.
    """
    if density <= 0:
        raise ValueError(f"density must be positive, got {density}")
    if horizontal_jitter < 0 or vertical_jitter < 0:
        raise ValueError("jitter must be non-negative")
    rng = np.random.default_rng(seed)
    x, y, n = _sample_xy(plot, density, rng)

    if horizontal_jitter > 0:
        x = x + rng.uniform(-horizontal_jitter, horizontal_jitter, size=n)
        y = y + rng.uniform(-horizontal_jitter, horizontal_jitter, size=n)
    z = np.full(n, plane_z, dtype=float)
    if vertical_jitter > 0:
        z = z + rng.uniform(-vertical_jitter, vertical_jitter, size=n)

    xyz = np.column_stack([x, y, z])
    return PointCloud(
        xyz=xyz, attributes={"surface": np.array([SURFACE_GROUND] * n)}
    )


class GridField:
    """Regular grid of scalar values over local plot coordinates.

    Row j of `values` corresponds to y = y0 + j * cell, column i to
    x = x0 + i * cell. Sampling is bilinear with clamping at the grid
    edges. Used for generated DTMs (values are elevations in metres) and
    for normalised noise fields (vigor, values in [0, 1]).
    """

    def __init__(self, x0: float, y0: float, cell: float, values: np.ndarray) -> None:
        values = np.asarray(values, dtype=float)
        if values.ndim != 2 or min(values.shape) < 2:
            raise ValueError(f"values must be a 2-D array with both dims >= 2, got {values.shape}")
        if cell <= 0:
            raise ValueError(f"cell must be positive, got {cell}")
        self.x0 = float(x0)
        self.y0 = float(y0)
        self.cell = float(cell)
        self.values = values

    @property
    def shape(self) -> tuple[int, int]:
        """Grid shape as (ny, nx)."""
        return self.values.shape

    def min(self) -> float:
        return float(self.values.min())

    def max(self) -> float:
        return float(self.values.max())

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Bilinear-interpolated values at (x, y), clamped to the grid edges."""
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        ny, nx = self.values.shape
        fx = np.clip((x - self.x0) / self.cell, 0.0, nx - 1.0)
        fy = np.clip((y - self.y0) / self.cell, 0.0, ny - 1.0)
        i0 = np.floor(fx).astype(int)
        j0 = np.floor(fy).astype(int)
        i1 = np.minimum(i0 + 1, nx - 1)
        j1 = np.minimum(j0 + 1, ny - 1)
        tx = fx - i0
        ty = fy - j0
        v00 = self.values[j0, i0]
        v01 = self.values[j0, i1]
        v10 = self.values[j1, i0]
        v11 = self.values[j1, i1]
        return (
            v00 * (1 - tx) * (1 - ty)
            + v01 * tx * (1 - ty)
            + v10 * (1 - tx) * ty
            + v11 * tx * ty
        )


def diamond_square_values(size: int, roughness: float, rng: np.random.Generator) -> np.ndarray:
    """Classic diamond-square noise on a (size, size) grid.

    `size - 1` must be a power of two. Returns values roughly in [-1, 1];
    each octave's amplitude is `roughness` times the previous one, so
    smaller roughness gives smoother fields.
    """
    if size < 3 or (size - 1) & (size - 2):
        raise ValueError(f"size - 1 must be a power of two, got size={size}")
    if not 0.0 < roughness < 1.0:
        raise ValueError(f"roughness must be in (0, 1), got {roughness}")
    data = np.zeros((size, size))
    data[0, 0] = rng.uniform(-1.0, 1.0)
    data[0, -1] = rng.uniform(-1.0, 1.0)
    data[-1, 0] = rng.uniform(-1.0, 1.0)
    data[-1, -1] = rng.uniform(-1.0, 1.0)
    # generous NaN padding so edge midpoints see fewer neighbours without
    # negative-index wraparound
    pad = size
    step = size - 1
    scale = 1.0
    while step > 1:
        half = step // 2
        padded = np.pad(data, pad, constant_values=np.nan)
        off = pad  # original (r, c) sits at padded (r + off, c + off)

        # square step: cell centres
        idx = np.arange(half, size, step)
        r = idx[:, None] + off
        c = idx[None, :] + off
        neighbours = np.stack(
            [
                padded[r - half, c - half],
                padded[r - half, c + half],
                padded[r + half, c - half],
                padded[r + half, c + half],
            ]
        )
        data[idx[:, None], idx[None, :]] = (
            np.nanmean(neighbours, axis=0) + rng.normal(0.0, scale, (len(idx), len(idx)))
        )

        # diamond step: edge midpoints (3 neighbours at the borders)
        padded = np.pad(data, pad, constant_values=np.nan)
        rows_h = np.arange(half, size, step)
        cols_0 = np.arange(0, size, step)
        # vertical midpoints: (row in rows_h, col in cols_0)
        r = rows_h[:, None] + off
        c = cols_0[None, :] + off
        neighbours = np.stack(
            [padded[r - half, c], padded[r + half, c], padded[r, c - half], padded[r, c + half]]
        )
        data[rows_h[:, None], cols_0[None, :]] = (
            np.nanmean(neighbours, axis=0)
            + rng.normal(0.0, scale, (len(rows_h), len(cols_0)))
        )
        # horizontal midpoints: (row in cols_0, col in rows_h)
        r = cols_0[:, None] + off
        c = rows_h[None, :] + off
        neighbours = np.stack(
            [padded[r - half, c], padded[r + half, c], padded[r, c - half], padded[r, c + half]]
        )
        data[cols_0[:, None], rows_h[None, :]] = (
            np.nanmean(neighbours, axis=0)
            + rng.normal(0.0, scale, (len(cols_0), len(rows_h)))
        )

        step = half
        scale *= roughness
    return data


def _noise_grid_size(extent_m: float, patch_scale_m: float) -> int:
    """Diamond-square grid size (2^k + 1) whose cell is ~patch_scale / 4,
    so the largest octave's features are ~patch_scale across."""
    if patch_scale_m <= 0:
        raise ValueError(f"patch_scale_m must be positive, got {patch_scale_m}")
    cells = max(2, int(np.ceil(extent_m / (patch_scale_m / 4.0))))
    k = int(np.ceil(np.log2(cells)))
    return (1 << k) + 1


def noise_field(
    plot: PlotGeometry,
    patch_scale_m: float = DEFAULT_PATCH_SCALE_M,
    cell_size_m: float = DEFAULT_DTM_CELL_M,
    roughness: float = DEFAULT_ROUGHNESS,
    seed: int = 0,
    margin_m: float = 1.0,
) -> GridField:
    """Diamond-square noise over the plot bounding box (+ margin), sampled
    onto a `cell_size_m` grid and normalised to [0, 1]. Feature size is
    governed by `patch_scale_m` (larger values give coarser patches).
    Deterministic for a given seed.
    """
    rng = np.random.default_rng(seed)
    ext_x, ext_y = plot.extents()
    ext_x += 2.0 * margin_m
    ext_y += 2.0 * margin_m
    # both plot frames have bounding boxes starting at local (0, 0)
    x0 = y0 = -margin_m
    size = _noise_grid_size(max(ext_x, ext_y), patch_scale_m)
    raw = diamond_square_values(size, roughness, rng)
    span = float(raw.max() - raw.min())
    normalised = (raw - raw.min()) / span if span > 0 else np.zeros_like(raw)
    coarse = GridField(x0, y0, max(ext_x, ext_y) / (size - 1), normalised)
    # resample onto the requested cell grid
    nx = int(np.ceil(ext_x / cell_size_m)) + 1
    ny = int(np.ceil(ext_y / cell_size_m)) + 1
    gx = x0 + np.arange(nx) * cell_size_m
    gy = y0 + np.arange(ny) * cell_size_m
    values = coarse.sample(gx[None, :], gy[:, None])
    return GridField(x0, y0, cell_size_m, values)


def generate_dtm(
    plot: PlotGeometry,
    relief_m: float = DEFAULT_DTM_RELIEF_M,
    patch_scale_m: float = DEFAULT_PATCH_SCALE_M,
    cell_size_m: float = DEFAULT_DTM_CELL_M,
    base_z: float = 0.0,
    roughness: float = DEFAULT_ROUGHNESS,
    seed: int = 0,
) -> GridField:
    """Randomly generated DTM (the doc's random-DTM terrain option):
    `base_z + relief_m * noise`, deterministic for a given seed."""
    if relief_m < 0:
        raise ValueError(f"relief_m must be non-negative, got {relief_m}")
    field = noise_field(plot, patch_scale_m, cell_size_m, roughness, seed)
    return GridField(field.x0, field.y0, field.cell, base_z + relief_m * field.values)


def elevation_at(ground: float | GridField, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Ground elevation at (x, y): a scalar level broadcasts, a GridField
    (DTM) is sampled bilinearly."""
    x = np.asarray(x, dtype=float)
    if isinstance(ground, GridField):
        return ground.sample(x, np.asarray(y, dtype=float))
    return np.full(x.shape, float(ground))


def sample_ground(
    plot: PlotGeometry,
    ground: float | GridField,
    density: float = DEFAULT_GROUND_DENSITY,
    horizontal_jitter: float = 0.0,
    vertical_jitter: float = 0.0,
    seed: int = 0,
) -> PointCloud:
    """Ground points draped on `ground` (scalar level or GridField DTM).

    Same footprint sampling and jitter semantics as sample_plane; z follows
    the ground surface (plus vertical jitter) instead of a constant level.
    """
    if density <= 0:
        raise ValueError(f"density must be positive, got {density}")
    if horizontal_jitter < 0 or vertical_jitter < 0:
        raise ValueError("jitter must be non-negative")
    rng = np.random.default_rng(seed)
    x, y, n = _sample_xy(plot, density, rng)
    if horizontal_jitter > 0:
        x = x + rng.uniform(-horizontal_jitter, horizontal_jitter, size=n)
        y = y + rng.uniform(-horizontal_jitter, horizontal_jitter, size=n)
    z = elevation_at(ground, x, y)
    if vertical_jitter > 0:
        z = z + rng.uniform(-vertical_jitter, vertical_jitter, size=n)
    xyz = np.column_stack([x, y, z])
    return PointCloud(
        xyz=xyz, attributes={"surface": np.array([SURFACE_GROUND] * n)}
    )
