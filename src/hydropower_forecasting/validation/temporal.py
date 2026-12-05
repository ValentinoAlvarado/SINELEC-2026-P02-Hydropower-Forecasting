"""Validation rules for causal, timestamped observations."""
from __future__ import annotations

import pandas as pd

REQUIRED_COLUMNS = {
    "entity_id", "variable", "value", "unit", "observed_at",
    "available_at", "source_id",
}


def validate_observations(frame: pd.DataFrame) -> list[str]:
    """Return schema and integrity errors without modifying the input frame."""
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
    if frame.duplicated(
        ["entity_id", "variable", "observed_at", "source_id"]
    ).any():
        errors.append("duplicate_observation_key")
    observed = pd.to_datetime(frame["observed_at"], utc=True, errors="coerce")
    available = pd.to_datetime(frame["available_at"], utc=True, errors="coerce")
    if observed.isna().any() or available.isna().any():
        errors.append("invalid_timestamp")
    values = pd.to_numeric(frame["value"], errors="coerce")
    if values.isna().any():
        errors.append("non_numeric_or_null_value")
    return errors


def filter_available_as_of(
    frame: pd.DataFrame, origin_time: str | pd.Timestamp
) -> pd.DataFrame:
    """Return only rows published/available no later than forecast issuance."""
    available = pd.to_datetime(frame["available_at"], utc=True, errors="coerce")
    origin = pd.Timestamp(origin_time)
    origin = origin.tz_localize("UTC") if origin.tzinfo is None else origin.tz_convert("UTC")
    return frame.loc[available.notna() & (available <= origin)].copy()
