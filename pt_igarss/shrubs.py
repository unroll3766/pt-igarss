"""Shrub vegetation module: cover, generator, and placement submodules.

Implements the doc's shrub module (optional, pipeline position after tree
placement/trimming and terrain, before grass). Shrubs are naive irregular
ellipsoids sampled directly as point clouds. Points carry the surface label
"shrub"; per-point SHRUB_ID dimensions are deferred with the parked
point-cloud schema item.

Stage functions communicate through the output directory (the doc's
artifact model):

    shrub_list.parquet                 cover submodule output (one row per shrub)
    shrub_cover_log.json               cover parameters, cell counts, skips
    individual_shrubs/raw/{UID}.laz    generated shrub clouds (local frame)
    individual_shrubs.parquet          shrub database (generator, updated by placement)
    shrub_generator_log.json           per-shrub call params and STATUS
    individual_shrubs/placed/{UID}_PLACED.laz
    shrub_placement_log.json           draping, removals, final volumes
    plot/plot_shrubs.laz               scene cloud + surviving shrub points

Deviations from the doc, flagged for the owner:
- Only the "random" shrub pattern is implemented; "uniform" and "clustered"
  raise (their semantics are TBD in the doc).
- Fully-masked cells are detected by rejection sampling (64 draws per cell),
  not by exact mask geometry.
- Radial noise is a smooth lump field (sum of plane waves in direction
  space) drawn once per shrub, not per-point white noise: white noise makes
  a spiky surface the voxelized-infill volume estimate leaks through, and
  the probe and the exported cloud must sample the same surface.
- `min_max_width` (cover stage) rejects candidate points with too little
  available space, retrying another cell; without it a shrub squeezed
  against a mask edge degenerates to a sliver.
- Numeric semantic codes for shrub/grass are provisional (pointcloud_io).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from pt_igarss.generators.base import PointCloud
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.spatial import GridIndex, voxel_infill_volume
from pt_igarss.terrain import GridField, elevation_at
from pt_igarss.tree_list import PlotGeometry

SURFACE_SHRUB = "shrub"
SHRUB_LIST_NAME = "shrub_list.parquet"
SHRUB_DB_NAME = "individual_shrubs.parquet"
SHRUB_COVER_LOG_NAME = "shrub_cover_log.json"
SHRUB_GENERATOR_LOG_NAME = "shrub_generator_log.json"
SHRUB_PLACEMENT_LOG_NAME = "shrub_placement_log.json"
RAW_SHRUBS_DIR = Path("individual_shrubs") / "raw"
PLACED_SHRUBS_DIR = Path("individual_shrubs") / "placed"
PLOT_SHRUBS_NAME = "plot_shrubs.laz"

UID_ZERO_PADDING = 4
_MASK_REJECTION_DRAWS = 64  # draws per cell before declaring it fully masked
_DEFAULT_PROXIMITY_TOLERANCE_M = 0.05
_DEFAULT_BELOW_GROUND_TOLERANCE_M = 1e-6

LIST_COLUMNS = ("SHRUB_UID", "X", "Y", "Z", "MAX_WIDTH")
DB_COLUMNS = (
    "SHRUB_UID", "X", "Y", "Z", "LENGTH", "WIDTH", "HEIGHT",
    "ROTATION_DEG", "VOLUME_PRIMITIVE", "VOLUME_NOISED",
)


def _inside_footprint(plot: PlotGeometry, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bool mask: points inside the plot footprint (disc or rectangle)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if plot.shape == "circular":
        r = float(plot.radius)
        return np.hypot(x - r, y - r) <= r
    return (x >= 0.0) & (x <= float(plot.length)) & (y >= 0.0) & (y <= float(plot.width))


def _boundary_distance(plot: PlotGeometry, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Distance from (x, y) to the plot boundary (inside the footprint)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if plot.shape == "circular":
        r = float(plot.radius)
        return r - np.hypot(x - r, y - r)
    return np.minimum(
        np.minimum(x, float(plot.length) - x),
        np.minimum(y, float(plot.width) - y),
    )


def _merge_clouds(clouds: list[PointCloud]) -> PointCloud:
    """Concatenate point clouds, keeping the surface attribute."""
    xyz = np.vstack([c.xyz for c in clouds])
    surfaces = np.concatenate([np.asarray(c.attributes["surface"]) for c in clouds])
    return PointCloud(xyz=xyz, attributes={"surface": surfaces})


def run_shrub_cover_stage(
    output_dir: str | Path,
    plot: PlotGeometry,
    tree_db: pd.DataFrame | None,
    ground: float | GridField,
    target_cover: float,
    cell_resolution: float,
    tree_distance: float,
    max_tries: int,
    pattern: str = "random",
    compute_max_width: bool = True,
    min_max_width: float = 0.0,
    seed: int = 0,
) -> pd.DataFrame:
    """Shrub cover submodule: place shrub base centroids on a cell grid to
    hit a target cover fraction. Returns the shrub list DataFrame and writes
    shrub_list.parquet + shrub_cover_log.json.

    Cover is the fraction of eligible cells (centres inside the footprint)
    that receive a shrub, at most one shrub per cell. `tree_distance` is the
    minimum allowed distance from a shrub centroid to the nearest trunk
    circumference (mask radius = DBH/2 + tree_distance per tree). A user
    inventory would bypass this stage and feed the generator directly.
    `min_max_width` (only with compute_max_width) rejects candidate points
    whose available space (MAX_WIDTH) is below it, retrying another cell —
    without it a shrub squeezed against a mask edge degenerates to a sliver.
    """
    if not 0.0 <= target_cover <= 1.0:
        raise ValueError(f"target_cover must be in [0, 1], got {target_cover}")
    if cell_resolution <= 0:
        raise ValueError(f"cell_resolution must be positive, got {cell_resolution}")
    if tree_distance < 0:
        raise ValueError(f"tree_distance must be non-negative, got {tree_distance}")
    if max_tries < 1:
        raise ValueError(f"max_tries must be >= 1, got {max_tries}")
    if pattern != "random":
        raise ValueError(
            f"shrub pattern {pattern!r} is not implemented; only 'random' "
            "(uniform and clustered semantics are TBD in the doc)"
        )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    ext_x, ext_y = plot.extents()

    # cell centres inside the footprint
    nx = max(1, int(np.floor(ext_x / cell_resolution)))
    ny = max(1, int(np.floor(ext_y / cell_resolution)))
    cx = (np.arange(nx) + 0.5) * cell_resolution
    cy = (np.arange(ny) + 0.5) * cell_resolution
    gx, gy = np.meshgrid(cx, cy)
    centres = np.column_stack([gx.ravel(), gy.ravel()])
    eligible = centres[_inside_footprint(plot, centres[:, 0], centres[:, 1])]

    # tree exclusion mask: disc of DBH/2 + tree_distance around each trunk
    if tree_db is not None and len(tree_db):
        tx = tree_db["X"].to_numpy(dtype=float)
        ty = tree_db["Y"].to_numpy(dtype=float)
        mask_r = tree_db["DBH"].to_numpy(dtype=float) / 2.0 + tree_distance
    else:
        tx = ty = mask_r = np.zeros(0)

    def masked(px: np.ndarray, py: np.ndarray) -> np.ndarray:
        m = ~_inside_footprint(plot, px, py)
        for i in range(len(tx)):
            m |= np.hypot(px - tx[i], py - ty[i]) < mask_r[i]
        return m

    n_select = int(round(target_cover * len(eligible)))
    if n_select and not len(eligible):
        print("shrub cover: no eligible cells inside the plot footprint", file=sys.stderr)
    chosen = [int(c) for c in rng.choice(len(eligible), size=n_select, replace=False)] if n_select else []
    assigned = set(chosen)
    used_cells: set[int] = set()
    rows: list[dict] = []
    log_cells: list[dict] = []
    skipped: list[dict] = []

    for cell_idx in chosen:
        attempts = 0
        placed = False
        x = y = width = None
        while True:
            x0 = eligible[cell_idx, 0] - cell_resolution / 2.0
            y0 = eligible[cell_idx, 1] - cell_resolution / 2.0
            px = rng.uniform(x0, x0 + cell_resolution, _MASK_REJECTION_DRAWS)
            py = rng.uniform(y0, y0 + cell_resolution, _MASK_REJECTION_DRAWS)
            free = ~masked(px, py)
            x = y = width = None
            if free.any():
                k = int(np.flatnonzero(free)[0])
                x, y = float(px[k]), float(py[k])
                if compute_max_width:
                    width = float(_boundary_distance(plot, np.array([x]), np.array([y]))[0])
                    for i in range(len(tx)):
                        width = min(width, float(np.hypot(x - tx[i], y - ty[i])) - mask_r[i])
                    width = max(width, 0.0)
                    if width < min_max_width:
                        x = y = width = None  # reject: too little space
            if x is not None:
                placed = True
                break
            attempts += 1
            if attempts > max_tries:
                break
            # a different, not-yet-assigned eligible cell (at most one shrub per cell)
            alternatives = [i for i in range(len(eligible)) if i not in assigned and i not in used_cells]
            if not alternatives:
                break
            cell_idx = int(rng.choice(alternatives))
        if not placed:
            skipped.append({"cell": cell_idx, "attempts": attempts})
            continue
        used_cells.add(cell_idx)
        row = {
            "SHRUB_UID": f"{len(rows) + 1:0{UID_ZERO_PADDING}d}",
            "X": x,
            "Y": y,
            "Z": float(elevation_at(ground, np.array([x]), np.array([y]))[0]),
        }
        if compute_max_width:
            row["MAX_WIDTH"] = width
        rows.append(row)
        log_cells.append({"SHRUB_UID": row["SHRUB_UID"], "cell": cell_idx, "attempts": attempts})

    cols = list(LIST_COLUMNS) if not rows else [c for c in LIST_COLUMNS if c in rows[0]]
    shrub_list = pd.DataFrame(rows, columns=cols)
    shrub_list.to_parquet(output_dir / SHRUB_LIST_NAME, index=False)
    cover_log = {
        "parameters": {
            "target_cover": target_cover,
            "cell_resolution": cell_resolution,
            "tree_distance": tree_distance,
            "max_tries": max_tries,
            "pattern": pattern,
            "seed": seed,
        },
        "total_cells": int(len(centres)),
        "eligible_cells": int(len(eligible)),
        "selected_cells": int(n_select),
        "placed_shrubs": int(len(rows)),
        "cells": log_cells,
        "skipped": skipped,
        "note": "actual footprint cover (sum of shrub base areas / plot area) "
        "is reported in shrub_placement_log.json; shrub sizes are drawn by "
        "the generator stage, after this log is written",
    }
    (output_dir / SHRUB_COVER_LOG_NAME).write_text(json.dumps(cover_log, indent=2), encoding="utf-8")
    return shrub_list


def _ellipsoid_surface_area(length: float, width: float, height: float) -> float:
    """Knud Thomsen approximate surface area of an ellipsoid."""
    a, b, c = length / 2.0, width / 2.0, height / 2.0
    p = 1.6075
    return float(4.0 * np.pi * ((a**p * b**p + a**p * c**p + b**p * c**p) / 3.0) ** (1.0 / p))


def _draw_lump_field(rng: np.random.Generator, waves: int = 6) -> dict[str, np.ndarray]:
    """Random smooth radial-noise field on the unit sphere: a sum of plane
    waves in direction space, normalised to [-1, 1]. Drawn once per shrub so
    the volume probe and the exported cloud sample the same surface. Smooth
    (spatially correlated) noise keeps the surface closed at voxel scale,
    which per-point white noise does not."""
    w = rng.normal(size=(waves, 3))
    w /= np.linalg.norm(w, axis=1, keepdims=True)
    return {
        "w": w,
        "freq": rng.uniform(1.0, 3.0, waves),
        "phase": rng.uniform(0.0, 2.0 * np.pi, waves),
        "amp": rng.uniform(0.5, 1.0, waves),
    }


def _sample_ellipsoid_surface(
    rng: np.random.Generator,
    n: int,
    length: float,
    width: float,
    height: float,
    lump: dict[str, np.ndarray],
    complexity: float,
) -> np.ndarray:
    """Surface points of a noised ellipsoid in the shrub-local frame: base
    centroid at the origin, min z exactly 0 (the doc's z_local >= 0 contract).
    Radial modulation is the smooth lump field scaled by `complexity`,
    clipped to [0.3, 2.0] so it cannot pinch the surface."""
    dirs = rng.normal(size=(n, 3))
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    lump_value = np.zeros(n)
    for w, f, ph, a in zip(lump["w"], lump["freq"], lump["phase"], lump["amp"]):
        lump_value += a * np.sin(f * (dirs @ w) + ph)
    lump_value /= lump["amp"].sum()
    radial = np.clip(1.0 + complexity * lump_value, 0.3, 2.0)
    pts = dirs * radial[:, None] * np.array([length / 2.0, width / 2.0, height / 2.0])
    pts[:, 2] -= pts[:, 2].min()
    return pts


def run_shrub_generate_stage(
    output_dir: str | Path,
    shrub_list: pd.DataFrame,
    length_range: tuple[float, float],
    width_range: tuple[float, float],
    height_range: tuple[float, float],
    surface_complexity: float,
    points_per_m2: float,
    voxel_size: float,
    seed: int = 0,
) -> pd.DataFrame:
    """Shrub generator submodule: irregular ellipsoids sampled as point
    clouds. Returns the shrub database and writes individual_shrubs.parquet,
    per-shrub clouds under individual_shrubs/raw/, and shrub_generator_log.json.

    Clouds are stored in the shrub-local frame (base centroid at the origin,
    z >= 0); placement translates and drapes them. `surface_complexity`
    scales the smooth radial lump field. Volumes: VOLUME_PRIMITIVE is the
    ellipsoid formula, VOLUME_NOISED is voxelized infill of the noised
    surface (dense probe sample so the flood fill cannot leak).
    """
    output_dir = Path(output_dir)
    raw_dir = output_dir / RAW_SHRUBS_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name, rng_ in (("length_range", length_range), ("width_range", width_range), ("height_range", height_range)):
        if len(rng_) != 2 or rng_[0] <= 0 or rng_[1] < rng_[0]:
            raise ValueError(f"{name} must be [lo, hi] with 0 < lo <= hi, got {rng_}")
    if surface_complexity < 0:
        raise ValueError(f"surface_complexity must be non-negative, got {surface_complexity}")
    if points_per_m2 <= 0 or voxel_size <= 0:
        raise ValueError("points_per_m2 and voxel_size must be positive")
    rng = np.random.default_rng(seed)

    db_rows: list[dict] = []
    log_entries: list[dict] = []
    for _, row in shrub_list.iterrows():
        uid = str(row["SHRUB_UID"])
        entry: dict = {"SHRUB_UID": uid, "STATUS": "SUCCESS"}
        max_width = float(row["MAX_WIDTH"]) if "MAX_WIDTH" in row and pd.notna(row["MAX_WIDTH"]) else None
        if max_width is not None and max_width <= 0.0:
            entry["STATUS"] = "ERROR"
            entry["MESSAGE"] = f"MAX_WIDTH {max_width} leaves no room for a shrub"
            log_entries.append(entry)
            print(f"shrub {uid}: {entry['MESSAGE']}", file=sys.stderr)
            continue
        length = float(rng.uniform(*length_range))
        width = float(rng.uniform(*width_range))
        height = float(rng.uniform(*height_range))
        if max_width is not None:
            length = min(length, max_width)
            width = min(width, max_width)
        v_primitive = float(4.0 / 3.0 * np.pi * (length / 2) * (width / 2) * (height / 2))

        # one lump field per shrub: the volume probe and the exported cloud
        # sample the same noised surface
        lump = _draw_lump_field(rng)
        # first pass: noised surface for the volume estimate. Sampled densely
        # (spacing <= voxel/2) so the voxelized shell is closed and the flood
        # fill cannot leak into the interior.
        area = _ellipsoid_surface_area(length, width, height)
        probe_n = max(2048, int(np.ceil(4.0 * area / voxel_size**2)))
        probe = _sample_ellipsoid_surface(rng, probe_n, length, width, height, lump, surface_complexity)
        v_noised = voxel_infill_volume(probe, voxel_size)

        # resample to the target density over the ellipsoid surface area
        n_target = max(1, int(round(points_per_m2 * area)))
        pts = _sample_ellipsoid_surface(rng, n_target, length, width, height, lump, surface_complexity)
        rotation_deg = float(rng.uniform(0.0, 360.0))
        theta = np.deg2rad(rotation_deg)
        cos_t, sin_t = np.cos(theta), np.sin(theta)
        x = pts[:, 0] * cos_t - pts[:, 1] * sin_t
        y = pts[:, 0] * sin_t + pts[:, 1] * cos_t
        cloud = PointCloud(
            xyz=np.column_stack([x, y, pts[:, 2]]),
            attributes={"surface": np.array([SURFACE_SHRUB] * len(pts))},
        )
        write_laz(raw_dir / f"{uid}.laz", cloud)
        db_rows.append(
            {
                "SHRUB_UID": uid,
                "X": float(row["X"]),
                "Y": float(row["Y"]),
                "Z": float(row["Z"]),
                "LENGTH": length,
                "WIDTH": width,
                "HEIGHT": height,
                "ROTATION_DEG": rotation_deg,
                "VOLUME_PRIMITIVE": v_primitive,
                "VOLUME_NOISED": v_noised,
            }
        )
        entry["call"] = {
            "length": length, "width": width, "height": height,
            "surface_complexity": surface_complexity, "points_per_m2": points_per_m2,
            "voxel_size": voxel_size, "rotation_deg": rotation_deg, "n_points": n_target,
        }
        log_entries.append(entry)

    db = pd.DataFrame(db_rows, columns=list(DB_COLUMNS))
    db.to_parquet(output_dir / SHRUB_DB_NAME, index=False)
    (output_dir / SHRUB_GENERATOR_LOG_NAME).write_text(
        json.dumps(log_entries, indent=2), encoding="utf-8"
    )
    return db


def run_shrub_place_stage(
    output_dir: str | Path,
    plot: PlotGeometry,
    ground: float | GridField,
    scene: PointCloud,
    proximity_tolerance: float = _DEFAULT_PROXIMITY_TOLERANCE_M,
    below_ground_tolerance: float = _DEFAULT_BELOW_GROUND_TOLERANCE_M,
    voxel_size: float = 0.05,
) -> pd.DataFrame:
    """Shrub placement submodule: merge generated shrubs into the scene.

    Reads individual_shrubs.parquet and the raw shrub clouds, drapes each
    shrub onto the ground per point (z = z_local + ground(x, y)), clips to
    the plot footprint, removes points below ground, points within
    `proximity_tolerance` of any tree point (trees take precedence), and
    points inside an already-placed shrub's base ellipse (larger shrubs
    claim space first). Returns the updated shrub database and writes
    plot/plot_shrubs.laz, the placed per-shrub clouds, the updated database,
    and shrub_placement_log.json.
    """
    output_dir = Path(output_dir)
    db = pd.read_parquet(output_dir / SHRUB_DB_NAME)
    raw_dir = output_dir / RAW_SHRUBS_DIR
    placed_dir = output_dir / PLACED_SHRUBS_DIR
    placed_dir.mkdir(parents=True, exist_ok=True)

    tree_mask = np.isin(np.asarray(scene.attributes["surface"]), ["trunk", "branch", "foliage"])
    tree_points = scene.xyz[tree_mask]
    tree_index = GridIndex(tree_points, cell=max(proximity_tolerance, 1e-3)) if len(tree_points) else None

    order = db.sort_values("VOLUME_NOISED", ascending=False)
    placed_ellipses: list[tuple[float, float, float, float, float]] = []  # x, y, a, b, cos/sin handled below
    placed_rows: list[dict] = []
    log_entries: list[dict] = []
    shrub_clouds: list[PointCloud] = []

    for _, row in order.iterrows():
        uid = str(row["SHRUB_UID"])
        cloud = read_laz(raw_dir / f"{uid}.laz")
        n_in = int(len(cloud.xyz))
        x = cloud.xyz[:, 0] + float(row["X"])
        y = cloud.xyz[:, 1] + float(row["Y"])
        z_local = cloud.xyz[:, 2]

        keep = _inside_footprint(plot, x, y)
        n_footprint = int((~keep).sum())
        x, y, z_local = x[keep], y[keep], z_local[keep]
        ground_z = elevation_at(ground, x, y)
        z = z_local + ground_z
        keep = z >= ground_z - below_ground_tolerance
        n_below = int((~keep).sum())
        x, y, z = x[keep], y[keep], z[keep]

        if tree_index is not None and len(x):
            hit = tree_index.any_within(np.column_stack([x, y, z]), proximity_tolerance)
            n_tree = int(hit.sum())
            x, y, z = x[~hit], y[~hit], z[~hit]
        else:
            n_tree = 0

        n_shrub = 0
        if len(x) and placed_ellipses:
            inside = np.zeros(len(x), dtype=bool)
            for ex, ey, ea, eb, etheta in placed_ellipses:
                dx = x - ex
                dy = y - ey
                c, s = np.cos(etheta), np.sin(etheta)
                u = (dx * c + dy * s) / ea
                v = (-dx * s + dy * c) / eb
                inside |= (u * u + v * v) <= 1.0
            n_shrub = int(inside.sum())
            x, y, z = x[~inside], y[~inside], z[~inside]

        entry = {
            "SHRUB_UID": uid,
            "points_in": n_in,
            "points_removed_footprint": n_footprint,
            "points_removed_below_ground": n_below,
            "points_removed_tree": n_tree,
            "points_removed_shrub": n_shrub,
            "points_kept": int(len(x)),
        }
        if len(x) == 0:
            entry["STATUS"] = "DROPPED_NO_POINTS"
            log_entries.append(entry)
            print(f"shrub {uid}: no points survive placement; dropped from database", file=sys.stderr)
            continue

        pts = np.column_stack([x, y, z])
        # Surviving points are sparse relative to the voxel size, so this
        # recompute is a rough lower-bound estimate (gaps wider than the
        # closable ~3 voxels leak); VOLUME_NOISED from the generator's dense
        # probe is the better volume figure. See spatial.voxel_infill_volume.
        v_placed = voxel_infill_volume(pts, voxel_size, close_gaps=True)
        entry["VOLUME_PLACED"] = v_placed
        entry["STATUS"] = "SUCCESS"
        log_entries.append(entry)

        placed_cloud = PointCloud(
            xyz=pts, attributes={"surface": np.array([SURFACE_SHRUB] * len(pts))}
        )
        write_laz(placed_dir / f"{uid}_PLACED.laz", placed_cloud)
        shrub_clouds.append(placed_cloud)
        theta = np.deg2rad(float(row["ROTATION_DEG"]))
        placed_ellipses.append(
            (float(row["X"]), float(row["Y"]), float(row["LENGTH"]) / 2.0, float(row["WIDTH"]) / 2.0, theta)
        )
        new_row = dict(row)
        new_row["VOLUME_PLACED"] = v_placed
        new_row["POINTS_REMOVED"] = n_below + n_tree + n_shrub
        placed_rows.append(new_row)

    updated = pd.DataFrame(placed_rows, columns=list(db.columns) + ["VOLUME_PLACED", "POINTS_REMOVED"])
    updated.to_parquet(output_dir / SHRUB_DB_NAME, index=False)
    plot_area = (
        float(np.pi * float(plot.radius) ** 2)
        if plot.shape == "circular"
        else float(plot.length) * float(plot.width)
    )
    footprint_cover = (
        float((np.pi * updated["LENGTH"] / 2.0 * updated["WIDTH"] / 2.0).sum() / plot_area)
        if len(updated)
        else 0.0
    )
    placement_log = {
        "entries": log_entries,
        "plot_area_m2": plot_area,
        "footprint_cover": footprint_cover,
        "note": "footprint_cover = sum of placed shrub base ellipse areas / plot area",
    }
    (output_dir / SHRUB_PLACEMENT_LOG_NAME).write_text(
        json.dumps(placement_log, indent=2), encoding="utf-8"
    )
    if shrub_clouds:
        write_laz(output_dir / "plot" / PLOT_SHRUBS_NAME, _merge_clouds([scene] + shrub_clouds))
    return updated
