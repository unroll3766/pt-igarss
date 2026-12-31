"""Tests for the shrub module (cover, generator, placement submodules)."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pt_igarss.generators.base import PointCloud
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.shrubs import (
    DB_COLUMNS,
    run_shrub_cover_stage,
    run_shrub_generate_stage,
    run_shrub_place_stage,
)
from pt_igarss.tree_list import PlotGeometry

CIRC = PlotGeometry(shape="circular", center_x=0.0, center_y=0.0, radius=10.0)


def make_tree_db() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "TREE_UID": ["0001"],
            "X": [10.0],
            "Y": [10.0],
            "Z": [0.0],
            "DBH": [0.4],
            "HT": [12.0],
            "TREE_CODE": ["A"],
        }
    )


def test_cover_places_shrubs_on_cells_deterministically(tmp_path: Path) -> None:
    a = run_shrub_cover_stage(
        tmp_path / "a", CIRC, None, 0.0,
        target_cover=0.5, cell_resolution=5.0, tree_distance=0.0, max_tries=3, seed=7,
    )
    b = run_shrub_cover_stage(
        tmp_path / "b", CIRC, None, 0.0,
        target_cover=0.5, cell_resolution=5.0, tree_distance=0.0, max_tries=3, seed=7,
    )
    pd.testing.assert_frame_equal(a, b)
    assert len(a) > 0
    assert a["SHRUB_UID"].is_unique
    assert a["SHRUB_UID"].str.len().eq(4).all()
    # one shrub per cell: no two centroids in the same 5 m cell
    cells = set(
        zip((a["X"] // 5.0).astype(int), (a["Y"] // 5.0).astype(int))
    )
    assert len(cells) == len(a)
    # all centroids inside the disc (local centre (10, 10), radius 10)
    assert (np.hypot(a["X"] - 10.0, a["Y"] - 10.0) <= 10.0).all()
    assert (a["Z"] == 0.0).all()
    log = json.loads((tmp_path / "a" / "shrub_cover_log.json").read_text())
    assert log["placed_shrubs"] == len(a)
    assert log["eligible_cells"] > 0


def test_cover_respects_tree_exclusion(tmp_path: Path) -> None:
    shrubs = run_shrub_cover_stage(
        tmp_path, CIRC, make_tree_db(), 0.0,
        target_cover=1.0, cell_resolution=2.0, tree_distance=3.0, max_tries=5, seed=3,
    )
    # mask radius = DBH/2 + tree_distance = 3.2 m around (10, 10)
    dist = np.hypot(shrubs["X"] - 10.0, shrubs["Y"] - 10.0)
    assert (dist >= 3.2 - 1e-9).all()


def test_cover_rejects_unimplemented_pattern(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not implemented"):
        run_shrub_cover_stage(
            tmp_path, CIRC, None, 0.0,
            target_cover=0.5, cell_resolution=5.0, tree_distance=0.0,
            max_tries=3, pattern="clustered",
        )


def make_shrub_list(tmp_path: Path, n: int = 3) -> pd.DataFrame:
    run_shrub_cover_stage(
        tmp_path, CIRC, None, 0.0,
        target_cover=0.3, cell_resolution=5.0, tree_distance=0.0, max_tries=3, seed=11,
    )
    return pd.read_parquet(tmp_path / "shrub_list.parquet")


def generate(tmp_path: Path, shrub_list: pd.DataFrame, **overrides) -> pd.DataFrame:
    params = dict(
        length_range=(0.8, 1.2),
        width_range=(0.6, 1.0),
        height_range=(0.4, 0.8),
        surface_complexity=0.15,
        points_per_m2=100.0,
        voxel_size=0.05,
        seed=5,
    )
    params.update(overrides)
    return run_shrub_generate_stage(tmp_path, shrub_list, **params)


def test_generate_database_and_clouds(tmp_path: Path) -> None:
    shrub_list = make_shrub_list(tmp_path)
    db = generate(tmp_path, shrub_list)
    assert len(db) == len(shrub_list)
    assert list(db.columns) == list(DB_COLUMNS)
    for _, row in db.iterrows():
        expected = 4.0 / 3.0 * np.pi * (row["LENGTH"] / 2) * (row["WIDTH"] / 2) * (row["HEIGHT"] / 2)
        assert row["VOLUME_PRIMITIVE"] == pytest.approx(expected)
        assert row["VOLUME_NOISED"] > 0
        assert 0.0 <= row["ROTATION_DEG"] < 360.0
        cloud = read_laz(tmp_path / "individual_shrubs" / "raw" / f"{row['SHRUB_UID']}.laz")
        assert set(np.unique(cloud.attributes["surface"])) == {"shrub"}
        assert cloud.xyz[:, 2].min() >= -1e-9  # z_local >= 0 contract
        assert len(cloud.xyz) > 0
    assert (tmp_path / "shrub_generator_log.json").exists()


def test_generate_clamps_to_max_width(tmp_path: Path) -> None:
    shrub_list = make_shrub_list(tmp_path)
    shrub_list["MAX_WIDTH"] = 0.5
    shrub_list.to_parquet(tmp_path / "shrub_list.parquet", index=False)
    db = generate(tmp_path, shrub_list)
    assert (db["LENGTH"] <= 0.5 + 1e-9).all()
    assert (db["WIDTH"] <= 0.5 + 1e-9).all()


def test_generate_deterministic(tmp_path: Path) -> None:
    shrub_list = make_shrub_list(tmp_path)
    a = generate(tmp_path / "a", shrub_list)
    b = generate(tmp_path / "b", shrub_list)
    pd.testing.assert_frame_equal(a, b)


def make_scene(tmp_path: Path) -> PointCloud:
    """Ground plane + one trunk column of points at the disc centre."""
    rng = np.random.default_rng(1)
    n = 200
    r = 10.0 * np.sqrt(rng.uniform(size=n))
    theta = rng.uniform(0, 2 * np.pi, n)
    ground = np.column_stack(
        [10.0 + r * np.cos(theta), 10.0 + r * np.sin(theta), np.zeros(n)]
    )
    tz = np.linspace(0.0, 5.0, 50)
    trunk = np.column_stack([np.full(50, 10.0), np.full(50, 10.0), tz])
    xyz = np.vstack([ground, trunk])
    surfaces = np.array(["ground"] * n + ["trunk"] * 50)
    scene = PointCloud(xyz=xyz, attributes={"surface": surfaces})
    write_laz(tmp_path / "plot" / "plot_placed.laz", scene)
    return scene


def test_place_appends_shrubs_and_updates_db(tmp_path: Path) -> None:
    shrub_list = make_shrub_list(tmp_path)
    generate(tmp_path, shrub_list)
    scene = make_scene(tmp_path)
    db = run_shrub_place_stage(tmp_path, CIRC, 0.0, scene, proximity_tolerance=0.05)
    assert len(db) == len(shrub_list)
    assert "VOLUME_PLACED" in db.columns
    merged = read_laz(tmp_path / "plot" / "plot_shrubs.laz")
    assert set(np.unique(merged.attributes["surface"])) == {"ground", "trunk", "shrub"}
    assert (merged.attributes["surface"] == "shrub").sum() > 0
    log = json.loads((tmp_path / "shrub_placement_log.json").read_text())
    assert "footprint_cover" in log and log["footprint_cover"] > 0
    for entry in log["entries"]:
        accounted = (
            entry["points_removed_footprint"]
            + entry["points_removed_below_ground"]
            + entry["points_removed_tree"]
            + entry["points_removed_shrub"]
            + entry["points_kept"]
        )
        assert accounted == entry["points_in"]


def test_place_zero_point_guard_drops_shrub(tmp_path: Path) -> None:
    """A shrub whose every point sits within the proximity tolerance of tree
    points is dropped from the database with a warning."""
    shrub_list = make_shrub_list(tmp_path, n=1)
    # pin the single shrub onto the trunk column
    shrub_list["X"] = 10.0
    shrub_list["Y"] = 10.0
    shrub_list.to_parquet(tmp_path / "shrub_list.parquet", index=False)
    generate(tmp_path, shrub_list, points_per_m2=50.0)
    scene = make_scene(tmp_path)
    db = run_shrub_place_stage(tmp_path, CIRC, 0.0, scene, proximity_tolerance=2.0)
    assert len(db) == 0
    log = json.loads((tmp_path / "shrub_placement_log.json").read_text())
    assert log["entries"][0]["STATUS"] == "DROPPED_NO_POINTS"


def test_cover_min_max_width_rejects_tight_spots(tmp_path: Path) -> None:
    """Candidate points whose available space is below min_max_width are
    rejected and retried elsewhere."""
    tree_db = make_tree_db()
    tree_db.loc[0, "X"] = 10.0
    tree_db.loc[0, "Y"] = 10.0
    common = dict(
        target_cover=1.0, cell_resolution=2.0, tree_distance=0.5, max_tries=8, seed=3,
    )
    loose = run_shrub_cover_stage(tmp_path / "loose", CIRC, tree_db, 0.0, **common)
    strict = run_shrub_cover_stage(
        tmp_path / "strict", CIRC, tree_db, 0.0, min_max_width=1.0, **common
    )
    # every strict shrub keeps at least 1 m of space to mask edge / boundary
    assert (strict["MAX_WIDTH"] >= 1.0 - 1e-9).all()
    # the loose run accepts points the strict run rejects
    assert (loose["MAX_WIDTH"] < 1.0).any()
