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


# --- generated DTM (diamond-square) ---

from pt_igarss.terrain import (  # noqa: E402
    GridField,
    diamond_square_values,
    elevation_at,
    generate_dtm,
    noise_field,
    sample_ground,
)


def test_diamond_square_requires_power_of_two() -> None:
    rng = np.random.default_rng(0)
    with pytest.raises(ValueError, match="power of two"):
        diamond_square_values(6, 0.5, rng)


def test_diamond_square_deterministic_and_bounded() -> None:
    rng = np.random.default_rng(3)
    a = diamond_square_values(17, 0.55, rng)
    rng = np.random.default_rng(3)
    b = diamond_square_values(17, 0.55, rng)
    assert np.array_equal(a, b)
    assert a.shape == (17, 17)
    assert np.abs(a).max() < 10.0  # bounded, not exploding


def test_grid_field_bilinear_and_clamped() -> None:
    values = np.array([[0.0, 1.0], [2.0, 3.0]])  # row = y, col = x
    field = GridField(10.0, 20.0, 1.0, values)
    # exact nodes
    assert field.sample(np.array([10.0]), np.array([20.0]))[0] == pytest.approx(0.0)
    assert field.sample(np.array([11.0]), np.array([21.0]))[0] == pytest.approx(3.0)
    # midpoint bilinear
    assert field.sample(np.array([10.5]), np.array([20.5]))[0] == pytest.approx(1.5)
    # clamped outside the grid
    assert field.sample(np.array([99.0]), np.array([20.0]))[0] == pytest.approx(1.0)
    assert field.sample(np.array([10.0]), np.array([-5.0]))[0] == pytest.approx(0.0)


def test_noise_field_normalised_and_deterministic() -> None:
    a = noise_field(CIRC, patch_scale_m=8.0, cell_size_m=0.5, seed=11)
    b = noise_field(CIRC, patch_scale_m=8.0, cell_size_m=0.5, seed=11)
    assert np.array_equal(a.values, b.values)
    assert a.min() >= 0.0 and a.max() <= 1.0
    assert a.max() > 0.9  # normalisation actually spans the range


def test_generate_dtm_relief_and_base() -> None:
    dtm = generate_dtm(CIRC, relief_m=4.0, base_z=10.0, patch_scale_m=8.0, seed=5)
    assert dtm.min() >= 10.0 - 1e-9
    assert dtm.max() <= 14.0 + 1e-9
    assert dtm.max() - dtm.min() > 1.0  # real relief, not a flat field


def test_sample_ground_follows_dtm() -> None:
    dtm = generate_dtm(CIRC, relief_m=4.0, patch_scale_m=8.0, seed=5)
    cloud = sample_ground(CIRC, dtm, density=0.5, seed=2)
    z_expected = elevation_at(dtm, cloud.xyz[:, 0], cloud.xyz[:, 1])
    assert np.allclose(cloud.xyz[:, 2], z_expected)
    assert set(np.unique(cloud.attributes["surface"])) == {"ground"}


def test_elevation_at_scalar_broadcasts() -> None:
    out = elevation_at(3.0, np.array([1.0, 2.0]), np.array([0.0, 0.0]))
    assert np.allclose(out, [3.0, 3.0])
