import numpy as np
from hydropower_forecasting.models.forecast import persistence_forecast, seasonal_naive_forecast, build_point_model, build_quantile_model

def test_baselines():
    assert persistence_forecast(np.array([2.,3.])) == 3.
    assert seasonal_naive_forecast(np.arange(14.),7) == 7.

def test_models_fit_small_real_numeric_frame():
    x=np.arange(30,dtype=float).reshape(-1,1); y=2*x[:,0]+1
    for model in (build_point_model("ridge"),build_quantile_model(.5)):
        model.fit(x,y)
        assert np.isfinite(model.predict(x[-2:])).all()
