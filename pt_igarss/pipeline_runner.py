"""PDAL-style JSON pipeline runner.

The user supplies a JSON file whose "pipeline" array lists stage elements;
each element is a module informed by the prior one through the output
directory's artifacts (the doc's artifact model). Optional modules are
simply omitted from the array. Input paths (csv, config, dictionary) in the
spec resolve relative to the pipeline file's directory; "output_dir"
resolves against the current working directory.

Spec shape:

    {
      "output_dir": "outputs/run1",
      "pipeline": [
        {"type": "tree_list", "csv": "trees.csv", "config": "config.json",
         "max_trees": 10},
        {"type": "generate", "generator": "lpy",
         "dictionary": "lpy_dictionary.json",
         "params": {"seed": 1, "points_per_m2": 500}},
        {"type": "terrain", "plane_z": 0.0, "density": 0.05, "seed": 1},
        {"type": "placement", "seed": 1},
        {"type": "trimming", "clearance_tolerance": 1.0, "seed": 1}
      ]
    }

Stage types register in STAGES below; each handler takes (ctx, params,
base_dir) and returns a dict of outputs merged into ctx for later stages.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from pt_igarss.dictionary import load_dictionary
from pt_igarss.grass import run_grass_stage
from pt_igarss.pipeline import (
    latest_scene_path,
    run_generation,
    run_placement,
    run_terrain_stage,
)
from pt_igarss.pointcloud_io import read_laz
from pt_igarss.shrubs import (
    run_shrub_cover_stage,
    run_shrub_generate_stage,
    run_shrub_place_stage,
)
from pt_igarss.terrain import (
    DEFAULT_DTM_CELL_M,
    DEFAULT_DTM_RELIEF_M,
    DEFAULT_GROUND_DENSITY,
    DEFAULT_PATCH_SCALE_M,
    DEFAULT_ROUGHNESS,
)
from pt_igarss.trimming import (
    DEFAULT_CLEARANCE_TOLERANCE_M,
    INTERSECTIONS_LOG_NAME,
    run_trimming_stage,
)
from pt_igarss.tree_list import TreeListConfig, load_tree_list

StageHandler = Callable[[dict[str, Any], dict[str, Any], Path], dict[str, Any]]


def _resolve(base_dir: Path, value: str) -> Path:
    """Resolve an input path against the pipeline file's directory."""
    p = Path(value)
    return p if p.is_absolute() else base_dir / p


def _required(params: dict[str, Any], key: str, stage: str) -> Any:
    if key not in params:
        raise ValueError(f"stage {stage!r} is missing required parameter {key!r}")
    return params[key]


def _stage_tree_list(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    config = TreeListConfig.from_json(_resolve(base, _required(p, "config", "tree_list")))
    df = load_tree_list(_resolve(base, _required(p, "csv", "tree_list")), config)
    if "max_trees" in p:
        max_trees = int(p["max_trees"])
        if max_trees < 0:
            raise ValueError(
                f"stage 'tree_list': max_trees must be non-negative, got {max_trees}"
            )
        df = df.head(max_trees)
    return {"tree_list": df, "plot": config.plot, "trees_in_list": int(len(df))}


def _stage_generate(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    if "tree_list" not in ctx:
        raise ValueError("stage 'generate' requires a prior 'tree_list' stage")
    generator_kwargs: dict[str, Any] = {}
    if "dictionary" in p:
        generator_kwargs["dictionary"] = load_dictionary(
            _resolve(base, p["dictionary"])
        )
    raw_db = run_generation(
        ctx["tree_list"],
        _required(p, "generator", "generate"),
        ctx["output_dir"],
        params=p.get("params"),
        generator_kwargs=generator_kwargs,
    )
    return {"raw_db": raw_db, "trees_generated": int(len(raw_db))}


def _stage_terrain(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    plot = ctx.get("plot")
    if plot is None:
        raise ValueError(
            "stage 'terrain' requires plot geometry from the 'tree_list' "
            "stage's config"
        )
    info = run_terrain_stage(
        ctx["output_dir"],
        plot,
        density=float(p.get("density", DEFAULT_GROUND_DENSITY)),
        plane_z=float(p.get("plane_z", 0.0)),
        horizontal_jitter=float(p.get("horizontal_jitter", 0.0)),
        vertical_jitter=float(p.get("vertical_jitter", 0.0)),
        seed=int(p.get("seed", 0)),
        dtm=str(p.get("dtm", "plane")),
        relief_m=float(p.get("relief_m", DEFAULT_DTM_RELIEF_M)),
        patch_scale_m=float(p.get("patch_scale_m", DEFAULT_PATCH_SCALE_M)),
        cell_size_m=float(p.get("cell_size_m", DEFAULT_DTM_CELL_M)),
        base_z=float(p.get("base_z", 0.0)),
        roughness=float(p.get("roughness", DEFAULT_ROUGHNESS)),
    )
    outputs = {"ground": info["ground"], "ground_points": info["ground_points"]}
    for key in ("ground_z", "dtm_min", "dtm_max"):
        if key in info:
            outputs[key] = info[key]
    return outputs


def _stage_placement(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    if "raw_db" not in ctx:
        raise ValueError("stage 'placement' requires a prior stage providing 'raw_db'")
    ground = ctx.get("ground", ctx.get("ground_z"))
    if ground is None:
        raise ValueError(
            "stage 'placement' requires a prior stage providing 'ground' (terrain)"
        )
    placed_db = run_placement(
        ctx["output_dir"], ctx["raw_db"], ground, seed=int(p.get("seed", 0))
    )
    return {"placed_db": placed_db, "trees_placed": int(len(placed_db))}


def _stage_trimming(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    if "placed_db" not in ctx:
        raise ValueError("stage 'trimming' requires a prior 'placement' stage")
    trimmed_db = run_trimming_stage(
        ctx["output_dir"],
        str(p.get("source_stage", "placed")),
        seed=int(p.get("seed", 0)),
        clearance_tolerance=float(
            p.get("clearance_tolerance", DEFAULT_CLEARANCE_TOLERANCE_M)
        ),
    )
    log_path = Path(ctx["output_dir"]) / INTERSECTIONS_LOG_NAME
    intersections = len(json.loads(log_path.read_text(encoding="utf-8")))
    return {"trimmed_db": trimmed_db, "trees_trimmed": int(len(trimmed_db)),
            "intersections": intersections}


def _stage_shrub_cover(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    for key in ("plot", "ground"):
        if key not in ctx:
            raise ValueError(f"stage 'shrub_cover' requires a prior stage providing {key!r}")
    tree_db = ctx.get("trimmed_db") if ctx.get("trimmed_db") is not None else ctx.get("placed_db")
    shrub_list = run_shrub_cover_stage(
        ctx["output_dir"],
        ctx["plot"],
        tree_db,
        ctx["ground"],
        target_cover=float(_required(p, "target_cover", "shrub_cover")),
        cell_resolution=float(_required(p, "cell_resolution", "shrub_cover")),
        tree_distance=float(_required(p, "tree_distance", "shrub_cover")),
        max_tries=int(_required(p, "max_tries", "shrub_cover")),
        pattern=str(p.get("pattern", "random")),
        compute_max_width=bool(p.get("compute_max_width", True)),
        min_max_width=float(p.get("min_max_width", 0.0)),
        seed=int(p.get("seed", 0)),
    )
    return {"shrub_list": shrub_list, "shrubs_planned": int(len(shrub_list))}


def _stage_shrub_generate(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    if "shrub_list" not in ctx:
        raise ValueError("stage 'shrub_generate' requires a prior 'shrub_cover' stage")
    shrub_db = run_shrub_generate_stage(
        ctx["output_dir"],
        ctx["shrub_list"],
        length_range=tuple(_required(p, "length_range", "shrub_generate")),
        width_range=tuple(_required(p, "width_range", "shrub_generate")),
        height_range=tuple(_required(p, "height_range", "shrub_generate")),
        surface_complexity=float(_required(p, "surface_complexity", "shrub_generate")),
        points_per_m2=float(_required(p, "points_per_m2", "shrub_generate")),
        voxel_size=float(_required(p, "voxel_size", "shrub_generate")),
        seed=int(p.get("seed", 0)),
    )
    return {"shrub_db": shrub_db, "shrubs_generated": int(len(shrub_db))}


def _stage_shrub_place(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    for key in ("plot", "ground"):
        if key not in ctx:
            raise ValueError(f"stage 'shrub_place' requires a prior stage providing {key!r}")
    scene = read_laz(latest_scene_path(ctx["output_dir"]))
    shrub_db = run_shrub_place_stage(
        ctx["output_dir"],
        ctx["plot"],
        ctx["ground"],
        scene,
        proximity_tolerance=float(p.get("proximity_tolerance", 0.05)),
        below_ground_tolerance=float(p.get("below_ground_tolerance", 1e-6)),
        voxel_size=float(p.get("voxel_size", 0.05)),
    )
    return {"shrubs_placed": int(len(shrub_db))}


def _stage_grass(ctx: dict[str, Any], p: dict[str, Any], base: Path) -> dict[str, Any]:
    for key in ("plot", "ground"):
        if key not in ctx:
            raise ValueError(f"stage 'grass' requires a prior stage providing {key!r}")
    summary = run_grass_stage(
        ctx["output_dir"],
        ctx["plot"],
        ctx["ground"],
        density=float(_required(p, "density", "grass")),
        height_range=tuple(_required(p, "height_range", "grass")),
        vigor_patch_scale=float(_required(p, "vigor_patch_scale", "grass")),
        canopy_attenuation=float(_required(p, "canopy_attenuation", "grass")),
        candidate_density=float(_required(p, "candidate_density", "grass")),
        voxel_size=float(_required(p, "voxel_size", "grass")),
        proximity_tolerance=float(p.get("proximity_tolerance", 0.05)),
        seed=int(p.get("seed", 0)),
    )
    return summary


STAGES: dict[str, StageHandler] = {
    "tree_list": _stage_tree_list,
    "generate": _stage_generate,
    "terrain": _stage_terrain,
    "placement": _stage_placement,
    "trimming": _stage_trimming,
    "shrub_cover": _stage_shrub_cover,
    "shrub_generate": _stage_shrub_generate,
    "shrub_place": _stage_shrub_place,
    "grass": _stage_grass,
}

# Context keys that are stage outputs, not summary material.
_CONTEXT_ONLY_KEYS = {
    "tree_list", "raw_db", "placed_db", "trimmed_db", "plot", "ground",
    "shrub_list", "shrub_db",
}


def run_pipeline(spec: dict[str, Any], base_dir: str | Path = ".") -> dict[str, Any]:
    """Run a pipeline spec (already-loaded JSON object); return a summary.

    Raises ValueError on spec/stage errors with a message naming the stage.
    """
    if not isinstance(spec, dict):
        raise ValueError("pipeline spec must be a JSON object")
    output_dir = spec.get("output_dir")
    if not output_dir:
        raise ValueError("pipeline spec is missing required key 'output_dir'")
    elements = spec.get("pipeline")
    if not isinstance(elements, list) or not elements:
        raise ValueError("pipeline spec needs a non-empty 'pipeline' array")
    base = Path(base_dir)
    ctx: dict[str, Any] = {"output_dir": Path(output_dir)}
    summary: dict[str, Any] = {"output_dir": str(output_dir), "stages": []}
    for element in elements:
        if not isinstance(element, dict) or "type" not in element:
            raise ValueError(f"pipeline element must be an object with a 'type': {element!r}")
        stage_type = str(element["type"])
        handler = STAGES.get(stage_type)
        if handler is None:
            raise ValueError(
                f"unknown stage type {stage_type!r}; known: {sorted(STAGES)}"
            )
        params = {k: v for k, v in element.items() if k != "type"}
        try:
            outputs = handler(ctx, params, base)
        except KeyError as exc:
            # e.g. an unknown generator name from the registry; message must
            # not assume a stage-order problem (owner decision 2026-12-27)
            raise ValueError(f"stage {stage_type!r} failed: {exc}") from exc
        ctx.update(outputs)
        summary["stages"].append(stage_type)
        for key, value in outputs.items():
            if key not in _CONTEXT_ONLY_KEYS and not isinstance(value, pd.DataFrame):
                summary[key] = value
    return summary


def run_pipeline_file(path: str | Path) -> dict[str, Any]:
    """Load a pipeline JSON file and run it; input paths resolve relative to
    the file's directory."""
    path = Path(path)
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"pipeline file {path} is not valid JSON: {exc}") from exc
    return run_pipeline(spec, base_dir=path.parent)
