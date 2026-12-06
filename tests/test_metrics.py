import numpy as np
import pytest

from hydropower_forecasting.metrics import interval_metrics, normalized_errors, pinball_loss


def test_metrics_and_explicit_normalization():
    result = normalized_errors(np.array([1.0, 3.0]), np.array([2.0, 2.0]), 10.0)
    assert result["mae"] == 1.0 and result["nmae"] == 0.1
    assert normalized_errors(np.array([1.0]), np.array([2.0]))["nmae"] is None


def test_pinball_and_interval_metrics():
    assert pinball_loss(np.array([0.0]), np.array([1.0]), 0.5) == 0.5
    assert (
        interval_metrics(np.array([1.0, 3.0]), np.array([0.0, 2.0]), np.array([2.0, 4.0]))[
            "coverage"
        ]
        == 1.0
    )
    with pytest.raises(ValueError):
        pinball_loss(np.array([1.0]), np.array([1.0]), 1.0)
