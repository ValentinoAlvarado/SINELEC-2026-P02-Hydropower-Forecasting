"""Canonical observation processing and causal feature construction."""
from __future__ import annotations
import pandas as pd
from hydropower_forecasting.validation.temporal import validate_observations

class ProcessingError(ValueError):
    """Observations cannot be transformed without ambiguity."""

def observations_to_wide(frame: pd.DataFrame) -> pd.DataFrame:
    """Pivot validated long observations to entity/time rows."""
    errors = validate_observations(frame)
    if errors:
        raise ProcessingError(f"Invalid observations: {errors}")
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    if data.duplicated(["entity_id", "observed_at", "variable"]).any():
        raise ProcessingError("Duplicate entity/time/variable cells require explicit source resolution.")
    wide = data.pivot(index=["entity_id", "observed_at"], columns="variable", values="value")
    wide.columns.name = None
    return wide.sort_index().reset_index()

def build_generation_features(frame: pd.DataFrame, target: str,
                              lags: list[int], windows: list[int]) -> pd.DataFrame:
    """Create strictly historical lags, rolling means and calendar features.

    Rolling values are shifted one period before aggregation. Input must be
    sorted internally and represent a regular daily series for each entity.
    """
    if not {"entity_id", "observed_at", target}.issubset(frame.columns):
        raise ProcessingError("Input requires entity_id, observed_at and target.")
    if any(not isinstance(x, int) or x < 1 for x in lags + windows):
        raise ProcessingError("Lags and windows must be positive integers.")
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    data = data.sort_values(["entity_id", "observed_at"]).reset_index(drop=True)
    for lag in sorted(set(lags)):
        data[f"{target}_lag_{lag}"] = data.groupby("entity_id", sort=False)[target].shift(lag)
    for window in sorted(set(windows)):
        data[f"{target}_rolling_mean_{window}"] = data.groupby("entity_id", sort=False)[target].transform(
            lambda values: values.shift(1).rolling(window, min_periods=window).mean())
    data["day_of_week"] = data["observed_at"].dt.dayofweek
    data["month"] = data["observed_at"].dt.month
    data["day_of_year"] = data["observed_at"].dt.dayofyear
    return data
