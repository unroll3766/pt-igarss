"""Tests for the JSON pipeline runner (stub generator; runs in the main env)."""

import json
from pathlib import Path

import pytest

from pt_igarss.pipeline import (
    GENERATOR_LOG_NAME,
    PLACED_DB_NAME,
    PLACEMENT_LOG_NAME,
    RAW_DB_NAME,
)
from pt_igarss.pipeline_runner import run_pipeline, run_pipeline_file
from pt_igarss.trimming import INTERSECTIONS_LOG_NAME, TRIMMED_LOG_NAME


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


def make_spec(tmp_path: Path, stages: list[dict], out_name: str = "out") -> dict:
    return {"output_dir": str(tmp_path / out_name), "pipeline": stages}


def base_stages(tmp_path: Path, trim: bool = False) -> list[dict]:
    stages = [
        {"type": "tree_list", "csv": "trees.csv", "config": "config.json"},
        {"type": "generate", "generator": "stub", "params": {"seed": 5}},
        {"type": "terrain", "density": 0.1, "plane_z": 2.0, "seed": 5},
        {"type": "placement", "seed": 5},
    ]
    if trim:
        stages.append({"type": "trimming", "seed": 5})
    return stages


def test_full_pipeline_with_trimming(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    spec = make_spec(tmp_path, base_stages(tmp_path, trim=True))
    summary = run_pipeline(spec, base_dir=tmp_path)
    assert summary["trees_in_list"] == 3
    assert summary["trees_generated"] == 2  # the dbh=0 tree errored
    assert summary["trees_placed"] == 2
    assert summary["trees_trimmed"] == 2
    assert summary["ground_z"] == 2.0
    assert summary["stages"] == [
        "tree_list",
        "generate",
        "terrain",
        "placement",
        "trimming",
    ]
    out = tmp_path / "out"
    for rel in (
        RAW_DB_NAME,
        GENERATOR_LOG_NAME,
        PLACED_DB_NAME,
        PLACEMENT_LOG_NAME,
        INTERSECTIONS_LOG_NAME,
        TRIMMED_LOG_NAME,
        "plot/plot_raw.laz",
        "plot/plot_ground.laz",
        "plot/plot_placed.laz",
        "plot/plot_trimmed.laz",
    ):
        assert (out / rel).is_file(), rel


def test_omitting_trimming_stage_skips_it(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    summary = run_pipeline(make_spec(tmp_path, base_stages(tmp_path)), base_dir=tmp_path)
    assert "trees_trimmed" not in summary
    assert not (tmp_path / "out" / "plot" / "plot_trimmed.laz").exists()
    assert (tmp_path / "out" / "plot" / "plot_placed.laz").is_file()


def test_max_trees_limits_the_list(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    stages = base_stages(tmp_path)
    stages[0]["max_trees"] = 2
    summary = run_pipeline(make_spec(tmp_path, stages), base_dir=tmp_path)
    assert summary["trees_in_list"] == 2
    assert summary["trees_generated"] == 2


def test_unknown_stage_type_rejected(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    spec = make_spec(tmp_path, [{"type": "bogus"}])
    with pytest.raises(ValueError, match="unknown stage type 'bogus'"):
        run_pipeline(spec, base_dir=tmp_path)


def test_missing_output_dir_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="output_dir"):
        run_pipeline({"pipeline": [{"type": "tree_list"}]}, base_dir=tmp_path)


def test_empty_pipeline_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="non-empty 'pipeline'"):
        run_pipeline({"output_dir": str(tmp_path / "out"), "pipeline": []})


def test_stage_order_error_names_the_stage(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    # placement before generate/terrain: no raw_db or ground_z in context
    spec = make_spec(
        tmp_path,
        [
            {"type": "tree_list", "csv": "trees.csv", "config": "config.json"},
            {"type": "placement"},
        ],
    )
    with pytest.raises(ValueError, match="placement"):
        run_pipeline(spec, base_dir=tmp_path)


def test_generate_requires_tree_list(tmp_path: Path) -> None:
    spec = make_spec(tmp_path, [{"type": "generate", "generator": "stub"}])
    with pytest.raises(ValueError, match="tree_list"):
        run_pipeline(spec, base_dir=tmp_path)


def test_missing_required_param_names_stage_and_key(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    spec = make_spec(tmp_path, [{"type": "tree_list", "csv": "trees.csv"}])
    with pytest.raises(ValueError, match="tree_list.*config"):
        run_pipeline(spec, base_dir=tmp_path)


def test_relative_paths_resolve_against_spec_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Input paths are relative to the pipeline file, not the CWD."""
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    write_inputs(inputs)
    spec_dir = tmp_path / "specs"
    spec_dir.mkdir()
    spec = make_spec(spec_dir, base_stages(spec_dir), out_name="out")
    # output_dir is absolute here; input paths are relative to spec_dir,
    # which does NOT contain the csv/config -- they live in inputs/.
    spec["pipeline"][0]["csv"] = "../inputs/trees.csv"
    spec["pipeline"][0]["config"] = "../inputs/config.json"
    spec_path = spec_dir / "pipeline.json"
    spec_path.write_text(json.dumps(spec))
    monkeypatch.chdir(tmp_path)  # CWD differs from the spec directory
    summary = run_pipeline_file(spec_path)
    assert summary["trees_generated"] == 2
    assert (spec_dir / "out" / "plot" / "plot_placed.laz").is_file()


def test_output_dir_resolves_against_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_inputs(tmp_path)
    monkeypatch.chdir(tmp_path)
    spec = {
        "output_dir": "relative_out",
        "pipeline": [
            {"type": "tree_list", "csv": "trees.csv", "config": "config.json"},
            {"type": "generate", "generator": "stub"},
        ],
    }
    spec_path = tmp_path / "pipeline.json"
    spec_path.write_text(json.dumps(spec))
    run_pipeline_file(spec_path)
    assert (tmp_path / "relative_out" / RAW_DB_NAME).is_file()


def test_dictionary_loaded_and_passed_to_generator(tmp_path: Path) -> None:
    """The stub ignores the dictionary, but the runner must load and pass it
    without error (generator-agnostic spec)."""
    write_inputs(tmp_path)
    dictionary = tmp_path / "dict.json"
    dictionary.write_text(json.dumps({"GENERAL": {"preset": "generic"}}))
    stages = base_stages(tmp_path)
    stages[1]["dictionary"] = "dict.json"
    summary = run_pipeline(make_spec(tmp_path, stages), base_dir=tmp_path)
    assert summary["trees_generated"] == 2


def test_invalid_dictionary_rejected(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    dictionary = tmp_path / "dict.json"
    dictionary.write_text(json.dumps({"FIR": {"preset": "fir"}}))  # no GENERAL
    stages = base_stages(tmp_path)
    stages[1]["dictionary"] = "dict.json"
    with pytest.raises(ValueError, match="GENERAL"):
        run_pipeline(make_spec(tmp_path, stages), base_dir=tmp_path)


def test_invalid_json_spec_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json")
    with pytest.raises(ValueError, match="not valid JSON"):
        run_pipeline_file(path)


def test_unknown_generator_error_is_accurate(tmp_path: Path) -> None:
    """An unknown generator name must not be mislabeled as a stage-order
    problem (regression, owner decision 2026-12-27)."""
    write_inputs(tmp_path)
    spec = make_spec(
        tmp_path,
        [
            {"type": "tree_list", "csv": "trees.csv", "config": "config.json"},
            {"type": "generate", "generator": "bogus"},
        ],
    )
    with pytest.raises(ValueError, match="unknown generator 'bogus'"):
        run_pipeline(spec, base_dir=tmp_path)


def test_negative_max_trees_rejected(tmp_path: Path) -> None:
    """max_trees=-1 previously reached df.head(-1), silently dropping the
    last row (regression, owner decision 2026-12-27)."""
    write_inputs(tmp_path)
    stages = base_stages(tmp_path)
    stages[0]["max_trees"] = -1
    with pytest.raises(ValueError, match="max_trees must be non-negative"):
        run_pipeline(make_spec(tmp_path, stages), base_dir=tmp_path)


def test_full_pipeline_with_vegetation(tmp_path: Path) -> None:
    """All stages: tree list -> generate -> random-DTM terrain -> placement ->
    trimming -> shrub cover/generate/place -> grass."""
    write_inputs(tmp_path)
    stages = base_stages(tmp_path, trim=True)
    stages[2] = {
        "type": "terrain", "density": 0.1, "dtm": "random", "relief_m": 2.0,
        "patch_scale_m": 20.0, "base_z": 1.0, "seed": 5,
    }
    stages.extend(
        [
            {
                "type": "shrub_cover", "target_cover": 0.4, "cell_resolution": 10.0,
                "tree_distance": 1.0, "max_tries": 3, "seed": 5,
            },
            {
                "type": "shrub_generate", "length_range": [0.8, 1.2],
                "width_range": [0.6, 1.0], "height_range": [0.4, 0.8],
                "surface_complexity": 0.15, "points_per_m2": 100.0,
                "voxel_size": 0.05, "seed": 5,
            },
            {"type": "shrub_place", "proximity_tolerance": 0.05, "voxel_size": 0.05},
            {
                "type": "grass", "density": 0.8, "height_range": [0.1, 0.4],
                "vigor_patch_scale": 10.0, "canopy_attenuation": 0.5,
                "candidate_density": 5.0, "voxel_size": 0.1, "seed": 5,
            },
        ]
    )
    spec = make_spec(tmp_path, stages)
    summary = run_pipeline(spec, base_dir=tmp_path)
    assert summary["trees_placed"] == 2
    assert summary["trees_trimmed"] == 2
    assert summary["dtm_min"] >= 1.0 - 1e-9
    assert summary["dtm_max"] <= 3.0 + 1e-9
    assert summary["shrubs_planned"] > 0
    assert summary["shrubs_generated"] == summary["shrubs_planned"]
    assert summary["grass_points"] > 0
    assert summary["stages"] == [
        "tree_list", "generate", "terrain", "placement", "trimming",
        "shrub_cover", "shrub_generate", "shrub_place", "grass",
    ]
    out = tmp_path / "out"
    assert (out / "plot" / "plot_ground.laz").exists()
    assert (out / "plot" / "plot_shrubs.laz").exists()
    assert (out / "plot" / "plot_grass.laz").exists()
    assert (out / "shrub_list.parquet").exists()
    assert (out / "individual_shrubs.parquet").exists()
    assert (out / "shrub_cover_log.json").exists()
    assert (out / "shrub_generator_log.json").exists()
    assert (out / "shrub_placement_log.json").exists()
    assert (out / "grass_log.json").exists()
    # the final scene carries every surface class
    from pt_igarss.pointcloud_io import read_laz

    import numpy as np

    merged = read_laz(out / "plot" / "plot_grass.laz")
    surfaces = set(np.unique(np.asarray(merged.attributes["surface"])))
    # the stub generator emits no foliage class
    assert {"ground", "trunk", "shrub", "grass"} <= surfaces
