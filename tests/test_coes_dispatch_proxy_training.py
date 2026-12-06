from __future__ import annotations

import numpy as np
import pandas as pd

from hydropower_forecasting.models.dispatch_proxy_trainer import TARGET, build_features


def test_proxy_model_features_use_only_prior_target_observations():
    rows = []
    for entity in ("point_151", "point_152"):
        for day, value in enumerate(range(1, 41), start=1):
            rows.append({
                "entity_id": entity,
                "observed_at": f"2025-01-{day:02d}" if day <= 31 else f"2025-02-{day - 31:02d}",
                TARGET: float(value),
            })
    frame = build_features(pd.DataFrame(rows), "entity_id", "observed_at")
    first_valid = frame.loc[frame["lag_1"].notna()].iloc[0]
    assert first_valid[TARGET] == 2.0
    assert first_valid["lag_1"] == 1.0
    assert first_valid["lag_1"] != first_valid[TARGET]
    assert frame["entity_id"].dtype.name == "category"
    assert np.isfinite(frame.loc[frame["lag_28"].notna(), "rolling_mean_7"]).all()
