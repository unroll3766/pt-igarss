"""Vertical-slice pipeline: generation -> terrain -> placement -> plot output.

Implements the doc's v0.1 "done" criterion: generate >= 2 trees (point cloud
and skeleton), place them on a plane, and create an output. Stages
communicate through the output directory (the doc's artifact model). Within
a run the JSON runner passes stage context in memory; only the trimming
stage re-reads prior artifacts from disk, and re-running a stage re-does its
work (skip-existing resume is not implemented yet).

Output layout under OUTPUT_DIR (doc placeholders made concrete):
    individual_trees/raw/{TREE_UID}_{GENERATOR}.laz   generated trees
    individual_tree_skeletons/raw/{TREE_UID}.swc       generated skeletons
    individual_trees_raw.parquet                       tree database (SUCCESS only)
    generator_log.json                                 per-tree call log
    plot/plot_raw.laz                                  trees at designated (X, Y, Z)
    plot/plot_ground.laz                               flat-plane ground points
    individual_trees/placed/{TREE_UID}_PLACED.laz     rotated/shifted/trimmed trees
    individual_tree_skeletons/placed/{TREE_UID}.swc    placed skeletons
    individual_trees_placed.parquet                    placed tree database
    placement_log.json                                 rotation, z shift, points removed
    plot/plot_placed.laz                               ground + placed trees

Decisions where the doc is blank or inconsistent (flagged for the owner):
- RAW tree files are named {TREE_UID}_{GENERATOR}.laz (outputs section) rather
  than {TREE_UID}.laz (pseudocode); skeletons are .swc, not .json.
- Trees whose generation returns ERROR are excluded from the parquet database
  but recorded in generator_log.json with STATUS ERROR.
- The placed parquet keeps the contract columns; Z is the ground elevation
  the tree base was placed at. Rotation/shift/removal details live in
  placement_log.json.
- Placement ground level is the plane elevation for a flat plane, or the
  lowest DTM elevation under the tree's base disc for a generated DTM;
  below-ground trimming tests against the same surface.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from pt_igarss.generators.base import (
    STATUS_SUCCESS,
    PointCloud,
    TreeRecord,
)
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.registry import create_generator
from pt_igarss.skeleton import SwcSkeleton
from pt_igarss.terrain import (
    DEFAULT_DTM_CELL_M,
    DEFAULT_DTM_RELIEF_M,
    DEFAULT_GROUND_DENSITY,
    DEFAULT_PATCH_SCALE_M,
    DEFAULT_ROUGHNESS,
    GridField,
    elevation_at,
    generate_dtm,
    sample_ground,
    sample_plane,
)
from pt_igarss.trimming import (
    DEFAULT_CLEARANCE_TOLERANCE_M,
    INTERSECTIONS_LOG_NAME,
    run_trimming_stage,
)
from pt_igarss.tree_list import (
    CONTRACT_COLUMNS,
    OPTIONAL_COLUMNS,
    PlotGeometry,
    TreeListConfig,
    load_tree_list,
)

GROUND_EPS = 1e-9  # tolerance for below-ground trimming

# Plot scene clouds in processing order; the vegetation stages chain off the
# most processed one present on disk.
SCENE_CANDIDATES = ("plot_grass.laz", "plot_shrubs.laz", "plot_trimmed.laz", "plot_placed.laz")


def latest_scene_path(output_dir: str | Path) -> Path:
    """Path of the most processed plot scene cloud present on disk."""
    plot_dir = Path(output_dir) / PLOT_DIR
    for name in SCENE_CANDIDATES:
        candidate = plot_dir / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"no plot scene cloud found under {plot_dir}")

RAW_TREES_DIR = Path("individual_trees") / "raw"
PLACED_TREES_DIR = Path("individual_trees") / "placed"
RAW_SKELETONS_DIR = Path("individual_tree_skeletons") / "raw"
PLACED_SKELETONS_DIR = Path("individual_tree_skeletons") / "placed"
PLOT_DIR = Path("plot")
RAW_DB_NAME = "individual_trees_raw.parquet"
PLACED_DB_NAME = "individual_trees_placed.parquet"
GENERATOR_LOG_NAME = "generator_log.json"
PLACEMENT_LOG_NAME = "placement_log.json"


def _merge_clouds(clouds: list[PointCloud]) -> PointCloud:
    """Concatenate point clouds, keeping the surface attribute."""
    xyz = np.vstack([c.xyz for c in clouds])
    surfaces = np.concatenate([np.asarray(c.attributes["surface"]) for c in clouds])
    return PointCloud(xyz=xyz, attributes={"surface": surfaces})


def _db_columns(frame: pd.DataFrame) -> list[str]:
    return [c for c in CONTRACT_COLUMNS if c in frame.columns] + [
        c for c in OPTIONAL_COLUMNS if c in frame.columns
    ]

def run_generation(
    tree_list: pd.DataFrame,
    generator_name: str,
    output_dir: str | Path,
    params: dict | None = None,
    generator_kwargs: dict | None = None,
) -> pd.DataFrame:
    """Tree generator module stage.

    Generates every tree in `tree_list` with the registered generator, writes
    individual LAZ files, skeletons, the raw tree database (SUCCESS trees
    only), the generator log, and plot_raw.laz (trees at their designated
    positions). Returns the raw tree database. `params` are module-level
    params passed through to generate() unmerged (generators merge their own
    defaults); `generator_kwargs` go to the generator constructor (e.g. a
    tree-code dictionary for the lpy generator).
    """
    output_dir = Path(output_dir)
    raw_dir = output_dir / RAW_TREES_DIR
    skel_dir = output_dir / RAW_SKELETONS_DIR
    plot_dir = output_dir / PLOT_DIR
    for directory in (raw_dir, skel_dir, plot_dir):
        directory.mkdir(parents=True, exist_ok=True)

    generator = create_generator(generator_name, **(generator_kwargs or {}))
    log_entries: list[dict] = []
    db_rows: list[dict] = []
    plot_clouds: list[PointCloud] = []

    for _, row in tree_list.iterrows():
        tree = TreeRecord(
            tree_uid=str(row["TREE_UID"]),
            dbh=float(row["DBH"]),
            ht=float(row["HT"]),
            tree_code=str(row["TREE_CODE"]),
            x=float(row["X"]),
            y=float(row["Y"]),
            z=float(row["Z"]),
        )
        result = generator.generate(tree, params or {})
        entry = {
            "TREE_UID": tree.tree_uid,
            "TREE_GENERATOR": generator_name,
            "GENERATOR_CALL": {"params": result.call_params},
            "STATUS": result.status,
        }
        if result.message:
            entry["MESSAGE"] = result.message
        log_entries.append(entry)
        if result.status != STATUS_SUCCESS:
            print(
                f"generation failed for {tree.tree_uid}: {result.message}",
                file=sys.stderr,
            )
            continue
        if result.points is None:
            raise RuntimeError(f"generator returned SUCCESS without points for {tree.tree_uid}")
        write_laz(raw_dir / f"{tree.tree_uid}_{generator_name}.laz", result.points)
        if result.skeleton is not None:
            result.skeleton.write(skel_dir / f"{tree.tree_uid}.swc")
        db_rows.append({c: row[c] for c in _db_columns(tree_list)})
        plot_clouds.append(
            PointCloud(
                xyz=result.points.xyz + np.array([tree.x, tree.y, tree.z]),
                attributes=result.points.attributes,
            )
        )

    raw_db = pd.DataFrame(db_rows, columns=_db_columns(tree_list))
    raw_db.to_parquet(output_dir / RAW_DB_NAME, index=False)
    (output_dir / GENERATOR_LOG_NAME).write_text(
        json.dumps(log_entries, indent=2), encoding="utf-8"
    )
    if plot_clouds:
        write_laz(plot_dir / "plot_raw.laz", _merge_clouds(plot_clouds))
    return raw_db


def run_terrain_stage(
    output_dir: str | Path,
    plot: PlotGeometry,
    density: float = DEFAULT_GROUND_DENSITY,
    plane_z: float = 0.0,
    horizontal_jitter: float = 0.0,
    vertical_jitter: float = 0.0,
    seed: int = 0,
    dtm: str = "plane",
    relief_m: float = DEFAULT_DTM_RELIEF_M,
    patch_scale_m: float = DEFAULT_PATCH_SCALE_M,
    cell_size_m: float = DEFAULT_DTM_CELL_M,
    base_z: float = 0.0,
    roughness: float = DEFAULT_ROUGHNESS,
) -> dict:
    """Terrain stage. Writes plot/plot_ground.laz.

    `dtm="plane"` (default) samples a flat plane at `plane_z`; `dtm="random"`
    generates a diamond-square DTM (`base_z + relief_m * noise`, feature size
    `patch_scale_m`, grid cell `cell_size_m`) and drapes ground points on it.

    Returns {"ground": float | GridField, "ground_points": n} plus "ground_z"
    for a plane or "dtm_min"/"dtm_max" for a random DTM. `ground` is what
    placement and the vegetation stages drape onto.
    """
    output_dir = Path(output_dir)
    plot_dir = output_dir / PLOT_DIR
    plot_dir.mkdir(parents=True, exist_ok=True)
    if dtm == "plane":
        ground: float | GridField = plane_z
        cloud = sample_plane(
            plot,
            density=density,
            plane_z=plane_z,
            horizontal_jitter=horizontal_jitter,
            vertical_jitter=vertical_jitter,
            seed=seed,
        )
    elif dtm == "random":
        ground = generate_dtm(
            plot,
            relief_m=relief_m,
            patch_scale_m=patch_scale_m,
            cell_size_m=cell_size_m,
            base_z=base_z,
            roughness=roughness,
            seed=seed,
        )
        cloud = sample_ground(
            plot,
            ground,
            density=density,
            horizontal_jitter=horizontal_jitter,
            vertical_jitter=vertical_jitter,
            seed=seed,
        )
    else:
        raise ValueError(f"unknown dtm option {dtm!r}; known: 'plane', 'random'")
    write_laz(plot_dir / "plot_ground.laz", cloud)
    info = {"ground": ground, "ground_points": int(len(cloud.xyz))}
    if isinstance(ground, GridField):
        info["dtm_min"] = ground.min()
        info["dtm_max"] = ground.max()
    else:
        info["ground_z"] = float(ground)
    return info


def _tree_base_z(ground: float | GridField, x: float, y: float, base_radius: float) -> float:
    """Lowest ground elevation under the tree's base disc (centre + rim),
    per the doc's placement pseudocode. A plane has a single level."""
    if not isinstance(ground, GridField):
        return float(ground)
    angles = np.linspace(0.0, 2.0 * np.pi, 17)[:-1]  # 16 rim points
    xs = np.concatenate([[x], x + base_radius * np.cos(angles)])
    ys = np.concatenate([[y], y + base_radius * np.sin(angles)])
    return float(ground.sample(xs, ys).min())


def run_placement(
    output_dir: str | Path,
    raw_db: pd.DataFrame,
    ground: float | GridField,
    seed: int = 0,
) -> pd.DataFrame:
    """Placement stage.

    For each tree in the raw database: read its generated cloud from disk,
    rotate it randomly in [0, 360) about its axis, shift it so its base sits
    at the ground elevation under its base disc (the plane level, or the
    lowest DTM elevation under the base circle) centred on (X, Y), trim
    points below the ground surface, and write the placed LAZ, placed
    skeleton, placed database, placement log, and plot_placed.laz (ground +
    placed trees). Returns the placed database.
    """
    output_dir = Path(output_dir)
    raw_dir = output_dir / RAW_TREES_DIR
    placed_dir = output_dir / PLACED_TREES_DIR
    skel_raw_dir = output_dir / RAW_SKELETONS_DIR
    skel_placed_dir = output_dir / PLACED_SKELETONS_DIR
    plot_dir = output_dir / PLOT_DIR
    for directory in (placed_dir, skel_placed_dir, plot_dir):
        directory.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(seed)
    log_entries: list[dict] = []
    db_rows: list[dict] = []
    placed_clouds: list[PointCloud] = []

    for _, row in raw_db.iterrows():
        uid = str(row["TREE_UID"])
        matches = sorted(raw_dir.glob(f"{uid}_*.laz"))
        if len(matches) != 1:
            raise RuntimeError(
                f"expected exactly one raw cloud for {uid} in {raw_dir}, found {len(matches)}"
            )
        cloud = read_laz(matches[0])

        rotation_deg = float(rng.uniform(0.0, 360.0))
        theta = np.deg2rad(rotation_deg)
        cos_t, sin_t = np.cos(theta), np.sin(theta)
        x = cloud.xyz[:, 0] * cos_t - cloud.xyz[:, 1] * sin_t + float(row["X"])
        y = cloud.xyz[:, 0] * sin_t + cloud.xyz[:, 1] * cos_t + float(row["Y"])
        base_z = _tree_base_z(ground, float(row["X"]), float(row["Y"]), float(row["DBH"]) / 2.0)
        z_shift = base_z - float(cloud.xyz[:, 2].min())
        z = cloud.xyz[:, 2] + z_shift

        below = z < elevation_at(ground, x, y) - GROUND_EPS
        points_removed = int(below.sum())
        keep = ~below
        if not keep.any():
            raise RuntimeError(f"all points of {uid} lie below ground; nothing to place")
        placed = PointCloud(
            xyz=np.column_stack([x[keep], y[keep], z[keep]]),
            attributes={"surface": np.asarray(cloud.attributes["surface"])[keep]},
        )
        write_laz(placed_dir / f"{uid}_PLACED.laz", placed)

        skel_matches = sorted(skel_raw_dir.glob(f"{uid}.swc"))
        if skel_matches:
            skeleton = SwcSkeleton.read(skel_matches[0])
            moved = skeleton.transformed(
                rotation_deg, (float(row["X"]), float(row["Y"]), z_shift)
            )
            moved.write(skel_placed_dir / f"{uid}.swc")

        log_entries.append(
            {
                "TREE_UID": uid,
                "ROTATION_DEG": rotation_deg,
                "BASE_Z": base_z,
                "Z_SHIFT": z_shift,
                "POINTS_REMOVED": points_removed,
            }
        )
        db_row = {c: row[c] for c in _db_columns(raw_db)}
        db_row["Z"] = base_z
        db_rows.append(db_row)
        placed_clouds.append(placed)

    placed_db = pd.DataFrame(db_rows, columns=_db_columns(raw_db))
    placed_db.to_parquet(output_dir / PLACED_DB_NAME, index=False)
    (output_dir / PLACEMENT_LOG_NAME).write_text(
        json.dumps(log_entries, indent=2), encoding="utf-8"
    )

    ground = read_laz(plot_dir / "plot_ground.laz")
    write_laz(plot_dir / "plot_placed.laz", _merge_clouds([ground] + placed_clouds))
    return placed_db


def run_vertical_slice(
    tree_list_csv: str | Path,
    config_json: str | Path,
    output_dir: str | Path,
    generator: str = "stub",
    max_trees: int | None = None,
    ground_density: float = DEFAULT_GROUND_DENSITY,
    plane_z: float = 0.0,
    horizontal_jitter: float = 0.0,
    vertical_jitter: float = 0.0,
    seed: int = 0,
    generator_params: dict | None = None,
    trim: bool = False,
    clearance_tolerance: float = DEFAULT_CLEARANCE_TOLERANCE_M,
) -> dict:
    """Run the full vertical slice and return a summary dict."""
    config = TreeListConfig.from_json(config_json)
    if config.plot is None:
        raise ValueError("the vertical slice requires plot geometry in the tree-list config")
    tree_list = load_tree_list(tree_list_csv, config)
    if max_trees is not None:
        tree_list = tree_list.head(max_trees)

    raw_db = run_generation(tree_list, generator, output_dir, generator_params)
    terrain = run_terrain_stage(
        output_dir,
        config.plot,
        density=ground_density,
        plane_z=plane_z,
        horizontal_jitter=horizontal_jitter,
        vertical_jitter=vertical_jitter,
        seed=seed,
    )
    placed_db = run_placement(output_dir, raw_db, terrain["ground"], seed=seed)

    summary = {
        "output_dir": str(output_dir),
        "generator": generator,
        "trees_in_list": int(len(tree_list)),
        "trees_generated": int(len(raw_db)),
        "trees_placed": int(len(placed_db)),
        "ground_points": terrain["ground_points"],
        "ground_z": terrain["ground_z"],
    }
    if trim:
        trimmed_db = run_trimming_stage(
            output_dir, "placed", seed=seed, clearance_tolerance=clearance_tolerance
        )
        intersections = json.loads(
            (Path(output_dir) / INTERSECTIONS_LOG_NAME).read_text(encoding="utf-8")
        )
        summary["trees_trimmed"] = int(len(trimmed_db))
        summary["intersections"] = len(intersections)
        summary["clearance_tolerance"] = clearance_tolerance
    return summary
