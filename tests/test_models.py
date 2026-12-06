import numpy as np

from hydropower_forecasting.models.forecast import (
    build_point_model,
    build_quantile_model,
    persistence_forecast,
    seasonal_naive_forecast,
)


def test_baselines():
    assert persistence_forecast(np.array([2.0, 3.0])) == 3.0
    assert seasonal_naive_forecast(np.arange(14.0), 7) == 7.0


def test_models_fit_small_real_numeric_frame():
    x = np.arange(30, dtype=float).reshape(-1, 1)
    y = 2 * x[:, 0] + 1
    for model in (build_point_model("ridge"), build_quantile_model(0.5)):
        model.fit(x, y)
        assert np.isfinite(model.predict(x[-2:])).all()
