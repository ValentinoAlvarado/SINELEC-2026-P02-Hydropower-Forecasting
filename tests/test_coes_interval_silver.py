from __future__ import annotations

import csv
import gzip
import json

import pandas as pd

from hydropower_forecasting.data.coes_interval_silver import build_coes_interval_silver


def _write_wide(path, stamps, values_by_column, labels=("PLANT A",)):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["fechahora", *labels])
        for row_index, stamp in enumerate(stamps):
            writer.writerow([
                stamp.strftime("%d/%m/%Y %H:%M"),
                *[values[row_index] for values in values_by_column],
            ])


def test_builds_one_long_master_table_and_flags_zero_runs_without_deleting(tmp_path):
    stamps_1 = pd.date_range("2025-01-01 00:15", periods=96, freq="15min")
    stamps_2 = pd.date_range("2025-01-02 00:15", periods=96, freq="15min")
    first_values = ["0"] * 4 + ["10"] * 92
    second_values = ["0"] * 96
    first = tmp_path / "2018-2019.csv"
    second = tmp_path / "2020-2021.csv"
    _write_wide(first, stamps_1, [first_values])
    _write_wide(second, stamps_2, [second_values])

    output = tmp_path / "silver"
    report = build_coes_interval_silver([first, second], output)

    panel_path = output / "silver_coes_15min_panel.csv.gz"
    with gzip.open(panel_path, "rt", encoding="utf-8", newline="") as stream:
        panel = pd.read_csv(stream)
    daily = pd.read_csv(output / "silver_coes_daily_quality.csv")
    catalog = pd.read_csv(output / "silver_coes_series_catalog.csv")
    zero_runs = pd.read_csv(output / "silver_coes_zero_runs_ge_threshold.csv")

    assert len(panel) == 192
    assert panel["source_series_id"].nunique() == 1
    assert panel["quality_flag"].eq("EXACT_ZERO").sum() == 100
    assert panel["zero_run_ge_review_threshold"].sum() == 100
    assert len(zero_runs) == 2
    assert report["daily_energy_derived"] is False
    assert daily["complete_96_unique_regular_valid_intervals"].all()
    assert daily.loc[daily["complete_zero_day"], "operating_date_candidate"].tolist() == [
        "2025-01-02"
    ]
    assert daily["pre_first_positive_candidate"].eq(False).all()
    assert catalog.loc[0, "operating_start_status"] == "PROXY_ONLY_NOT_OFFICIAL"
    mappings = json.loads(catalog.loc[0, "source_column_mappings"])
    assert {item["source_file"] for item in mappings} == {
        "2018-2019.csv", "2020-2021.csv"
    }


def test_duplicate_headers_remain_separate_candidate_series(tmp_path):
    stamps = pd.date_range("2025-01-01 00:15", periods=2, freq="15min")
    source = tmp_path / "duplicate_headers.csv"
    _write_wide(source, stamps, [["1", "2"], ["3", "4"]], labels=("A", "A"))

    output = tmp_path / "silver"
    report = build_coes_interval_silver([source], output)
    with gzip.open(output / "silver_coes_15min_panel.csv.gz", "rt", encoding="utf-8") as stream:
        panel = pd.read_csv(stream)

    assert report["candidate_series_count"] == 2
    assert panel["source_series_id"].nunique() == 2
    assert panel.groupby("source_series_id")["value_numeric_candidate"].count().eq(2).all()


def test_missing_nonnumeric_nonfinite_and_negative_values_are_distinguished(tmp_path):
    stamps = pd.date_range("2025-01-01 00:15", periods=5, freq="15min")
    source = tmp_path / "quality.csv"
    _write_wide(source, stamps, [["", "bad", "NaN", "-1", "0"]])

    output = tmp_path / "silver"
    report = build_coes_interval_silver([source], output)
    with gzip.open(output / "silver_coes_15min_panel.csv.gz", "rt", encoding="utf-8") as stream:
        panel = pd.read_csv(stream)

    assert panel["quality_flag"].tolist() == [
        "MISSING", "NON_NUMERIC", "NON_FINITE", "NEGATIVE_REVIEW", "EXACT_ZERO"
    ]
    assert report["quality_flag_counts"]["MISSING"] == 1
    assert report["quality_flag_counts"]["NON_NUMERIC"] == 1
    assert report["quality_flag_counts"]["NON_FINITE"] == 1
    assert report["quality_flag_counts"]["NEGATIVE_REVIEW"] == 1
    assert report["quality_flag_counts"]["EXACT_ZERO"] == 1
