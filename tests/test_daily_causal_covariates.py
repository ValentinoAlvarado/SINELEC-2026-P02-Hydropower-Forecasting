import pandas as pd

from hydropower_forecasting.sources.causality import (
    build_daily_forecast_grid,
    validate_forecast_vintages,
    validate_observation_covariates,
)


def test_daily_forecast_grid_creates_d1_d3_d7_in_lima():
    origins = pd.DataFrame({
        "entity_id": ["P1"],
        "forecast_origin": ["2026-01-01T23:00:00-05:00"],
    })
    result = build_daily_forecast_grid(origins)
    assert result["horizon_days"].tolist() == [1, 3, 7]
    assert result["target_date"].tolist() == ["2026-01-02", "2026-01-04", "2026-01-08"]


def test_observation_after_origin_is_rejected_even_if_downloaded_later():
    frame = pd.DataFrame([{
        "entity_id": "P1", "source_id": "ANA", "variable": "flow", "value": 5.0, "unit": "m3/s",
        "observed_at": "2026-01-03T00:00:00Z", "available_at": "2026-01-03T03:00:00Z",
        "forecast_origin": "2026-01-02T23:00:00Z", "target_date": "2026-01-03",
    }])
    errors = validate_observation_covariates(frame)
    assert "observation_after_forecast_origin" in errors


def test_late_available_observation_is_rejected():
    frame = pd.DataFrame([{
        "entity_id": "P1", "source_id": "SENAMHI", "variable": "rain", "value": 2.0, "unit": "mm",
        "observed_at": "2026-01-01T00:00:00Z", "available_at": "2026-01-03T00:00:00Z",
        "forecast_origin": "2026-01-02T00:00:00Z", "target_date": "2026-01-04",
    }])
    assert "observation_not_yet_available_at_forecast_origin" in validate_observation_covariates(frame)


def test_archived_forecast_vintage_may_have_future_valid_time():
    frame = pd.DataFrame([{
        "source_id": "FORECAST", "variable": "precipitation", "value": 8.0, "unit": "mm",
        "forecast_issue_at": "2026-01-01T00:00:00Z", "available_at": "2026-01-01T01:00:00Z",
        "valid_time": "2026-01-04T00:00:00Z", "forecast_origin": "2026-01-02T00:00:00Z",
        "target_date": "2026-01-03",
    }])
    assert validate_forecast_vintages(frame) == []
