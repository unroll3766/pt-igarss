"""Run a JSON pipeline spec (PDAL-style stage array).

Usage (from the repo root, with the project env's interpreter):

    <pt-igarss-env>/bin/python examples/run_pipeline.py \
        examples/pipeline.example.json

    # LPy generator needs its own env:
    <pt-igarss-lpy-env>/bin/python examples/run_pipeline.py \
        examples/pipeline_lpy.example.json

The single positional argument is the pipeline JSON file. Input paths inside
the spec (csv, config, dictionary) resolve relative to that file's directory;
"output_dir" resolves against the current working directory. The run summary
is printed as JSON to stdout; diagnostics go to stderr.

See examples/pipeline.example.json and examples/pipeline_lpy.example.json for
the spec format, and pt_igarss/pipeline_runner.py for the stage handlers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root, no install needed

from pt_igarss.pipeline_runner import run_pipeline_file


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        summary = run_pipeline_file(sys.argv[1])
    except ValueError as exc:
        print(f"pipeline error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
