"""Tests for the tree-code dictionary (pt_igarss.dictionary)."""

import json
from pathlib import Path

import pytest

from pt_igarss.dictionary import GENERAL_KEY, load_dictionary, resolve_entry


def write_dict(tmp_path: Path, data: object, name: str = "dict.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def test_load_valid_dictionary(tmp_path: Path) -> None:
    path = write_dict(
        tmp_path,
        {
            "GENERAL": {"preset": "generic", "angle": 68.0},
            "FIR": {"DESCRIPTION": "doc only", "preset": "fir", "droop": 12},
        },
    )
    data = load_dictionary(path)
    assert data["FIR"]["droop"] == 12
    assert data["GENERAL"]["preset"] == "generic"


def test_missing_general_entry_rejected(tmp_path: Path) -> None:
    path = write_dict(tmp_path, {"FIR": {"preset": "fir"}})
    with pytest.raises(ValueError, match="GENERAL"):
        load_dictionary(path)


def test_empty_object_rejected(tmp_path: Path) -> None:
    path = write_dict(tmp_path, {})
    with pytest.raises(ValueError, match="non-empty"):
        load_dictionary(path)


def test_non_object_entry_rejected(tmp_path: Path) -> None:
    path = write_dict(tmp_path, {"GENERAL": {"preset": "generic"}, "FW": 3})
    with pytest.raises(ValueError, match="must be an object"):
        load_dictionary(path)


@pytest.mark.parametrize(
    "bad_value",
    [
        [0.1, 0.3],  # range
        {"lo": 0.1, "hi": 0.3},  # bounds object
        None,
        True,
    ],
)
def test_non_scalar_values_rejected(tmp_path: Path, bad_value: object) -> None:
    path = write_dict(tmp_path, {"GENERAL": {"preset": "generic", "X": bad_value}})
    with pytest.raises(ValueError, match="non-scalar"):
        load_dictionary(path)


def test_string_values_allowed_for_enum_keys(tmp_path: Path) -> None:
    path = write_dict(tmp_path, {"GENERAL": {"preset": "generic"}})
    assert load_dictionary(path)["GENERAL"]["preset"] == "generic"


def test_invalid_json_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_dictionary(path)


def test_resolve_exact_match() -> None:
    dictionary = {"GENERAL": {"preset": "generic"}, "FIR": {"preset": "fir"}}
    assert resolve_entry(dictionary, "FIR")["preset"] == "fir"


def test_resolve_falls_back_to_general() -> None:
    dictionary = {"GENERAL": {"preset": "generic"}, "FIR": {"preset": "fir"}}
    assert resolve_entry(dictionary, "UNKNOWN")["preset"] == "generic"
    # non-string codes are stringified before matching
    assert resolve_entry(dictionary, 52)["preset"] == "generic"


def test_resolve_numeric_code_matches_string_key() -> None:
    dictionary = {GENERAL_KEY: {"preset": "generic"}, "52": {"preset": "fir"}}
    assert resolve_entry(dictionary, 52)["preset"] == "fir"
    assert resolve_entry(dictionary, "52")["preset"] == "fir"
