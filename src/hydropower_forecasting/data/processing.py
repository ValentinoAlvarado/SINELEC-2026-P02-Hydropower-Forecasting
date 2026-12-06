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
    data["value"] = pd.to_numeric(data["value"], errors="raise")
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    if data.duplicated(["entity_id", "observed_at", "variable"]).any():
        raise ProcessingError(
            "Duplicate entity/time/variable cells require explicit source resolution."
        )
    wide = data.pivot(index=["entity_id", "observed_at"], columns="variable", values="value")
    wide.columns.name = None
    return wide.sort_index().reset_index()


def build_generation_features(
    frame: pd.DataFrame, target: str, lags: list[int], windows: list[int]
) -> pd.DataFrame:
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
        data[f"{target}_rolling_mean_{window}"] = data.groupby("entity_id", sort=False)[
            target
        ].transform(lambda values, window=window: values.shift(1).rolling(window, min_periods=window).mean())
    data["day_of_week"] = data["observed_at"].dt.dayofweek
    data["month"] = data["observed_at"].dt.month
    data["day_of_year"] = data["observed_at"].dt.dayofyear
    return data


def build_causal_generation_features(
    frame: pd.DataFrame,
    target: str,
    lags: list[int],
    windows: list[int],
    forecast_horizon_days: int = 1,
) -> pd.DataFrame:
    """Build daily target features using only records available at each forecast origin.

    Timestamps denote the start of the target interval. The forecast origin is
    the instant immediately before that interval, shifted backward by
    horizon_days - 1 whole days. Lag features require the exact historical day
    and availability no later than that origin. Rolling means require a complete
    daily window with every value available at the origin; incomplete windows
    remain NaN.
    """
    required = {"entity_id", "observed_at", "available_at", target}
    if not required.issubset(frame.columns):
        raise ProcessingError(f"Causal features require columns: {sorted(required)}")
    if forecast_horizon_days < 1 or any(x < 1 for x in lags + windows):
        raise ProcessingError("Horizon, lags and windows must be positive integers.")
    for column in ("observed_at", "available_at"):
        try:
            aware = all(pd.Timestamp(value).tzinfo is not None for value in frame[column].dropna())
        except (TypeError, ValueError):
            aware = False
        if not aware:
            raise ProcessingError(f"{column} must contain timezone-aware timestamps.")
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    data["available_at"] = pd.to_datetime(data["available_at"], utc=True)
    if data[["observed_at", "available_at"]].isna().any().any():
        raise ProcessingError("Invalid observed_at or available_at timestamp.")
    if data.duplicated(["entity_id", "observed_at"]).any():
        raise ProcessingError("Target series must have one record per entity and day.")
    outputs = []
    for entity, group in data.groupby("entity_id", sort=False):
        group = group.sort_values("observed_at").copy()
        lookup = group.set_index("observed_at")
        for lag in sorted(set(lags)):
            values = []
            for timestamp in group["observed_at"]:
                origin = (
                    timestamp
                    - pd.Timedelta(forecast_horizon_days - 1, unit="D")
                    - pd.Timedelta(1, unit="ns")
                )
                source_time = timestamp - pd.Timedelta(lag, unit="D")
                if (
                    source_time in lookup.index
                    and lookup.loc[source_time, "available_at"] <= origin
                ):
                    values.append(float(lookup.loc[source_time, target]))
                else:
                    values.append(float("nan"))
            group[f"{target}_lag_{lag}"] = values
        for window in sorted(set(windows)):
            values = []
            for timestamp in group["observed_at"]:
                origin = (
                    timestamp
                    - pd.Timedelta(forecast_horizon_days - 1, unit="D")
                    - pd.Timedelta(1, unit="ns")
                )
                expected = pd.date_range(
                    end=timestamp - pd.Timedelta(1, unit="D"), periods=window, freq="D", tz="UTC"
                )
                if all(
                    day in lookup.index and lookup.loc[day, "available_at"] <= origin
                    for day in expected
                ):
                    values.append(float(lookup.loc[expected, target].mean()))
                else:
                    values.append(float("nan"))
            group[f"{target}_rolling_mean_{window}"] = values
        outputs.append(group)
    result = (
        pd.concat(outputs, ignore_index=True)
        .sort_values(["entity_id", "observed_at"])
        .reset_index(drop=True)
    )
    result["day_of_week"] = result["observed_at"].dt.dayofweek
    result["month"] = result["observed_at"].dt.month
    result["day_of_year"] = result["observed_at"].dt.dayofyear
    return result


def normalize_source_timestamps(
    frame: pd.DataFrame,
    source_timezone: str,
    columns: tuple[str, ...] = ("observed_at", "available_at"),
) -> pd.DataFrame:
    """Normalize naive source timestamps only with an explicitly declared IANA timezone.

    Mixed naive/aware timestamp columns are rejected. Aware timestamps are
    converted to UTC; naive timestamps are localized to source_timezone first.
    The input frame is never mutated.
    """
    if not source_timezone:
        raise ProcessingError("An explicit source_timezone is required.")
    data = frame.copy()
    for column in columns:
        if column not in data:
            raise ProcessingError(f"Missing timestamp column: {column}")
        parsed = pd.to_datetime(data[column], errors="coerce")
        if parsed.isna().any():
            raise ProcessingError(f"Invalid timestamps in {column}.")
        awareness = [pd.Timestamp(value).tzinfo is not None for value in data[column].dropna()]
        if awareness and any(awareness) and not all(awareness):
            raise ProcessingError(f"Mixed timezone-aware and naive values in {column}.")
        try:
            if awareness and all(awareness):
                data[column] = pd.to_datetime(data[column], utc=True)
            else:
                data[column] = parsed.dt.tz_localize(
                    source_timezone, ambiguous="raise", nonexistent="raise"
                ).dt.tz_convert("UTC")
        except (TypeError, ValueError) as exc:
            raise ProcessingError(
                f"Could not localize {column} using {source_timezone}: {exc}"
            ) from exc
    return data
