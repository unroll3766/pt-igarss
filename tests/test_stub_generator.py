"""Tests for the SWC skeleton writer and the stub generator."""

from pathlib import Path

import numpy as np
import pytest

import pt_igarss.generators  # noqa: F401  (registers built-in generators)
from pt_igarss.generators.base import STATUS_ERROR, STATUS_SUCCESS, TreeRecord
from pt_igarss.generators.stub import (
    BRANCH_LENGTH_FACTOR,
    DEFAULT_N_BRANCHES,
    DEFAULT_N_TRUNK_SEGMENTS,
    StubGenerator,
)
from pt_igarss.registry import create_generator, get_generator_class
from pt_igarss.skeleton import (
    BRANCH_ORDER_FIRST_BRANCH,
    BRANCH_ORDER_SECOND_BRANCH,
    BRANCH_ORDER_TRUNK,
    ROOT_PARENT,
    SwcSkeleton,
)


def make_tree(**overrides) -> TreeRecord:
    defaults = dict(tree_uid="0001", dbh=0.30, ht=12.0, tree_code="52", x=5.0, y=5.0)
    defaults.update(overrides)
    return TreeRecord(**defaults)


def generate(tree: TreeRecord | None = None, **param_overrides):
    gen = StubGenerator()
    tree = tree or make_tree()
    params = {**gen.default_params(tree.tree_code), **param_overrides}
    return gen.generate(tree, params)


def test_stub_is_registered() -> None:
    assert get_generator_class("stub") is StubGenerator
    assert isinstance(create_generator("stub"), StubGenerator)


def test_default_params_general_entry() -> None:
    gen = StubGenerator()
    general = gen.default_params("GENERAL")
    assert general == gen.default_params("any-code")
    assert {"points_per_m2", "n_trunk_segments", "n_branches", "seed"} <= set(general)


def test_generate_success() -> None:
    tree = make_tree()
    result = generate(tree)
    assert result.status == STATUS_SUCCESS
    assert result.generator == "stub"
    assert result.tree_uid == "0001"
    assert result.message == ""
    points = result.points
    assert points is not None
    assert points.xyz.ndim == 2 and points.xyz.shape[1] == 3
    assert len(points.xyz) > 0
    assert points.xyz[:, 2].min() >= -1e-9
    assert points.xyz[:, 2].max() <= tree.ht + 1e-9
    surfaces = points.attributes["surface"]
    assert len(surfaces) == len(points.xyz)
    assert set(np.unique(surfaces)) == {"trunk", "branch"}


def test_points_within_expected_reach() -> None:
    tree = make_tree()
    result = generate(tree)
    radial = np.hypot(result.points.xyz[:, 0], result.points.xyz[:, 1])
    # branch tips reach BRANCH_LENGTH_FACTOR * HT plus the trunk radius
    assert radial.max() <= BRANCH_LENGTH_FACTOR * tree.ht + tree.dbh


def test_skeleton_structure() -> None:
    result = generate()
    skel = result.skeleton
    assert skel is not None
    n_trunk_nodes = DEFAULT_N_TRUNK_SEGMENTS + 1
    assert len(skel.node_id) == n_trunk_nodes + 2 * DEFAULT_N_BRANCHES
    assert (skel.branch_order == BRANCH_ORDER_TRUNK).sum() == n_trunk_nodes
    assert (skel.branch_order == BRANCH_ORDER_FIRST_BRANCH).sum() == 2 * DEFAULT_N_BRANCHES
    assert (skel.parent == ROOT_PARENT).sum() == 1
    assert skel.z.max() == pytest.approx(12.0)


def test_swc_write_format(tmp_path: Path) -> None:
    result = generate()
    path = tmp_path / "tree.swc"
    result.skeleton.write(path)
    lines = [
        line for line in path.read_text().splitlines() if line and not line.startswith("#")
    ]
    assert len(lines) == len(result.skeleton.node_id)
    ids = set()
    parents = []
    for line in lines:
        fields = line.split()
        assert len(fields) == 7  # id type x y z radius parent
        node_id, _type, x, y, z, radius, parent = fields
        ids.add(int(node_id))
        float(x); float(y); float(z); float(radius)  # parseable
        assert int(_type) in (BRANCH_ORDER_TRUNK, BRANCH_ORDER_FIRST_BRANCH)
        parents.append(int(parent))
    assert parents.count(ROOT_PARENT) == 1
    for parent in parents:
        assert parent == ROOT_PARENT or parent in ids


def test_determinism_same_seed() -> None:
    first = generate(seed=42)
    second = generate(seed=42)
    assert np.array_equal(first.points.xyz, second.points.xyz)
    assert np.array_equal(first.skeleton.z, second.skeleton.z)


def test_different_seed_gives_different_points() -> None:
    first = generate(seed=1)
    second = generate(seed=2)
    assert not np.array_equal(first.points.xyz, second.points.xyz)


def test_error_status_on_nonpositive_inputs() -> None:
    for bad in (
        make_tree(dbh=0.0),
        make_tree(ht=-1.0),
        make_tree(dbh=float("nan")),
        make_tree(ht=float("inf")),
    ):
        result = generate(bad)
        assert result.status == STATUS_ERROR
        assert result.points is None
        assert result.skeleton is None
        assert "finite" in result.message


def test_small_tree_below_breast_height() -> None:
    tree = make_tree(dbh=0.05, ht=1.0)
    result = generate(tree)
    assert result.status == STATUS_SUCCESS
    assert result.points.xyz[:, 2].max() <= 1.0 + 1e-9


def test_generate_via_registry() -> None:
    gen = create_generator("stub")
    tree = make_tree(tree_uid="0007")
    result = gen.generate(tree, gen.default_params(tree.tree_code))
    assert result.status == STATUS_SUCCESS
    assert result.tree_uid == "0007"


def test_second_order_branches_opt_in() -> None:
    tree = make_tree()
    n_so = 2
    result = generate(tree, n_second_order=n_so)
    assert result.status == STATUS_SUCCESS
    skel = result.skeleton
    n_first = 2 * DEFAULT_N_BRANCHES
    n_second = 2 * DEFAULT_N_BRANCHES * n_so  # 2 nodes per order-2 branch
    assert (skel.branch_order == BRANCH_ORDER_TRUNK).sum() == DEFAULT_N_TRUNK_SEGMENTS + 1
    assert (skel.branch_order == BRANCH_ORDER_FIRST_BRANCH).sum() == n_first
    assert (skel.branch_order == BRANCH_ORDER_SECOND_BRANCH).sum() == n_second
    assert len(skel.node_id) == (DEFAULT_N_TRUNK_SEGMENTS + 1) + n_first + n_second
    # order-2 nodes attach to order-1 tips or to other order-2 nodes
    index_of = {int(n): i for i, n in enumerate(skel.node_id)}
    n_attach_to_first = 0
    for i in range(len(skel.node_id)):
        if int(skel.branch_order[i]) == BRANCH_ORDER_SECOND_BRANCH:
            parent_order = int(skel.branch_order[index_of[int(skel.parent[i])]])
            assert parent_order in (BRANCH_ORDER_FIRST_BRANCH, BRANCH_ORDER_SECOND_BRANCH)
            if parent_order == BRANCH_ORDER_FIRST_BRANCH:
                n_attach_to_first += 1
    assert n_attach_to_first == DEFAULT_N_BRANCHES * n_so
    # z stays within the tree height (tips are clamped)
    assert result.points.xyz[:, 2].max() <= tree.ht + 1e-9
    assert skel.z.max() <= tree.ht + 1e-9
    # determinism
    again = generate(tree, n_second_order=n_so)
    assert np.array_equal(result.points.xyz, again.points.xyz)
    assert np.array_equal(result.skeleton.node_id, again.skeleton.node_id)


def test_second_order_defaults_off() -> None:
    gen = StubGenerator()
    assert gen.default_params("A")["n_second_order"] == 0
    result = generate(make_tree())  # default params
    assert (result.skeleton.branch_order == BRANCH_ORDER_SECOND_BRANCH).sum() == 0
    assert len(result.skeleton.node_id) == (DEFAULT_N_TRUNK_SEGMENTS + 1) + 2 * DEFAULT_N_BRANCHES


def _skeleton(**overrides) -> SwcSkeleton:
    defaults = dict(
        node_id=np.array([1, 2]),
        branch_order=np.array([0, 0]),
        x=np.array([0.0, 0.0]),
        y=np.array([0.0, 0.0]),
        z=np.array([0.0, 1.0]),
        radius=np.array([0.1, 0.05]),
        parent=np.array([-1, 1]),
    )
    defaults.update(overrides)
    return SwcSkeleton(**defaults)


def test_skeleton_rejects_multiple_roots() -> None:
    with pytest.raises(ValueError, match="exactly one root"):
        _skeleton(parent=np.array([-1, -1]))


def test_skeleton_rejects_unknown_parent() -> None:
    with pytest.raises(ValueError, match="unknown parent"):
        _skeleton(parent=np.array([-1, 99]))


def test_skeleton_rejects_duplicate_ids() -> None:
    with pytest.raises(ValueError, match="unique"):
        _skeleton(node_id=np.array([1, 1]))


def test_skeleton_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError, match="length"):
        _skeleton(z=np.array([0.0]))
