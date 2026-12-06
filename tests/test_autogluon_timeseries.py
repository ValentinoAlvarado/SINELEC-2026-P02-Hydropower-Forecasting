from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from hydropower_forecasting.models.timeseries_trainer import (
    TARGET,
    TimeSeriesExperimentError,
    run_experiment,
    validate_experiment_frame,
)


PAST = ["ana_hydrology__streamflow_m3_s"]
KNOWN = [
    "calendar__minute_of_day_sin",
    "calendar__minute_of_day_cos",
    "calendar__day_of_week_sin",
    "calendar__day_of_week_cos",
    "calendar__day_of_year_sin",
    "calendar__day_of_year_cos",
    "calendar__is_weekend",
]


def config() -> dict:
    return {
        "project": {"target_frequency": "15min", "timezone": "America/Lima"},
        "target": {
            "variable": TARGET,
            "unit": "MW",
            "interval_minutes": 15,
        },
        "model": {"prediction_length_steps": 4, "model": "Chronos2"},
        "covariates": {
            "past": {"selected": PAST},
            "known": {"deterministic": KNOWN, "external_selected": []},
        },
        "scientific_gates": {
            "target_unit_confirmed": True,
            "point_crosswalk_approved": True,
            "measurement_boundary_verified": True,
            "source_availability_audited": True,
            "hydrological_station_crosswalk_approved": True,
            "training_authorized": True,
        },
    }


def frame() -> pd.DataFrame:
    interval_end = pd.date_range(
        "2025-01-01 00:15", periods=12, freq="15min", tz="UTC"
    )
    interval_start = interval_end - pd.Timedelta(minutes=15)
    return pd.DataFrame(
        {
            "entity_id": ["plant_A"] * 12,
            "interval_start": interval_start,
            "interval_end": interval_end,
            "forecast_origin": interval_start,
            "target_available_at": interval_end + pd.Timedelta(minutes=2),
            TARGET: np.arange(12, dtype=float) + 10.0,
            PAST[0]: np.arange(12, dtype=float) + 2.0,
            "ana_hydrology__event_time": interval_start - pd.Timedelta(hours=1),
            "ana_hydrology__available_at": interval_start - pd.Timedelta(minutes=30),
        }
    )


def test_accepts_explicit_past_and_generated_known_covariates():
    result, past, known = validate_experiment_frame(frame(), config())
    assert len(result) == 12
    assert past == PAST
    assert known == KNOWN
    assert set(KNOWN).issubset(result.columns)
    assert np.isfinite(result[KNOWN].to_numpy(dtype=float)).all()


def test_blocks_unapproved_scientific_gates():
    cfg = config()
    cfg["scientific_gates"]["point_crosswalk_approved"] = False
    with pytest.raises(TimeSeriesExperimentError, match="Scientific authorization"):
        validate_experiment_frame(frame(), cfg)


def test_blocks_missing_selected_past_covariate():
    with pytest.raises(TimeSeriesExperimentError, match="missing required"):
        validate_experiment_frame(frame().drop(columns=PAST[0]), config())


def test_blocks_irregular_series():
    data = frame()
    data.loc[5:, "interval_end"] += pd.Timedelta(minutes=15)
    with pytest.raises(TimeSeriesExperimentError, match="regular 15-minute"):
        validate_experiment_frame(data, config())


def test_blocks_short_series():
    with pytest.raises(TimeSeriesExperimentError, match="at least 12"):
        validate_experiment_frame(frame().iloc[:8], config())


def test_blocks_past_covariate_published_after_row_origin():
    data = frame()
    data.loc[4, "ana_hydrology__available_at"] = (
        data.loc[4, "forecast_origin"] + pd.Timedelta(minutes=1)
    )
    with pytest.raises(TimeSeriesExperimentError, match="published after"):
        validate_experiment_frame(data, config())


def test_blocks_past_covariate_with_future_event_time():
    data = frame()
    data.loc[4, "ana_hydrology__event_time"] = (
        data.loc[4, "forecast_origin"] + pd.Timedelta(minutes=1)
    )
    with pytest.raises(TimeSeriesExperimentError, match="event_time after"):
        validate_experiment_frame(data, config())


def test_blocks_naive_source_availability_timestamps():
    data = frame()
    data["ana_hydrology__available_at"] = (
        data["ana_hydrology__available_at"].dt.tz_localize(None)
    )
    with pytest.raises(TimeSeriesExperimentError, match="timezone-aware"):
        validate_experiment_frame(data, config())


def test_blocks_energy_target_in_power_predictor():
    cfg = config()
    cfg["target"]["variable"] = "generation_energy_mwh"
    cfg["target"]["unit"] = "MWh"
    with pytest.raises(TimeSeriesExperimentError, match="restricted to active_power"):
        validate_experiment_frame(frame(), cfg)


def test_holds_before_loading_data_when_scientific_gates_are_false(tmp_path: Path):
    cfg = config()
    cfg["scientific_gates"]["training_authorized"] = False
    config_path = tmp_path / "experiment.yaml"
    config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    result = run_experiment(config_path)

    assert result["status"] == "HOLD"
    assert result["reason"] == "scientific_authorization_unresolved"
    assert "training_authorized" in result["unmet_gates"]
