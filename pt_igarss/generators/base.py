"""Generator-agnostic contract for tree generator modules.

A tree generator is an external, user-provided module that turns one tree
record (DBH, height, tree code, position) plus a generator-specific parameter
dictionary into a point cloud and, optionally, an SWC skeleton. The framework
only relies on the abstract base class below; the parameter dictionary (the
"tree-code dictionary") is generator-specific and user-supplied, passed to
the generator constructor (see pt_igarss.dictionary), with one entry per
tree code plus a required GENERAL default.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from pt_igarss.skeleton import SwcSkeleton

STATUS_SUCCESS = "SUCCESS"
STATUS_ERROR = "ERROR"


@dataclass(frozen=True)
class TreeRecord:
    """One tree from the tree list, in local plot coordinates (metres)."""

    tree_uid: str
    dbh: float  # trunk diameter at breast height (1.37 m), metres
    ht: float  # tree height, metres
    tree_code: str
    x: float
    y: float
    z: float = 0.0


@dataclass
class PointCloud:
    """Sampled points of a generated tree in the tree's local frame (metres).

    `attributes` maps a per-point label name to an array of length N, e.g.
    {"surface": array(["trunk", "branch", ...])}.
    """

    xyz: np.ndarray  # (N, 3) float, metres
    attributes: dict[str, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.xyz.ndim != 2 or self.xyz.shape[1] != 3:
            raise ValueError(f"xyz must have shape (N, 3), got {self.xyz.shape}")
        for key, values in self.attributes.items():
            if len(values) != len(self.xyz):
                raise ValueError(
                    f"attribute {key!r} has {len(values)} values for {len(self.xyz)} points"
                )


@dataclass
class GeneratorResult:
    """Outcome of one generator call for one tree."""

    tree_uid: str
    generator: str
    status: str  # STATUS_SUCCESS or STATUS_ERROR
    points: PointCloud | None = None
    skeleton: SwcSkeleton | None = None
    call_params: dict[str, Any] = field(default_factory=dict)
    message: str = ""


class TreeGenerator(ABC):
    """Contract every tree generator module must implement."""

    name: str

    def __init__(self, dictionary: dict[str, dict[str, Any]] | None = None) -> None:
        """`dictionary` is the optional user-supplied tree-code dictionary
        (see pt_igarss.dictionary), an input to the tree generator module
        per the design doc. Generators that parameterize from it read it in
        default_params; generators that ignore it (e.g. the stub) simply
        don't."""
        self.dictionary = dictionary

    @abstractmethod
    def default_params(self, tree_code: str) -> dict[str, Any]:
        """Parameter dictionary for `tree_code`, falling back to the required
        GENERAL entry when the code has no specific entry."""

    @abstractmethod
    def generate(self, tree: TreeRecord, params: dict[str, Any]) -> GeneratorResult:
        """Generate one tree.

        Must not raise on bad input; report status ERROR with a message
        instead, so one bad tree does not abort a plot run.

        The returned cloud must not contain points below the tree's local
        z=0 (the trunk base): placement anchors the cloud's lowest point at
        ground level, so a sub-zero point would make the tree float (owner
        decision 2026-12-27).
        """
