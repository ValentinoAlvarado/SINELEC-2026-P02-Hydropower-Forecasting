import pandas as pd
import pytest

from hydropower_forecasting.data.processing import ProcessingError, normalize_source_timestamps


def test_naive_source_timestamps_are_localized_only_with_explicit_timezone():
    frame = pd.DataFrame(
        {"observed_at": ["2026-01-01 00:00:00"], "available_at": ["2026-01-01 03:00:00"]}
    )
    normalized = normalize_source_timestamps(frame, "America/Lima")
    assert str(normalized.loc[0, "observed_at"]) == "2026-01-01 05:00:00+00:00"
    assert frame.loc[0, "observed_at"] == "2026-01-01 00:00:00"


def test_mixed_aware_and_naive_timestamps_are_rejected():
    frame = pd.DataFrame(
        {
            "observed_at": ["2026-01-01T00:00:00Z", "2026-01-02 00:00:00"],
            "available_at": ["2026-01-01T01:00:00Z", "2026-01-02T01:00:00Z"],
        }
    )
    with pytest.raises(ProcessingError):
        normalize_source_timestamps(frame, "America/Lima")
