from __future__ import annotations

import pandas as pd
import pytest

from hydropower_forecasting.data.daily_external_panel import (
    DailyExternalPanelError,
    build_daily_external_candidate_panel,
    validate_external_records,
)


def test_observation_requires_source_and_spatial_ids_and_availability():
    frame = pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-01",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "variable": "streamflow",
        "value": 10.0,
        "unit": "m3/s",
        "observed_at": "2020-01-01T00:00:00Z",
        "available_at": "2020-01-02T00:00:00Z",
    }])
    result = validate_external_records(frame, "observation")
    assert result.iloc[0]["spatial_id"] == "ANA-001"
    assert result.iloc[0]["available_at"] > result.iloc[0]["observed_at"]


def test_reject_observation_available_before_event():
    frame = pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-01",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "variable": "streamflow",
        "value": 10.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-01T00:00:00Z",
    }])
    with pytest.raises(DailyExternalPanelError, match="available_at earlier"):
        validate_external_records(frame, "observation")


def test_candidate_target_without_canonical_plant_id_is_blocked(tmp_path):
    target = tmp_path / "target.csv"
    pd.DataFrame([{
        "source_series_id": "COES-SERIES-1",
        "date": "2020-01-01",
        "generation_energy_mwh_candidate": 123.0,
    }]).to_csv(target, index=False)
    with pytest.raises(DailyExternalPanelError, match="canonical_plant_id"):
        build_daily_external_candidate_panel(
            target, [], [], tmp_path / "out.csv"
        )


def test_forecast_requires_issue_availability_member_and_valid_time():
    frame = pd.DataFrame([{
        "dataset_id": "ecmwf_seas5_forecast",
        "source_id": "seas5",
        "source_record_id": "run1:member0:grid1:2020-01-02",
        "entity_id": "plant:001",
        "spatial_id": "grid:001",
        "variable": "precipitation",
        "value": 2.0,
        "unit": "mm",
        "forecast_issue_at": "2020-01-01T00:00:00Z",
        "available_at": "2020-01-01T06:00:00Z",
        "ensemble_member": "0",
        "valid_time": "2020-01-02T00:00:00Z",
    }])
    result = validate_external_records(frame, "forecast")
    assert result.iloc[0]["ensemble_member"] == "0"
