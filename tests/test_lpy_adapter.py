"""Tests for the LPy adapter (generic + fir presets, dictionary-driven).

Skipped entirely in environments without openalea.lpy (the main pt-igarss
env); run with the pt-igarss-lpy env's interpreter. Most tests use reduced
tree parameters (SMALL / SMALL_FIR) to keep runtime sane; two tests exercise
the full default parameter sets.
"""

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("openalea.lpy")

import pt_igarss.generators  # noqa: F401  (registers built-in generators)
from pt_igarss.generators.base import STATUS_ERROR, STATUS_SUCCESS, TreeRecord
from pt_igarss.generators.lpy_adapter import LpyGenerator
from pt_igarss.pipeline_runner import run_pipeline_file
from pt_igarss.registry import create_generator, get_generator_class
from pt_igarss.skeleton import ROOT_PARENT

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "trimming_plot"

# Reduced trees for fast tests; default n_iter still covers the shorter chains.
SMALL = {"n_seg": 4, "lat_seg": 1, "lat2_seg": 1}
SMALL_FIR = {"n_seg": 5, "n_whorl": 3, "lat_seg": 2, "lat2_seg": 1, "whorl_prob": 1.0}

# Dictionary selecting the fir preset for tree code "FIR"; everything else
# falls back to GENERAL (generic).
FIR_DICT = {"GENERAL": {"preset": "generic"}, "FIR": {"preset": "fir"}}


def make_tree(**overrides) -> TreeRecord:
    defaults = dict(tree_uid="0001", dbh=0.30, ht=12.0, tree_code="A", x=5.0, y=5.0)
    defaults.update(overrides)
    return TreeRecord(**defaults)


def generate(
    tree: TreeRecord | None = None,
    dictionary: dict | None = None,
    **param_overrides,
):
    """Generate with module params only (the adapter merges its own defaults,
    layered with the dictionary entry for the tree's code)."""
    gen = LpyGenerator(dictionary=dictionary)
    tree = tree or make_tree()
    return gen.generate(tree, param_overrides)


def test_lpy_is_registered() -> None:
    assert get_generator_class("lpy") is LpyGenerator
    assert isinstance(create_generator("lpy"), LpyGenerator)


def test_default_params_without_dictionary() -> None:
    gen = LpyGenerator()
    assert gen.default_params("any-code")["preset"] == "generic"
    assert gen.default_params("FIR")["preset"] == "generic"  # no dictionary
    assert gen.default_params("any-code")["points_per_m2"] == 500.0


def test_default_params_dictionary_driven() -> None:
    gen = LpyGenerator(dictionary=FIR_DICT)
    assert gen.default_params("FIR")["preset"] == "fir"
    assert gen.default_params("other")["preset"] == "generic"  # GENERAL fallback
    # numeric overrides from the dictionary entry flow through
    gen = LpyGenerator(
        dictionary={
            "GENERAL": {"preset": "generic"},
            "SW": {"DESCRIPTION": "doc only", "preset": "fir", "droop": 12.0, "n_whorl": 5},
        }
    )
    params = gen.default_params("SW")
    assert params["preset"] == "fir"
    assert params["droop"] == 12.0
    assert params["n_whorl"] == 5
    assert params["points_per_m2"] == 500.0  # built-in default underneath
    assert "DESCRIPTION" not in params  # documentation metadata, not a parameter


def test_generate_success_generic() -> None:
    tree = make_tree()
    result = generate(tree, **SMALL)
    assert result.status == STATUS_SUCCESS, result.message
    assert result.generator == "lpy"
    points = result.points
    assert points is not None and len(points.xyz) > 0
    assert points.xyz[:, 2].min() >= -1e-9
    assert points.xyz[:, 2].max() <= tree.ht + 1e-6
    surfaces = points.attributes["surface"]
    assert set(np.unique(surfaces)) == {"trunk", "branch", "foliage"}
    skel = result.skeleton
    assert skel is not None
    assert (skel.parent == ROOT_PARENT).sum() == 1
    root = int(np.flatnonzero(skel.parent == ROOT_PARENT)[0])
    assert skel.x[root] == pytest.approx(0.0, abs=1e-9)
    assert skel.y[root] == pytest.approx(0.0, abs=1e-9)
    assert skel.z[root] == pytest.approx(0.0, abs=1e-9)


def test_generate_success_fir() -> None:
    tree = make_tree(tree_code="FIR")
    result = generate(tree, dictionary=FIR_DICT, **SMALL_FIR)
    assert result.status == STATUS_SUCCESS, result.message
    orders = set(int(v) for v in np.unique(result.skeleton.branch_order))
    assert orders == {0, 1, 2}
    assert set(np.unique(result.points.attributes["surface"])) == {
        "trunk",
        "branch",
        "foliage",
    }


def test_generate_default_params_generic() -> None:
    """Full default parameter set (slower; guards the defaults path)."""
    result = generate(make_tree())
    assert result.status == STATUS_SUCCESS, result.message
    assert result.points.xyz[:, 2].max() <= 12.0 + 1e-6
    assert result.skeleton.z.max() == pytest.approx(12.0, abs=1e-6)


def test_generate_default_params_fir() -> None:
    result = generate(
        make_tree(tree_code="FIR", ht=15.0, dbh=0.40), dictionary=FIR_DICT
    )
    assert result.status == STATUS_SUCCESS, result.message
    assert result.points.xyz[:, 2].max() <= 15.0 + 1e-6
    assert result.skeleton.z.max() == pytest.approx(15.0, abs=1e-6)


def test_determinism_same_seed() -> None:
    first = generate(seed=42, **SMALL)
    second = generate(seed=42, **SMALL)
    assert first.status == second.status == STATUS_SUCCESS
    assert np.array_equal(first.points.xyz, second.points.xyz)
    assert np.array_equal(first.skeleton.z, second.skeleton.z)
    assert np.array_equal(first.skeleton.node_id, second.skeleton.node_id)


def test_different_seed_gives_different_tree() -> None:
    first = generate(seed=1, **SMALL)
    second = generate(seed=2, **SMALL)
    assert first.status == second.status == STATUS_SUCCESS
    assert not np.array_equal(first.points.xyz, second.points.xyz)
    same_structure = np.array_equal(first.skeleton.node_id, second.skeleton.node_id) and (
        np.array_equal(first.skeleton.z, second.skeleton.z)
    )
    assert not same_structure  # branch counts/lengths are stochastic


def test_crown_within_ht_across_seeds() -> None:
    tree = make_tree()
    for seed in range(3):
        result = generate(tree, seed=seed, **SMALL)
        assert result.status == STATUS_SUCCESS, result.message
        assert result.points.xyz[:, 2].max() <= tree.ht + 1e-6
        assert result.skeleton.z.max() <= tree.ht + 1e-6
        # the main axis tops out at exactly HT
        assert result.skeleton.z.max() == pytest.approx(tree.ht, abs=1e-6)


def test_generic_internode_lengths_varied_and_sum_to_ht() -> None:
    result = generate(make_tree(), **SMALL)
    assert result.status == STATUS_SUCCESS, result.message
    skel = result.skeleton
    trunk_z = np.sort(skel.z[skel.branch_order == 0])
    seg_lengths = np.diff(trunk_z)
    assert seg_lengths.std() > 0.05 * seg_lengths.mean()  # scattered, not uniform
    assert trunk_z.max() == pytest.approx(12.0, abs=1e-6)  # sums to exactly HT


def test_fir_whorls_droop_and_crown_base() -> None:
    tree = make_tree(tree_code="FIR", ht=15.0, dbh=0.40)
    # Explicit droop: this test pins the droop mechanism, not the tuned
    # defaults (at the tuned droop=2.0 with branch_angle=88 the first
    # lateral internode rises slightly above horizontal).
    params = {**SMALL_FIR, "crown_base": 0.25, "droop": 8.0, "droop2": 10.0}
    result = generate(tree, dictionary=FIR_DICT, **params)
    assert result.status == STATUS_SUCCESS, result.message
    skel = result.skeleton
    index_of = {int(n): i for i, n in enumerate(skel.node_id)}
    order = skel.branch_order
    # whorls: every trunk node that has order-1 children has exactly n_whorl
    whorl_sizes = {}
    for i in np.flatnonzero(order == 1):
        par = int(skel.parent[i])
        if order[index_of[par]] == 0:
            whorl_sizes[par] = whorl_sizes.get(par, 0) + 1
    assert whorl_sizes, "no whorls found"
    assert set(whorl_sizes.values()) == {3}
    # crown base: order-1 branches attach at or above crown_base * HT
    for i in np.flatnonzero(order == 1):
        par = int(skel.parent[i])
        if order[index_of[par]] == 0:
            assert skel.z[index_of[par]] >= 0.25 * tree.ht - 1e-6
    # droop: lateral edges lose height on average
    dzs = [
        skel.z[i] - skel.z[index_of[int(skel.parent[i])]]
        for i in range(len(skel.node_id))
        if int(skel.parent[i]) in index_of
        and order[i] >= 1
        and order[index_of[int(skel.parent[i])]] >= 1
    ]
    assert dzs and np.mean(dzs) < 0


def test_points_density_param_scales_point_count() -> None:
    sparse = generate(make_tree(), points_per_m2=50.0, **SMALL)
    dense = generate(make_tree(), points_per_m2=500.0, **SMALL)
    assert sparse.status == dense.status == STATUS_SUCCESS
    assert len(dense.points.xyz) > 3 * len(sparse.points.xyz)
    # same seed -> same structure, only sampling density differs
    assert np.array_equal(sparse.skeleton.node_id, dense.skeleton.node_id)


def test_leaves_per_node_scales_foliage_area() -> None:
    """More leaf brackets per site -> more leaf area -> more foliage points
    at fixed points_per_m2; skeleton (branch axes) is unaffected."""
    few = generate(make_tree(), points_per_m2=100.0, leaves_per_node=1, **SMALL)
    many = generate(make_tree(), points_per_m2=100.0, leaves_per_node=6, **SMALL)
    legacy = generate(make_tree(), points_per_m2=100.0, **SMALL)
    assert few.status == many.status == legacy.status == STATUS_SUCCESS

    def foliage_count(result) -> int:
        surf = result.points.attributes["surface"]
        return int(np.sum(surf == "foliage"))

    assert foliage_count(many) > foliage_count(few)
    assert foliage_count(legacy) != foliage_count(many)
    assert np.array_equal(few.skeleton.node_id, many.skeleton.node_id)


def test_density_factors_shift_class_fractions() -> None:
    """Per-class density factors rebalance point fractions without touching
    the skeleton; explicit 1.0 factors reproduce the default cloud exactly."""
    base = generate(make_tree(), points_per_m2=100.0, seed=7, **SMALL)
    explicit = generate(
        make_tree(),
        points_per_m2=100.0,
        seed=7,
        trunk_density_factor=1.0,
        branch_density_factor=1.0,
        foliage_density_factor=1.0,
        **SMALL,
    )
    trunk_boost = generate(
        make_tree(), points_per_m2=100.0, seed=7, trunk_density_factor=4.0, **SMALL
    )
    foliage_cut = generate(
        make_tree(), points_per_m2=100.0, seed=7, foliage_density_factor=0.25, **SMALL
    )
    assert base.status == trunk_boost.status == foliage_cut.status == STATUS_SUCCESS
    assert np.array_equal(base.points.xyz, explicit.points.xyz)

    def frac(result, cls: str) -> float:
        surf = result.points.attributes["surface"]
        return float(np.mean(surf == cls))

    assert frac(trunk_boost, "trunk") > frac(base, "trunk")
    assert frac(foliage_cut, "foliage") < frac(base, "foliage")
    assert np.array_equal(base.skeleton.node_id, trunk_boost.skeleton.node_id)
    assert np.array_equal(base.skeleton.node_id, foliage_cut.skeleton.node_id)


def test_error_status_on_nonpositive_inputs() -> None:
    for bad in (
        make_tree(dbh=0.0),
        make_tree(ht=-1.0),
        make_tree(dbh=float("nan")),
        make_tree(ht=float("inf")),
    ):
        result = generate(bad, **SMALL)
        assert result.status == STATUS_ERROR
        assert result.points is None
        assert result.skeleton is None
        assert "finite" in result.message


def test_error_status_when_derivation_too_short() -> None:
    result = generate(make_tree(), n_iter=2, **SMALL)
    assert result.status == STATUS_ERROR
    assert "n_iter" in result.message


def test_error_status_on_unknown_preset() -> None:
    result = generate(
        make_tree(), dictionary={"GENERAL": {"preset": "bogus"}}, **SMALL
    )
    assert result.status == STATUS_ERROR
    assert "preset" in result.message


def test_error_preset_in_module_params() -> None:
    """preset is dictionary-only; module params must not set it."""
    result = generate(make_tree(), preset="fir", **SMALL)
    assert result.status == STATUS_ERROR
    assert "dictionary" in result.message


def test_generate_via_registry() -> None:
    gen = create_generator("lpy")
    tree = make_tree(tree_uid="0007")
    result = gen.generate(tree, SMALL)
    assert result.status == STATUS_SUCCESS, result.message
    assert result.tree_uid == "0007"


def test_pipeline_end_to_end(tmp_path: Path) -> None:
    """Full pipeline via the JSON runner: lpy generator + dictionary + trimming."""
    dictionary = tmp_path / "dict.json"
    dictionary.write_text(json.dumps(FIR_DICT))
    spec = {
        "output_dir": str(tmp_path / "out"),
        "pipeline": [
            {
                "type": "tree_list",
                "csv": str(FIXTURE_DIR / "trees.csv"),
                "config": str(FIXTURE_DIR / "config.json"),
                "max_trees": 2,
            },
            {
                "type": "generate",
                "generator": "lpy",
                "dictionary": "dict.json",
                "params": SMALL,
            },
            {"type": "terrain", "density": 0.05, "seed": 1},
            {"type": "placement", "seed": 1},
            {"type": "trimming", "seed": 1},
        ],
    }
    spec_path = tmp_path / "pipeline.json"
    spec_path.write_text(json.dumps(spec))
    summary = run_pipeline_file(spec_path)
    assert summary["trees_generated"] == summary["trees_in_list"] == 2
    assert summary["trees_placed"] == 2
    assert summary["trees_trimmed"] == 2
    out = tmp_path / "out"
    assert (out / "plot" / "plot_placed.laz").exists()
    assert (out / "plot" / "plot_trimmed.laz").exists()
    assert len(list((out / "individual_trees" / "raw").glob("*_lpy.laz"))) == 2
    assert len(list((out / "individual_tree_skeletons" / "raw").glob("*.swc"))) == 2
