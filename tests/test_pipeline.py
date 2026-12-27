"""End-to-end tests for the vertical-slice pipeline."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pt_igarss.generators.stub import BRANCH_LENGTH_FACTOR
from pt_igarss.pipeline import (
    GENERATOR_LOG_NAME,
    PLACEMENT_LOG_NAME,
    PLACED_DB_NAME,
    RAW_DB_NAME,
    run_vertical_slice,
)
from pt_igarss.pointcloud_io import read_laz
from pt_igarss.skeleton import SwcSkeleton
from pt_igarss.tree_list import CONTRACT_COLUMNS

PLANE_Z = 2.0
SEED = 5


def write_inputs(tmp_path: Path) -> tuple[Path, Path]:
    """Three-tree list (one invalid) + config with a 50x50 m plot at origin."""
    csv = tmp_path / "trees.csv"
    csv.write_text(
        "x,y,d,h,c\n"
        "10,10,0.30,12.0,A\n"
        "30,30,0.40,15.0,A\n"
        "20,20,0.00,10.0,A\n"  # dbh = 0 -> generator ERROR
    )
    config = {
        "column_map": {"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        "dia_unit": "m",
        "plot": {
            "shape": "rectangular",
            "center_x": 25.0,
            "center_y": 25.0,
            "length": 50.0,
            "width": 50.0,
        },
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    return csv, config_path


def run_slice(tmp_path: Path, out_name: str = "out") -> tuple[dict, Path]:
    csv, config = write_inputs(tmp_path)
    out = tmp_path / out_name
    summary = run_vertical_slice(
        csv,
        config,
        out,
        generator="stub",
        ground_density=0.1,
        plane_z=PLANE_Z,
        seed=SEED,
    )
    return summary, out


def test_summary_counts(tmp_path: Path) -> None:
    summary, _ = run_slice(tmp_path)
    assert summary["trees_in_list"] == 3
    assert summary["trees_generated"] == 2  # the dbh=0 tree errored
    assert summary["trees_placed"] == 2
    assert summary["ground_points"] == round(0.1 * 50.0 * 50.0)
    assert summary["ground_z"] == PLANE_Z


def test_all_artifacts_exist(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    expected = [
        "individual_trees/raw/0001_stub.laz",
        "individual_trees/raw/0002_stub.laz",
        "individual_tree_skeletons/raw/0001.swc",
        "individual_tree_skeletons/raw/0002.swc",
        RAW_DB_NAME,
        GENERATOR_LOG_NAME,
        "plot/plot_raw.laz",
        "plot/plot_ground.laz",
        "individual_trees/placed/0001_PLACED.laz",
        "individual_trees/placed/0002_PLACED.laz",
        "individual_tree_skeletons/placed/0001.swc",
        "individual_tree_skeletons/placed/0002.swc",
        PLACED_DB_NAME,
        PLACEMENT_LOG_NAME,
        "plot/plot_placed.laz",
    ]
    for rel in expected:
        assert (out / rel).is_file(), rel
    # the errored tree produced no cloud or skeleton
    assert not (out / "individual_trees/raw/0003_stub.laz").exists()
    assert not (out / "individual_tree_skeletons/raw/0003.swc").exists()


def test_generator_log_records_error(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    log = json.loads((out / GENERATOR_LOG_NAME).read_text())
    assert [e["TREE_UID"] for e in log] == ["0001", "0002", "0003"]
    assert [e["STATUS"] for e in log] == ["SUCCESS", "SUCCESS", "ERROR"]
    assert log[2]["MESSAGE"]
    assert log[0]["TREE_GENERATOR"] == "stub"
    assert "params" in log[0]["GENERATOR_CALL"]


def test_databases(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    raw = pd.read_parquet(out / RAW_DB_NAME)
    assert list(raw.columns) == list(CONTRACT_COLUMNS)
    assert list(raw["TREE_UID"]) == ["0001", "0002"]
    assert (raw["Z"] == 0.0).all()
    placed = pd.read_parquet(out / PLACED_DB_NAME)
    assert list(placed.columns) == list(CONTRACT_COLUMNS)
    assert (placed["Z"] == PLANE_Z).all()  # base elevation after placement
    assert list(placed["X"]) == [10.0, 30.0]


def test_placement_log(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    log = json.loads((out / PLACEMENT_LOG_NAME).read_text())
    assert len(log) == 2
    # z_shift puts the bottom of the *sampled cloud* exactly at ground level;
    # the stub's lowest sampled point is slightly above z=0, so the shift is
    # plane_z minus that small value, not plane_z itself.
    raw_min_z = read_laz(out / "individual_trees/raw/0001_stub.laz").xyz[:, 2].min()
    for entry in log:
        assert 0.0 <= entry["ROTATION_DEG"] < 360.0
        assert entry["Z_SHIFT"] == pytest.approx(PLANE_Z - raw_min_z, abs=1e-9)
        assert entry["POINTS_REMOVED"] == 0  # flat plane: nothing below ground


def test_placed_cloud_geometry(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    placed = read_laz(out / "individual_trees/placed/0001_PLACED.laz")
    xy = placed.xyz[:, :2]
    radial = np.hypot(xy[:, 0] - 10.0, xy[:, 1] - 10.0)
    assert radial.max() <= BRANCH_LENGTH_FACTOR * 12.0 + 0.30 + 1e-3
    assert placed.xyz[:, 2].min() >= PLANE_Z - 1e-6
    assert placed.xyz[:, 2].max() <= PLANE_Z + 12.0 + 1e-3
    assert set(np.unique(placed.attributes["surface"])) == {"trunk", "branch"}


def test_placed_skeleton_matches_cloud_frame(tmp_path: Path) -> None:
    _, out = run_slice(tmp_path)
    skel = SwcSkeleton.read(out / "individual_tree_skeletons/placed/0001.swc")
    cloud = read_laz(out / "individual_trees/placed/0001_PLACED.laz")
    # The skeleton root node sits at model z=0 while the cloud's lowest
    # sampled point is slightly above it; both are shifted by the same
    # z_shift, so their bases agree to within the sampling gap (sub-mm here).
    assert abs(skel.z.min() - cloud.xyz[:, 2].min()) <= 1e-3
    assert skel.z.min() >= PLANE_Z - 1e-3
    assert skel.z.max() <= PLANE_Z + 12.0 + 1e-3
    radial = np.hypot(skel.x - 10.0, skel.y - 10.0)
    assert radial.max() <= BRANCH_LENGTH_FACTOR * 12.0 + 0.30 + 1e-6


def test_plot_placed_merges_ground_and_trees(tmp_path: Path) -> None:
    summary, out = run_slice(tmp_path)
    plot = read_laz(out / "plot/plot_placed.laz")
    ground = read_laz(out / "plot/plot_ground.laz")
    tree_points = sum(
        len(read_laz(p).xyz)
        for p in sorted((out / "individual_trees/placed").glob("*_PLACED.laz"))
    )
    assert len(plot.xyz) == len(ground.xyz) + tree_points
    assert len(ground.xyz) == summary["ground_points"]
    labels = set(np.unique(plot.attributes["surface"]))
    assert labels == {"ground", "trunk", "branch"}


def test_deterministic_per_seed(tmp_path: Path) -> None:
    _, out_a = run_slice(tmp_path, "out_a")
    _, out_b = run_slice(tmp_path, "out_b")
    cloud_a = read_laz(out_a / "plot/plot_placed.laz")
    cloud_b = read_laz(out_b / "plot/plot_placed.laz")
    assert np.allclose(cloud_a.xyz, cloud_b.xyz, atol=1e-9)
    assert np.array_equal(cloud_a.attributes["surface"], cloud_b.attributes["surface"])
    log_a = json.loads((out_a / PLACEMENT_LOG_NAME).read_text())
    log_b = json.loads((out_b / PLACEMENT_LOG_NAME).read_text())
    assert log_a == log_b


def test_slice_requires_plot_geometry(tmp_path: Path) -> None:
    csv, _ = write_inputs(tmp_path)
    config = tmp_path / "noplot.json"
    config.write_text(
        json.dumps(
            {"column_map": {"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"}}
        )
    )
    with pytest.raises(ValueError, match="plot geometry"):
        run_vertical_slice(csv, config, tmp_path / "out")
