"""Terrain module: flat-plane ground generation (v0.1 vertical slice).

Samples ground points over the plot at a target density on a plane at
`plane_z`, with optional horizontal/vertical jitter. User-provided DTM and
randomly generated DTM are out of scope for the slice; the ground level used
by placement is `plane_z` everywhere (a plane has a single elevation).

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
