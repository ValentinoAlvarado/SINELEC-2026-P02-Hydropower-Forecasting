from __future__ import annotations

import csv
from datetime import date

import pytest

from scripts.validate_coes_meter_export import parse_date, validate_export


def _write_csv(path, rows):
    headers = ["Medifecha", "Ptomedicodi", "Central", *[f"H{i}" for i in range(1, 97)]]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _row(day="2025-01-01", point="101"):
    return {"Medifecha": day, "Ptomedicodi": point, "Central": "C.H. TEST",
            **{f"H{i}": "1.0" for i in range(1, 97)}}


def _validate(source):
    return validate_export(
        source, date_from=date(2025, 1, 1), date_to=date(2025, 1, 31),
        company="TEST", generation_type="Hidroelectrica",
        parameter="Potencia activa", source_url="https://example.invalid",
    )


def test_parse_date_accepts_coes_date_formats():
    assert parse_date("2025-01-03") == date(2025, 1, 3)
    assert parse_date("03/01/2025") == date(2025, 1, 3)
    assert parse_date("2025-01-03T11:52:37.9314507-05:00") == date(2025, 1, 3)
    assert parse_date("not-a-date") is None


def test_valid_export_passes_structure_but_keeps_scientific_gates_closed(tmp_path):
    source = tmp_path / "export.csv"
    _write_csv(source, [_row()])
    report = _validate(source)
    assert report["decision"]["structural_validation"] == "PASS"
    assert report["decision"]["daily_mwh_aggregation"] == "NOT_AUTHORIZED"
    assert report["observations"]["distinct_point_ids"] == 1
    assert report["observations"]["non_null_slot_counts"]["H96"] == 1


def test_blank_dates_are_retained_and_get_only_provisional_query_anchor(tmp_path):
    source = tmp_path / "undated.csv"
    _write_csv(source, [_row(day="")])
    report = _validate(source)
    assert report["decision"]["structural_validation"] == "PASS_WITH_UNDATED_ROWS"
    assert report["decision"]["date_resolution"] == "PARTIAL_UNRESOLVED"
    assert report["decision"]["provisional_dates_are_observations"] is False
    assert report["observations"]["blank_dates"] == 1
    assert report["observations"]["undated_row_anchors"] == [{
        "source_csv_row": 2,
        "ptomedicodi": "101",
        "provisional_date": "2025-01-01",
        "provisional_date_role": "QUERY_WINDOW_START_NOT_OBSERVED",
    }]


def test_duplicate_point_date_is_a_structural_failure(tmp_path):
    source = tmp_path / "duplicates.csv"
    _write_csv(source, [_row(), _row()])
    report = _validate(source)
    assert report["decision"]["structural_validation"] == "FAIL"
    assert report["observations"]["duplicate_point_date_groups"] == 1


def test_out_of_range_date_is_a_structural_failure(tmp_path):
    source = tmp_path / "out-of-range.csv"
    _write_csv(source, [_row(day="2025-02-01")])
    report = _validate(source)
    assert report["decision"]["structural_validation"] == "FAIL"
    assert report["observations"]["out_of_query_range_rows"] == 1


def test_malformed_nonempty_date_is_not_treated_as_blank(tmp_path):
    source = tmp_path / "malformed.csv"
    _write_csv(source, [_row(day="not-a-date")])
    report = _validate(source)
    assert report["decision"]["structural_validation"] == "FAIL"
    assert report["observations"]["malformed_dates"] == 1
    assert report["observations"]["blank_dates"] == 0


def test_missing_native_slot_fails_fast(tmp_path):
    source = tmp_path / "missing-slot.csv"
    headers = ["Medifecha", "Ptomedicodi", *[f"H{i}" for i in range(1, 96)]]
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerow({"Medifecha": "2025-01-01", "Ptomedicodi": "101"})
    with pytest.raises(ValueError, match="H96"):
        _validate(source)
