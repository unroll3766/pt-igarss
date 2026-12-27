"""Tests for the flat-plane terrain module."""

import numpy as np
import pytest

from pt_igarss.terrain import sample_plane
from pt_igarss.tree_list import PlotGeometry

RECT = PlotGeometry(shape="rectangular", center_x=0.0, center_y=0.0, length=40.0, width=20.0)
CIRC = PlotGeometry(shape="circular", center_x=0.0, center_y=0.0, radius=10.0)


def test_rectangular_plane_count_and_bounds() -> None:
    cloud = sample_plane(RECT, density=0.5, plane_z=3.0, seed=1)
    assert len(cloud.xyz) == round(0.5 * 40.0 * 20.0)
    assert cloud.xyz[:, 0].min() >= 0.0 and cloud.xyz[:, 0].max() <= 40.0
    assert cloud.xyz[:, 1].min() >= 0.0 and cloud.xyz[:, 1].max() <= 20.0
    assert (cloud.xyz[:, 2] == 3.0).all()
    assert set(np.unique(cloud.attributes["surface"])) == {"ground"}


def test_circular_plane_within_disc() -> None:
    cloud = sample_plane(CIRC, density=0.5, seed=1)
    assert len(cloud.xyz) == round(0.5 * np.pi * 100.0)
    # local disc centre is (R, R) = (10, 10)
    radial = np.hypot(cloud.xyz[:, 0] - 10.0, cloud.xyz[:, 1] - 10.0)
    assert radial.max() <= 10.0 + 1e-9


def test_deterministic_per_seed() -> None:
    first = sample_plane(RECT, density=0.5, seed=7)
    second = sample_plane(RECT, density=0.5, seed=7)
    assert np.array_equal(first.xyz, second.xyz)
    other = sample_plane(RECT, density=0.5, seed=8)
    assert not np.array_equal(first.xyz, other.xyz)


def test_jitter_bounds() -> None:
    cloud = sample_plane(RECT, density=0.5, plane_z=0.0, horizontal_jitter=0.5, vertical_jitter=0.25, seed=3)
    assert cloud.xyz[:, 0].min() >= -0.5 and cloud.xyz[:, 0].max() <= 40.5
    assert cloud.xyz[:, 1].min() >= -0.5 and cloud.xyz[:, 1].max() <= 20.5
    assert cloud.xyz[:, 2].min() >= -0.25 and cloud.xyz[:, 2].max() <= 0.25
    assert not (cloud.xyz[:, 2] == 0.0).all()


def test_invalid_params_raise() -> None:
    with pytest.raises(ValueError, match="density"):
        sample_plane(RECT, density=0.0)
    with pytest.raises(ValueError, match="jitter"):
        sample_plane(RECT, horizontal_jitter=-1.0)
