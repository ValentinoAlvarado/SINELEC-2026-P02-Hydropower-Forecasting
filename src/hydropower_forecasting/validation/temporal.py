"""Validation rules for timestamped observations and causal availability."""
from __future__ import annotations
import pandas as pd

REQUIRED_COLUMNS = {"entity_id", "variable", "value", "unit", "observed_at",
                    "available_at", "source_id"}

def _timezone_aware(series: pd.Series) -> bool:
    """Return whether every non-null timestamp carries an explicit UTC offset."""
    try:
        return all(pd.Timestamp(value).tzinfo is not None for value in series.dropna())
    except (TypeError, ValueError):
        return False

def validate_observations(frame: pd.DataFrame) -> list[str]:
    """Return schema/integrity errors without mutating or silently localizing timestamps."""
    errors: list[str] = []
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        return [f"missing_columns:{','.join(sorted(missing))}"]
    if frame["entity_id"].isna().any():
        errors.append("null_entity_id")
    if frame["source_id"].isna().any():
        errors.append("null_source_id")
    if frame["variable"].isna().any() or frame["unit"].isna().any():
        errors.append("null_variable_or_unit")
    if frame.duplicated(["entity_id", "variable", "observed_at", "source_id"]).any():
        errors.append("duplicate_observation_key")
    for column in ("observed_at", "available_at"):
        if not _timezone_aware(frame[column]):
            errors.append(f"timezone_missing_or_invalid:{column}")
    observed = pd.to_datetime(frame["observed_at"], utc=True, errors="coerce")
    available = pd.to_datetime(frame["available_at"], utc=True, errors="coerce")
    if observed.isna().any() or available.isna().any():
        errors.append("invalid_timestamp")
    if pd.to_numeric(frame["value"], errors="coerce").isna().any():
        errors.append("non_numeric_or_null_value")
    return errors

def filter_available_as_of(frame: pd.DataFrame,
                           origin_time: str | pd.Timestamp) -> pd.DataFrame:
    """Return only rows available no later than a timezone-aware forecast origin."""
    origin = pd.Timestamp(origin_time)
    if origin.tzinfo is None:
        raise ValueError("origin_time must include an explicit timezone offset.")
    available = pd.to_datetime(frame["available_at"], utc=True, errors="coerce")
    return frame.loc[available.notna() & (available <= origin.tz_convert("UTC"))].copy()
