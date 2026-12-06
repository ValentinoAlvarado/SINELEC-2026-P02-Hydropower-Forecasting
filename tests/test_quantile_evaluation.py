import numpy as np
import pandas as pd
from hydropower_forecasting.evaluation import walk_forward_quantile_evaluate

def test_quantile_walk_forward_produces_oos_predictions_and_pinball_scores():
    n = 45
    dates = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    frame = pd.DataFrame({
        "observed_at": dates,
        "available_at": dates + pd.Timedelta(1, unit="h"),
        "target": np.linspace(10., 20., n),
        "lag": np.r_[np.nan, np.linspace(9., 19.75, n - 1)],
    })
    result = walk_forward_quantile_evaluate(
        frame, "target", ["lag"], quantiles=(0.1, 0.5, 0.9),
        min_train_days=20, step_days=5,
    )
    assert not result["predictions"].empty
    assert "pinball_q0.5" in result["metrics"]
    assert "quantile_crossing_rate" in result["metrics"]
    assert "wql" in result["metrics"]
