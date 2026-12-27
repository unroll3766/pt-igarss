"""Tree trimming submodule (v0.1).

Implements the doc's "Tree trimming submodule": skeleton-based intersection
detection between trees and age-proxy trim rules (younger growth trimmed
first). Operates on PLACED artifacts (clouds and skeletons in plot
coordinates, where intersections actually occur); RAW clouds are in
tree-local frames and are rejected.

Interpretation decisions where the doc is ambiguous (flagged for the owner):
- Intersection test: 3D segment-segment distance between skeleton segment
  center-lines; segments intersect when the distance is within the sum of
  the (interpolated) SWC radii at the closest points PLUS a configurable
  clearance tolerance (owner decision 2026-12-26: pure capsule intersection
  almost never triggers because branch wood radii are centimetres; the
  tolerance stands in for the foliage envelope around the woody skeleton).
  Default DEFAULT_CLEARANCE_TOLERANCE_M. The bounding-sphere prefilter
  includes the tolerance as well (owner decision 2026-12-27), otherwise
  near-miss pairs beyond sphere contact would never be tested.
- Trim unit for a branch collision is the whole branch SUBTREE rooted at the
  branch joint (attachment node), including higher-order sub-branches. This
  reads the doc's "nearest joint before the collision; points connected to
  that joint are trimmed" as the branch attachment joint, and keeps trimmed
  skeletons valid (no orphaned sub-branch nodes) when generators emit
  multiple branch orders.
- Trunk-trunk collision: the losing tree's trunk is trimmed ABOVE the
  collision — the subtree rooted at the colliding segment's child node
  (upper trunk plus branches attached above) is removed.
- Branch length (rule ii) is the summed segment length from the colliding
  segment back to the trunk; trunk skeletal length (rule iv) is the summed
  length of all trunk (order 0) segments.
- Points are attributed to their NEAREST skeleton segment (the doc has the
  framework consult the skeleton to attribute points); a point is trimmed
  iff its nearest segment is trimmed. Near junctions this is approximate.
- Each unordered tree pair is checked once, in the doc's processing order
  (shuffled, then stable-sorted ascending by HT, DBH), with a fixpoint loop
  per pair so trims exclude parts from further checks.
- Trees without a skeleton pass through untrimmed (logged NO_SKELETON);
  the doc calls skeletons necessary, but aborting a whole plot run on one
  missing skeleton is worse.
- A tree left with zero points is dropped from the trimmed outputs and
  logged EMPTY.

Outputs (under OUTPUT_DIR): individual_trees/trimmed/{UID}_TRIMMED.laz,
individual_tree_skeletons/trimmed/{UID}.swc, individual_trees_trimmed.parquet,
intersections_log.json, trimmed_log.json, plot/plot_trimmed.laz.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pt_igarss.generators.base import PointCloud
from pt_igarss.pointcloud_io import read_laz, write_laz
from pt_igarss.skeleton import ROOT_PARENT, SwcSkeleton

TRIMMED_TREES_DIR = Path("individual_trees") / "trimmed"
TRIMMED_SKELETONS_DIR = Path("individual_tree_skeletons") / "trimmed"
TRIMMED_DB_NAME = "individual_trees_trimmed.parquet"
INTERSECTIONS_LOG_NAME = "intersections_log.json"
TRIMMED_LOG_NAME = "trimmed_log.json"
PLOT_TRIMMED_NAME = "plot_trimmed.laz"

MAX_PAIR_ITERATIONS = 1000  # fixpoint guard per tree pair
POINT_CHUNK = 4096  # points per chunk in nearest-segment attribution
EPS = 1e-12
DEFAULT_CLEARANCE_TOLERANCE_M = 0.25  # owner decision 2026-12-26

RULE_BRANCH_BRANCH = "branch_branch"
RULE_BRANCH_TRUNK = "branch_trunk"
RULE_TRUNK_TRUNK = "trunk_trunk"


@dataclass
class SegmentTable:
    """Skeleton segments; segment i ends at child node child_id[i]."""

    child_id: np.ndarray  # (M,) int node id of the child endpoint (part id)
    parent_id: np.ndarray  # (M,) int
    p0: np.ndarray  # (M, 3) parent endpoint
    p1: np.ndarray  # (M, 3) child endpoint
    r0: np.ndarray  # (M,) parent radius
    r1: np.ndarray  # (M,) child radius
    length: np.ndarray  # (M,)
    branch_order: np.ndarray  # (M,) branch order of the child node
    branch_root: np.ndarray  # (M,) branch root node id (order>=1); child_id for trunk
    length_to_trunk: np.ndarray  # (M,) summed length from segment back to trunk
    node_to_segment: dict  # node_id -> segment index (nodes with a parent)


@dataclass
class TreeScene:
    tree_uid: str
    dbh: float
    ht: float
    cloud: PointCloud
    skeleton: SwcSkeleton | None
    segments: SegmentTable | None
    trunk_length: float
    bound_center: np.ndarray  # (3,)
    bound_radius: float
    trimmed: np.ndarray  # (M,) bool per segment
    trimmed_part_ids: set  # part ids removed (branch roots / trunk cut nodes)


def build_segments(skeleton: SwcSkeleton) -> SegmentTable:
    """Build the segment table from an SWC skeleton."""
    node_id = np.asarray(skeleton.node_id, dtype=int)
    parent = np.asarray(skeleton.parent, dtype=int)
    order = np.asarray(skeleton.branch_order, dtype=int)
    pos = np.column_stack([skeleton.x, skeleton.y, skeleton.z]).astype(float)
    radius = np.asarray(skeleton.radius, dtype=float)
    index_of = {int(n): i for i, n in enumerate(node_id)}

    child_ids, parent_ids, seg_index_of_node = [], [], {}
    for i, n in enumerate(node_id):
        if int(parent[i]) == ROOT_PARENT:
            continue
        seg_index_of_node[int(n)] = len(child_ids)
        child_ids.append(int(n))
        parent_ids.append(int(parent[i]))
    child_id = np.array(child_ids, dtype=int)
    parent_id = np.array(parent_ids, dtype=int)
    child_idx = np.array([index_of[int(n)] for n in child_id])
    parent_idx = np.array([index_of[int(n)] for n in parent_id])

    p0 = pos[parent_idx]
    p1 = pos[child_idx]
    r0 = radius[parent_idx]
    r1 = radius[child_idx]
    length = np.linalg.norm(p1 - p0, axis=1)
    seg_order = order[child_idx]

    # branch root: walk up while the parent has the same branch order
    branch_root = np.empty(len(child_id), dtype=int)
    for k, n in enumerate(child_id):
        cur = int(n)
        while True:
            p = int(parent[index_of[cur]])
            if p == ROOT_PARENT or order[index_of[p]] != order[index_of[cur]]:
                break
            cur = p
        branch_root[k] = cur if seg_order[k] >= 1 else int(n)

    # length from each segment back to the trunk (sum over order>=1 segments
    # on the path from the segment's child node up to the first order-0 node)
    length_to_trunk = np.zeros(len(child_id))
    for k, n in enumerate(child_id):
        total = 0.0
        cur = int(n)
        while order[index_of[cur]] >= 1:
            total += length[seg_index_of_node[cur]]
            p = int(parent[index_of[cur]])
            if p == ROOT_PARENT:
                break
            cur = p
        length_to_trunk[k] = total

    return SegmentTable(
        child_id=child_id,
        parent_id=parent_id,
        p0=p0,
        p1=p1,
        r0=r0,
        r1=r1,
        length=length,
        branch_order=seg_order,
        branch_root=branch_root,
        length_to_trunk=length_to_trunk,
        node_to_segment=seg_index_of_node,
    )


def _closest_segment_segment(
    p1: np.ndarray, q1: np.ndarray, p2: np.ndarray, q2: np.ndarray
) -> tuple[float, float, float]:
    """Closest distance between two 3D segments, with parameters (s, t).

    Standard algorithm (Ericson, Real-Time Collision Detection, 5.1.9).
    """
    d1 = q1 - p1
    d2 = q2 - p2
    r = p1 - p2
    a = float(d1 @ d1)
    e = float(d2 @ d2)
    f = float(d2 @ r)
    if a <= EPS and e <= EPS:
        return float(np.linalg.norm(p1 - p2)), 0.0, 0.0
    if a <= EPS:
        s = 0.0
        t = min(max(f / e, 0.0), 1.0)
    else:
        c = float(d1 @ r)
        if e <= EPS:
            t = 0.0
            s = min(max(-c / a, 0.0), 1.0)
        else:
            b = float(d1 @ d2)
            denom = a * e - b * b
            s = min(max((b * f - c * e) / denom, 0.0), 1.0) if denom > EPS else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t = 0.0
                s = min(max(-c / a, 0.0), 1.0)
            elif t > 1.0:
                t = 1.0
                s = min(max((b - c) / a, 0.0), 1.0)
    c1 = p1 + d1 * s
    c2 = p2 + d2 * t
    return float(np.linalg.norm(c1 - c2)), s, t


def _point_segment_distances(points: np.ndarray, seg: SegmentTable) -> np.ndarray:
    """(N, M) distances from points to each segment, computed in chunks."""
    n = len(points)
    m = len(seg.child_id)
    out = np.empty((n, m))
    d = seg.p1 - seg.p0  # (M, 3)
    dd = np.einsum("ij,ij->i", d, d)  # (M,)
    for start in range(0, n, POINT_CHUNK):
        chunk = points[start : start + POINT_CHUNK]  # (C, 3)
        diff = chunk[:, None, :] - seg.p0[None, :, :]  # (C, M, 3)
        t = np.einsum("cmn,mn->cm", diff, d) / np.maximum(dd, EPS)
        t = np.clip(t, 0.0, 1.0)
        closest = seg.p0[None, :, :] + t[:, :, None] * d[None, :, :]
        out[start : start + len(chunk)] = np.linalg.norm(
            chunk[:, None, :] - closest, axis=2
        )
    return out


def _subtree_segment_indices(seg: SegmentTable, skeleton: SwcSkeleton, root_node: int) -> list[int]:
    """Segment indices in the subtree rooted at `root_node` (inclusive)."""
    parent = np.asarray(skeleton.parent, dtype=int)
    node_id = np.asarray(skeleton.node_id, dtype=int)
    children: dict[int, list[int]] = {}
    for n, p in zip(node_id, parent):
        if int(p) != ROOT_PARENT:
            children.setdefault(int(p), []).append(int(n))
    index_of = {int(n): i for i, n in enumerate(node_id)}
    result = []
    stack = [int(root_node)]
    while stack:
        node = stack.pop()
        if node in seg.node_to_segment:
            result.append(seg.node_to_segment[node])
        stack.extend(children.get(node, []))
    return result


def _load_scene(output_dir: Path, source_stage: str, row: pd.Series) -> TreeScene:
    uid = str(row["TREE_UID"])
    trees_dir = output_dir / "individual_trees" / source_stage
    skel_dir = output_dir / "individual_tree_skeletons" / source_stage
    matches = sorted(trees_dir.glob(f"{uid}_*.laz"))
    if len(matches) != 1:
        raise RuntimeError(f"expected one cloud for {uid} in {trees_dir}, found {len(matches)}")
    cloud = read_laz(matches[0])
    skel_matches = sorted(skel_dir.glob(f"{uid}.swc"))
    skeleton = SwcSkeleton.read(skel_matches[0]) if skel_matches else None

    if skeleton is None:
        return TreeScene(
            tree_uid=uid,
            dbh=float(row["DBH"]),
            ht=float(row["HT"]),
            cloud=cloud,
            skeleton=None,
            segments=None,
            trunk_length=0.0,
            bound_center=np.zeros(3),
            bound_radius=0.0,
            trimmed=np.zeros(0, dtype=bool),
            trimmed_part_ids=set(),
        )

    seg = build_segments(skeleton)
    pos = np.column_stack([skeleton.x, skeleton.y, skeleton.z]).astype(float)
    center = (pos.min(axis=0) + pos.max(axis=0)) / 2.0
    radius = float(np.linalg.norm(pos - center, axis=1).max() + skeleton.radius.max())
    trunk_length = float(seg.length[seg.branch_order == 0].sum())
    return TreeScene(
        tree_uid=uid,
        dbh=float(row["DBH"]),
        ht=float(row["HT"]),
        cloud=cloud,
        skeleton=skeleton,
        segments=seg,
        trunk_length=trunk_length,
        bound_center=center,
        bound_radius=radius,
        trimmed=np.zeros(len(seg.child_id), dtype=bool),
        trimmed_part_ids=set(),
    )


def _mark_branch(scene: TreeScene, segment_idx: int) -> int:
    """Trim the whole branch subtree at the branch joint; return the joint node id.

    Subtree semantics (not just same-order segments) so that higher-order
    sub-branches are removed together with their parent branch and the
    trimmed skeleton keeps valid parent links.
    """
    seg = scene.segments
    root = int(seg.branch_root[segment_idx])
    for idx in _subtree_segment_indices(seg, scene.skeleton, root):
        scene.trimmed[idx] = True
    scene.trimmed_part_ids.add(root)
    return root


def _mark_trunk_subtree(scene: TreeScene, segment_idx: int) -> int:
    """Trim the subtree above the colliding trunk segment; return the cut node id."""
    seg = scene.segments
    cut_node = int(seg.child_id[segment_idx])
    for idx in _subtree_segment_indices(seg, scene.skeleton, cut_node):
        scene.trimmed[idx] = True
    scene.trimmed_part_ids.add(cut_node)
    return cut_node


def _apply_collision(
    scene_a: TreeScene,
    idx_a: int,
    scene_b: TreeScene,
    idx_b: int,
    rng: np.random.Generator,
    log_entries: list[dict],
) -> None:
    """Apply the doc's trim rules to one colliding segment pair."""
    seg_a, seg_b = scene_a.segments, scene_b.segments
    order_a = int(seg_a.branch_order[idx_a])
    order_b = int(seg_b.branch_order[idx_b])
    part_type_a = "branch" if order_a >= 1 else "trunk"
    part_type_b = "branch" if order_b >= 1 else "trunk"

    if order_a >= 1 and order_b >= 1:
        rule = RULE_BRANCH_BRANCH
        len_a = float(seg_a.length_to_trunk[idx_a])
        len_b = float(seg_b.length_to_trunk[idx_b])
        if len_a < len_b:
            loser = scene_a
            loser_idx = idx_a
        elif len_b < len_a:
            loser = scene_b
            loser_idx = idx_b
        else:
            loser, loser_idx = (scene_a, idx_a) if rng.random() < 0.5 else (scene_b, idx_b)
        trimmed_part = _mark_branch(loser, loser_idx)
    elif order_a >= 1 or order_b >= 1:
        rule = RULE_BRANCH_TRUNK
        if order_a >= 1:
            loser, loser_idx = scene_a, idx_a
        else:
            loser, loser_idx = scene_b, idx_b
        trimmed_part = _mark_branch(loser, loser_idx)
    else:
        rule = RULE_TRUNK_TRUNK
        if scene_a.trunk_length < scene_b.trunk_length:
            loser, loser_idx = scene_a, idx_a
        elif scene_b.trunk_length < scene_a.trunk_length:
            loser, loser_idx = scene_b, idx_b
        else:
            # tie: the trunk with the higher Tree ID is cut
            if scene_a.tree_uid > scene_b.tree_uid:
                loser, loser_idx = scene_a, idx_a
            else:
                loser, loser_idx = scene_b, idx_b
        trimmed_part = _mark_trunk_subtree(loser, loser_idx)

    log_entries.append(
        {
            "TREE_UID_1": scene_a.tree_uid,
            "TREE_UID_2": scene_b.tree_uid,
            "BRANCH_UID_1": int(seg_a.child_id[idx_a]),
            "BRANCH_UID_2": int(seg_b.child_id[idx_b]),
            "PART_TYPE_1": part_type_a,
            "PART_TYPE_2": part_type_b,
            "RULE": rule,
            "TRIMMED_TREE": loser.tree_uid,
            "TRIMMED_PART": int(trimmed_part),
        }
    )


def _process_pair(
    scene_a: TreeScene,
    scene_b: TreeScene,
    rng: np.random.Generator,
    log_entries: list[dict],
    clearance_tolerance: float,
) -> None:
    """Fixpoint intersection check between two trees (bounding-sphere prefilter)."""
    center_dist = float(np.linalg.norm(scene_a.bound_center - scene_b.bound_center))
    # The prefilter must include the clearance tolerance: bound radii cover
    # the wood only, and the tolerance stands in for the foliage envelope,
    # so pairs beyond sphere contact can still collide in the narrow phase
    # (owner decision 2026-12-27, adversarial review).
    if center_dist > scene_a.bound_radius + scene_b.bound_radius + clearance_tolerance:
        return
    seg_a, seg_b = scene_a.segments, scene_b.segments
    for _ in range(MAX_PAIR_ITERATIONS):
        collisions = []
        for ia in range(len(seg_a.child_id)):
            if scene_a.trimmed[ia]:
                continue
            for ib in range(len(seg_b.child_id)):
                if scene_b.trimmed[ib]:
                    continue
                dist, s, t = _closest_segment_segment(
                    seg_a.p0[ia], seg_a.p1[ia], seg_b.p0[ib], seg_b.p1[ib]
                )
                r_a = seg_a.r0[ia] + (seg_a.r1[ia] - seg_a.r0[ia]) * s
                r_b = seg_b.r0[ib] + (seg_b.r1[ib] - seg_b.r0[ib]) * t
                if dist <= r_a + r_b + clearance_tolerance:
                    collisions.append((ia, ib))
        if not collisions:
            return
        for ia, ib in collisions:
            if scene_a.trimmed[ia] or scene_b.trimmed[ib]:
                continue
            _apply_collision(scene_a, ia, scene_b, ib, rng, log_entries)
    raise RuntimeError(
        f"pair {scene_a.tree_uid}/{scene_b.tree_uid} did not reach a fixpoint "
        f"in {MAX_PAIR_ITERATIONS} iterations"
    )


def _trimmed_skeleton(scene: TreeScene) -> SwcSkeleton:
    """Skeleton with trimmed segments removed (parent links stay valid)."""
    skel = scene.skeleton
    seg = scene.segments
    keep_node = np.zeros(len(skel.node_id), dtype=bool)
    index_of = {int(n): i for i, n in enumerate(skel.node_id)}
    for i, n in enumerate(skel.node_id):
        if int(skel.parent[i]) == ROOT_PARENT:
            keep_node[i] = True  # root always kept
    for k in range(len(seg.child_id)):
        if not scene.trimmed[k]:
            keep_node[index_of[int(seg.child_id[k])]] = True
    idx = np.where(keep_node)[0]
    return SwcSkeleton(
        node_id=np.asarray(skel.node_id)[idx],
        branch_order=np.asarray(skel.branch_order)[idx],
        x=np.asarray(skel.x)[idx],
        y=np.asarray(skel.y)[idx],
        z=np.asarray(skel.z)[idx],
        radius=np.asarray(skel.radius)[idx],
        parent=np.asarray(skel.parent)[idx],
    )


def run_trimming_stage(
    output_dir: str | Path,
    source_stage: str = "placed",
    seed: int = 0,
    clearance_tolerance: float = DEFAULT_CLEARANCE_TOLERANCE_M,
) -> pd.DataFrame:
    """Run tree trimming on a prior stage's artifacts; return the trimmed DB.

    Reads individual_trees_{source_stage}.parquet, the stage's clouds and
    skeletons, and plot/plot_ground.laz; writes the TRIMMED outputs, both
    logs, and plot/plot_trimmed.laz. Only "placed" is supported in v0.1
    (RAW clouds are in tree-local frames). `clearance_tolerance` (metres) is
    added to the radii sum in the intersection test.
    """
    if source_stage != "placed":
        raise ValueError(
            f"v0.1 trimming supports source_stage='placed' only, got {source_stage!r} "
            "(RAW clouds are in tree-local coordinates)"
        )
    output_dir = Path(output_dir)
    db = pd.read_parquet(output_dir / f"individual_trees_{source_stage}.parquet")
    trimmed_dir = output_dir / TRIMMED_TREES_DIR
    trimmed_skel_dir = output_dir / TRIMMED_SKELETONS_DIR
    plot_dir = output_dir / "plot"
    for directory in (trimmed_dir, trimmed_skel_dir, plot_dir):
        directory.mkdir(parents=True, exist_ok=True)

    scenes = {str(row["TREE_UID"]): _load_scene(output_dir, source_stage, row) for _, row in db.iterrows()}

    # doc processing order: shuffle, then stable ascending sort by HT, DBH
    order_df = db.sample(frac=1.0, random_state=seed).sort_values(
        ["HT", "DBH"], ascending=True, kind="stable"
    )
    order = [str(uid) for uid in order_df["TREE_UID"]]
    rng = np.random.default_rng(seed)

    intersection_log: list[dict] = []
    for i, uid_a in enumerate(order):
        for uid_b in order[i + 1 :]:
            scene_a, scene_b = scenes[uid_a], scenes[uid_b]
            if scene_a.segments is None or scene_b.segments is None:
                continue
            _process_pair(scene_a, scene_b, rng, intersection_log, clearance_tolerance)

    trimmed_log: list[dict] = []
    db_rows: list[dict] = []
    trimmed_clouds: list[PointCloud] = []
    for _, row in db.iterrows():
        uid = str(row["TREE_UID"])
        scene = scenes[uid]
        if scene.segments is None:
            print(f"trimming: {uid} has no skeleton; passed through untrimmed", file=sys.stderr)
            write_laz(trimmed_dir / f"{uid}_TRIMMED.laz", scene.cloud)
            db_rows.append({c: row[c] for c in db.columns})
            trimmed_clouds.append(scene.cloud)
            trimmed_log.append(
                {"TREE_UID": uid, "STATUS": "NO_SKELETON", "POINTS_REMOVED": 0,
                 "SEGMENTS_REMOVED": 0, "BRANCH_UIDS_REMOVED": []}
            )
            continue

        seg = scene.segments
        n_segments_removed = int(scene.trimmed.sum())
        if n_segments_removed:
            distances = _point_segment_distances(scene.cloud.xyz, seg)
            nearest = distances.argmin(axis=1)
            point_trimmed = scene.trimmed[nearest]
        else:
            point_trimmed = np.zeros(len(scene.cloud.xyz), dtype=bool)
        points_removed = int(point_trimmed.sum())
        keep = ~point_trimmed

        status = "UNCHANGED" if points_removed == 0 else "TRIMMED"
        if not keep.any():
            print(f"trimming: {uid} lost all points; dropped from trimmed outputs", file=sys.stderr)
            trimmed_log.append(
                {"TREE_UID": uid, "STATUS": "EMPTY", "POINTS_REMOVED": points_removed,
                 "SEGMENTS_REMOVED": n_segments_removed,
                 "BRANCH_UIDS_REMOVED": sorted(scene.trimmed_part_ids)}
            )
            continue

        cloud = PointCloud(
            xyz=scene.cloud.xyz[keep],
            attributes={"surface": np.asarray(scene.cloud.attributes["surface"])[keep]},
        )
        write_laz(trimmed_dir / f"{uid}_TRIMMED.laz", cloud)
        _trimmed_skeleton(scene).write(trimmed_skel_dir / f"{uid}.swc")
        db_rows.append({c: row[c] for c in db.columns})
        trimmed_clouds.append(cloud)
        trimmed_log.append(
            {
                "TREE_UID": uid,
                "STATUS": status,
                "POINTS_REMOVED": points_removed,
                "SEGMENTS_REMOVED": n_segments_removed,
                "BRANCH_UIDS_REMOVED": sorted(scene.trimmed_part_ids),
            }
        )

    trimmed_db = pd.DataFrame(db_rows, columns=db.columns)
    trimmed_db.to_parquet(output_dir / TRIMMED_DB_NAME, index=False)
    (output_dir / INTERSECTIONS_LOG_NAME).write_text(
        json.dumps(intersection_log, indent=2), encoding="utf-8"
    )
    (output_dir / TRIMMED_LOG_NAME).write_text(
        json.dumps(trimmed_log, indent=2), encoding="utf-8"
    )

    ground = read_laz(plot_dir / "plot_ground.laz")
    merged_xyz = np.vstack([ground.xyz] + [c.xyz for c in trimmed_clouds])
    merged_surface = np.concatenate(
        [np.asarray(ground.attributes["surface"])]
        + [np.asarray(c.attributes["surface"]) for c in trimmed_clouds]
    )
    write_laz(
        plot_dir / PLOT_TRIMMED_NAME,
        PointCloud(xyz=merged_xyz, attributes={"surface": merged_surface}),
    )
    return trimmed_db
