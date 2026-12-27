"""Tests for the tree trimming submodule.

Rule tests use hand-built placed-stage scenes (SWC skeletons + center-line
point clouds) so each doc trim rule is exercised in isolation; the fixture
test runs the full slice on the dense 25x25 m plot.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pt_igarss.generators.base import PointCloud
from pt_igarss.pipeline import run_vertical_slice
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.skeleton import ROOT_PARENT, SwcSkeleton
from pt_igarss.tree_list import CONTRACT_COLUMNS
from pt_igarss.trimming import (
    INTERSECTIONS_LOG_NAME,
    TRIMMED_DB_NAME,
    TRIMMED_LOG_NAME,
    run_trimming_stage,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "trimming_plot"


def write_scene(out: Path, uid: str, dbh: float, ht: float, nodes: list[tuple]) -> dict:
    """Write one placed-stage tree. nodes: (id, order, x, y, z, radius, parent)."""
    skel = SwcSkeleton(
        node_id=np.array([n[0] for n in nodes]),
        branch_order=np.array([n[1] for n in nodes]),
        x=np.array([n[2] for n in nodes], dtype=float),
        y=np.array([n[3] for n in nodes], dtype=float),
        z=np.array([n[4] for n in nodes], dtype=float),
        radius=np.array([n[5] for n in nodes], dtype=float),
        parent=np.array([n[6] for n in nodes]),
    )
    (out / "individual_tree_skeletons/placed").mkdir(parents=True, exist_ok=True)
    skel.write(out / f"individual_tree_skeletons/placed/{uid}.swc")

    pos = np.column_stack([skel.x, skel.y, skel.z])
    index_of = {int(n): i for i, n in enumerate(skel.node_id)}
    pts, labels = [], []
    for i in range(len(skel.node_id)):
        parent = int(skel.parent[i])
        if parent == ROOT_PARENT:
            continue
        p0, p1 = pos[index_of[parent]], pos[i]
        for t in np.linspace(0.1, 0.9, 5):
            pts.append(p0 + t * (p1 - p0))
            labels.append("trunk" if int(skel.branch_order[i]) == 0 else "branch")
    cloud = PointCloud(xyz=np.array(pts), attributes={"surface": np.array(labels)})
    (out / "individual_trees/placed").mkdir(parents=True, exist_ok=True)
    write_laz(out / f"individual_trees/placed/{uid}_PLACED.laz", cloud)
    return {"TREE_UID": uid, "DBH": dbh, "HT": ht, "X": 0.0, "Y": 0.0, "Z": 0.0, "TREE_CODE": "A"}


def finalize(out: Path, rows: list[dict]) -> None:
    """Write the placed parquet and a minimal ground cloud."""
    pd.DataFrame(rows, columns=list(CONTRACT_COLUMNS)).to_parquet(
        out / "individual_trees_placed.parquet", index=False
    )
    (out / "plot").mkdir(parents=True, exist_ok=True)
    ground = PointCloud(
        xyz=np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 0.0]]),
        attributes={"surface": np.array(["ground", "ground"])},
    )
    write_laz(out / "plot/plot_ground.laz", ground)


def run_trim(out: Path, tolerance: float = 0.25, seed: int = 0) -> tuple[list, list, pd.DataFrame]:
    db = run_trimming_stage(out, "placed", seed=seed, clearance_tolerance=tolerance)
    intersections = json.loads((out / INTERSECTIONS_LOG_NAME).read_text())
    trimmed_log = json.loads((out / TRIMMED_LOG_NAME).read_text())
    return intersections, trimmed_log, db


def placed_count(out: Path, uid: str) -> int:
    return len(read_laz(out / f"individual_trees/placed/{uid}_PLACED.laz").xyz)


def trimmed_count(out: Path, uid: str) -> int:
    return len(read_laz(out / f"individual_trees/trimmed/{uid}_TRIMMED.laz").xyz)


def trunk_nodes(x: float, y: float, heights: list[float], radii: list[float]) -> list[tuple]:
    nodes = []
    for i, (z, r) in enumerate(zip(heights, radii)):
        nodes.append((i + 1, 0, x, y, z, r, i if i > 0 else ROOT_PARENT))
    return nodes


def test_branch_branch_shorter_branch_trimmed(tmp_path: Path) -> None:
    out = tmp_path / "out"
    # A: branch reach 4.0 m toward +x; B at x=6: branch reach 3.0 m toward -x.
    # Center-lines overlap on x in [3, 4] at z=5 -> collision; B is shorter.
    row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.20, 0.15, 0.05]) + [
        (4, 1, 0.15, 0.0, 5.0, 0.03, 2),
        (5, 1, 4.0, 0.0, 5.0, 0.01, 4),
    ])
    row_b = write_scene(out, "0002", 0.3, 10.0, trunk_nodes(6.0, 0.0, [0, 5, 10], [0.20, 0.15, 0.05]) + [
        (4, 1, 5.85, 0.0, 5.0, 0.03, 2),
        (5, 1, 3.0, 0.0, 5.0, 0.01, 4),
    ])
    finalize(out, [row_a, row_b])

    intersections, trimmed_log, db = run_trim(out)
    assert len(intersections) == 1
    entry = intersections[0]
    assert entry["RULE"] == "branch_branch"
    assert entry["TRIMMED_TREE"] == "0002"  # shorter branch loses
    assert {entry["TREE_UID_1"], entry["TREE_UID_2"]} == {"0001", "0002"}
    assert trimmed_count(out, "0001") == placed_count(out, "0001")  # A untouched
    assert trimmed_count(out, "0002") < placed_count(out, "0002")
    skel_b = SwcSkeleton.read(out / "individual_tree_skeletons/trimmed/0002.swc")
    assert set(skel_b.node_id.tolist()) == {1, 2, 3}  # branch nodes 4, 5 removed
    status = {e["TREE_UID"]: e["STATUS"] for e in trimmed_log}
    assert status["0001"] == "UNCHANGED" and status["0002"] == "TRIMMED"


def test_branch_trunk_branch_trimmed(tmp_path: Path) -> None:
    out = tmp_path / "out"
    # B's branch crosses A's trunk axis at (0, 0, 5).
    row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.20, 0.15, 0.05]))
    row_b = write_scene(out, "0002", 0.3, 8.0, trunk_nodes(3.0, 0.0, [0, 5, 8], [0.15, 0.10, 0.05]) + [
        (4, 1, 2.9, 0.0, 5.0, 0.03, 2),
        (5, 1, -1.0, 0.0, 5.0, 0.01, 4),
    ])
    finalize(out, [row_a, row_b])

    intersections, _, _ = run_trim(out)
    assert len(intersections) == 1
    assert intersections[0]["RULE"] == "branch_trunk"
    assert intersections[0]["TRIMMED_TREE"] == "0002"  # the branch is always trimmed
    assert trimmed_count(out, "0001") == placed_count(out, "0001")
    assert trimmed_count(out, "0002") < placed_count(out, "0002")


def test_trunk_trunk_shorter_trunk_trimmed_above_collision(tmp_path: Path) -> None:
    out = tmp_path / "out"
    # A: vertical trunk, length 10. B: lower trunk far away (x=2), upper segment
    # leaning into A's crown; only the upper segment collides, so B keeps its
    # lower trunk (cut at the colliding segment's child node).
    row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.15, 0.10, 0.05]))
    row_b = write_scene(out, "0002", 0.3, 6.0, [
        (1, 0, 2.0, 0.0, 0.0, 0.15, ROOT_PARENT),
        (2, 0, 2.0, 0.0, 3.0, 0.12, 1),
        (3, 0, 0.1, 0.0, 6.0, 0.05, 2),
    ])
    finalize(out, [row_a, row_b])

    intersections, _, _ = run_trim(out)
    assert len(intersections) == 1
    entry = intersections[0]
    assert entry["RULE"] == "trunk_trunk"
    assert entry["TRIMMED_TREE"] == "0002"  # shorter trunk (6.55 m vs 10 m)
    assert trimmed_count(out, "0001") == placed_count(out, "0001")
    count_b = trimmed_count(out, "0002")
    assert 0 < count_b < placed_count(out, "0002")  # lower trunk survives
    skel_b = SwcSkeleton.read(out / "individual_tree_skeletons/trimmed/0002.swc")
    assert set(skel_b.node_id.tolist()) == {1, 2}
    assert skel_b.z.max() <= 3.0 + 1e-6


def test_trunk_trunk_tie_higher_uid_trimmed_and_empty(tmp_path: Path) -> None:
    out = tmp_path / "out"
    # Identical vertical trunks 0.3 m apart: equal lengths -> tie -> higher UID
    # is cut; the cut is at the base segment so B loses everything (EMPTY).
    row_a = write_scene(out, "0001", 0.3, 6.0, trunk_nodes(0.0, 0.0, [0, 3, 6], [0.15, 0.10, 0.05]))
    row_b = write_scene(out, "0002", 0.3, 6.0, trunk_nodes(0.3, 0.0, [0, 3, 6], [0.15, 0.10, 0.05]))
    finalize(out, [row_a, row_b])

    intersections, trimmed_log, db = run_trim(out, tolerance=0.5)
    assert len(intersections) >= 1
    assert intersections[0]["RULE"] == "trunk_trunk"
    assert intersections[0]["TRIMMED_TREE"] == "0002"  # higher Tree ID on tie
    status = {e["TREE_UID"]: e["STATUS"] for e in trimmed_log}
    assert status["0002"] == "EMPTY"
    assert list(db["TREE_UID"]) == ["0001"]  # EMPTY tree dropped from the DB
    assert not (out / "individual_trees/trimmed/0002_TRIMMED.laz").exists()


def test_clearance_tolerance_controls_detection(tmp_path: Path) -> None:
    def build(out: Path) -> None:
        # Parallel branches 0.1 m apart (y offset), radii sum 0.04 -> clearance 0.06.
        row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.15, 0.10, 0.05]) + [
            (4, 1, 0.1, 0.0, 5.0, 0.02, 2),
            (5, 1, 4.0, 0.0, 5.0, 0.02, 4),
        ])
        row_b = write_scene(out, "0002", 0.3, 10.0, trunk_nodes(6.0, 0.1, [0, 5, 10], [0.15, 0.10, 0.05]) + [
            (4, 1, 5.9, 0.1, 5.0, 0.02, 2),
            (5, 1, 3.0, 0.1, 5.0, 0.02, 4),
        ])
        finalize(out, [row_a, row_b])

    out_low = tmp_path / "low"
    build(out_low)
    intersections, _, _ = run_trim(out_low, tolerance=0.05)
    assert intersections == []  # 0.1 > 0.04 + 0.05

    out_high = tmp_path / "high"
    build(out_high)
    intersections, _, _ = run_trim(out_high, tolerance=0.10)
    assert len(intersections) == 1
    assert intersections[0]["RULE"] == "branch_branch"
    assert intersections[0]["TRIMMED_TREE"] == "0002"  # B's branch is shorter (3.0 vs 4.0)


def test_prefilter_includes_clearance_tolerance(tmp_path: Path) -> None:
    """Regression (adversarial review 2026-12-27): the bounding-sphere
    prefilter must include the clearance tolerance, else near-miss pairs
    beyond sphere contact are never tested no matter how large the
    tolerance. Two 2 m trunks at x=0 and x=2.5: bound spheres (radius 1.05)
    are disjoint (2.5 > 2.1), but the segment gap 2.5 is within
    radii-sum + tolerance when tolerance = 2.5."""

    def build(out: Path) -> None:
        row_a = write_scene(out, "0001", 0.1, 2.0, trunk_nodes(0.0, 0.0, [0, 2], [0.05, 0.05]))
        row_b = write_scene(out, "0002", 0.1, 2.0, trunk_nodes(2.5, 0.0, [0, 2], [0.05, 0.05]))
        finalize(out, [row_a, row_b])

    out_low = tmp_path / "low"
    build(out_low)
    intersections, _, _ = run_trim(out_low, tolerance=0.25)
    assert intersections == []  # 2.5 > 0.10 + 0.25: no collision either phase

    out_high = tmp_path / "high"
    build(out_high)
    intersections, _, _ = run_trim(out_high, tolerance=2.5)
    assert len(intersections) == 1  # old prefilter skipped the pair entirely
    assert intersections[0]["RULE"] == "trunk_trunk"
    # equal trunk lengths -> tie -> higher UID loses, independent of pair order
    assert intersections[0]["TRIMMED_TREE"] == "0002"


def test_no_intersection_nothing_trimmed(tmp_path: Path) -> None:
    out = tmp_path / "out"
    row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.15, 0.10, 0.05]))
    row_b = write_scene(out, "0002", 0.3, 10.0, trunk_nodes(20.0, 0.0, [0, 5, 10], [0.15, 0.10, 0.05]))
    finalize(out, [row_a, row_b])

    intersections, trimmed_log, db = run_trim(out)
    assert intersections == []
    assert all(e["STATUS"] == "UNCHANGED" for e in trimmed_log)
    assert trimmed_count(out, "0001") == placed_count(out, "0001")
    assert trimmed_count(out, "0002") == placed_count(out, "0002")
    assert len(db) == 2


def test_raw_source_stage_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="placed"):
        run_trimming_stage(tmp_path, "raw")


def test_branch_trim_removes_second_order_subtree(tmp_path: Path) -> None:
    """Regression: trimming a first-order branch must remove its order-2
    sub-branches too, leaving a valid skeleton (no orphaned parent links).

    A's branch (reach 2.0 m) carries an order-2 sub-branch attached at its
    start node, outside B's reach so the sub-branch itself never collides;
    B's branch (reach 5.0 m) overlaps A's, so A loses the branch-branch
    comparison and its whole subtree must go.
    """
    out = tmp_path / "out"
    row_a = write_scene(out, "0001", 0.3, 10.0, trunk_nodes(0.0, 0.0, [0, 5, 10], [0.20, 0.15, 0.05]) + [
        (4, 1, 0.15, 0.0, 5.0, 0.03, 2),
        (5, 1, 2.0, 0.0, 5.0, 0.01, 4),
        (6, 2, 0.15, 0.5, 5.5, 0.02, 4),
        (7, 2, 0.15, 1.5, 6.0, 0.01, 6),
    ])
    row_b = write_scene(out, "0002", 0.3, 10.0, trunk_nodes(6.0, 0.0, [0, 5, 10], [0.20, 0.15, 0.05]) + [
        (4, 1, 5.85, 0.0, 5.0, 0.03, 2),
        (5, 1, 1.0, 0.0, 5.0, 0.01, 4),
    ])
    finalize(out, [row_a, row_b])

    intersections, _, _ = run_trim(out)
    assert len(intersections) == 1
    entry = intersections[0]
    assert entry["RULE"] == "branch_branch"
    assert entry["TRIMMED_TREE"] == "0001"  # A's branch is shorter (2.0 vs 5.0)
    # reads back as valid SWC: order-2 nodes 6, 7 removed with their parent branch
    skel_a = SwcSkeleton.read(out / "individual_tree_skeletons/trimmed/0001.swc")
    assert set(skel_a.node_id.tolist()) == {1, 2, 3}
    assert trimmed_count(out, "0001") < placed_count(out, "0001")
    assert trimmed_count(out, "0002") == placed_count(out, "0002")


def test_fixture_with_second_order_branches_end_to_end(tmp_path: Path) -> None:
    out = tmp_path / "out"
    summary = run_vertical_slice(
        FIXTURE_DIR / "trees.csv",
        FIXTURE_DIR / "config.json",
        out,
        ground_density=0.05,
        seed=1,
        trim=True,
        clearance_tolerance=1.0,
        generator_params={"n_branches": 6, "n_second_order": 2},
    )
    assert summary["trees_generated"] == 25
    assert summary["intersections"] > 8  # more than the nb=3 baseline at this tolerance
    # order-2 nodes present in placed skeletons
    raw = SwcSkeleton.read(out / "individual_tree_skeletons/placed/0001.swc")
    assert (raw.branch_order == 2).any()
    # every trimmed skeleton reads back as valid SWC (consistent parent links)
    trimmed_skel_paths = sorted((out / "individual_tree_skeletons/trimmed").glob("*.swc"))
    assert trimmed_skel_paths
    for path in trimmed_skel_paths:
        assert len(SwcSkeleton.read(path).node_id) > 0


def test_fixture_end_to_end(tmp_path: Path) -> None:
    out_a = tmp_path / "out_a"
    summary = run_vertical_slice(
        FIXTURE_DIR / "trees.csv",
        FIXTURE_DIR / "config.json",
        out_a,
        ground_density=0.05,
        seed=1,
        trim=True,
        clearance_tolerance=1.0,
    )
    assert summary["trees_in_list"] == 25
    assert summary["trees_generated"] == 25
    assert summary["intersections"] >= 1
    assert summary["trees_trimmed"] <= 25

    for rel in (
        INTERSECTIONS_LOG_NAME,
        TRIMMED_LOG_NAME,
        TRIMMED_DB_NAME,
        "plot/plot_trimmed.laz",
    ):
        assert (out_a / rel).is_file(), rel

    intersections = json.loads((out_a / INTERSECTIONS_LOG_NAME).read_text())
    for entry in intersections:
        assert {"TREE_UID_1", "TREE_UID_2", "BRANCH_UID_1", "BRANCH_UID_2", "TRIMMED_TREE"} <= set(entry)

    # point conservation: plot_trimmed = ground + trimmed clouds, and trimming
    # removed something
    ground = read_laz(out_a / "plot/plot_ground.laz")
    placed_total = sum(
        len(read_laz(p).xyz) for p in (out_a / "individual_trees/placed").glob("*_PLACED.laz")
    )
    trimmed_total = sum(
        len(read_laz(p).xyz) for p in (out_a / "individual_trees/trimmed").glob("*_TRIMMED.laz")
    )
    plot = read_laz(out_a / "plot/plot_trimmed.laz")
    assert len(plot.xyz) == len(ground.xyz) + trimmed_total
    assert trimmed_total < placed_total

    # determinism: same seed -> identical logs
    out_b = tmp_path / "out_b"
    run_vertical_slice(
        FIXTURE_DIR / "trees.csv",
        FIXTURE_DIR / "config.json",
        out_b,
        ground_density=0.05,
        seed=1,
        trim=True,
        clearance_tolerance=1.0,
    )
    assert (out_a / INTERSECTIONS_LOG_NAME).read_bytes() == (out_b / INTERSECTIONS_LOG_NAME).read_bytes()
    assert (out_a / TRIMMED_LOG_NAME).read_bytes() == (out_b / TRIMMED_LOG_NAME).read_bytes()
