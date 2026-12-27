"""Trivial original stub generator, for tests and pipeline shakedown.

Not ecologically meaningful: a tapered trunk (piecewise-linear radius profile
through a base flare, breast height, and the top) plus straight first-order
branches, optionally with second-order branches fanning out from each
first-order tip (opt-in via the n_second_order param, default 0), sampled as
surface points with per-point surface labels, and a matching SWC skeleton.
It exists so the framework's contract, registry, and file formats can be
exercised without an external generator.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from pt_igarss.generators.base import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    GeneratorResult,
    PointCloud,
    TreeGenerator,
    TreeRecord,
)
from pt_igarss.registry import register_generator
from pt_igarss.skeleton import (
    BRANCH_ORDER_FIRST_BRANCH,
    BRANCH_ORDER_SECOND_BRANCH,
    BRANCH_ORDER_TRUNK,
    ROOT_PARENT,
    SwcSkeleton,
)

BREAST_HEIGHT_M = 1.37
BASE_FLARE_FACTOR = 1.3  # base radius as a multiple of DBH/2
TOP_RADIUS_FACTOR = 0.1  # top radius as a multiple of DBH/2
MIN_TOP_RADIUS_M = 0.01
BRANCH_RADIUS_FACTOR = 0.15  # branch radius as a multiple of DBH/2
BRANCH_TIP_RADIUS_FACTOR = 0.5  # tip radius as a multiple of branch radius
BRANCH_LENGTH_FACTOR = 0.25  # branch radial length as a multiple of HT
BRANCH_RISE_FACTOR = 0.15  # branch tip rise as a multiple of HT
ORDER2_LENGTH_FACTOR = 0.5  # order-2 branch length as a multiple of parent branch length
ORDER2_TILT_DEG = 45.0  # angle between parent and order-2 branch directions
ORDER2_RADIUS_FACTOR = 0.6  # order-2 radius as a multiple of parent branch radius
ORDER2_ANGLE_JITTER_RAD = 0.3  # random jitter on the order-2 fan angle
DEFAULT_POINTS_PER_M2 = 200.0
DEFAULT_N_TRUNK_SEGMENTS = 4
DEFAULT_N_BRANCHES = 3
DEFAULT_N_SECOND_ORDER = 0  # order-2 branches per first-order branch tip (opt-in)
DEFAULT_SEED = 0
SURFACE_TRUNK = "trunk"
SURFACE_BRANCH = "branch"


def _radius_profile(dbh: float, ht: float) -> tuple[np.ndarray, np.ndarray]:
    """Control points (z, r) of the trunk radius profile, z ascending."""
    r_base = dbh / 2.0 * BASE_FLARE_FACTOR
    r_top = max(dbh / 2.0 * TOP_RADIUS_FACTOR, MIN_TOP_RADIUS_M)
    if ht > BREAST_HEIGHT_M:
        return (
            np.array([0.0, BREAST_HEIGHT_M, ht]),
            np.array([r_base, dbh / 2.0, r_top]),
        )
    return np.array([0.0, ht]), np.array([r_base, r_top])


def _sample_frustum(
    rng: np.random.Generator,
    z0: float,
    r0: float,
    z1: float,
    r1: float,
    density: float,
) -> np.ndarray:
    """Sample points uniformly on a cone frustum's lateral surface.

    Height parameter t is drawn with density proportional to the local
    circumference (inverse-CDF of the linear radius profile), so points are
    uniform per unit surface area.
    """
    slant = float(np.hypot(z1 - z0, r1 - r0))
    area = np.pi * (r0 + r1) * slant
    n = max(1, int(round(area * density)))
    u = rng.uniform(size=n)
    if abs(r1 - r0) < 1e-12:
        t = u
    else:
        a = 0.5 * (r1 - r0)
        b = r0
        c = -u * (r0 + 0.5 * (r1 - r0))
        t = (-b + np.sqrt(b * b - 4.0 * a * c)) / (2.0 * a)
    theta = rng.uniform(0.0, 2.0 * np.pi, size=n)
    r_t = r0 + (r1 - r0) * t
    return np.column_stack(
        [r_t * np.cos(theta), r_t * np.sin(theta), z0 + t * (z1 - z0)]
    )


def _sample_cylinder(
    rng: np.random.Generator,
    start: np.ndarray,
    end: np.ndarray,
    radius: float,
    density: float,
) -> np.ndarray:
    """Sample points on a cylinder's lateral surface between two 3D points."""
    axis = np.asarray(end, dtype=float) - np.asarray(start, dtype=float)
    length = float(np.linalg.norm(axis))
    if length <= 0:
        return np.repeat(np.asarray(start, dtype=float)[None, :], 1, axis=0)
    n = max(1, int(round(2.0 * np.pi * radius * length * density)))
    t = rng.uniform(size=n)
    phi = rng.uniform(0.0, 2.0 * np.pi, size=n)
    axis_unit = axis / length
    ref = np.array([0.0, 0.0, 1.0]) if abs(axis_unit[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(axis_unit, ref)
    u /= np.linalg.norm(u)
    v = np.cross(axis_unit, u)
    centers = np.asarray(start, dtype=float) + t[:, None] * axis
    offsets = radius * (np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v)
    return centers + offsets


@register_generator()
class StubGenerator(TreeGenerator):
    """Tapered-trunk stub tree; see module docstring."""

    name = "stub"

    def default_params(self, tree_code: str) -> dict[str, Any]:
        # Single GENERAL entry; tree_code is accepted and ignored.
        return {
            "points_per_m2": DEFAULT_POINTS_PER_M2,
            "n_trunk_segments": DEFAULT_N_TRUNK_SEGMENTS,
            "n_branches": DEFAULT_N_BRANCHES,
            "n_second_order": DEFAULT_N_SECOND_ORDER,
            "seed": DEFAULT_SEED,
        }

    def generate(self, tree: TreeRecord, params: dict[str, Any]) -> GeneratorResult:
        p = {**self.default_params(tree.tree_code), **params}
        try:
            if (
                not np.isfinite(tree.dbh)
                or not np.isfinite(tree.ht)
                or tree.dbh <= 0
                or tree.ht <= 0
            ):
                return GeneratorResult(
                    tree_uid=tree.tree_uid,
                    generator=self.name,
                    status=STATUS_ERROR,
                    call_params=p,
                    message=(
                        "dbh and ht must be finite and positive, got "
                        f"dbh={tree.dbh}, ht={tree.ht}"
                    ),
                )
            rng = np.random.default_rng(int(p["seed"]))
            density = float(p["points_per_m2"])
            n_seg = int(p["n_trunk_segments"])
            n_branches = int(p["n_branches"])
            n_second_order = int(p["n_second_order"])
            zs, rs = _radius_profile(tree.dbh, tree.ht)

            trunk_xyz = np.vstack(
                [
                    _sample_frustum(rng, zs[i], rs[i], zs[i + 1], rs[i + 1], density)
                    for i in range(len(zs) - 1)
                ]
            )

            node_z = np.linspace(0.0, tree.ht, n_seg + 1)
            node_r = np.interp(node_z, zs, rs)
            trunk_ids = np.arange(1, n_seg + 2)
            skel_ids = list(int(v) for v in trunk_ids)
            skel_order = [BRANCH_ORDER_TRUNK] * len(trunk_ids)
            skel_x = [0.0] * len(trunk_ids)
            skel_y = [0.0] * len(trunk_ids)
            skel_z = [float(v) for v in node_z]
            skel_r = [float(v) for v in node_r]
            skel_parent = [ROOT_PARENT] + [int(v) for v in trunk_ids[:-1]]

            def _append_node(
                node_id: int, pos: np.ndarray, radius: float, parent: int, order: int
            ) -> None:
                skel_ids.append(node_id)
                skel_order.append(order)
                skel_x.append(float(pos[0]))
                skel_y.append(float(pos[1]))
                skel_z.append(float(pos[2]))
                skel_r.append(float(radius))
                skel_parent.append(parent)

            branch_parts: list[np.ndarray] = []
            if n_branches > 0:
                theta0 = rng.uniform(0.0, 2.0 * np.pi)
                r_branch = tree.dbh / 2.0 * BRANCH_RADIUS_FACTOR
                for k in range(n_branches):
                    frac = (k + 1) / (n_branches + 1)
                    z_b = frac * tree.ht
                    theta = theta0 + 2.0 * np.pi * k / n_branches
                    r_at = float(np.interp(z_b, zs, rs))
                    start = np.array(
                        [r_at * np.cos(theta), r_at * np.sin(theta), z_b]
                    )
                    length = BRANCH_LENGTH_FACTOR * tree.ht
                    tip = np.array(
                        [
                            start[0] + length * np.cos(theta),
                            start[1] + length * np.sin(theta),
                            min(z_b + BRANCH_RISE_FACTOR * tree.ht, tree.ht),
                        ]
                    )
                    branch_parts.append(_sample_cylinder(rng, start, tip, r_branch, density))
                    parent_id = int(trunk_ids[np.argmin(np.abs(node_z - z_b))])
                    start_id = len(skel_ids) + 1
                    tip_id = start_id + 1
                    _append_node(start_id, start, r_branch, parent_id, BRANCH_ORDER_FIRST_BRANCH)
                    _append_node(
                        tip_id, tip, r_branch * BRANCH_TIP_RADIUS_FACTOR, start_id,
                        BRANCH_ORDER_FIRST_BRANCH,
                    )
                    if n_second_order > 0:
                        # Order-2 branches fan out from the first-order tip.
                        axis = tip - start
                        dir1 = axis / np.linalg.norm(axis)
                        ref = (
                            np.array([0.0, 0.0, 1.0])
                            if abs(dir1[2]) < 0.9
                            else np.array([1.0, 0.0, 0.0])
                        )
                        u = np.cross(dir1, ref)
                        u /= np.linalg.norm(u)
                        v = np.cross(dir1, u)
                        len2 = ORDER2_LENGTH_FACTOR * length
                        r2 = r_branch * ORDER2_RADIUS_FACTOR
                        tilt = np.deg2rad(ORDER2_TILT_DEG)
                        for j in range(n_second_order):
                            phi = (
                                2.0 * np.pi * j / n_second_order
                                + rng.uniform(-ORDER2_ANGLE_JITTER_RAD, ORDER2_ANGLE_JITTER_RAD)
                            )
                            dir2 = (
                                np.cos(tilt) * dir1
                                + np.sin(tilt) * (np.cos(phi) * u + np.sin(phi) * v)
                            )
                            a_pos = tip + dir2 * r_branch
                            b_pos = tip + dir2 * len2
                            a_pos[2] = min(a_pos[2], tree.ht)
                            b_pos[2] = min(b_pos[2], tree.ht)
                            branch_parts.append(_sample_cylinder(rng, tip, b_pos, r2, density))
                            a_id = len(skel_ids) + 1
                            _append_node(a_id, a_pos, r2, tip_id, BRANCH_ORDER_SECOND_BRANCH)
                            _append_node(
                                a_id + 1, b_pos, r2 * BRANCH_TIP_RADIUS_FACTOR, a_id,
                                BRANCH_ORDER_SECOND_BRANCH,
                            )

            xyz = np.vstack([trunk_xyz] + branch_parts) if branch_parts else trunk_xyz
            surfaces = np.array(
                [SURFACE_TRUNK] * len(trunk_xyz)
                + [SURFACE_BRANCH] * sum(len(part) for part in branch_parts)
            )
            skeleton = SwcSkeleton(
                node_id=np.array(skel_ids),
                branch_order=np.array(skel_order),
                x=np.array(skel_x),
                y=np.array(skel_y),
                z=np.array(skel_z),
                radius=np.array(skel_r),
                parent=np.array(skel_parent),
            )
            return GeneratorResult(
                tree_uid=tree.tree_uid,
                generator=self.name,
                status=STATUS_SUCCESS,
                points=PointCloud(xyz=xyz, attributes={"surface": surfaces}),
                skeleton=skeleton,
                call_params=p,
            )
        except Exception as exc:  # contract: never raise on bad input
            return GeneratorResult(
                tree_uid=tree.tree_uid,
                generator=self.name,
                status=STATUS_ERROR,
                call_params=p,
                message=f"{type(exc).__name__}: {exc}",
            )
