import pandas as pd
import pytest

from hydropower_forecasting.data.processing import (
    ProcessingError,
    build_generation_features,
    observations_to_wide,
)


def test_generation_lags_are_strictly_historical():
    frame = pd.DataFrame(
        {
            "entity_id": ["A"] * 4,
            "observed_at": pd.date_range("2026-01-01", periods=4, tz="UTC"),
            "generation": [1.0, 2.0, 3.0, 4.0],
        }
    )
    out = build_generation_features(frame, "generation", [1], [2])
    assert pd.isna(out.loc[0, "generation_lag_1"])
    assert out.loc[1, "generation_lag_1"] == 1.0
    assert pd.isna(out.loc[1, "generation_rolling_mean_2"])
    assert out.loc[2, "generation_rolling_mean_2"] == 1.5


def test_wide_conversion_rejects_duplicate_cells():
    frame = pd.DataFrame(
        [
            {
                "entity_id": "A",
                "variable": "flow",
                "value": 1,
                "unit": "m3/s",
                "observed_at": "2026-01-01T00:00:00Z",
                "available_at": "2026-01-01T00:00:00Z",
                "source_id": "S1",
            },
            {
                "entity_id": "A",
                "variable": "flow",
                "value": 2,
                "unit": "m3/s",
                "observed_at": "2026-01-01T00:00:00Z",
                "available_at": "2026-01-01T00:00:00Z",
                "source_id": "S2",
            },
        ]
    )
    with pytest.raises(ProcessingError):
        observations_to_wide(frame)


def test_causal_rolling_window_uses_forecast_origin_not_previous_midnight():
    from hydropower_forecasting.data.processing import build_causal_generation_features

    observed = pd.date_range("2026-01-01", periods=3, freq="D", tz="UTC")
    frame = pd.DataFrame(
        {
            "entity_id": ["A", "A", "A"],
            "observed_at": observed,
            "available_at": observed + pd.Timedelta(12, unit="h"),
            "generation": [1.0, 2.0, 3.0],
        }
    )
    result = build_causal_generation_features(
        frame, "generation", lags=[1], windows=[2], forecast_horizon_days=1
    )
    # At the start of Jan 3, Jan 2's noon publication is already available.
    assert result.loc[2, "generation_lag_1"] == 2.0
    assert result.loc[2, "generation_rolling_mean_2"] == 1.5
