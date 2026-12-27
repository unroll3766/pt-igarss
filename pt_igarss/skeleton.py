"""SWC tree skeleton format.

SWC spec: http://www.neuronland.org/NLMorphologyConverter/MorphologyFormats/SWC/Spec.html
Declared diversions from the spec (design doc, "Notes on tree skeleton format"):
- coordinates and radius are in METRES, not micrometres;
- the type column holds the BRANCH ORDER: 0 = trunk, 1 = first-order branch,
  2 = second-order branch, ... (the spec's neuronal type codes are unused).
  Mapping pinned 2026-12-26.

Each line: `id type x y z radius parent`; the root node has parent = -1.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

BRANCH_ORDER_TRUNK = 0
BRANCH_ORDER_FIRST_BRANCH = 1
BRANCH_ORDER_SECOND_BRANCH = 2
ROOT_PARENT = -1

SWC_HEADER = (
    "# SWC skeleton, pt-igarss diversions: units are metres; "
    "type = branch order (0=trunk, 1=first-order branch, ...)\n"
    "# id type x y z radius parent\n"
)


@dataclass
class SwcSkeleton:
    """A tree skeleton as SWC node tables (metres)."""

    node_id: np.ndarray  # (N,) int, unique
    branch_order: np.ndarray  # (N,) int; the SWC "type" column
    x: np.ndarray  # (N,) float, metres
    y: np.ndarray  # (N,) float, metres
    z: np.ndarray  # (N,) float, metres
    radius: np.ndarray  # (N,) float, metres
    parent: np.ndarray  # (N,) int; node_id of the parent, -1 for the root

    def __post_init__(self) -> None:
        n = len(self.node_id)
        for name in ("branch_order", "x", "y", "z", "radius", "parent"):
            if len(getattr(self, name)) != n:
                raise ValueError(f"{name} has length {len(getattr(self, name))}, expected {n}")
        ids = set(int(v) for v in self.node_id)
        if len(ids) != n:
            raise ValueError("node_id values must be unique")
        roots = 0
        for node, par in zip(self.node_id, self.parent):
            par = int(par)
            if par == ROOT_PARENT:
                roots += 1
            elif par not in ids:
                raise ValueError(f"node {int(node)} has unknown parent {par}")
        if roots != 1:
            raise ValueError(f"expected exactly one root (parent=-1), found {roots}")
        # Cycle detection: every parent chain must terminate at the root.
        # Without this, a cyclic graph with one root elsewhere passes the
        # checks above and hangs consumers (e.g. trimming's branch-root walk).
        parent_of = {int(node): int(par) for node, par in zip(self.node_id, self.parent)}
        for start in parent_of:
            seen: set[int] = set()
            cur = start
            while cur != ROOT_PARENT:
                if cur in seen:
                    raise ValueError(f"cycle detected in parent chain at node {cur}")
                seen.add(cur)
                cur = parent_of[cur]

    def to_swc(self) -> str:
        """Serialize to SWC text (header comments plus one line per node)."""
        lines = [SWC_HEADER]
        for i in range(len(self.node_id)):
            lines.append(
                f"{int(self.node_id[i])} {int(self.branch_order[i])} "
                f"{self.x[i]:.6f} {self.y[i]:.6f} {self.z[i]:.6f} "
                f"{self.radius[i]:.6f} {int(self.parent[i])}\n"
            )
        return "".join(lines)

    def write(self, path: str | Path) -> None:
        """Write the skeleton to an SWC file."""
        Path(path).write_text(self.to_swc(), encoding="utf-8")

    @classmethod
    def read(cls, path: str | Path) -> SwcSkeleton:
        """Read an SWC file (comment lines starting with # are skipped)."""
        rows = []
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            fields = line.split()
            if len(fields) != 7:
                raise ValueError(f"malformed SWC line in {path}: {line!r}")
            rows.append(fields)
        if not rows:
            raise ValueError(f"no nodes found in {path}")
        data = np.array(rows, dtype=float)
        return cls(
            node_id=data[:, 0].astype(int),
            branch_order=data[:, 1].astype(int),
            x=data[:, 2],
            y=data[:, 3],
            z=data[:, 4],
            radius=data[:, 5],
            parent=data[:, 6].astype(int),
        )

    def transformed(
        self, rotation_deg: float, offset: tuple[float, float, float]
    ) -> SwcSkeleton:
        """Return a copy rotated about the z axis (degrees, CCW) then translated.

        Radii and topology are unchanged; used by the placement stage to move
        a skeleton exactly like its point cloud.
        """
        theta = np.deg2rad(rotation_deg)
        cos_t, sin_t = np.cos(theta), np.sin(theta)
        x = self.x * cos_t - self.y * sin_t + offset[0]
        y = self.x * sin_t + self.y * cos_t + offset[1]
        z = self.z + offset[2]
        return SwcSkeleton(
            node_id=self.node_id.copy(),
            branch_order=self.branch_order.copy(),
            x=x,
            y=y,
            z=z,
            radius=self.radius.copy(),
            parent=self.parent.copy(),
        )
