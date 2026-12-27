"""Tests for LAZ point-cloud I/O."""

from pathlib import Path

import numpy as np
import pytest

from pt_igarss.generators.base import PointCloud
from pt_igarss.pointcloud_io import CODE_SURFACES, SURFACE_CODES, read_laz, write_laz


def make_cloud() -> PointCloud:
    return PointCloud(
        xyz=np.array(
            [
                [1.0, 2.0, 0.0],
                [1.5, 2.5, 3.25],
                [-4.0, 10.0, 12.0],
            ]
        ),
        attributes={"surface": np.array(["trunk", "branch", "ground"])},
    )


def test_laz_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "cloud.laz"
    write_laz(path, make_cloud())
    back = read_laz(path)
    assert back.xyz == pytest.approx(make_cloud().xyz, abs=1e-3)
    assert list(back.attributes["surface"]) == ["trunk", "branch", "ground"]


def test_laz_roundtrip_all_surface_labels(tmp_path: Path) -> None:
    """Every label in SURFACE_CODES (incl. foliage) survives a roundtrip."""
    labels = list(SURFACE_CODES)
    cloud = PointCloud(
        xyz=np.arange(len(labels) * 3, dtype=float).reshape(-1, 3),
        attributes={"surface": np.array(labels)},
    )
    path = tmp_path / "all.laz"
    write_laz(path, cloud)
    back = read_laz(path)
    assert list(back.attributes["surface"]) == labels


def test_laz_roundtrip_large_coordinates(tmp_path: Path) -> None:
    cloud = PointCloud(
        xyz=np.array([[18120.5, -27880.2, 0.0], [18932.4, -26081.1, 23.1]]),
        attributes={"surface": np.array(["trunk", "branch"])},
    )
    path = tmp_path / "big.laz"
    write_laz(path, cloud)
    back = read_laz(path)
    assert back.xyz == pytest.approx(cloud.xyz, abs=1e-3)


def test_write_rejects_unknown_surface_label(tmp_path: Path) -> None:
    cloud = PointCloud(
        xyz=np.zeros((2, 3)), attributes={"surface": np.array(["trunk", "leaf"])}
    )
    with pytest.raises(ValueError, match="unknown surface labels"):
        write_laz(tmp_path / "bad.laz", cloud)


def test_write_rejects_empty_cloud(tmp_path: Path) -> None:
    cloud = PointCloud(xyz=np.zeros((0, 3)), attributes={"surface": np.array([])})
    with pytest.raises(ValueError, match="empty"):
        write_laz(tmp_path / "empty.laz", cloud)


def test_write_requires_surface_attribute(tmp_path: Path) -> None:
    cloud = PointCloud(xyz=np.zeros((2, 3)))
    with pytest.raises(KeyError):
        write_laz(tmp_path / "nosurface.laz", cloud)


def test_code_maps_are_inverse() -> None:
    assert {CODE_SURFACES[c] for c in CODE_SURFACES} == set(SURFACE_CODES)
    for label, code in SURFACE_CODES.items():
        assert CODE_SURFACES[code] == label
