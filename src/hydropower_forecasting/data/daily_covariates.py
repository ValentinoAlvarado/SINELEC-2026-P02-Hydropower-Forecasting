"""Daily known-future covariates and versioned plant-static feature contracts.

Known covariates are generated for every requested future timestamp. Static metadata
is kept in a separate one-row-per-entity registry and can only be time-expanded
for models whose API requires covariates repeated on the forecast grid.
"""
from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd


class DailyCovariateError(ValueError):
    """Known/static covariates violate the daily forecasting contract."""


KNOWN_FEATURE_COLUMNS = (
    "calendar__day_of_week_sin",
    "calendar__day_of_week_cos",
    "calendar__day_of_year_sin",
    "calendar__day_of_year_cos",
    "calendar__month_sin",
    "calendar__month_cos",
    "calendar__is_weekend",
)

STATIC_VALUE_COLUMNS = (
    "effective_capacity_mw",
    "gross_head_m",
    "regulation_regime",
)

REGULATION_LEVELS = (
    "run_of_river",
    "intraday_pondage",
    "short_term_reservoir",
    "seasonal_reservoir",
    "multiannual_reservoir",
)


def _local_timestamps(values: pd.Series, timezone: str, name: str) -> pd.Series:
    parsed = pd.to_datetime(values, errors="coerce")
    if parsed.isna().any():
        raise DailyCovariateError(f"{name} contains invalid timestamps.")
    if parsed.dt.tz is None:
        raise DailyCovariateError(f"{name} must contain timezone-aware timestamps.")
    return parsed.dt.tz_convert(timezone)


def build_daily_known_covariates(
    forecast_grid: pd.DataFrame,
    *,
    timezone: str = "America/Lima",
    entity_column: str = "entity_id",
    timestamp_column: str = "timestamp",
) -> pd.DataFrame:
    """Generate deterministic calendar covariates for historical or future daily rows.

    The input grid must explicitly enumerate every entity/timestamp needed by the
    caller, including the full forecast horizon. No observations are consulted.
    """
    required = {entity_column, timestamp_column}
    missing = required - set(forecast_grid.columns)
    if missing:
        raise DailyCovariateError(f"Forecast grid missing columns: {sorted(missing)}")
    if forecast_grid.empty:
        raise DailyCovariateError("Forecast grid is empty.")

    result = forecast_grid[[entity_column, timestamp_column]].copy()
    result[entity_column] = result[entity_column].astype("string")
    if result[entity_column].isna().any() or result[entity_column].str.strip().eq("").any():
        raise DailyCovariateError("Forecast grid contains null or empty entity IDs.")
    if result.duplicated([entity_column, timestamp_column]).any():
        raise DailyCovariateError("Forecast grid contains duplicate entity/timestamp keys.")

    local = _local_timestamps(result[timestamp_column], timezone, timestamp_column)
    if not local.dt.hour.eq(0).all() or not local.dt.minute.eq(0).all() or not local.dt.second.eq(0).all():
        raise DailyCovariateError("Daily known covariates require local midnight timestamps.")

    dow = local.dt.dayofweek.to_numpy(dtype=float)
    doy = local.dt.dayofyear.to_numpy(dtype=float)
    month = local.dt.month.to_numpy(dtype=float)
    # A tropical-year denominator avoids a discontinuity in the annual phase
    # while retaining the actual day-of-year as the phase input.
    annual_phase = 2.0 * np.pi * (doy - 1.0) / 365.2425
    weekly_phase = 2.0 * np.pi * dow / 7.0
    monthly_phase = 2.0 * np.pi * (month - 1.0) / 12.0

    result["calendar__day_of_week_sin"] = np.sin(weekly_phase)
    result["calendar__day_of_week_cos"] = np.cos(weekly_phase)
    result["calendar__day_of_year_sin"] = np.sin(annual_phase)
    result["calendar__day_of_year_cos"] = np.cos(annual_phase)
    result["calendar__month_sin"] = np.sin(monthly_phase)
    result["calendar__month_cos"] = np.cos(monthly_phase)
    result["calendar__is_weekend"] = (dow >= 5).astype("int8")
    return result.reset_index(drop=True)


def build_static_feature_table(
    cohort: pd.DataFrame,
    *,
    allowed_regimes: Iterable[str] = REGULATION_LEVELS,
) -> pd.DataFrame:
    """Build a verified, versioned, one-row-per-entity static feature registry.

    Static values are not inferred from plant names and are not imputed. The
    metadata vintage must cover the entire declared operating window.
    """
    required = {
        "entity_id", "operation_start_date", "operation_end_date",
        "regulation_regime", "regulation_regime_status",
        "regulation_regime_source_ref", "regulation_regime_classification_rationale",
        "effective_capacity_mw", "gross_head_m", "metadata_available_at",
        "metadata_source_ref", "metadata_valid_from", "metadata_valid_to",
        "metadata_status",
    }
    missing = required - set(cohort.columns)
    if missing:
        raise DailyCovariateError(f"Static cohort missing columns: {sorted(missing)}")
    if cohort.empty:
        raise DailyCovariateError("Static cohort is empty.")

    data = cohort.copy()
    data["entity_id"] = data["entity_id"].astype("string")
    if data["entity_id"].isna().any() or data["entity_id"].str.strip().eq("").any():
        raise DailyCovariateError("Static cohort contains null or empty entity IDs.")
    if data["entity_id"].duplicated().any():
        raise DailyCovariateError("Static registry must contain one row per entity_id.")

    for column in ("metadata_status", "regulation_regime_status"):
        if not data[column].astype(str).str.upper().eq("VERIFIED").all():
            raise DailyCovariateError(f"Every entity must have {column}=VERIFIED.")

    for column in (
        "metadata_source_ref", "regulation_regime_source_ref",
        "regulation_regime_classification_rationale",
    ):
        values = data[column].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            raise DailyCovariateError(f"Every entity requires {column}.")

    allowed = {str(value).casefold() for value in allowed_regimes}
    data["regulation_regime"] = data["regulation_regime"].astype("string").str.casefold().str.strip()
    unknown = sorted(set(data["regulation_regime"].dropna()) - allowed)
    if unknown or data["regulation_regime"].isna().any():
        raise DailyCovariateError(f"Unclassified regulation regimes: {unknown}")

    capacity = pd.to_numeric(data["effective_capacity_mw"], errors="coerce")
    head = pd.to_numeric(data["gross_head_m"], errors="coerce")
    if not np.isfinite(capacity.to_numpy(dtype=float)).all() or (capacity <= 0).any():
        raise DailyCovariateError("effective_capacity_mw must be finite and positive.")
    if not np.isfinite(head.to_numpy(dtype=float)).all() or (head <= 0).any():
        raise DailyCovariateError("gross_head_m must be finite and positive.")

    available = pd.to_datetime(data["metadata_available_at"], errors="coerce")
    if available.isna().any() or available.dt.tz is None:
        raise DailyCovariateError("metadata_available_at must be timezone-aware.")
    start = pd.to_datetime(data["operation_start_date"], errors="coerce")
    end = pd.to_datetime(data["operation_end_date"], errors="coerce")
    valid_from = pd.to_datetime(data["metadata_valid_from"], errors="coerce")
    valid_to = pd.to_datetime(data["metadata_valid_to"], errors="coerce")
    if any(series.isna().any() for series in (start, end, valid_from, valid_to)):
        raise DailyCovariateError("Operating and metadata validity dates must be valid.")
    if (end < start).any() or (valid_from > start).any() or (valid_to < end).any():
        raise DailyCovariateError("Static metadata validity must cover the full operating window.")

    result = pd.DataFrame({
        "entity_id": data["entity_id"].astype(str),
        "static__effective_capacity_mw": capacity.astype(float),
        "static__gross_head_m": head.astype(float),
        "static__regulation_regime": data["regulation_regime"].astype(str),
        "metadata_available_at": available,
        "metadata_valid_from": valid_from.dt.date.astype(str),
        "metadata_valid_to": valid_to.dt.date.astype(str),
        "metadata_source_ref": data["metadata_source_ref"].astype(str).str.strip(),
        "regulation_regime_source_ref": data["regulation_regime_source_ref"].astype(str).str.strip(),
        "regulation_regime_classification_rationale": data[
            "regulation_regime_classification_rationale"
        ].astype(str).str.strip(),
        "metadata_status": "VERIFIED",
        "regulation_regime_status": "VERIFIED",
    })
    # Preserve optional static descriptors only when supplied by the verified cohort.
    optional = (
        "installed_capacity_mw", "useful_reservoir_capacity_m3",
        "turbine_type", "basin_area_km2", "technology",
    )
    for column in optional:
        if column in data.columns:
            result[f"static__{column}"] = data[column].to_numpy()
    return result.reset_index(drop=True)


def expand_static_as_known_covariates(
    static_features: pd.DataFrame,
    future_grid: pd.DataFrame,
    *,
    timezone: str = "America/Lima",
    timestamp_column: str = "timestamp",
) -> pd.DataFrame:
    """Time-expand verified static metadata for APIs requiring future covariates.

    This adapter is not a claim that a forecasting library supports native
    static features. It enforces metadata availability and validity at each
    forecast origin/target timestamp before repeating values.
    """
    required_static = {
        "entity_id", "static__effective_capacity_mw", "static__gross_head_m",
        "static__regulation_regime", "metadata_available_at",
        "metadata_valid_from", "metadata_valid_to", "metadata_status",
    }
    required_grid = {"entity_id", timestamp_column, "forecast_origin"}
    if missing := required_static - set(static_features.columns):
        raise DailyCovariateError(f"Static registry missing columns: {sorted(missing)}")
    if missing := required_grid - set(future_grid.columns):
        raise DailyCovariateError(f"Future grid missing columns: {sorted(missing)}")
    if static_features["entity_id"].astype(str).duplicated().any():
        raise DailyCovariateError("Static registry must contain one row per entity_id.")

    grid = future_grid.copy()
    grid["entity_id"] = grid["entity_id"].astype(str)
    static = static_features.copy()
    static["entity_id"] = static["entity_id"].astype(str)
    merged = grid.merge(static, on="entity_id", how="left", validate="many_to_one", indicator=True)
    if not merged["_merge"].eq("both").all():
        missing_entities = sorted(merged.loc[merged["_merge"] != "both", "entity_id"].unique())
        raise DailyCovariateError(f"Missing verified static metadata for entities: {missing_entities}")
    if not merged["metadata_status"].astype(str).str.upper().eq("VERIFIED").all():
        raise DailyCovariateError("Static metadata is not VERIFIED.")

    origins = pd.to_datetime(merged["forecast_origin"], errors="coerce")
    available = pd.to_datetime(merged["metadata_available_at"], errors="coerce")
    if origins.isna().any() or available.isna().any():
        raise DailyCovariateError("Forecast origin or metadata availability contains invalid timestamps.")
    if origins.dt.tz is None or available.dt.tz is None:
        raise DailyCovariateError("Forecast origin and metadata availability must be timezone-aware.")
    if (available.dt.tz_convert("UTC") > origins.dt.tz_convert("UTC")).any():
        raise DailyCovariateError("Static metadata was not available at forecast_origin.")

    target_local = _local_timestamps(merged[timestamp_column], timezone, timestamp_column).dt.date
    valid_from = pd.to_datetime(merged["metadata_valid_from"], errors="coerce").dt.date
    valid_to = pd.to_datetime(merged["metadata_valid_to"], errors="coerce").dt.date
    if ((target_local < valid_from) | (target_local > valid_to)).any():
        raise DailyCovariateError("Static metadata validity does not cover a forecast timestamp.")

    result = merged[[ "entity_id", timestamp_column ]].copy()
    result["plant_static__effective_capacity_mw"] = merged["static__effective_capacity_mw"].astype(float)
    result["plant_static__gross_head_m"] = merged["static__gross_head_m"].astype(float)
    regime = merged["static__regulation_regime"].astype(str)
    for level in REGULATION_LEVELS:
        result[f"plant_regulation_regime__{level}"] = regime.eq(level).astype("int8")
    optional_columns = [
        column for column in merged.columns
        if column.startswith("static__")
        and column not in {
            "static__effective_capacity_mw", "static__gross_head_m", "static__regulation_regime"
        }
    ]
    for column in optional_columns:
        result[f"plant_{column}"] = merged[column].to_numpy()
    return result.reset_index(drop=True)
