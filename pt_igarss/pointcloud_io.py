"""LAZ point-cloud I/O with per-point surface labels.

Points are stored as LAS 1.4 / point format 6 with one extra byte dimension
`surface` holding a small integer code per point. The code map is PROVISIONAL
(semantic code values are an open design item); it lives in one place here:

    ground = 0, trunk = 1, branch = 2, foliage = 3, shrub = 4, grass = 5

(shrub/grass codes added 2026-12-30 with the vegetation stages; the old
repo's demo used 8/9 — renumbering is a schema decision still open.)

Coordinates are metres. Scale is 1 mm; header offsets are set to the cloud's
minimum coordinates so large absolute values keep full precision.
"""

from __future__ import annotations

from pathlib import Path

import laspy
import numpy as np

from pt_igarss.generators.base import PointCloud

SURFACE_CODES: dict[str, int] = {
    "ground": 0,
    "trunk": 1,
    "branch": 2,
    "foliage": 3,
    "shrub": 4,
    "grass": 5,
}
CODE_SURFACES: dict[int, str] = {code: label for label, code in SURFACE_CODES.items()}
SURFACE_DIMENSION = "surface"
COORD_SCALE = 0.001  # metres per LAS integer unit (1 mm)


def write_laz(path: str | Path, cloud: PointCloud) -> None:
    """Write a PointCloud to a LAZ file.

    The cloud must carry a "surface" attribute whose string labels are all
    present in SURFACE_CODES; unknown labels raise ValueError.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    xyz = np.asarray(cloud.xyz, dtype=float)
    if xyz.shape[0] == 0:
        raise ValueError("cannot write an empty point cloud")
    labels = np.asarray(cloud.attributes["surface"])
    unknown = set(labels.tolist()) - set(SURFACE_CODES)
    if unknown:
        raise ValueError(f"unknown surface labels {sorted(unknown)}; known: {sorted(SURFACE_CODES)}")
    codes = np.array([SURFACE_CODES[label] for label in labels], dtype=np.uint8)

    header = laspy.LasHeader(point_format=6, version="1.4")
    header.scales = [COORD_SCALE, COORD_SCALE, COORD_SCALE]
    header.offsets = [float(xyz[:, i].min()) for i in range(3)]
    las = laspy.LasData(header)
    las.x, las.y, las.z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    las.add_extra_dim(laspy.ExtraBytesParams(name=SURFACE_DIMENSION, type=np.uint8))
    las[SURFACE_DIMENSION] = codes
    las.write(path)


def read_laz(path: str | Path) -> PointCloud:
    """Read a LAZ file written by write_laz back into a PointCloud."""
    las = laspy.read(path)
    xyz = np.column_stack([np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)])
    codes = np.asarray(las[SURFACE_DIMENSION])
    unknown = set(int(c) for c in np.unique(codes)) - set(CODE_SURFACES)
    if unknown:
        raise ValueError(f"unknown surface codes {sorted(unknown)} in {path}")
    labels = np.array([CODE_SURFACES[int(c)] for c in codes])
    return PointCloud(xyz=xyz, attributes={"surface": labels})
