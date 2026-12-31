"""Grass module: generator submodule (the doc's module level is left open).

Populates grass throughout the plot by thinning a candidate point set with a
spatially varying acceptance probability driven by a diamond-square vigor
field. Pipeline position: last — after trees, terrain, and shrubs. Grass
points carry the surface label "grass" only (no per-plant identity; numeric
semantic codes are provisional, see pointcloud_io).

Precedence rule: grass is placed last, so grass points yield to any
already-placed non-ground point (tree or shrub).

Artifacts:
    plot/plot_grass.laz    scene cloud + surviving grass points
    grass_log.json         parameters, candidate/accepted counts, attenuation
                           statistics, occupied-voxel volume estimate

Deviations from the doc, flagged for the owner:
- Tree canopy footprints are circles derived from each tree's latest cloud
  (max radial extent of its points from the trunk position); the doc leaves
  the footprint shape open.
- Grass volume is logged as occupied voxels x voxel volume in grass_log.json;
  the plot database it would update is tabled.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from pt_igarss.generators.base import PointCloud
from pt_igarss.pipeline import latest_scene_path
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.spatial import GridIndex
from pt_igarss.terrain import GridField, elevation_at, noise_field
from pt_igarss.tree_list import PlotGeometry

SURFACE_GRASS = "grass"
PLOT_GRASS_NAME = "plot_grass.laz"
GRASS_LOG_NAME = "grass_log.json"

_DEFAULT_PROXIMITY_TOLERANCE_M = 0.05
_VIGOR_CELL_M = 0.5


def _merge_clouds(clouds: list[PointCloud]) -> PointCloud:
    xyz = np.vstack([c.xyz for c in clouds])
    surfaces = np.concatenate([np.asarray(c.attributes["surface"]) for c in clouds])
    return PointCloud(xyz=xyz, attributes={"surface": surfaces})


def _inside_footprint(plot: PlotGeometry, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if plot.shape == "circular":
        r = float(plot.radius)
        return np.hypot(x - r, y - r) <= r
    return (x >= 0.0) & (x <= float(plot.length)) & (y >= 0.0) & (y <= float(plot.width))


def _tree_canopy_radii(output_dir: Path, tree_db: pd.DataFrame) -> np.ndarray:
    """Canopy radius per tree: max radial extent of the tree's latest cloud
    (trimmed if present, else placed) from its trunk position."""
    trimmed_dir = output_dir / "individual_trees" / "trimmed"
    placed_dir = output_dir / "individual_trees" / "placed"
    radii = []
    for _, row in tree_db.iterrows():
        uid = str(row["TREE_UID"])
        candidates = sorted(trimmed_dir.glob(f"{uid}_TRIMMED.laz")) or sorted(
            placed_dir.glob(f"{uid}_PLACED.laz")
        )
        if not candidates:
            radii.append(0.0)
            continue
        cloud = read_laz(candidates[0])
        r = np.hypot(cloud.xyz[:, 0] - float(row["X"]), cloud.xyz[:, 1] - float(row["Y"]))
        radii.append(float(r.max()) if len(r) else 0.0)
    return np.asarray(radii)


def run_grass_stage(
    output_dir: str | Path,
    plot: PlotGeometry,
    ground: float | GridField,
    density: float,
    height_range: tuple[float, float],
    vigor_patch_scale: float,
    canopy_attenuation: float,
    candidate_density: float,
    voxel_size: float,
    proximity_tolerance: float = _DEFAULT_PROXIMITY_TOLERANCE_M,
    seed: int = 0,
) -> dict:
    """Grass generator submodule. Reads the latest plot scene cloud, the
    latest tree database, and the shrub database (if any) from the output
    directory; writes plot/plot_grass.laz and grass_log.json. Returns a
    summary dict.

    Acceptance probability per candidate: p = clip(density * D * attenuation^n,
    0, 1) with D the vigor field in [0, 1] and n the number of overlapping
    tree-canopy circles plus shrub base ellipses. Accepted blade height
    h = lo + (hi - lo) * D; z = ground(x, y) + h * u^2 with u ~ U(0, 1),
    biasing points toward the blade base.
    """
    if not 0.0 <= density <= 1.0:
        raise ValueError(f"density must be in [0, 1], got {density}")
    if len(height_range) != 2 or height_range[0] < 0 or height_range[1] < height_range[0]:
        raise ValueError(f"height_range must be [lo, hi] with 0 <= lo <= hi, got {height_range}")
    if not 0.0 < canopy_attenuation <= 1.0:
        raise ValueError(f"canopy_attenuation must be in (0, 1], got {canopy_attenuation}")
    if candidate_density <= 0 or voxel_size <= 0:
        raise ValueError("candidate_density and voxel_size must be positive")
    output_dir = Path(output_dir)
    rng = np.random.default_rng(seed)
    ext_x, ext_y = plot.extents()
    plot_area = (
        float(np.pi * float(plot.radius) ** 2)
        if plot.shape == "circular"
        else float(ext_x) * float(ext_y)
    )

    scene = read_laz(latest_scene_path(output_dir))

    # vigor field D(x, y) in [0, 1]
    vigor = noise_field(plot, patch_scale_m=vigor_patch_scale, cell_size_m=_VIGOR_CELL_M, seed=seed)

    # candidates uniform over the bounding box, clipped to the footprint
    n_candidates = max(1, int(round(candidate_density * ext_x * ext_y)))
    cx = rng.uniform(0.0, ext_x, n_candidates)
    cy = rng.uniform(0.0, ext_y, n_candidates)
    inside = _inside_footprint(plot, cx, cy)
    cx, cy = cx[inside], cy[inside]
    n_footprint = int(len(cx))

    d = vigor.sample(cx, cy)

    # overlapping footprints: tree canopy circles + shrub base ellipses
    n_overlap = np.zeros(len(cx), dtype=np.int64)
    tree_db_path = output_dir / "individual_trees_trimmed.parquet"
    if not tree_db_path.exists():
        tree_db_path = output_dir / "individual_trees_placed.parquet"
    attenuation_stats = {"tree_canopy_overlaps": 0, "shrub_overlaps": 0}
    if tree_db_path.exists():
        tree_db = pd.read_parquet(tree_db_path)
        radii = _tree_canopy_radii(output_dir, tree_db)
        for (_, row), radius in zip(tree_db.iterrows(), radii):
            if radius <= 0:
                continue
            hit = np.hypot(cx - float(row["X"]), cy - float(row["Y"])) <= radius
            n_overlap += hit
            attenuation_stats["tree_canopy_overlaps"] += int(hit.sum())
    shrub_db_path = output_dir / "individual_shrubs.parquet"
    if shrub_db_path.exists():
        shrub_db = pd.read_parquet(shrub_db_path)
        for _, row in shrub_db.iterrows():
            dx = cx - float(row["X"])
            dy = cy - float(row["Y"])
            theta = np.deg2rad(float(row["ROTATION_DEG"]))
            c, s = np.cos(theta), np.sin(theta)
            u = (dx * c + dy * s) / (float(row["LENGTH"]) / 2.0)
            v = (-dx * s + dy * c) / (float(row["WIDTH"]) / 2.0)
            hit = (u * u + v * v) <= 1.0
            n_overlap += hit
            attenuation_stats["shrub_overlaps"] += int(hit.sum())

    p = np.clip(density * d * canopy_attenuation ** n_overlap, 0.0, 1.0)
    accepted = rng.uniform(size=len(cx)) < p
    cx, cy, d = cx[accepted], cy[accepted], d[accepted]

    h = height_range[0] + (height_range[1] - height_range[0]) * d
    u = rng.uniform(size=len(cx))
    z = elevation_at(ground, cx, cy) + h * u**2

    # grass yields to any already-placed non-ground point
    non_ground = ~np.isin(np.asarray(scene.attributes["surface"]), ["ground"])
    removed = 0
    if len(cx) and non_ground.any():
        index = GridIndex(scene.xyz[non_ground], cell=max(proximity_tolerance, 1e-3))
        hit = index.any_within(np.column_stack([cx, cy, z]), proximity_tolerance)
        removed = int(hit.sum())
        cx, cy, z = cx[~hit], cy[~hit], z[~hit]

    grass_cloud = PointCloud(
        xyz=np.column_stack([cx, cy, z]),
        attributes={"surface": np.array([SURFACE_GRASS] * len(cx))},
    )
    if len(cx):
        write_laz(output_dir / "plot" / PLOT_GRASS_NAME, _merge_clouds([scene, grass_cloud]))
    else:
        # no grass survived: keep the scene chain intact with a copy
        write_laz(output_dir / "plot" / PLOT_GRASS_NAME, scene)

    voxels = np.unique(np.floor(grass_cloud.xyz / voxel_size).astype(np.int64), axis=0)
    log = {
        "parameters": {
            "density": density,
            "height_range": list(height_range),
            "vigor_patch_scale": vigor_patch_scale,
            "canopy_attenuation": canopy_attenuation,
            "candidate_density": candidate_density,
            "voxel_size": voxel_size,
            "proximity_tolerance": proximity_tolerance,
            "seed": seed,
        },
        "plot_area_m2": plot_area,
        "candidates_scattered": int(n_candidates),
        "candidates_in_footprint": n_footprint,
        "candidates_accepted": int(accepted.sum()),
        "points_removed_proximity": removed,
        "grass_points": int(len(cx)),
        "attenuation": attenuation_stats,
        "mean_acceptance_probability": float(p.mean()) if len(p) else 0.0,
        "grass_volume_occupied_voxels_m3": float(len(voxels) * voxel_size**3),
        "note": "volume is occupied voxels x voxel volume; the plot database "
        "it would update is tabled",
    }
    (output_dir / GRASS_LOG_NAME).write_text(json.dumps(log, indent=2), encoding="utf-8")
    return {
        "grass_candidates": int(n_candidates),
        "grass_points": int(len(cx)),
        "grass_volume_m3": log["grass_volume_occupied_voxels_m3"],
    }
