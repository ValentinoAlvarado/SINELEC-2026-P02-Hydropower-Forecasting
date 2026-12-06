import numpy as np
import pytest
from hydropower_forecasting.metrics import normalized_errors, pinball_loss, interval_metrics

def test_metrics_and_explicit_normalization():
    result=normalized_errors(np.array([1.,3.]),np.array([2.,2.]),10.)
    assert result["mae"] == 1. and result["nmae"] == .1
    assert normalized_errors(np.array([1.]),np.array([2.]))["nmae"] is None

def test_pinball_and_interval_metrics():
    assert pinball_loss(np.array([0.]),np.array([1.]),.5) == .5
    assert interval_metrics(np.array([1.,3.]),np.array([0.,2.]),np.array([2.,4.]))["coverage"] == 1.
    with pytest.raises(ValueError): pinball_loss(np.array([1.]),np.array([1.]),1.)
