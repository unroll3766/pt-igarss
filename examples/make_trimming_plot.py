"""Generate the dense trimming test plot fixture (deterministic, seeded).

Owner-specified 2026-12-26: 25x25 m plot, 25 trees on a jittered 5x5 grid
(~5 m spacing), HT 10-16 m, DBH 0.20-0.40 m. With the stub generator's crown
reach of 0.25 x HT (2.5-4 m per tree), most neighbouring pairs overlap, which
exercises the tree trimming rules; the jitter also leaves some non-overlapping
pairs so no-trim cases are covered.

Writes tests/fixtures/trimming_plot/trees.csv and config.json. Source
coordinates are already local plot coordinates (the config's plot origin is
(0, 0), so the loader transform is the identity). Re-run to regenerate;
output is byte-identical for the same seed.

Usage (from repo root):
    <pt-igarss-env>/bin/python examples/make_trimming_plot.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "trimming_plot"

SEED = 20261226
PLOT_SIZE_M = 25.0
GRID_N = 5
GRID_OFFSET_M = 2.5  # first grid line; spacing = PLOT_SIZE / GRID_N = 5 m
JITTER_M = 1.5
HT_RANGE_M = (10.0, 16.0)
DBH_RANGE_M = (0.20, 0.40)
TREE_CODE = "A"


def main() -> int:
    rng = np.random.default_rng(SEED)
    spacing = PLOT_SIZE_M / GRID_N
    rows = []
    for i in range(GRID_N):
        for j in range(GRID_N):
            x = GRID_OFFSET_M + i * spacing + rng.uniform(-JITTER_M, JITTER_M)
            y = GRID_OFFSET_M + j * spacing + rng.uniform(-JITTER_M, JITTER_M)
            ht = rng.uniform(*HT_RANGE_M)
            dbh = rng.uniform(*DBH_RANGE_M)
            rows.append((x, y, dbh, ht, TREE_CODE))

    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = FIXTURE_DIR / "trees.csv"
    lines = ["x,y,dbh,ht,code"]
    for x, y, dbh, ht, code in rows:
        lines.append(f"{x:.6f},{y:.6f},{dbh:.6f},{ht:.6f},{code}")
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    config = {
        "column_map": {"X": "x", "Y": "y", "DBH": "dbh", "HT": "ht", "TREE_CODE": "code"},
        "dia_unit": "m",
        "plot": {
            "shape": "rectangular",
            "center_x": PLOT_SIZE_M / 2.0,
            "center_y": PLOT_SIZE_M / 2.0,
            "length": PLOT_SIZE_M,
            "width": PLOT_SIZE_M,
        },
    }
    (FIXTURE_DIR / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    print(f"wrote {len(rows)} trees to {csv_path}", file=sys.stderr)
    print(f"wrote config to {FIXTURE_DIR / 'config.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
