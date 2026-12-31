"""Tests for the grass generator stage."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pt_igarss.generators.base import PointCloud
from pt_igarss.grass import run_grass_stage
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.tree_list import PlotGeometry

CIRC = PlotGeometry(shape="circular", center_x=0.0, center_y=0.0, radius=10.0)


def make_scene(tmp_path: Path) -> None:
    """plot_placed.laz: ground disc + one trunk column at the disc centre,
    plus the placed tree database and cloud the canopy footprint needs."""
    rng = np.random.default_rng(1)
    n = 300
    r = 10.0 * np.sqrt(rng.uniform(size=n))
    theta = rng.uniform(0, 2 * np.pi, n)
    ground = np.column_stack(
        [10.0 + r * np.cos(theta), 10.0 + r * np.sin(theta), np.zeros(n)]
    )
    tz = np.linspace(0.0, 5.0, 50)
    trunk = np.column_stack([np.full(50, 10.0), np.full(50, 10.0), tz])
    # canopy points out to radius 3 m at z = 4
    cr = 3.0 * np.sqrt(rng.uniform(size=80))
    ct = rng.uniform(0, 2 * np.pi, 80)
    canopy = np.column_stack(
        [10.0 + cr * np.cos(ct), 10.0 + cr * np.sin(ct), np.full(80, 4.0)]
    )
    xyz = np.vstack([ground, trunk, canopy])
    surfaces = np.array(["ground"] * n + ["trunk"] * 50 + ["foliage"] * 80)
    write_laz(
        tmp_path / "plot" / "plot_placed.laz",
        PointCloud(xyz=xyz, attributes={"surface": surfaces}),
    )
    tree_db = pd.DataFrame(
        {
            "TREE_UID": ["0001"], "X": [10.0], "Y": [10.0], "Z": [0.0],
            "DBH": [0.4], "HT": [12.0], "TREE_CODE": ["A"],
        }
    )
    tree_db.to_parquet(tmp_path / "individual_trees_placed.parquet", index=False)
    write_laz(
        tmp_path / "individual_trees" / "placed" / "0001_PLACED.laz",
        PointCloud(xyz=np.vstack([trunk, canopy]),
                   attributes={"surface": np.array(["trunk"] * 50 + ["foliage"] * 80)}),
    )


def grass_params(**overrides) -> dict:
    params = dict(
        density=0.8,
        height_range=(0.1, 0.4),
        vigor_patch_scale=5.0,
        canopy_attenuation=0.5,
        candidate_density=20.0,
        voxel_size=0.1,
        seed=3,
    )
    params.update(overrides)
    return params


def test_grass_appends_points_and_logs(tmp_path: Path) -> None:
    make_scene(tmp_path)
    summary = run_grass_stage(tmp_path, CIRC, 0.0, **grass_params())
    assert summary["grass_points"] > 0
    merged = read_laz(tmp_path / "plot" / "plot_grass.laz")
    surfaces = np.asarray(merged.attributes["surface"])
    assert set(np.unique(surfaces)) == {"ground", "trunk", "foliage", "grass"}
    grass = merged.xyz[surfaces == "grass"]
    # blades sit above ground and below the max height
    assert (grass[:, 2] >= -1e-9).all()
    assert (grass[:, 2] <= 0.4 + 1e-9).all()
    log = json.loads((tmp_path / "grass_log.json").read_text())
    assert log["grass_points"] == summary["grass_points"]
    assert log["candidates_in_footprint"] > 0
    assert log["grass_volume_occupied_voxels_m3"] > 0


def test_grass_attenuation_reduces_acceptance_under_canopy(tmp_path: Path) -> None:
    make_scene(tmp_path / "a")
    make_scene(tmp_path / "b")
    strong = run_grass_stage(tmp_path / "a", CIRC, 0.0, **grass_params(canopy_attenuation=1.0))
    weak = run_grass_stage(tmp_path / "b", CIRC, 0.0, **grass_params(canopy_attenuation=0.05))
    assert weak["grass_points"] < strong["grass_points"]


def test_grass_zero_density_keeps_scene(tmp_path: Path) -> None:
    make_scene(tmp_path)
    summary = run_grass_stage(tmp_path, CIRC, 0.0, **grass_params(density=0.0))
    assert summary["grass_points"] == 0
    merged = read_laz(tmp_path / "plot" / "plot_grass.laz")
    assert "grass" not in set(np.unique(merged.attributes["surface"]))


def test_grass_deterministic(tmp_path: Path) -> None:
    make_scene(tmp_path / "a")
    make_scene(tmp_path / "b")
    a = run_grass_stage(tmp_path / "a", CIRC, 0.0, **grass_params())
    b = run_grass_stage(tmp_path / "b", CIRC, 0.0, **grass_params())
    assert a == b


def test_grass_rejects_bad_params(tmp_path: Path) -> None:
    make_scene(tmp_path)
    with pytest.raises(ValueError, match="density"):
        run_grass_stage(tmp_path, CIRC, 0.0, **grass_params(density=1.5))
    with pytest.raises(ValueError, match="canopy_attenuation"):
        run_grass_stage(tmp_path, CIRC, 0.0, **grass_params(canopy_attenuation=0.0))
