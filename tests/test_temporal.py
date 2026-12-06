import pandas as pd

from hydropower_forecasting.validation.temporal import filter_available_as_of, validate_observations


def sample():
    return pd.DataFrame(
        [
            {
                "entity_id": "P1",
                "variable": "flow",
                "value": 10.0,
                "unit": "m3/s",
                "observed_at": "2026-01-01T00:00:00Z",
                "available_at": "2026-01-01T03:00:00Z",
                "source_id": "SRC1",
            }
        ]
    )


def test_valid_observation():
    assert validate_observations(sample()) == []


def test_future_unavailable_data_is_excluded():
    frame = sample()
    assert filter_available_as_of(frame, "2026-01-01T02:00:00Z").empty
    assert len(filter_available_as_of(frame, "2026-01-01T03:00:00Z")) == 1
