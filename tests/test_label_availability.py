import numpy as np
import pandas as pd

from hydropower_forecasting.evaluation import walk_forward_evaluate


def test_unavailable_training_label_is_excluded_until_publication():
    n = 30
    dates = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    available = dates + pd.Timedelta(1, unit="h")
    available = available.to_series(index=range(n))
    available.iloc[19] = dates[20] + pd.Timedelta(1, unit="h")
    frame = pd.DataFrame(
        {
            "observed_at": dates,
            "available_at": available.to_numpy(),
            "target": np.arange(n, dtype=float),
            "feature": np.arange(n, dtype=float),
        }
    )
    result = walk_forward_evaluate(
        frame,
        "target",
        ["feature"],
        min_train_days=20,
        model_names=("persistence",),
    )
    assert result["predictions"].iloc[0]["timestamp"] == dates[21]
    assert result["predictions"].iloc[0]["train_rows"] >= 20
