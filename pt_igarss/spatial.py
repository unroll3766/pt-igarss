"""Spatial helpers shared by the vegetation stages (numpy-only).

The project envs have no scipy, so the proximity index and the voxelized
infill volume estimate are implemented here directly.
"""

from __future__ import annotations

from collections import deque

import numpy as np


class GridIndex:
    """Uniform-grid hash index for proximity queries over 3D points.

    Cell size is fixed at construction; queries with `radius <= cell` only
    need to inspect the 27 surrounding cells.
    """

    def __init__(self, xyz: np.ndarray, cell: float) -> None:
        if cell <= 0:
            raise ValueError(f"cell must be positive, got {cell}")
        self.xyz = np.asarray(xyz, dtype=float)
        self.cell = float(cell)
        keys = np.floor(self.xyz / self.cell).astype(np.int64)
        cells: dict[tuple[int, int, int], list[int]] = {}
        for i, key in enumerate(map(tuple, keys.tolist())):
            cells.setdefault(key, []).append(i)
        self._cells = {k: np.asarray(v, dtype=np.int64) for k, v in cells.items()}

    def any_within(self, queries: np.ndarray, radius: float) -> np.ndarray:
        """Bool mask: True where a query point has any indexed point within
        `radius` (3D Euclidean). Requires radius <= cell."""
        if radius > self.cell:
            raise ValueError(f"radius {radius} exceeds index cell {self.cell}")
        queries = np.asarray(queries, dtype=float)
        out = np.zeros(len(queries), dtype=bool)
        if len(self.xyz) == 0 or len(queries) == 0:
            return out
        r2 = radius * radius
        qk = np.floor(queries / self.cell).astype(np.int64)
        for i in range(len(queries)):
            qx, qy, qz = qk[i]
            found = False
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        idx = self._cells.get((qx + dx, qy + dy, qz + dz))
                        if idx is None:
                            continue
                        d = self.xyz[idx] - queries[i]
                        if float((d * d).sum(axis=1).min()) <= r2:
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
            out[i] = found
        return out


def _dilate(mask: np.ndarray, diagonals: bool) -> np.ndarray:
    """Binary dilation by one voxel; 26-neighbourhood if `diagonals`, else
    6-neighbourhood (face-adjacent only)."""
    out = mask.copy()
    dims = mask.shape
    offsets = [
        (di, dj, dk)
        for di in (-1, 0, 1)
        for dj in (-1, 0, 1)
        for dk in (-1, 0, 1)
        if (di, dj, dk) != (0, 0, 0) and (diagonals or abs(di) + abs(dj) + abs(dk) == 1)
    ]
    for di, dj, dk in offsets:
        shifted = np.zeros_like(mask)
        src = [slice(max(0, -d), min(s, s - d)) for d, s in zip((di, dj, dk), dims)]
        dst = [slice(max(0, d), min(s, s + d)) for d, s in zip((di, dj, dk), dims)]
        shifted[tuple(dst)] = mask[tuple(src)]
        out |= shifted
    return out


def voxel_infill_volume(xyz: np.ndarray, voxel: float, close_gaps: bool = True) -> float:
    """Solid volume enclosed by a surface point sample, estimated by
    voxelized infill: voxelize the points, flood-fill the exterior from the
    grid border through unoccupied voxels, and count the enclosed voxels
    times the voxel volume. `xyz` may be in any frame; the estimate is
    translation-invariant.

    Point-sampled surfaces only block a face-connected flood where their
    voxels are face-connected, which sample spacing does not guarantee. With
    `close_gaps=True` (default) the flood barrier is the occupied set dilated
    by one voxel (26-neighbourhood), closing gaps up to ~2 voxels. The count
    excludes the original occupied voxels and the barrier's outer ring
    (voxels face-adjacent to the exterior), which keeps the estimate within
    roughly half a voxel layer of the true volume for closed surfaces.
    Limitation: open surfaces (e.g. a shrub half-eaten by tree removal) can
    report up to ~one dilation layer of spurious volume. With
    close_gaps=False the barrier is the raw occupied set; use that only with
    dense samples (spacing <= voxel/2), which can still leak through
    edge/corner contacts.
    """
    if voxel <= 0:
        raise ValueError(f"voxel must be positive, got {voxel}")
    xyz = np.asarray(xyz, dtype=float)
    if len(xyz) == 0:
        return 0.0
    lo = xyz.min(axis=0) - voxel
    hi = xyz.max(axis=0) + voxel
    dims = np.ceil((hi - lo) / voxel).astype(np.int64) + 1
    occupied = np.zeros(tuple(dims), dtype=bool)
    idx = np.floor((xyz - lo) / voxel).astype(np.int64)
    idx = np.clip(idx, 0, dims - 1)
    occupied[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    barrier = _dilate(occupied, diagonals=True) if close_gaps else occupied

    exterior = np.zeros(tuple(dims), dtype=bool)
    queue: deque[tuple[int, int, int]] = deque()
    nx, ny, nz = (int(d) for d in dims)
    for i in range(nx):
        for j in range(ny):
            for k in (0, nz - 1):
                if not barrier[i, j, k] and not exterior[i, j, k]:
                    exterior[i, j, k] = True
                    queue.append((i, j, k))
    for i in range(nx):
        for k in range(nz):
            for j in (0, ny - 1):
                if not barrier[i, j, k] and not exterior[i, j, k]:
                    exterior[i, j, k] = True
                    queue.append((i, j, k))
    for j in range(ny):
        for k in range(nz):
            for i in (0, nx - 1):
                if not barrier[i, j, k] and not exterior[i, j, k]:
                    exterior[i, j, k] = True
                    queue.append((i, j, k))
    while queue:
        i, j, k = queue.popleft()
        for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            a, b, c = i + di, j + dj, k + dk
            if 0 <= a < nx and 0 <= b < ny and 0 <= c < nz:
                if not barrier[a, b, c] and not exterior[a, b, c]:
                    exterior[a, b, c] = True
                    queue.append((a, b, c))
    interior = ~occupied & ~_dilate(exterior, diagonals=False)
    return float(interior.sum()) * voxel**3
