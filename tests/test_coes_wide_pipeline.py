from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pandas as pd

from hydropower_forecasting.data.coes_wide_exports import audit_coes_wide_exports
from hydropower_forecasting.data.coes_wide_silver import build_wide_silver
from hydropower_forecasting.data.coes_gold import build_gold_daily, GOLD_COLUMNS
from hydropower_forecasting.data.coes_static_dimension import validate_static_dimension
from hydropower_forecasting.models.daily_tabular_forecaster import (
    build_horizon_examples, chronological_train_test,
)


def _write_wide(path: Path, rows, labels=("A", "A")):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["fechahora", *labels])
        writer.writerows(rows)


def test_bronze_preserves_duplicate_header_positions_and_hash(tmp_path):
    path = tmp_path / "2018.csv"
    _write_wide(path, [
        ["01/01/2018 00:15", "1.0", "0"],
        ["01/01/2018 00:30", "", "2.0"],
    ])
    report, catalog = audit_coes_wide_exports([path])
    assert report["bronze_integrity"] == "PASS"
    assert len(catalog) == 2
    assert catalog["duplicate_label_in_file"].all()
    assert catalog["source_series_id"].nunique() == 2
    assert report["files"][0]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_silver_keeps_zero_and_missing_distinct_and_does_not_derive_energy(tmp_path):
    path = tmp_path / "2018.csv"
    _write_wide(path, [
        ["01/01/2018 00:15", "0", ""],
        ["01/01/2018 00:30", "0", "2"],
    ])
    report = build_wide_silver([path], tmp_path / "silver")
    frame = pd.read_csv(tmp_path / "silver/silver_daily_qc_profiles.csv")
    assert report["daily_energy_derived"] is False
    assert (frame["zero_count"] == 2).any()
    assert (frame["missing_or_invalid_count"] > 0).any()


def test_silver_counts_only_complete_96_slot_zero_days_as_inactivity(tmp_path):
    path = tmp_path / "complete.csv"
    stamps = pd.date_range("2025-01-01 00:15", periods=192, freq="15min")
    rows = []
    for stamp in stamps:
        rows.append([stamp.strftime("%d/%m/%Y %H:%M"), "0", "1"])
    _write_wide(path, rows, labels=("zero_series", "positive_series"))
    report = build_wide_silver([path], tmp_path / "silver", thresholds_days=(1, 7, 30, 90))
    profiles = pd.read_csv(tmp_path / "silver/silver_daily_qc_profiles.csv")
    zero = profiles.loc[profiles["source_series_label"].eq("zero_series")]
    assert len(zero) == 2
    assert zero["complete_zero_day"].all()
    assert not profiles.loc[
        profiles["source_series_label"].eq("positive_series"), "complete_zero_day"
    ].any()
    inactivity = pd.read_csv(tmp_path / "silver/silver_inactivity_summary.csv")
    series = inactivity.loc[inactivity["source_series_label"].eq("zero_series")].iloc[0]
    assert series["longest_consecutive_complete_zero_days"] == 2
    assert report["daily_energy_derived"] is False


def test_gold_holds_without_official_energy_and_writes_empty_schema(tmp_path):
    report = build_gold_daily(
        tmp_path / "missing.csv", tmp_path / "gold.csv", tmp_path / "status.json"
    )
    assert report["status"] == "HOLD"
    assert report["rows_written"] == 0
    assert list(pd.read_csv(tmp_path / "gold.csv").columns) == GOLD_COLUMNS


def test_gold_rejects_unverified_or_wrong_unit_target(tmp_path):
    source = tmp_path / "energy.csv"
    pd.DataFrame([{
        "date": "2025-01-01", "company_id": "1", "plant_id": "P", "unit_id": "U",
        "canonical_unit_id": "COES:UNIT:U", "canonical_plant_id": "COES:PLANT:P",
        "generation_energy_mwh": 10, "energy_unit": "MW", "source_file": "a.csv",
        "source_sha256": "abc", "observed_at": "2025-01-02T00:00:00Z",
        "available_at": "2025-01-02T01:00:00Z", "measurement_boundary": "UNVERIFIED", "measurement_boundary_status": "PENDING",
        "measurement_boundary_source_ref": "boundary-doc", "identity_crosswalk_ref": "x",
        "target_definition_source_ref": "target-doc", "unit_source_ref": "unit-doc",
        "identity_status": "PENDING", "unit_status": "VERIFIED",
        "target_definition_status": "VERIFIED", "validation_status": "PENDING",
    }]).to_csv(source, index=False)
    report = build_gold_daily(source, tmp_path / "gold.csv", tmp_path / "status.json")
    assert report["status"] == "HOLD"
    assert "target_energy_unit_unrecognized" in report["blockers"]


def test_gold_converts_verified_wh_to_canonical_mwh_without_power_substitution(tmp_path):
    source_record = tmp_path / "daily_energy_raw.csv"
    source_record.write_text("official daily energy source\n", encoding="utf-8")
    digest = hashlib.sha256(source_record.read_bytes()).hexdigest()
    source = tmp_path / "energy.csv"
    pd.DataFrame([{
        "date": "2025-01-01", "company_id": "1", "plant_id": "P", "unit_id": "U",
        "canonical_unit_id": "COES:UNIT:U", "canonical_plant_id": "COES:PLANT:P",
        "generation_energy_mwh": 250000, "energy_unit": "Wh",
        "source_file": str(source_record), "source_sha256": digest,
        "observed_at": "2025-01-02T00:00:00Z", "available_at": "2025-01-02T01:00:00Z",
        "measurement_boundary": "generator_terminal", "measurement_boundary_status": "VERIFIED",
        "measurement_boundary_source_ref": "boundary-doc", "identity_crosswalk_ref": "crosswalk.csv#1",
        "target_definition_source_ref": "target-doc", "unit_source_ref": "unit-doc",
        "identity_status": "VERIFIED", "unit_status": "VERIFIED",
        "target_definition_status": "VERIFIED", "validation_status": "VERIFIED",
    }]).to_csv(source, index=False)
    report = build_gold_daily(source, tmp_path / "gold.csv", tmp_path / "status.json")
    gold = pd.read_csv(tmp_path / "gold.csv")
    assert report["status"] == "BUILT"
    assert gold.loc[0, "generation_energy_mwh"] == 0.25
    assert gold.loc[0, "energy_unit"] == "MWh/day"
    assert gold.loc[0, "target_source_unit"] == "Wh"
    assert gold.loc[0, "target_source"] == "COES_OFFICIAL_DAILY_ENERGY"


def test_static_dimension_marks_unverified_metadata_not_promoted():
    frame = pd.DataFrame([{
        "company_id": "1", "plant_id": "P", "unit_id": "U", "attribute": "altitude",
        "value": 3000, "unit": "m", "source_ref": "doc", "reference_date": "2025-01-01",
        "available_at": "2025-01-01T00:00:00Z", "valid_from": "2025-01-01",
        "valid_to": "2026-01-01", "confidence": "high", "validation_status": "PENDING",
    }])
    assert not validate_static_dimension(frame).iloc[0]["attribute_verified"]


def test_horizon_examples_use_only_available_lag_features_and_preserve_future_label_time():
    dates = pd.date_range("2025-01-01", periods=25, freq="D")
    frame = pd.DataFrame({
        "company_id": "1", "plant_id": "P", "unit_id": "U",
        "date": dates, "generation_energy_mwh": range(25),
        "available_at": [f"{d.date()}T23:00:00Z" for d in dates],
        "quality_flag": "VERIFIED", "target_source": "COES_OFFICIAL_DAILY_ENERGY",
        "energy_unit": "MWh/day", "measurement_boundary": "generator_terminal",
        "identity_crosswalk_ref": "crosswalk.csv#1", "source_sha256": "abc123",
    })
    examples = build_horizon_examples(frame, horizon_days=1)
    assert not examples.empty
    assert (examples["target_available_at"] > examples["forecast_origin"]).any()
    train, test = chronological_train_test(examples)
    fit_origin = test["forecast_origin"].min()
    assert train["forecast_origin"].max() < test["forecast_origin"].min()
    assert (train["target_available_at"] <= fit_origin).all()
    assert (train["feature_available_at"] <= train["forecast_origin"]).all()
    assert (test["feature_available_at"] <= test["forecast_origin"]).all()


def test_gap_in_daily_calendar_is_not_interpreted_as_contiguous_lags():
    dates = pd.to_datetime([
        "2025-01-01", "2025-01-02", "2025-01-04", "2025-01-05",
        "2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09",
        "2025-01-10", "2025-01-11",
    ])
    frame = pd.DataFrame({
        "company_id": "1", "plant_id": "P", "unit_id": "U",
        "date": dates, "generation_energy_mwh": range(10),
        "available_at": [f"{d.date()}T23:00:00Z" for d in dates],
        "quality_flag": "VERIFIED", "target_source": "COES_OFFICIAL_DAILY_ENERGY",
        "energy_unit": "MWh/day", "measurement_boundary": "generator_terminal",
        "identity_crosswalk_ref": "crosswalk.csv#1", "source_sha256": "abc123",
    })
    examples = build_horizon_examples(frame, horizon_days=1)
    assert examples.empty



def test_static_predictors_are_included_only_when_available_at_origin():
    dates = pd.date_range("2025-01-01", periods=25, freq="D")
    available_metadata = json.dumps({
        "altitude_m": {
            "value": 3500, "unit": "m", "source_ref": "technical-sheet",
            "reference_date": "2024-01-01", "available_at": "2024-01-01T00:00:00Z",
            "valid_from": "2024-01-01", "valid_to": "2030-01-01", "confidence": "high",
        }
    })
    future_metadata = json.dumps({
        "altitude_m": {
            "value": 3500, "unit": "m", "source_ref": "technical-sheet",
            "reference_date": "2024-01-01", "available_at": "2026-01-01T00:00:00Z",
            "valid_from": "2024-01-01", "valid_to": "2030-01-01", "confidence": "high",
        }
    })
    base = {
        "company_id": "1", "plant_id": "P", "unit_id": "U",
        "date": dates, "generation_energy_mwh": range(25),
        "available_at": [f"{d.date()}T23:00:00Z" for d in dates],
        "quality_flag": "VERIFIED", "target_source": "COES_OFFICIAL_DAILY_ENERGY",
        "energy_unit": "MWh/day", "measurement_boundary": "generator_terminal",
        "identity_crosswalk_ref": "crosswalk.csv#1", "source_sha256": "abc123",
    }
    known = pd.DataFrame({**base, "static_attributes_json": available_metadata})
    examples = build_horizon_examples(known, horizon_days=1)
    assert not examples.empty
    assert (examples["static__altitude_m"] == 3500).all()
    assert (examples["feature_available_at"] <= examples["forecast_origin"]).all()

    not_yet_known = pd.DataFrame({**base, "static_attributes_json": future_metadata})
    future_examples = build_horizon_examples(not_yet_known, horizon_days=1)
    assert "static__altitude_m" not in future_examples.columns


def test_missing_calendar_date_breaks_consecutive_zero_run(tmp_path):
    path = tmp_path / "missing_day.csv"
    rows = []
    for day in ("2025-01-01", "2025-01-03"):
        stamps = pd.date_range(f"{day} 00:15", periods=96, freq="15min")
        rows.extend([[stamp.strftime("%d/%m/%Y %H:%M"), "0"]
                     for stamp in stamps])
    _write_wide(path, rows, labels=("zero_series",))
    build_wide_silver([path], tmp_path / "silver")
    inactivity = pd.read_csv(tmp_path / "silver/silver_inactivity_summary.csv")
    series = inactivity.iloc[0]
    assert series["days_without_any_source_row"] == 1
    assert series["complete_zero_days"] == 2
    assert series["longest_consecutive_complete_zero_days"] == 1
    assert json.loads(series["zero_run_counts_at_threshold"])["1"] == 2


def test_horizon_examples_support_d_plus_14_without_changing_target_semantics():
    dates = pd.date_range("2025-01-01", periods=40, freq="D")
    frame = pd.DataFrame({
        "company_id": "1", "plant_id": "P", "unit_id": "U",
        "date": dates, "generation_energy_mwh": range(40),
        "available_at": [f"{d.date()}T23:00:00Z" for d in dates],
        "quality_flag": "VERIFIED", "target_source": "COES_OFFICIAL_DAILY_ENERGY",
        "energy_unit": "MWh/day", "measurement_boundary": "generator_terminal",
        "identity_crosswalk_ref": "crosswalk.csv#1", "source_sha256": "abc123",
    })
    examples = build_horizon_examples(frame, horizon_days=14)
    assert not examples.empty
    assert examples["horizon_days"].eq(14).all()
