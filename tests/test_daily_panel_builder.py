from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from hydropower_forecasting.data.daily_panel import (
    DailyPanelError,
    aggregate_15min_power_to_daily,
    attach_daily_past_covariate,
    build_calendar_spine,
    build_daily_panel,
)


def cohort(start="2025-03-01", end="2025-03-02"):
    return pd.DataFrame([{
        "entity_id": "plant_1",
        "plant_name": "Hydro Plant 1",
        "operation_start_date": start,
        "operation_end_date": end,
        "operation_window_status": "VERIFIED",
        "operation_window_source_ref": "https://example.invalid/official-operating-record",
        "approval_status": "APPROVED",
        "identity_status": "VERIFIED",
        "target_unit_status": "VERIFIED",
        "power_statistic_status": "VERIFIED",
        "measurement_boundary_status": "VERIFIED",
        "target_availability_status": "VERIFIED",
        "target_unit_source_ref": "https://example.invalid/meter-unit-contract",
        "power_statistic_source_ref": "https://example.invalid/meter-statistic-contract",
        "measurement_boundary": "generator_terminal",
        "measurement_boundary_source_ref": "https://example.invalid/meter-boundary-contract",
        "target_availability_source_ref": "https://example.invalid/label-publication-contract",
        "ptomedicodi": "9001",
        "meter_point_crosswalk_source_ref": "https://example.invalid/coes-meter-crosswalk",
        "regulation_regime": "seasonal_reservoir",
        "regulation_regime_status": "VERIFIED",
        "regulation_regime_source_ref": "https://example.invalid/plant-technical-file",
        "regulation_regime_classification_rationale": "Reservoir operation supports wet-to-dry-season water transfer",
        "effective_capacity_mw": 50.0,
        "gross_head_m": 100.0,
        "metadata_available_at": "2025-02-28T12:00:00-05:00",
        "metadata_source_ref": "https://example.invalid/plant-registry",
        "metadata_valid_from": "2020-01-01",
        "metadata_valid_to": "2030-12-31",
        "metadata_status": "VERIFIED",
    }])


def interval_rows(days=2, missing_last_interval_on_day_two=True, power=2.0):
    records = []
    for day_index in range(days):
        day = pd.Timestamp("2025-03-01", tz="America/Lima") + pd.Timedelta(days=day_index)
        times = pd.date_range(day, periods=96, freq="15min")
        if day_index == 1 and missing_last_interval_on_day_two:
            times = times[:-1]
        for start in times:
            end = start + pd.Timedelta(minutes=15)
            records.append({
                "entity_id": "plant_1",
                "interval_start": start,
                "interval_end": end,
                "forecast_origin": start - pd.Timedelta(1, unit="ns"),
                "target_available_at": end + pd.Timedelta(hours=2),
                "ptomedicodi": "9001",
                "measurement_boundary": "generator_terminal",
                "measurement_variable": "active_power",
                "value_unit": "MW",
                "value_statistic": "interval_average",
                "active_power_mw_15min": power,
                "source_file": "coes_raw_2025_chunk_001.json",
            })
    return pd.DataFrame(records)


def test_calendar_spine_is_daily_and_uses_approved_operating_bounds():
    calendar = build_calendar_spine(cohort())

    assert len(calendar) == 2
    assert calendar["interval_start"].tolist() == [
        pd.Timestamp("2025-03-01 00:00", tz="America/Lima"),
        pd.Timestamp("2025-03-02 00:00", tz="America/Lima"),
    ]
    assert calendar["operation_start_date"].eq("2025-03-01").all()
    assert calendar["operation_end_date"].eq("2025-03-02").all()
    assert calendar["operation_window_status"].eq("VERIFIED").all()
    assert calendar["operation_window_source_ref"].eq(
        "https://example.invalid/official-operating-record"
    ).all()
    assert calendar["regulation_regime"].eq("seasonal_reservoir").all()
    assert calendar["effective_capacity_mw"].eq(50.0).all()
    assert calendar["gross_head_m"].eq(100.0).all()
    assert calendar["metadata_status"].eq("VERIFIED").all()
    assert calendar["forecast_origin"].iloc[0] == (
        calendar["interval_start"].iloc[0] - pd.Timedelta(1, unit="ns")
    )


def test_daily_mwh_is_integrated_only_when_all_96_intervals_are_present():
    calendar = build_calendar_spine(cohort())
    panel = aggregate_15min_power_to_daily(
        interval_rows(), calendar, interval_minutes=15
    )

    assert panel.loc[0, "generation_energy_mwh"] == pytest.approx(48.0)
    assert panel.loc[0, "target_interval_count"] == 96
    assert panel.loc[0, "target_coverage_fraction"] == 1.0
    assert pd.isna(panel.loc[1, "generation_energy_mwh"])
    assert panel.loc[1, "target_interval_count"] == 95
    assert panel.loc[1, "target_missing_interval_count"] == 1
    assert pd.isna(panel.loc[1, "target_available_at"])
    assert len(panel) == 2


def test_confirmed_zero_generation_requires_96_explicit_zero_intervals():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False, power=0.0)
    panel = aggregate_15min_power_to_daily(intervals, calendar)

    assert panel.loc[0, "generation_energy_mwh"] == 0.0
    assert panel.loc[0, "target_valid_interval_count"] == 96


def test_missing_interval_is_not_interpreted_as_zero_generation():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False).iloc[:-1]
    panel = aggregate_15min_power_to_daily(intervals, calendar)

    assert pd.isna(panel.loc[0, "generation_energy_mwh"])
    assert panel.loc[0, "target_missing_interval_count"] == 1


def test_duplicate_meter_intervals_are_rejected_not_implicitly_summed():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals = pd.concat([intervals, intervals.iloc[[0]]], ignore_index=True)

    with pytest.raises(DailyPanelError, match="Duplicate"):
        aggregate_15min_power_to_daily(intervals, calendar)


def test_past_covariates_are_joined_only_when_both_event_and_available_before_origin():
    calendar = build_calendar_spine(cohort())
    source = pd.DataFrame([
        {
            "entity_id": "plant_1",
            "event_time": pd.Timestamp("2025-02-28 12:00", tz="America/Lima"),
            "available_at": pd.Timestamp("2025-02-28 18:00", tz="America/Lima"),
            "streamflow_m3_s": 8.0,
        },
        {
            "entity_id": "plant_1",
            "event_time": pd.Timestamp("2025-03-02 00:30", tz="America/Lima"),
            "available_at": pd.Timestamp("2025-03-02 02:00", tz="America/Lima"),
            "streamflow_m3_s": 99.0,
        },
    ])
    result = attach_daily_past_covariate(
        calendar,
        source,
        source_id="ana_hydrology_daily",
        value_columns=["streamflow_m3_s"],
        max_event_age="7D",
    )

    assert result["ana_hydrology_daily__streamflow_m3_s"].tolist() == [8.0, 8.0]
    assert (
        result["ana_hydrology_daily__available_at"].iloc[0]
        <= result["forecast_origin"].iloc[0]
    )


def test_future_event_cannot_masquerade_as_a_past_hydrology_observation():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    origin = calendar["forecast_origin"].iloc[0]
    source = pd.DataFrame([{
        "entity_id": "plant_1",
        "event_time": origin + pd.Timedelta(minutes=1),
        "available_at": origin - pd.Timedelta(minutes=1),
        "streamflow_m3_s": 8.0,
    }])

    with pytest.raises(DailyPanelError, match="event_time is after forecast_origin"):
        attach_daily_past_covariate(
            calendar, source, source_id="ana_hydrology_daily",
            value_columns=["streamflow_m3_s"], max_event_age="7D",
        )


def test_daily_panel_preserves_target_and_covariate_gaps():
    calendar = build_calendar_spine(cohort())
    intervals = interval_rows()
    hydro = pd.DataFrame([{
        "entity_id": "plant_1",
        "event_time": pd.Timestamp("2025-02-28 12:00", tz="America/Lima"),
        "available_at": pd.Timestamp("2025-02-28 18:00", tz="America/Lima"),
        "streamflow_m3_s": 8.0,
    }])
    panel, report = build_daily_panel(
        cohort(),
        intervals,
        {"ana_hydrology_daily": hydro},
        [{
            "source_id": "ana_hydrology_daily",
            "value_columns": ["streamflow_m3_s"],
            "max_event_age": "7D",
            "crosswalk_status": "VERIFIED",
            "required": True,
        }],
    )

    assert len(panel) == 2
    assert pd.isna(panel.loc[1, "generation_energy_mwh"])
    assert panel["ana_hydrology_daily__streamflow_m3_s"].tolist() == [8.0, 8.0]
    assert report["rows_dropped"] == 0
    assert report["target_imputation_applied"] is False
    assert report["covariate_imputation_applied"] is False
    assert panel["calendar__day_of_week_sin"].notna().all()
    assert panel["calendar__day_of_year_cos"].notna().all()
    assert panel["calendar__is_weekend"].tolist() == [0, 1]


def test_unverified_station_crosswalk_is_blocked():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    hydro = pd.DataFrame([{
        "entity_id": "plant_1",
        "event_time": pd.Timestamp("2025-02-28 12:00", tz="America/Lima"),
        "available_at": pd.Timestamp("2025-02-28 18:00", tz="America/Lima"),
        "streamflow_m3_s": 8.0,
    }])

    with pytest.raises(DailyPanelError, match="crosswalk is not VERIFIED"):
        build_daily_panel(
            cohort("2025-03-01", "2025-03-01"),
            intervals,
            {"ana_hydrology_daily": hydro},
            [{
                "source_id": "ana_hydrology_daily",
                "value_columns": ["streamflow_m3_s"],
                "max_event_age": "7D",
                "crosswalk_status": "UNVERIFIED",
                "required": True,
            }],
        )


def test_builder_configuration_is_explicitly_held_until_all_sources_verified():
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (root / "configs" / "build_daily_mwh_panel.yaml").read_text(encoding="utf-8")
    )

    assert config["target"]["power_statistic_status"] == "UNVERIFIED"
    assert config["target"]["measurement_boundary_status"] == "UNVERIFIED"
    assert config["scientific_gates"]
    assert all(value is False for value in config["scientific_gates"].values())


def test_daily_panel_preserves_meter_point_and_measurement_boundary():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals["ptomedicodi"] = "9001"
    intervals["measurement_boundary"] = "generator_terminal"
    intervals["source_file"] = "coes_2025.json"

    panel = aggregate_15min_power_to_daily(intervals, calendar)

    assert panel.loc[0, "target_ptomedicodi"] == "9001"
    assert panel.loc[0, "target_measurement_boundary"] == "generator_terminal"
    assert panel.loc[0, "target_source_files"] == "coes_2025.json"


def test_daily_panel_rejects_multiple_meter_points_for_one_entity():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals["ptomedicodi"] = "9001"
    intervals.loc[0, "ptomedicodi"] = "9002"
    intervals["measurement_boundary"] = "generator_terminal"

    with pytest.raises(DailyPanelError, match="exactly one verified COES meter point"):
        aggregate_15min_power_to_daily(intervals, calendar)


def test_calendar_spine_rejects_unverified_regulation_regime_classification():
    data = cohort()
    data["regulation_regime_status"] = "UNVERIFIED"

    with pytest.raises(DailyPanelError, match="regulation_regime_status=VERIFIED"):
        build_calendar_spine(data)


def test_calendar_spine_rejects_static_metadata_without_operating_window_validity():
    data = cohort()
    data["metadata_valid_to"] = "2025-03-01"

    with pytest.raises(DailyPanelError, match="validity does not cover"):
        build_calendar_spine(data)


def test_calendar_spine_rejects_unverified_effective_capacity_or_head():
    data = cohort()
    data["metadata_status"] = "HOLD"

    with pytest.raises(DailyPanelError, match="metadata_status=VERIFIED"):
        build_calendar_spine(data)


def test_daily_aggregation_rejects_wrong_unit_statistic_or_measurement_variable():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)

    wrong_unit = intervals.copy()
    wrong_unit["value_unit"] = "kW"
    with pytest.raises(DailyPanelError, match="value_unit must be MW"):
        aggregate_15min_power_to_daily(wrong_unit, calendar)

    wrong_statistic = intervals.copy()
    wrong_statistic["value_statistic"] = "instantaneous"
    with pytest.raises(DailyPanelError, match="value_statistic must be interval_average"):
        aggregate_15min_power_to_daily(wrong_statistic, calendar)

    wrong_variable = intervals.copy()
    wrong_variable["measurement_variable"] = "reactive_power"
    with pytest.raises(DailyPanelError, match="measurement_variable must be active_power"):
        aggregate_15min_power_to_daily(wrong_variable, calendar)


def test_daily_aggregation_rejects_meter_point_or_boundary_not_in_approved_cohort():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals["ptomedicodi"] = "9002"

    with pytest.raises(DailyPanelError, match="does not match the approved cohort crosswalk"):
        aggregate_15min_power_to_daily(intervals, calendar)

    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals["measurement_boundary"] = "grid_connection"
    with pytest.raises(DailyPanelError, match="does not match the approved cohort"):
        aggregate_15min_power_to_daily(intervals, calendar)


def test_daily_aggregation_requires_source_file_for_every_meter_interval():
    calendar = build_calendar_spine(cohort("2025-03-01", "2025-03-01"))
    intervals = interval_rows(days=1, missing_last_interval_on_day_two=False)
    intervals.loc[0, "source_file"] = ""

    with pytest.raises(DailyPanelError, match="missing source_file"):
        aggregate_15min_power_to_daily(intervals, calendar)
