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


def _read_panel(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        return pd.read_csv(stream)


def test_builds_one_wide_master_table_and_flags_zero_runs_without_deleting(tmp_path):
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

    panel = _read_panel(output / "silver_coes_15min_panel.csv.gz")
    daily = pd.read_csv(output / "silver_coes_daily_quality.csv")
    catalog = pd.read_csv(output / "silver_coes_series_catalog.csv")
    zero_runs = pd.read_csv(output / "silver_coes_zero_runs_ge_threshold.csv")

    series_id = catalog.loc[0, "source_series_id"]
    assert len(panel) == 192
    assert series_id in panel.columns
    assert pd.to_numeric(panel[series_id]).eq(0).sum() == 100
    assert len(zero_runs) == 2
    assert report["daily_energy_derived"] is False
    assert daily["complete_96_unique_regular_valid_intervals"].all()
    assert daily.loc[daily["complete_zero_day"], "operating_date_candidate"].tolist() == [
        "2025-01-02"
    ]
    first_day = daily.loc[daily["operating_date_candidate"].eq("2025-01-01")].iloc[0]
    second_day = daily.loc[daily["operating_date_candidate"].eq("2025-01-02")].iloc[0]
    assert first_day["intervals_before_first_positive_candidate"] == 4
    assert first_day["pre_first_positive_candidate"]
    assert not second_day["pre_first_positive_candidate"]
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
    panel = _read_panel(output / "silver_coes_15min_panel.csv.gz")
    catalog = pd.read_csv(output / "silver_coes_series_catalog.csv")
    occurrence_one = catalog.loc[
        catalog["duplicate_label_occurrence"].eq(1), "source_series_id"
    ].iloc[0]
    occurrence_two = catalog.loc[
        catalog["duplicate_label_occurrence"].eq(2), "source_series_id"
    ].iloc[0]

    assert report["candidate_series_count"] == 2
    assert occurrence_one in panel.columns and occurrence_two in panel.columns
    assert len(panel) == 2
    assert pd.to_numeric(panel[occurrence_one]).tolist() == [1, 2]
    assert pd.to_numeric(panel[occurrence_two]).tolist() == [3, 4]


def test_missing_nonnumeric_nonfinite_and_negative_values_are_distinguished(tmp_path):
    stamps = pd.date_range("2025-01-01 00:15", periods=5, freq="15min")
    source = tmp_path / "quality.csv"
    _write_wide(source, stamps, [["", "bad", "NaN", "-1", "0"]])

    output = tmp_path / "silver"
    report = build_coes_interval_silver([source], output)
    panel = _read_panel(output / "silver_coes_15min_panel.csv.gz")
    catalog = pd.read_csv(output / "silver_coes_series_catalog.csv")
    series_id = catalog.loc[0, "source_series_id"]
    issues = pd.read_csv(output / "silver_coes_cell_issues.csv.gz")

    parsed = pd.to_numeric(panel[series_id], errors="coerce")
    assert parsed.iloc[:3].isna().all()
    assert parsed.iloc[3:].tolist() == [-1.0, 0.0]
    assert issues["quality_flag"].tolist() == [
        "MISSING", "NON_NUMERIC", "NON_FINITE", "NEGATIVE_REVIEW"
    ]
    assert report["cell_quality_counts"]["MISSING"] == 1
    assert report["cell_quality_counts"]["NON_NUMERIC"] == 1
    assert report["cell_quality_counts"]["NON_FINITE"] == 1
    assert report["cell_quality_counts"]["NEGATIVE_REVIEW"] == 1
    assert report["cell_quality_counts"]["EXACT_ZERO"] == 1

def test_first_positive_date_candidate_uses_shifted_operating_day(tmp_path):
    stamps = pd.date_range("2025-01-01 00:15", periods=96, freq="15min")
    values = ["0"] * 95 + ["10"]
    source = tmp_path / "midnight_boundary.csv"
    _write_wide(source, stamps, [values])

    output = tmp_path / "silver"
    build_coes_interval_silver([source], output)

    daily = pd.read_csv(output / "silver_coes_daily_quality.csv")
    catalog = pd.read_csv(output / "silver_coes_series_catalog.csv")

    # The last interval ends at 2025-01-02 00:00 but belongs to the
    # provisional operating date 2025-01-01 after the 15-minute shift.
    assert daily.loc[0, "operating_date_candidate"] == "2025-01-01"
    assert daily.loc[0, "first_positive_date_candidate"] == "2025-01-01"
    assert bool(daily.loc[0, "pre_first_positive_candidate"])
    assert catalog.loc[0, "first_positive_date_candidate"] == "2025-01-01"

def test_accepts_whitespace_around_timestamp_header(tmp_path):
    stamps = pd.date_range("2025-01-01 00:15", periods=4, freq="15min")
    source = tmp_path / "whitespace_header.csv"
    _write_wide(source, stamps, [["1", "2", "3", "4"]])
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("fechahora,PLANT A", " fechahora ,PLANT A", 1), encoding="utf-8")

    output = tmp_path / "silver"
    report = build_coes_interval_silver([source], output)

    assert report["timestamp_rows"] == 4
    assert report["candidate_series_count"] == 1
