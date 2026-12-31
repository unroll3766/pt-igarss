"""Tests for the spatial helpers (grid index, voxel infill)."""

import numpy as np
import pytest

from pt_igarss.spatial import GridIndex, voxel_infill_volume


def test_grid_index_finds_neighbours_within_radius() -> None:
    xyz = np.array([[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]])
    index = GridIndex(xyz, cell=1.0)
    queries = np.array([[0.5, 0.0, 0.0], [5.0, 5.0, 5.0], [10.4, 10.0, 10.0]])
    out = index.any_within(queries, radius=0.6)
    assert out.tolist() == [True, False, True]


def test_grid_index_radius_over_cell_rejected() -> None:
    index = GridIndex(np.zeros((1, 3)), cell=1.0)
    with pytest.raises(ValueError, match="exceeds"):
        index.any_within(np.zeros((1, 3)), radius=2.0)


def test_grid_index_empty() -> None:
    index = GridIndex(np.zeros((0, 3)), cell=1.0)
    assert not index.any_within(np.zeros((2, 3)), radius=0.5).any()


def test_voxel_infill_empty() -> None:
    assert voxel_infill_volume(np.zeros((0, 3)), 0.1) == 0.0


def test_voxel_infill_hollow_cube() -> None:
    """A dense point shell of a 1 m cube encloses roughly 1 m³ of interior
    (shell point spacing must be under the voxel size or the flood leaks)."""
    n = 25
    axis = np.linspace(0.0, 1.0, n)
    pts = []
    for a in axis:
        for b in axis:
            pts.extend(
                [
                    (a, b, 0.0), (a, b, 1.0),
                    (a, 0.0, b), (a, 1.0, b),
                    (0.0, a, b), (1.0, a, b),
                ]
            )
    volume = voxel_infill_volume(np.array(pts), voxel=0.05)
    assert 0.5 < volume < 1.5


def test_voxel_infill_sparse_shell_needs_gap_closing() -> None:
    """A shell with ~2-voxel point spacing leaks without close_gaps and
    holds volume with it."""
    n = 12
    axis = np.linspace(0.0, 1.0, n)
    pts = []
    for a in axis:
        for b in axis:
            pts.extend(
                [
                    (a, b, 0.0), (a, b, 1.0),
                    (a, 0.0, b), (a, 1.0, b),
                    (0.0, a, b), (1.0, a, b),
                ]
            )
    pts = np.array(pts)
    assert voxel_infill_volume(pts, voxel=0.05, close_gaps=False) < 0.05  # leaks
    volume = voxel_infill_volume(pts, voxel=0.05, close_gaps=True)
    assert 0.5 < volume < 1.5


def test_voxel_infill_open_surface_low_volume() -> None:
    """A flat sheet encloses no interior. Without gap closing it reports ~0;
    with gap closing the dilated slab can report up to ~one layer of
    spurious volume (documented limitation for open surfaces)."""
    axis = np.linspace(0.0, 1.0, 20)
    gx, gy = np.meshgrid(axis, axis)
    pts = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)])
    assert voxel_infill_volume(pts, voxel=0.05, close_gaps=False) < 0.05
    assert voxel_infill_volume(pts, voxel=0.05, close_gaps=True) < 0.2
