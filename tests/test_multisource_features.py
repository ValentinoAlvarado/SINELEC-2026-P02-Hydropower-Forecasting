from __future__ import annotations

import pandas as pd
import pytest

from scripts.build_multisource_features import attach_covariates


def test_covariates_are_joined_only_when_available_at_forecast_origin():
    target = pd.DataFrame({
        "entity_id": ["u1", "u1"],
        "observed_at": ["2025-01-01T01:15:00-05:00", "2025-01-01T01:30:00-05:00"],
        "active_power_mw_15min": [10.0, 11.0],
    })
    hydro = pd.DataFrame({
        "entity_id": ["u1", "u1"],
        "event_time": ["2025-01-01T00:00:00-05:00", "2025-01-01T01:00:00-05:00"],
        "available_at": ["2025-01-01T00:00:00-05:00", "2025-01-01T01:20:00-05:00"],
        "streamflow_m3_s": [20.0, 99.0],
    })
    result = attach_covariates(target, {"ana": hydro}, {"ana": "2h"})
    assert result.loc[0, "ana__streamflow_m3_s"] == 20.0
    assert result.loc[1, "ana__streamflow_m3_s"] == 20.0


def test_stale_covariate_is_not_carried_forward():
    target = pd.DataFrame({
        "entity_id": ["u1"],
        "observed_at": ["2025-01-03T00:15:00-05:00"],
        "active_power_mw_15min": [10.0],
    })
    hydro = pd.DataFrame({
        "entity_id": ["u1"],
        "event_time": ["2025-01-01T00:00:00-05:00"],
        "available_at": ["2025-01-01T00:00:00-05:00"],
        "streamflow_m3_s": [20.0],
    })
    result = attach_covariates(target, {"ana": hydro}, {"ana": "1D"})
    assert pd.isna(result.loc[0, "ana__streamflow_m3_s"])


def test_duplicate_covariate_timestamps_are_rejected():
    target = pd.DataFrame({
        "entity_id": ["u1"],
        "observed_at": ["2025-01-01T01:15:00-05:00"],
        "active_power_mw_15min": [10.0],
    })
    hydro = pd.DataFrame({
        "entity_id": ["u1", "u1"],
        "event_time": ["2025-01-01T00:00:00-05:00"] * 2,
        "available_at": ["2025-01-01T00:00:00-05:00"] * 2,
        "streamflow_m3_s": [20.0, 21.0],
    })
    with pytest.raises(ValueError, match="duplicate"):
        attach_covariates(target, {"ana": hydro}, {"ana": "1D"})


def test_late_arriving_observation_is_excluded_even_if_event_time_is_old():
    target = pd.DataFrame({
        "entity_id": ["u1"],
        "observed_at": ["2025-01-01T01:15:00-05:00"],
        "active_power_mw_15min": [10.0],
    })
    hydro = pd.DataFrame({
        "entity_id": ["u1"],
        "event_time": ["2025-01-01T00:30:00-05:00"],
        "available_at": ["2025-01-01T01:10:00-05:00"],
        "streamflow_m3_s": [99.0],
    })
    result = attach_covariates(target, {"ana": hydro}, {"ana": "2h"})
    assert pd.isna(result.loc[0, "ana__streamflow_m3_s"])


def test_future_event_is_not_allowed_in_a_past_only_source():
    target = pd.DataFrame({
        "entity_id": ["u1"],
        "observed_at": ["2025-01-01T01:15:00-05:00"],
        "active_power_mw_15min": [10.0],
    })
    future_weather = pd.DataFrame({
        "entity_id": ["u1"],
        "event_time": ["2025-01-01T02:00:00-05:00"],
        "available_at": ["2025-01-01T00:30:00-05:00"],
        "precipitation_mm": [5.0],
    })
    with pytest.raises(ValueError, match="event_time after forecast_origin"):
        attach_covariates(
            target,
            {"senamhi": future_weather},
            {"senamhi": "7D"},
        )


def test_covariate_is_stale_by_event_time_even_if_published_recently():
    target = pd.DataFrame({
        "entity_id": ["u1"],
        "observed_at": ["2025-01-03T00:15:00-05:00"],
        "active_power_mw_15min": [10.0],
    })
    hydro = pd.DataFrame({
        "entity_id": ["u1"],
        "event_time": ["2025-01-01T00:00:00-05:00"],
        "available_at": ["2025-01-02T23:59:00-05:00"],
        "streamflow_m3_s": [20.0],
    })
    result = attach_covariates(target, {"ana": hydro}, {"ana": "1D"})
    assert pd.isna(result.loc[0, "ana__streamflow_m3_s"])
