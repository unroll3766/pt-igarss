"""Tests for SWC reading and skeleton transformation."""

from pathlib import Path

import numpy as np
import pytest

from pt_igarss.skeleton import SwcSkeleton


def make_skeleton() -> SwcSkeleton:
    return SwcSkeleton(
        node_id=np.array([1, 2, 3]),
        branch_order=np.array([0, 0, 1]),
        x=np.array([0.0, 0.0, 1.0]),
        y=np.array([0.0, 0.0, 0.0]),
        z=np.array([0.0, 5.0, 6.0]),
        radius=np.array([0.2, 0.1, 0.02]),
        parent=np.array([-1, 1, 2]),
    )


def test_swc_read_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "tree.swc"
    make_skeleton().write(path)
    back = SwcSkeleton.read(path)
    for field in ("node_id", "branch_order", "x", "y", "z", "radius", "parent"):
        assert np.array_equal(getattr(back, field), getattr(make_skeleton(), field)), field


def test_swc_read_skips_comments_and_blanks(tmp_path: Path) -> None:
    path = tmp_path / "tree.swc"
    path.write_text("# comment\n\n1 0 0 0 0 0.2 -1\n# another\n2 0 0 0 5 0.1 1\n")
    skel = SwcSkeleton.read(path)
    assert len(skel.node_id) == 2


def test_swc_read_rejects_malformed_line(tmp_path: Path) -> None:
    path = tmp_path / "bad.swc"
    path.write_text("1 0 0 0 0 0.2\n")
    with pytest.raises(ValueError, match="malformed"):
        SwcSkeleton.read(path)


def test_swc_read_rejects_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.swc"
    path.write_text("# only comments\n")
    with pytest.raises(ValueError, match="no nodes"):
        SwcSkeleton.read(path)


def test_transformed_rotates_then_translates() -> None:
    skel = make_skeleton()
    moved = skel.transformed(90.0, (10.0, 20.0, 100.0))
    # node 3 at (1, 0, 6) rotated 90 deg CCW -> (0, 1, 6), then offset
    assert moved.x[2] == pytest.approx(10.0)
    assert moved.y[2] == pytest.approx(21.0)
    assert moved.z[2] == pytest.approx(106.0)
    # topology and radii unchanged
    assert np.array_equal(moved.parent, skel.parent)
    assert np.array_equal(moved.radius, skel.radius)
    assert np.array_equal(moved.node_id, skel.node_id)
    # original untouched
    assert skel.x[2] == 1.0


def test_transformed_zero_rotation_is_translation() -> None:
    skel = make_skeleton()
    moved = skel.transformed(0.0, (1.0, 2.0, 3.0))
    assert moved.x == pytest.approx(skel.x + 1.0)
    assert moved.y == pytest.approx(skel.y + 2.0)
    assert moved.z == pytest.approx(skel.z + 3.0)


def test_skeleton_rejects_parent_cycle() -> None:
    """A cyclic parent graph with one root elsewhere must be rejected;
    it would otherwise hang consumers like trimming's branch-root walk."""
    with pytest.raises(ValueError, match="cycle"):
        SwcSkeleton(
            node_id=np.array([1, 2, 3]),
            branch_order=np.array([0, 0, 0]),
            x=np.array([0.0, 0.0, 1.0]),
            y=np.array([0.0, 0.0, 0.0]),
            z=np.array([0.0, 5.0, 6.0]),
            radius=np.array([0.2, 0.1, 0.02]),
            parent=np.array([-1, 3, 2]),  # 2 <-> 3 cycle; root 1 separate
        )
