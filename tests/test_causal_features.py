import pandas as pd
from hydropower_forecasting.data.processing import build_causal_generation_features

def test_causal_features_exclude_values_not_available_at_origin():
    frame = pd.DataFrame({
        "entity_id": ["A"] * 4,
        "observed_at": pd.date_range("2026-01-01", periods=4, freq="D", tz="UTC"),
        "available_at": pd.to_datetime([
            "2026-01-01T00:00:00Z", "2026-01-02T03:00:00Z",
            "2026-01-03T00:00:00Z", "2026-01-04T00:00:00Z"]),
        "generation": [10., 20., 30., 40.],
    })
    result = build_causal_generation_features(frame, "generation", [1], [2], 1)
    # For the Jan 3 target, Jan 2 data was not yet available at Jan 2 00:00.
    assert pd.isna(result.loc[2, "generation_lag_1"])
    # For the Jan 4 target, Jan 3 data is available at the origin.
    assert result.loc[3, "generation_lag_1"] == 30.
    assert result.loc[3, "generation_rolling_mean_2"] == 25.
