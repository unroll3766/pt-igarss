"""Tree-list loader: user CSV -> framework tree-list contract DataFrame.

Contract columns: TREE_UID, X, Y, Z, DBH, HT, TREE_CODE (plus optional
LAT, LON, ELEV when mapped). Source columns are mapped onto contract columns
through a user config (JSON; see examples/tree_list_config.example.json).

Conventions (resolved with the owner, 2026-12-26):
- DBH may be centimetres (dia_unit="cm") and is converted to metres;
  dia_floor (e.g. 12.7 cm = 5 in) marks an inclusion floor: rows at the
  floor are valid data, never filtered or flagged.
- HT is metres.
- X/Y may be absolute projected-CRS coordinates; when plot geometry is
  supplied they are transformed to local plot coordinates in metres with the
  origin at the LOWER-LEFT CORNER OF THE PLOT BOUNDING BOX (rectangular
  L x W centred on (cx, cy): origin (cx - L/2, cy - W/2); circular radius R:
  origin (cx - R, cy - R), local range [0, 2R] on both axes). Trees outside
  the plot (the bounding box for rectangular plots, the disc for circular
  plots) produce a warning, not an error. Without plot geometry,
  X/Y pass through unchanged (assumed already local).
- TREE_UID is taken from a mapped column when present, otherwise generated
  deterministically as zero-padded sequential ids in file row order
  ("0001", "0002", ...). Mapped UIDs are read as strings so leading zeros
  are preserved (owner decision 2026-12-27).
- TREE_UID values must be unique: duplicates raise ValueError, because
  artifact files are named by UID and a duplicate would silently overwrite
  another tree's cloud (owner decision 2026-12-27, adversarial review).
- TREE_CODE is a string passthrough, read as a string so leading zeros in
  codes are preserved.
- Optional per-row distribution parameters (mu/sd source columns) can be
  used for validation: |z| > 3 emits a warning; rows are never dropped.
  DBH values at the inclusion floor are treated as expected-censored and
  not flagged.

Diagnostics go to stderr and are also collected in the returned DataFrame's
attrs["validation_warnings"].
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

CONTRACT_COLUMNS = ("TREE_UID", "X", "Y", "Z", "DBH", "HT", "TREE_CODE")
OPTIONAL_COLUMNS = ("LAT", "LON", "ELEV")
ALWAYS_MAPPED = ("X", "Y", "DBH", "HT", "TREE_CODE")
SUPPORTED_DIA_UNITS = ("m", "cm")
CM_PER_M = 100.0
UID_ZERO_PADDING = 4
Z_SCORE_WARN_THRESHOLD = 3.0


@dataclass(frozen=True)
class PlotGeometry:
    """Plot shape, size, and center in the source coordinate reference system."""

    shape: str  # "rectangular" or "circular"
    center_x: float
    center_y: float
    length: float | None = None  # rectangular: x extent, metres
    width: float | None = None  # rectangular: y extent, metres
    radius: float | None = None  # circular, metres

    def __post_init__(self) -> None:
        if self.shape == "rectangular":
            if self.length is None or self.width is None:
                raise ValueError("rectangular plot requires length and width")
            if self.radius is not None:
                raise ValueError("rectangular plot takes no radius")
            if self.length <= 0 or self.width <= 0:
                raise ValueError("plot length and width must be positive")
        elif self.shape == "circular":
            if self.radius is None:
                raise ValueError("circular plot requires radius")
            if self.length is not None or self.width is not None:
                raise ValueError("circular plot takes no length/width")
            if self.radius <= 0:
                raise ValueError("plot radius must be positive")
        else:
            raise ValueError(f"unknown plot shape {self.shape!r}")

    def extents(self) -> tuple[float, float]:
        """Bounding-box extents (x, y) in metres."""
        if self.shape == "rectangular":
            return (float(self.length), float(self.width))
        diameter = 2.0 * float(self.radius)
        return (diameter, diameter)

    def origin(self) -> tuple[float, float]:
        """Lower-left corner of the plot bounding box: the local coordinate origin."""
        x_ext, y_ext = self.extents()
        return (self.center_x - x_ext / 2.0, self.center_y - y_ext / 2.0)


@dataclass(frozen=True)
class TreeListConfig:
    """User configuration for load_tree_list (see module docstring)."""

    column_map: dict[str, str]  # contract column -> source column name
    dia_unit: str = "m"
    dia_floor: float | None = None  # in dia_unit; values at the floor are valid data
    plot: PlotGeometry | None = None  # None: X/Y assumed already local
    validate_distributions: bool = False
    distribution_columns: dict[str, tuple[str, str]] = field(default_factory=dict)
    # contract column ("DBH"/"HT") -> (mu source column, sd source column)

    def __post_init__(self) -> None:
        if self.dia_unit not in SUPPORTED_DIA_UNITS:
            raise ValueError(
                f"dia_unit must be one of {SUPPORTED_DIA_UNITS}, got {self.dia_unit!r}"
            )
        valid_keys = set(CONTRACT_COLUMNS) | set(OPTIONAL_COLUMNS)
        unknown = set(self.column_map) - valid_keys
        if unknown:
            raise ValueError(f"column_map keys must be contract columns; unknown: {sorted(unknown)}")
        missing = set(ALWAYS_MAPPED) - set(self.column_map)
        if missing:
            raise ValueError(f"column_map missing required contract columns: {sorted(missing)}")
        if self.validate_distributions:
            bad = set(self.distribution_columns) - {"DBH", "HT"}
            if bad:
                raise ValueError(
                    f"distribution_columns keys must be DBH/HT; unknown: {sorted(bad)}"
                )

    @classmethod
    def from_json(cls, path: str | Path) -> TreeListConfig:
        """Load a config from a JSON file (keys match the dataclass fields)."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        plot_raw = raw.pop("plot", None)
        plot = PlotGeometry(**plot_raw) if plot_raw is not None else None
        dist_raw = raw.pop("distribution_columns", {})
        distribution_columns = {k: tuple(v) for k, v in dist_raw.items()}
        return cls(plot=plot, distribution_columns=distribution_columns, **raw)


def load_tree_list(csv_path: str | Path, config: TreeListConfig) -> pd.DataFrame:
    """Load a tree-list CSV into the contract DataFrame.

    Raises ValueError on missing source columns or unmappable required
    columns. Validation warnings go to stderr and to
    DataFrame.attrs["validation_warnings"]; no rows are ever dropped.
    """
    csv_path = Path(csv_path)
    # Read TREE_UID/TREE_CODE as strings so leading zeros and code formats
    # survive ("0001" must not become "1"; pandas would otherwise parse them
    # as ints). pandas ignores dtype keys for absent columns, so missing
    # source columns are still reported by source_column below.
    dtype = {
        col: str
        for col in (config.column_map.get("TREE_UID"), config.column_map.get("TREE_CODE"))
        if col
    }
    source = pd.read_csv(csv_path, dtype=dtype or None)
    warnings: list[str] = []

    def source_column(contract: str) -> str:
        try:
            name = config.column_map[contract]
        except KeyError:
            raise ValueError(
                f"column_map has no entry for required column {contract!r}"
            ) from None
        if name not in source.columns:
            raise ValueError(f"source column {name!r} not found in {csv_path}")
        return name

    for contract in ALWAYS_MAPPED:
        source_column(contract)

    n = len(source)
    out = pd.DataFrame(index=source.index)

    if "TREE_UID" in config.column_map:
        out["TREE_UID"] = source[source_column("TREE_UID")].astype(str)
    else:
        out["TREE_UID"] = [f"{i:0{UID_ZERO_PADDING}d}" for i in range(1, n + 1)]

    duplicated = out["TREE_UID"][out["TREE_UID"].duplicated()].unique()
    if len(duplicated):
        shown = sorted(str(u) for u in duplicated)[:10]
        raise ValueError(
            f"duplicate TREE_UID values in {csv_path}: {shown}"
            f"{' ...' if len(duplicated) > 10 else ''} -- UIDs must be unique;"
            " artifact files are named by UID"
        )

    x_src = source[source_column("X")].to_numpy(dtype=float)
    y_src = source[source_column("Y")].to_numpy(dtype=float)
    if config.plot is not None:
        origin_x, origin_y = config.plot.origin()
        x_local = x_src - origin_x
        y_local = y_src - origin_y
        x_ext, y_ext = config.plot.extents()
        if config.plot.shape == "circular":
            # the plot is the disc, not its bounding box: check the radius
            # (local disc center is (R, R); owner decision 2026-12-27)
            radius = float(config.plot.radius)
            outside = np.hypot(x_local - radius, y_local - radius) > radius
        else:
            outside = (x_local < 0) | (x_local > x_ext) | (y_local < 0) | (y_local > y_ext)
        uids = out["TREE_UID"].to_numpy()
        for uid, xl, yl in zip(uids[outside], x_local[outside], y_local[outside]):
            if config.plot.shape == "circular":
                warnings.append(
                    f"{uid}: local position ({xl:.2f}, {yl:.2f}) outside circular plot "
                    f"(radius {float(config.plot.radius):.2f} m)"
                )
            else:
                warnings.append(
                    f"{uid}: local position ({xl:.2f}, {yl:.2f}) outside plot bounds "
                    f"[0, {x_ext:.2f}] x [0, {y_ext:.2f}]"
                )
    else:
        x_local, y_local = x_src, y_src
    out["X"] = x_local
    out["Y"] = y_local

    if "Z" in config.column_map:
        out["Z"] = source[source_column("Z")].to_numpy(dtype=float)
    else:
        out["Z"] = 0.0

    dia_src = source[source_column("DBH")].to_numpy(dtype=float)
    out["DBH"] = dia_src / CM_PER_M if config.dia_unit == "cm" else dia_src

    ht_src = source[source_column("HT")].to_numpy(dtype=float)
    out["HT"] = ht_src

    out["TREE_CODE"] = source[source_column("TREE_CODE")].astype(str)

    for contract in OPTIONAL_COLUMNS:
        if contract in config.column_map:
            out[contract] = source[source_column(contract)]

    if config.validate_distributions:
        _validate_distributions(
            source,
            config,
            out["TREE_UID"].to_numpy(),
            {"DBH": dia_src, "HT": ht_src},
            warnings,
        )

    for warning in warnings:
        print(f"tree-list warning: {warning}", file=sys.stderr)

    columns = list(CONTRACT_COLUMNS) + [c for c in OPTIONAL_COLUMNS if c in out.columns]
    result = out[columns]
    result.attrs["validation_warnings"] = warnings
    return result


def _validate_distributions(
    source: pd.DataFrame,
    config: TreeListConfig,
    uids: np.ndarray,
    source_values: dict[str, np.ndarray],
    warnings: list[str],
) -> None:
    """z-score check of DBH/HT against per-row mu/sd columns (source units).

    DBH values at the inclusion floor are expected-censored (draws clamped at
    the floor by the data source) and are skipped.
    """
    for contract, (mu_col, sd_col) in config.distribution_columns.items():
        for name in (mu_col, sd_col):
            if name not in source.columns:
                raise ValueError(f"distribution column {name!r} not found in source")
        mu = source[mu_col].to_numpy(dtype=float)
        sd = source[sd_col].to_numpy(dtype=float)
        values = source_values[contract]
        for i in range(len(source)):
            if sd[i] <= 0:
                continue
            if (
                contract == "DBH"
                and config.dia_floor is not None
                and np.isclose(values[i], config.dia_floor)
            ):
                continue
            z = (values[i] - mu[i]) / sd[i]
            if abs(z) > Z_SCORE_WARN_THRESHOLD:
                warnings.append(
                    f"{uids[i]}: {contract}={values[i]:.6g} is {z:.1f} sd from "
                    f"distribution mean {mu[i]:.6g} (sd {sd[i]:.6g})"
                )
