import numpy as np
import pandas as pd

from hydropower_forecasting.evaluation import walk_forward_quantile_evaluate
from hydropower_forecasting.metrics import pinball_loss


def test_quantile_walk_forward_produces_oos_predictions_and_pinball_scores():
    n = 45
    dates = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    frame = pd.DataFrame(
        {
            "observed_at": dates,
            "available_at": dates + pd.Timedelta(1, unit="h"),
            "target": np.linspace(10.0, 20.0, n),
            "lag": np.r_[np.nan, np.linspace(9.0, 19.75, n - 1)],
        }
    )
    result = walk_forward_quantile_evaluate(
        frame,
        "target",
        ["lag"],
        quantiles=(0.1, 0.5, 0.9),
        min_train_days=20,
        step_days=5,
    )
    assert not result["predictions"].empty
    assert "pinball_q0.5" in result["metrics"]
    assert "quantile_crossing_rate" in result["metrics"]
    assert "wql" in result["metrics"]
    y = result["predictions"]["actual"].to_numpy()
    pinballs = [
        pinball_loss(y, result["predictions"][f"q{q:g}"].to_numpy(), q) for q in (0.1, 0.5, 0.9)
    ]
    expected_wql = 2 * sum(pinballs) / np.mean(np.abs(y))
    assert np.isclose(result["metrics"]["wql"], expected_wql)
