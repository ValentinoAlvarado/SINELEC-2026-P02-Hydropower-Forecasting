import pytest

from hydropower_forecasting.runtime.device import resolve_device


def test_cpu_device_does_not_require_torch():
    assert resolve_device("cpu") == "cpu"


def test_invalid_device_fails_fast():
    with pytest.raises(ValueError):
        resolve_device("tpu")
