"""Daily forecast-origin and vintage controls for multisource covariates."""
from __future__ import annotations

from datetime import timedelta
from typing import Iterable

import pandas as pd


class CausalityError(ValueError):
    """A covariate is not demonstrably available at its forecast origin."""


def _utc_series(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame:
        raise CausalityError(f"Missing timestamp column: {column}")
    values = frame[column].dropna()
    if not all(pd.Timestamp(value).tzinfo is not None for value in values):
        raise CausalityError(f"{column} must contain timezone-aware timestamps.")
    result = pd.to_datetime(frame[column], utc=True, errors="coerce")
    if result.isna().any():
        raise CausalityError(f"{column} contains null or invalid timestamps.")
    return result


def build_daily_forecast_grid(
    origins: pd.DataFrame,
    horizons_days: Iterable[int] = (1, 3, 7),
    timezone: str = "America/Lima",
) -> pd.DataFrame:
    """Expand one forecast origin per entity into D+1, D+3 and D+7 target dates."""
    required = {"entity_id", "forecast_origin"}
    if not required.issubset(origins.columns):
        raise CausalityError(f"Origins require columns: {sorted(required)}")
    horizons = tuple(sorted(set(int(value) for value in horizons_days)))
    if not horizons or any(value < 1 for value in horizons):
        raise CausalityError("horizons_days must contain positive integers.")
    frame = origins.copy()
    frame["forecast_origin"] = _utc_series(frame, "forecast_origin")
    if frame["entity_id"].isna().any():
        raise CausalityError("entity_id cannot be null.")
    if frame.duplicated(["entity_id", "forecast_origin"]).any():
        raise CausalityError("Duplicate entity/forecast_origin rows.")
    local_origins = frame["forecast_origin"].dt.tz_convert(timezone)
    rows = []
    for idx, row in frame.iterrows():
        local_date = local_origins.loc[idx].date()
        for horizon in horizons:
            target_date = local_date + timedelta(days=horizon)
            rows.append({
                "entity_id": row["entity_id"],
                "forecast_origin": row["forecast_origin"].isoformat(),
                "target_date": target_date.isoformat(),
                "horizon_days": horizon,
                "target_timezone": timezone,
            })
    return pd.DataFrame(rows)


def validate_observation_covariates(frame: pd.DataFrame) -> list[str]:
    """Reject retrospective observations unavailable at the electrical forecast origin."""
    required = {
        "entity_id", "source_id", "variable", "value", "unit",
        "observed_at", "available_at", "forecast_origin", "target_date",
    }
    missing = required - set(frame.columns)
    if missing:
        return [f"missing_columns:{','.join(sorted(missing))}"]
    errors: list[str] = []
    try:
        observed = _utc_series(frame, "observed_at")
        available = _utc_series(frame, "available_at")
        origin = _utc_series(frame, "forecast_origin")
    except CausalityError as exc:
        return [str(exc)]
    if (observed > origin).any():
        errors.append("observation_after_forecast_origin")
    if (available > origin).any():
        errors.append("observation_not_yet_available_at_forecast_origin")
    if frame[["entity_id", "source_id", "variable", "unit"]].isna().any().any():
        errors.append("null_source_entity_variable_or_unit")
    target_dates = pd.to_datetime(frame["target_date"], errors="coerce")
    if target_dates.isna().any():
        errors.append("invalid_target_date")
    elif (target_dates.dt.date <= origin.dt.tz_convert("America/Lima").dt.date).any():
        errors.append("target_date_not_after_forecast_origin_day")
    return errors


def validate_forecast_vintages(frame: pd.DataFrame) -> list[str]:
    """Allow future valid times only when the archived forecast vintage was available."""
    required = {
        "source_id", "variable", "value", "unit", "forecast_issue_at",
        "available_at", "valid_time", "forecast_origin", "target_date",
    }
    missing = required - set(frame.columns)
    if missing:
        return [f"missing_columns:{','.join(sorted(missing))}"]
    try:
        issue = _utc_series(frame, "forecast_issue_at")
        available = _utc_series(frame, "available_at")
        valid = _utc_series(frame, "valid_time")
        origin = _utc_series(frame, "forecast_origin")
    except CausalityError as exc:
        return [str(exc)]
    errors = []
    if (issue > origin).any():
        errors.append("forecast_issue_after_forecast_origin")
    if (available > origin).any():
        errors.append("forecast_vintage_not_yet_available")
    timezone = "America/Lima"
    valid_dates = valid.dt.tz_convert(timezone).dt.date
    target_dates = pd.to_datetime(frame["target_date"], errors="coerce")
    if target_dates.isna().any():
        errors.append("invalid_target_date")
    elif not all(a == b for a, b in zip(valid_dates, target_dates.dt.date)):
        errors.append("valid_time_target_date_mismatch")
    if (valid <= issue).any():
        errors.append("forecast_valid_time_not_after_issue_time")
    if frame[["source_id", "variable", "unit"]].isna().any().any():
        errors.append("null_source_variable_or_unit")
    return errors
