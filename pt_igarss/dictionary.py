"""Tree-code dictionaries: user-supplied parameter tables for generators.

Per the design doc ("A note on generator agnosticism"), the dictionary is the
bridge between inventory data (DBH, HT, TREE_CODE) and generator parameters.
It is generator-specific, keyed by tree code, and must contain a GENERAL
entry used when no key matches.

Format (JSON object):

    {
      "GENERAL": {"preset": "generic", "angle": 68.0},
      "FIR":     {"preset": "fir", "droop": 12.0},
      "SW":      {"DESCRIPTION": "doc only", "preset": "fir"}
    }

Rules (v1, owner-decided 2026-12-26):
- Values are scalars only: int/float, or strings for enum-like keys such as
  "preset". Ranges, applicability bounds, and DBH/HT expressions are
  explicitly deferred; non-scalar values are rejected at load time.
- "DESCRIPTION" is allowed as documentation metadata and ignored by
  generators.
- Lookup is an exact string match on TREE_CODE, falling back to GENERAL.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GENERAL_KEY = "GENERAL"
DESCRIPTION_KEY = "DESCRIPTION"


def load_dictionary(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load and validate a tree-code dictionary JSON file.

    Raises ValueError with a clear message on any format violation.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"dictionary {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not data:
        raise ValueError(f"dictionary {path} must be a non-empty JSON object")
    if GENERAL_KEY not in data:
        raise ValueError(
            f"dictionary {path} is missing the required {GENERAL_KEY!r} entry"
        )
    for code, entry in data.items():
        if not isinstance(entry, dict):
            raise ValueError(f"dictionary entry {code!r} must be an object")
        for key, value in entry.items():
            if isinstance(value, bool) or value is None or isinstance(
                value, (list, dict)
            ):
                raise ValueError(
                    f"dictionary entry {code!r} key {key!r} has a non-scalar "
                    f"value {value!r}; ranges, bounds, and expressions are "
                    "deferred -- use int/float (or a string for enum keys "
                    "like 'preset')"
                )
    return data


def resolve_entry(dictionary: dict[str, dict[str, Any]], tree_code: str) -> dict[str, Any]:
    """Return the dictionary entry for `tree_code`, falling back to GENERAL."""
    entry = dictionary.get(str(tree_code))
    if entry is None:
        entry = dictionary.get(GENERAL_KEY)
    if entry is None:
        raise ValueError(
            f"no dictionary entry for tree code {tree_code!r} and no "
            f"{GENERAL_KEY!r} fallback"
        )
    return entry
