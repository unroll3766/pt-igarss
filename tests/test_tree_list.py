"""Tests for the tree-list loader, using the synthetic example CSV as the fixture."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pt_igarss.tree_list import (
    CONTRACT_COLUMNS,
    PlotGeometry,
    TreeListConfig,
    load_tree_list,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_CSV = REPO_ROOT / "examples" / "example_list.synthetic.csv"
EXAMPLE_CONFIG_JSON = REPO_ROOT / "examples" / "tree_list_config.example.json"

# Synthetic placeholder plot geometry; contains every tree in
# example_list.synthetic.csv.
EXAMPLE_PLOT = PlotGeometry(
    shape="rectangular",
    center_x=18500.0,
    center_y=-27000.0,
    length=1000.0,
    width=2000.0,
)


def example_config() -> TreeListConfig:
    return TreeListConfig(
        column_map={
            "X": "tree_x",
            "Y": "tree_y",
            "DBH": "DIA",
            "HT": "HT",
            "TREE_CODE": "SPCD",
        },
        dia_unit="cm",
        dia_floor=12.7,
        plot=EXAMPLE_PLOT,
        validate_distributions=True,
        distribution_columns={"DBH": ("DIA_mu", "DIA_sd"), "HT": ("HT_mu", "HT_sd")},
    )


def test_example_list_loads_to_contract() -> None:
    df = load_tree_list(EXAMPLE_CSV, example_config())
    assert list(df.columns) == list(CONTRACT_COLUMNS)
    assert len(df) == 16
    assert list(df["TREE_UID"]) == [f"{i:04d}" for i in range(1, 17)]
    assert (df["Z"] == 0.0).all()
    assert set(df["TREE_CODE"].unique()) == {"52"}


def test_example_list_units_and_ranges() -> None:
    df = load_tree_list(EXAMPLE_CSV, example_config())
    assert df["DBH"].min() == pytest.approx(0.127)  # 12.7 cm floor, in metres
    assert df["DBH"].max() == pytest.approx(0.425)
    assert (df["DBH"] >= 0.127).all()
    assert df["HT"].min() == pytest.approx(7.8)
    assert df["HT"].max() == pytest.approx(23.1)
    assert df["X"].between(0, 1000).all()
    assert df["Y"].between(0, 2000).all()


def test_example_list_local_origin_is_lower_left_of_bounding_box() -> None:
    df = load_tree_list(EXAMPLE_CSV, example_config())
    source = pd.read_csv(EXAMPLE_CSV)
    origin_x, origin_y = EXAMPLE_PLOT.origin()
    assert origin_x == pytest.approx(EXAMPLE_PLOT.center_x - 500.0)
    assert origin_y == pytest.approx(EXAMPLE_PLOT.center_y - 1000.0)
    assert df["X"].to_numpy() == pytest.approx(source["tree_x"].to_numpy() - origin_x)
    assert df["Y"].to_numpy() == pytest.approx(source["tree_y"].to_numpy() - origin_y)


def test_example_list_emits_no_validation_warnings() -> None:
    # Synthetic file: max |z| is 1.63 (DBH) and 1.47 (HT) by construction.
    df = load_tree_list(EXAMPLE_CSV, example_config())
    assert df.attrs["validation_warnings"] == []


def test_uids_are_deterministic_across_loads() -> None:
    first = load_tree_list(EXAMPLE_CSV, example_config())
    second = load_tree_list(EXAMPLE_CSV, example_config())
    assert list(first["TREE_UID"]) == list(second["TREE_UID"])


def test_example_config_json_loads() -> None:
    config = TreeListConfig.from_json(EXAMPLE_CONFIG_JSON)
    assert config.dia_unit == "cm"
    assert config.dia_floor == 12.7
    assert config.plot == EXAMPLE_PLOT
    assert config.distribution_columns == {
        "DBH": ("DIA_mu", "DIA_sd"),
        "HT": ("HT_mu", "HT_sd"),
    }
    df = load_tree_list(EXAMPLE_CSV, config)
    assert len(df) == 16


def test_circular_plot_origin_and_extents() -> None:
    plot = PlotGeometry(shape="circular", center_x=100.0, center_y=200.0, radius=50.0)
    assert plot.origin() == (50.0, 150.0)
    assert plot.extents() == (100.0, 100.0)


def test_circular_plot_local_range(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("x,y,d,h,c\n125,175,20,10,A\n175,225,30,12,B\n")
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        plot=PlotGeometry(shape="circular", center_x=150.0, center_y=200.0, radius=50.0),
    )
    df = load_tree_list(csv, config)
    assert list(df["X"]) == [25.0, 75.0]
    assert list(df["Y"]) == [25.0, 75.0]
    assert df.attrs["validation_warnings"] == []


def test_circular_plot_outside_disc_warns(tmp_path: Path) -> None:
    """A tree inside the bounding box but outside the disc must warn
    (regression: the check used the bounding box; owner decision 2026-12-27)."""
    csv = tmp_path / "trees.csv"
    # plot center (10,10) R=10 -> origin (0,0); local (0.5,0.5) is inside the
    # bbox [0,20]x[0,20] but ~13.4 m from the disc center (10,10)
    csv.write_text("x,y,d,h,c\n0.5,0.5,0.3,12,A\n10,10,0.3,12,B\n")
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        plot=PlotGeometry(shape="circular", center_x=10.0, center_y=10.0, radius=10.0),
    )
    df = load_tree_list(csv, config)
    assert len(df) == 2  # nothing dropped
    warnings = df.attrs["validation_warnings"]
    assert len(warnings) == 1
    assert "0001" in warnings[0] and "circular" in warnings[0]


def test_coordinates_pass_through_without_plot(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("x,y,d,h,c\n5.5,6.5,0.3,12,A\n")
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"}
    )
    df = load_tree_list(csv, config)
    assert df["X"].iloc[0] == 5.5
    assert df["Y"].iloc[0] == 6.5


def test_tree_outside_plot_warns_but_loads(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("x,y,d,h,c\n10,10,0.3,12,A\n500,10,0.3,12,B\n")
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        plot=PlotGeometry(shape="rectangular", center_x=50.0, center_y=50.0, length=100.0, width=100.0),
    )
    df = load_tree_list(csv, config)
    assert len(df) == 2  # nothing dropped
    warnings = df.attrs["validation_warnings"]
    assert len(warnings) == 1
    assert "0002" in warnings[0]  # second row is the one outside the plot
    assert "tree-list warning" in capsys.readouterr().err


def test_distribution_outlier_warns_but_loads(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text(
        "x,y,d,h,c,d_mu,d_sd,h_mu,h_sd\n"
        "10,10,20,10,A,20,5,10,2\n"  # in distribution
        "20,20,20,40,B,20,5,10,2\n"  # HT z = +15 -> warning
    )
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        validate_distributions=True,
        distribution_columns={"DBH": ("d_mu", "d_sd"), "HT": ("h_mu", "h_sd")},
    )
    df = load_tree_list(csv, config)
    assert len(df) == 2
    warnings = df.attrs["validation_warnings"]
    assert len(warnings) == 1
    assert "0002" in warnings[0] and "HT" in warnings[0]
    assert "tree-list warning" in capsys.readouterr().err


def test_floor_values_are_not_flagged_as_outliers(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text(
        "x,y,d,h,c,d_mu,d_sd,h_mu,h_sd\n"
        "10,10,12.7,10,A,30,5,10,2\n"  # DBH at floor, far below mu -> censored, no warning
    )
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
        dia_unit="cm",
        dia_floor=12.7,
        validate_distributions=True,
        distribution_columns={"DBH": ("d_mu", "d_sd"), "HT": ("h_mu", "h_sd")},
    )
    df = load_tree_list(csv, config)
    assert df.attrs["validation_warnings"] == []
    assert df["DBH"].iloc[0] == pytest.approx(0.127)


def test_provided_uid_column_is_used(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("uid,x,y,d,h,c\ntreeA,1,2,0.3,12,X\ntreeB,3,4,0.4,14,Y\n")
    config = TreeListConfig(
        column_map={
            "TREE_UID": "uid",
            "X": "x",
            "Y": "y",
            "DBH": "d",
            "HT": "h",
            "TREE_CODE": "c",
        }
    )
    df = load_tree_list(csv, config)
    assert list(df["TREE_UID"]) == ["treeA", "treeB"]


def test_duplicate_uids_raise(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("uid,x,y,d,h,c\ntreeA,1,2,0.3,12,X\ntreeA,3,4,0.4,14,Y\n")
    config = TreeListConfig(
        column_map={
            "TREE_UID": "uid",
            "X": "x",
            "Y": "y",
            "DBH": "d",
            "HT": "h",
            "TREE_CODE": "c",
        }
    )
    with pytest.raises(ValueError, match="duplicate TREE_UID"):
        load_tree_list(csv, config)


def test_zero_padded_uids_and_codes_preserved(tmp_path: Path) -> None:
    """UIDs/TREE_CODEs are read as strings: leading zeros survive the CSV
    roundtrip (pandas would otherwise parse '0001' as int 1)."""
    csv = tmp_path / "trees.csv"
    csv.write_text("uid,x,y,d,h,c\n0001,1,2,0.3,12,052\n0010,3,4,0.4,14,52\n")
    config = TreeListConfig(
        column_map={
            "TREE_UID": "uid",
            "X": "x",
            "Y": "y",
            "DBH": "d",
            "HT": "h",
            "TREE_CODE": "c",
        }
    )
    df = load_tree_list(csv, config)
    assert list(df["TREE_UID"]) == ["0001", "0010"]
    assert list(df["TREE_CODE"]) == ["052", "52"]


def test_optional_columns_pass_through(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("x,y,d,h,c,lat,lon,elev\n1,2,0.3,12,X,45.0,-120.0,500.0\n")
    config = TreeListConfig(
        column_map={
            "X": "x",
            "Y": "y",
            "DBH": "d",
            "HT": "h",
            "TREE_CODE": "c",
            "LAT": "lat",
            "LON": "lon",
            "ELEV": "elev",
        }
    )
    df = load_tree_list(csv, config)
    assert list(df.columns) == list(CONTRACT_COLUMNS) + ["LAT", "LON", "ELEV"]
    assert df["ELEV"].iloc[0] == 500.0


def test_missing_source_column_raises(tmp_path: Path) -> None:
    csv = tmp_path / "trees.csv"
    csv.write_text("x,y,d,h\n1,2,0.3,12\n")
    config = TreeListConfig(
        column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "nope"}
    )
    with pytest.raises(ValueError, match="not found"):
        load_tree_list(csv, config)


def test_config_requires_all_mapped_columns() -> None:
    with pytest.raises(ValueError, match="missing required"):
        TreeListConfig(column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h"})


def test_config_rejects_unknown_dia_unit() -> None:
    with pytest.raises(ValueError, match="dia_unit"):
        TreeListConfig(
            column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c"},
            dia_unit="furlongs",
        )


def test_config_rejects_unknown_column_map_keys() -> None:
    with pytest.raises(ValueError, match="unknown"):
        TreeListConfig(
            column_map={"X": "x", "Y": "y", "DBH": "d", "HT": "h", "TREE_CODE": "c", "FOO": "bar"}
        )


def test_plot_geometry_validation() -> None:
    with pytest.raises(ValueError, match="length and width"):
        PlotGeometry(shape="rectangular", center_x=0.0, center_y=0.0)
    with pytest.raises(ValueError, match="radius"):
        PlotGeometry(shape="circular", center_x=0.0, center_y=0.0)
    with pytest.raises(ValueError, match="unknown plot shape"):
        PlotGeometry(shape="triangular", center_x=0.0, center_y=0.0, radius=1.0)


def test_config_from_json_roundtrip(tmp_path: Path) -> None:
    raw = json.loads(EXAMPLE_CONFIG_JSON.read_text())
    path = tmp_path / "config.json"
    path.write_text(json.dumps(raw))
    config = TreeListConfig.from_json(path)
    assert config.column_map["DBH"] == "DIA"
    assert config.plot is not None and config.plot.shape == "rectangular"
