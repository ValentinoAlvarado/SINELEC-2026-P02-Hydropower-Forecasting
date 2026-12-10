"""Build the canonical daily MWh panel without hiding missing timestamps or measurements."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from hydropower_forecasting.data.daily_covariates import build_daily_known_covariates


class DailyPanelError(ValueError):
    """Daily panel cannot be built without ambiguity."""


COHORT_REQUIRED = {
    "entity_id",
    "plant_name",
    "operation_start_date",
    "operation_end_date",
    "operation_window_status",
    "operation_window_source_ref",
    "approval_status",
    "identity_status",
    "target_unit_status",
    "power_statistic_status",
    "measurement_boundary_status",
    "target_availability_status",
    "target_unit_source_ref",
    "power_statistic_source_ref",
    "measurement_boundary",
    "measurement_boundary_source_ref",
    "target_availability_source_ref",
    "ptomedicodi",
    "meter_point_crosswalk_source_ref",
    "regulation_regime",
    "regulation_regime_status",
    "regulation_regime_source_ref",
    "regulation_regime_classification_rationale",
    "effective_capacity_mw",
    "gross_head_m",
    "metadata_available_at",
    "metadata_source_ref",
    "metadata_valid_from",
    "metadata_valid_to",
    "metadata_status",
}
TARGET_REQUIRED = {
    "entity_id",
    "interval_start",
    "interval_end",
    "forecast_origin",
    "target_available_at",
    "ptomedicodi",
    "measurement_boundary",
    "measurement_variable",
    "value_unit",
    "value_statistic",
    "active_power_mw_15min",
    "source_file",
}


def _require_aware(series: pd.Series, label: str, allow_all_null: bool = False) -> None:
    values = series.dropna()
    if values.empty and allow_all_null:
        return
    if values.empty or not all(pd.Timestamp(value).tzinfo is not None for value in values):
        raise DailyPanelError(f"{label} must contain explicit timezone-aware timestamps.")


def _to_utc(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.DataFrame:
    result = frame.copy()
    for column in columns:
        _require_aware(result[column], column, allow_all_null=True)
        result[column] = pd.to_datetime(result[column], utc=True, errors="coerce")
    return result


def build_calendar_spine(cohort: pd.DataFrame, timezone: str = "America/Lima") -> pd.DataFrame:
    """Create one daily row for each approved entity and every operational date, inclusive."""
    missing = COHORT_REQUIRED - set(cohort.columns)
    if missing:
        raise DailyPanelError(f"Cohort missing columns: {sorted(missing)}")
    if cohort.empty:
        raise DailyPanelError("Approved plant cohort is empty.")
    data = cohort.copy()
    data["entity_id"] = data["entity_id"].astype("string")
    if data["entity_id"].isna().any() or data["entity_id"].str.strip().eq("").any():
        raise DailyPanelError("Cohort contains null or empty entity_id.")
    if data["entity_id"].duplicated().any():
        raise DailyPanelError("Cohort must contain exactly one row per entity_id.")
    if not data["approval_status"].astype(str).str.upper().eq("APPROVED").all():
        raise DailyPanelError("Every cohort entity must have approval_status=APPROVED.")
    if not data["identity_status"].astype(str).str.upper().eq("VERIFIED").all():
        raise DailyPanelError("Every cohort entity must have identity_status=VERIFIED.")
    if not data["operation_window_status"].astype(str).str.upper().eq("VERIFIED").all():
        raise DailyPanelError("Every cohort entity must have operation_window_status=VERIFIED.")
    if (
        data["operation_window_source_ref"].isna().any()
        or data["operation_window_source_ref"].astype(str).str.strip().eq("").any()
    ):
        raise DailyPanelError("Every cohort entity requires an operational-window source reference.")
    for evidence_column in (
        "target_unit_source_ref",
        "power_statistic_source_ref",
        "measurement_boundary_source_ref",
        "target_availability_source_ref",
        "meter_point_crosswalk_source_ref",
    ):
        if (
            data[evidence_column].isna().any()
            or data[evidence_column].astype(str).str.strip().eq("").any()
        ):
            raise DailyPanelError(
                f"Every cohort entity requires {evidence_column}."
            )
    for identity_column in ("ptomedicodi", "measurement_boundary"):
        if (
            data[identity_column].isna().any()
            or data[identity_column].astype(str).str.strip().eq("").any()
        ):
            raise DailyPanelError(f"Every cohort entity requires a verified {identity_column}.")
    for status_column in (
        "target_unit_status",
        "power_statistic_status",
        "measurement_boundary_status",
        "target_availability_status",
        "regulation_regime_status",
        "metadata_status",
    ):
        if not data[status_column].astype(str).str.upper().eq("VERIFIED").all():
            raise DailyPanelError(
                f"Every cohort entity must have {status_column}=VERIFIED."
            )

    records: list[dict[str, Any]] = []
    for row in data.to_dict(orient="records"):
        start = pd.Timestamp(row["operation_start_date"]).date()
        end = pd.Timestamp(row["operation_end_date"]).date()
        valid_from = pd.Timestamp(row["metadata_valid_from"]).date()
        valid_to = pd.Timestamp(row["metadata_valid_to"]).date()
        regime = str(row["regulation_regime"]).strip().casefold()
        if not regime:
            raise DailyPanelError(f"{row['entity_id']}: regulation_regime is empty.")
        if not str(row["regulation_regime_source_ref"]).strip():
            raise DailyPanelError(
                f"{row['entity_id']}: regulation_regime_source_ref is required."
            )
        if not str(row["regulation_regime_classification_rationale"]).strip():
            raise DailyPanelError(
                f"{row['entity_id']}: regulation regime classification rationale is required."
            )
        if not str(row["metadata_source_ref"]).strip():
            raise DailyPanelError(
                f"{row['entity_id']}: static metadata source reference is required."
            )
        if end < start:
            raise DailyPanelError(f"{row['entity_id']}: operation_end_date precedes start.")
        if valid_from > start or valid_to < end:
            raise DailyPanelError(
                f"{row['entity_id']}: static metadata validity does not cover the full operation window."
            )
        metadata_available = pd.Timestamp(row["metadata_available_at"])
        if metadata_available.tzinfo is None:
            raise DailyPanelError(
                f"{row['entity_id']}: metadata_available_at must be timezone-aware."
            )
        metadata_available = metadata_available.tz_convert("UTC")
        effective_capacity = pd.to_numeric(row["effective_capacity_mw"], errors="coerce")
        gross_head = pd.to_numeric(row["gross_head_m"], errors="coerce")
        if not np.isfinite(effective_capacity) or effective_capacity <= 0:
            raise DailyPanelError(
                f"{row['entity_id']}: effective_capacity_mw must be finite and positive."
            )
        if not np.isfinite(gross_head) or gross_head <= 0:
            raise DailyPanelError(
                f"{row['entity_id']}: gross_head_m must be finite and positive."
            )
        for day in pd.date_range(start=start, end=end, freq="D"):
            local_start = pd.Timestamp(day.date(), tz=timezone)
            local_end = local_start + pd.Timedelta(days=1)
            records.append({
                "entity_id": str(row["entity_id"]),
                "plant_name": str(row["plant_name"]),
                "operation_start_date": start.isoformat(),
                "operation_end_date": end.isoformat(),
                "operation_window_status": "VERIFIED",
                "operation_window_source_ref": str(row["operation_window_source_ref"]).strip(),
                "ptomedicodi": str(row["ptomedicodi"]).strip(),
                "meter_point_crosswalk_source_ref": str(
                    row["meter_point_crosswalk_source_ref"]
                ).strip(),
                "measurement_boundary": str(row["measurement_boundary"]).strip(),
                "measurement_boundary_source_ref": str(
                    row["measurement_boundary_source_ref"]
                ).strip(),
                "target_unit_source_ref": str(row["target_unit_source_ref"]).strip(),
                "power_statistic_source_ref": str(row["power_statistic_source_ref"]).strip(),
                "target_availability_source_ref": str(
                    row["target_availability_source_ref"]
                ).strip(),
                "interval_start": local_start,
                "interval_end": local_end,
                "forecast_origin": local_start - pd.Timedelta(1, unit="ns"),
                "regulation_regime": regime,
                "regulation_regime_status": "VERIFIED",
                "regulation_regime_source_ref": str(row["regulation_regime_source_ref"]).strip(),
                "regulation_regime_classification_rationale": str(
                    row["regulation_regime_classification_rationale"]
                ).strip(),
                "effective_capacity_mw": float(effective_capacity),
                "gross_head_m": float(gross_head),
                "metadata_available_at": metadata_available,
                "metadata_source_ref": str(row["metadata_source_ref"]).strip(),
                "metadata_valid_from": valid_from.isoformat(),
                "metadata_valid_to": valid_to.isoformat(),
                "metadata_status": "VERIFIED",
            })
    return pd.DataFrame(records).sort_values(
        ["entity_id", "interval_start"]
    ).reset_index(drop=True)


def aggregate_15min_power_to_daily(
    intervals: pd.DataFrame,
    calendar: pd.DataFrame,
    *,
    timezone: str = "America/Lima",
    interval_minutes: int = 15,
) -> pd.DataFrame:
    """Integrate verified interval-average MW into complete-day MWh, preserving missing days.

    An incomplete day receives NaN. A confirmed zero day requires all expected intervals
    to be present and explicitly measured as zero; absent records are never converted to zero.
    """
    missing = TARGET_REQUIRED - set(intervals.columns)
    if missing:
        raise DailyPanelError(f"Interval target missing columns: {sorted(missing)}")
    if interval_minutes <= 0 or (24 * 60) % interval_minutes:
        raise DailyPanelError("interval_minutes must divide one 24-hour day exactly.")
    data = intervals.copy()
    data["entity_id"] = data["entity_id"].astype("string")
    data = _to_utc(
        data,
        ("interval_start", "interval_end", "forecast_origin", "target_available_at"),
    )
    if data[["interval_start", "interval_end", "forecast_origin"]].isna().any().any():
        raise DailyPanelError("Interval target contains invalid interval timestamps.")
    # Missing target publication metadata is retained; it prevents historical label use later.
    duration = pd.Timedelta(minutes=interval_minutes)
    if not data["interval_end"].sub(data["interval_start"]).eq(duration).all():
        raise DailyPanelError("Interval target contains an interval with unexpected duration.")
    if not data["forecast_origin"].eq(
        data["interval_start"] - pd.Timedelta(1, unit="ns")
    ).all():
        raise DailyPanelError("Interval target forecast_origin is not interval_start - 1 ns.")
    if data["target_available_at"].lt(data["interval_end"]).any():
        raise DailyPanelError("target_available_at precedes an interval end.")
    if data.duplicated(["entity_id", "interval_start"]).any():
        raise DailyPanelError("Duplicate entity_id/interval_start target intervals.")

    allowed_entities = set(calendar["entity_id"].astype(str))
    unknown_entities = set(data["entity_id"].dropna().astype(str)) - allowed_entities
    if unknown_entities:
        raise DailyPanelError(f"Target has entities outside the approved cohort: {sorted(unknown_entities)}")

    for column in (
        "ptomedicodi",
        "measurement_boundary",
        "measurement_variable",
        "value_unit",
        "value_statistic",
        "source_file",
    ):
        values = data[column].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            raise DailyPanelError(f"Interval target contains missing {column} values.")
        data[column] = values

    variable = data["measurement_variable"].str.casefold()
    units = data["value_unit"].str.casefold()
    statistics = data["value_statistic"].str.casefold()
    if not variable.eq("active_power").all():
        raise DailyPanelError("Target interval measurement_variable must be active_power.")
    if not units.eq("mw").all():
        raise DailyPanelError("Target interval value_unit must be MW.")
    if not statistics.eq("interval_average").all():
        raise DailyPanelError(
            "Target interval value_statistic must be interval_average; instantaneous or ambiguous values are not energy-integrable."
        )

    point_by_entity: dict[str, str] = {}
    boundary_by_entity: dict[str, str] = {}
    for entity, group in data.groupby("entity_id", sort=False):
        approved = calendar.loc[
            calendar["entity_id"].astype(str).eq(str(entity))
        ]
        approved_points = approved["ptomedicodi"].astype(str).str.strip().unique()
        approved_boundaries = approved["measurement_boundary"].astype(str).str.strip().unique()
        if len(approved_points) != 1 or len(approved_boundaries) != 1:
            raise DailyPanelError(
                f"{entity}: cohort meter crosswalk is not one point and one boundary per entity."
            )

        # Validate identity consistency within the submitted intervals before comparing
        # against the cohort. This distinguishes a mixed-meter entity from a single
        # meter that simply does not match the approved crosswalk.
        interval_points = group["ptomedicodi"].astype(str).str.strip().unique()
        if len(interval_points) != 1 or not interval_points[0]:
            raise DailyPanelError(
                f"{entity}: daily entity must map to exactly one verified COES meter point."
            )
        interval_boundaries = group["measurement_boundary"].astype(str).str.strip().unique()
        if len(interval_boundaries) != 1 or not interval_boundaries[0]:
            raise DailyPanelError(
                f"{entity}: measurement boundary is missing or changes within the entity."
            )

        if interval_points[0] != approved_points[0]:
            raise DailyPanelError(
                f"{entity}: interval ptomedicodi does not match the approved cohort crosswalk."
            )
        if interval_boundaries[0] != approved_boundaries[0]:
            raise DailyPanelError(
                f"{entity}: interval measurement_boundary does not match the approved cohort."
            )
        point_by_entity[str(entity)] = str(interval_points[0])
        boundary_by_entity[str(entity)] = str(interval_boundaries[0])

    power = pd.to_numeric(data["active_power_mw_15min"], errors="coerce")
    non_numeric = data["active_power_mw_15min"].notna() & power.isna()
    non_finite = power.notna() & ~np.isfinite(power.to_numpy(dtype=float))
    negative = power.notna() & power.lt(0)
    if non_numeric.any() or non_finite.any() or negative.any():
        raise DailyPanelError(
            "Interval active power contains non-numeric, non-finite or negative values."
        )
    data["active_power_mw_15min"] = power
    local_starts = data["interval_start"].dt.tz_convert(timezone)
    data["operating_date"] = local_starts.dt.date
    cohort_bounds = calendar.groupby("entity_id", sort=False).agg(
        first_date=("operation_start_date", "first"),
        last_date=("operation_end_date", "first"),
    ).to_dict(orient="index")
    for row in data[["entity_id", "operating_date"]].itertuples(index=False):
        bounds = cohort_bounds[str(row.entity_id)]
        if not (pd.Timestamp(bounds["first_date"]).date()
                <= row.operating_date
                <= pd.Timestamp(bounds["last_date"]).date()):
            raise DailyPanelError(
                f"Target interval for {row.entity_id} lies outside its approved operating period."
            )

    grouped = {
        (str(entity), date): group.sort_values("interval_start")
        for (entity, date), group in data.groupby(["entity_id", "operating_date"], sort=False)
    }
    expected_count = (24 * 60) // interval_minutes
    expected_delta = duration
    output = calendar.copy()
    energy_values: list[float] = []
    available_values: list[pd.Timestamp | pd.NaT] = []
    observed_counts: list[int] = []
    finite_counts: list[int] = []
    coverage_values: list[float] = []
    missing_counts: list[int] = []

    for row in output.itertuples(index=False):
        entity = str(row.entity_id)
        day = row.interval_start.date()
        group = grouped.get((entity, day))
        expected_start = pd.Timestamp(row.interval_start).tz_convert("UTC")
        expected_times = pd.date_range(
            start=expected_start, periods=expected_count, freq=expected_delta
        )
        if group is None:
            observed = 0
            finite = 0
            energy = np.nan
            available: pd.Timestamp | pd.NaT = pd.NaT
        else:
            starts = pd.DatetimeIndex(group["interval_start"])
            if not starts.equals(expected_times):
                missing_times = expected_times.difference(starts)
                extra_times = starts.difference(expected_times)
                if len(extra_times):
                    raise DailyPanelError(
                        f"{entity} {day}: target intervals are not aligned to the daily grid."
                    )
            observed = int(len(group))
            values = group["active_power_mw_15min"]
            finite = int(values.notna().sum())
            if observed == expected_count and finite == expected_count:
                energy = float((values * (interval_minutes / 60.0)).sum())
                if group["target_available_at"].isna().any():
                    available = pd.NaT
                else:
                    available = group["target_available_at"].max()
            else:
                energy = np.nan
                available = pd.NaT
        energy_values.append(energy)
        available_values.append(available)
        observed_counts.append(observed)
        finite_counts.append(finite)
        coverage_values.append(float(finite / expected_count))
        missing_counts.append(int(expected_count - finite))

    output["generation_energy_mwh"] = energy_values
    output["target_available_at"] = pd.to_datetime(available_values, utc=True)
    output["target_interval_count"] = observed_counts
    output["target_valid_interval_count"] = finite_counts
    output["target_expected_interval_count"] = expected_count
    output["target_coverage_fraction"] = coverage_values
    output["target_missing_interval_count"] = missing_counts
    if point_by_entity:
        output["target_ptomedicodi"] = output["entity_id"].astype(str).map(point_by_entity)
    if boundary_by_entity:
        output["target_measurement_boundary"] = (
            output["entity_id"].astype(str).map(boundary_by_entity)
        )
    if "source_file" in data:
        source_files = {
            (str(entity), date): ",".join(sorted(group["source_file"].dropna().astype(str).unique()))
            for (entity, date), group in data.groupby(["entity_id", "operating_date"], sort=False)
        }
        output["target_source_files"] = [
            source_files.get((str(row.entity_id), row.interval_start.date()), "")
            for row in output.itertuples(index=False)
        ]
    return output


def attach_daily_past_covariate(
    panel: pd.DataFrame,
    source: pd.DataFrame,
    *,
    source_id: str,
    value_columns: list[str],
    max_event_age: str,
    timezone: str = "America/Lima",
) -> pd.DataFrame:
    """As-of join daily observations to the forecast origin; do not use future/current-day data."""
    required = {"entity_id", "event_time", "available_at", *value_columns}
    missing = required - set(source.columns)
    if missing:
        raise DailyPanelError(f"{source_id}: source missing columns {sorted(missing)}.")
    if not value_columns:
        raise DailyPanelError(f"{source_id}: value_columns is empty.")
    frame = source.copy()
    frame["entity_id"] = frame["entity_id"].astype("string")
    frame = _to_utc(frame, ("event_time", "available_at"))
    if frame[["event_time", "available_at"]].isna().any().any():
        raise DailyPanelError(f"{source_id}: source event_time/available_at contains null timestamps.")
    if frame.duplicated(["entity_id", "available_at"]).any():
        raise DailyPanelError(f"{source_id}: duplicate entity_id/available_at observations.")
    for column in value_columns:
        numeric = pd.to_numeric(frame[column], errors="coerce")
        bad = frame[column].notna() & numeric.isna()
        if bad.any() or (numeric.notna() & ~np.isfinite(numeric.to_numpy(dtype=float))).any():
            raise DailyPanelError(f"{source_id}: non-numeric or non-finite values in {column}.")
        if any(token in column.lower() for token in ("streamflow", "precipitation")):
            if (numeric.notna() & numeric.lt(0)).any():
                raise DailyPanelError(f"{source_id}: negative values in {column}.")
        frame[column] = numeric

    max_age = pd.Timedelta(max_event_age)
    if max_age <= pd.Timedelta(0):
        raise DailyPanelError(f"{source_id}: max_event_age must be positive.")
    output = panel.copy()
    origin = pd.to_datetime(output["forecast_origin"], utc=True)
    output["forecast_origin"] = origin
    frame = frame.sort_values(["available_at", "entity_id"]).reset_index(drop=True)
    parts: list[pd.DataFrame] = []
    for entity, left in output.groupby("entity_id", sort=False):
        right = frame.loc[frame["entity_id"].astype(str).eq(str(entity))].copy()
        left = left.sort_values("forecast_origin")
        prefix = source_id
        value_names = {column: f"{prefix}__{column}" for column in value_columns}
        event_name = f"{prefix}__event_time"
        available_name = f"{prefix}__available_at"
        if right.empty:
            joined = left.copy()
            joined[event_name] = pd.NaT
            joined[available_name] = pd.NaT
            for output_name in value_names.values():
                joined[output_name] = np.nan
        else:
            right = right.rename(columns={
                "event_time": event_name,
                "available_at": available_name,
                **value_names,
            })
            joined = pd.merge_asof(
                left.sort_values("forecast_origin"),
                right.sort_values(available_name).drop(columns=["entity_id"]),
                left_on="forecast_origin",
                right_on=available_name,
                direction="backward",
                allow_exact_matches=True,
            )
            future_event = (
                joined[event_name].notna()
                & joined[event_name].gt(joined["forecast_origin"])
            )
            if future_event.any():
                raise DailyPanelError(
                    f"{source_id}: selected event_time is after forecast_origin."
                )
            stale = (
                joined[event_name].notna()
                & (joined["forecast_origin"] - joined[event_name]).gt(max_age)
            )
            for output_name in value_names.values():
                joined.loc[stale, output_name] = np.nan
        parts.append(joined)
    return pd.concat(parts, ignore_index=True).sort_values(
        ["entity_id", "interval_start"]
    ).reset_index(drop=True)


def build_daily_panel(
    cohort: pd.DataFrame,
    intervals: pd.DataFrame,
    covariates: dict[str, pd.DataFrame],
    source_config: list[dict[str, Any]],
    *,
    timezone: str = "America/Lima",
    interval_minutes: int = 15,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build the full date spine, aggregate measured generation, and attach as-of covariates."""
    panel = build_calendar_spine(cohort, timezone)
    panel = aggregate_15min_power_to_daily(
        intervals, panel, timezone=timezone, interval_minutes=interval_minutes
    )
    for item in source_config:
        source_id = str(item["source_id"])
        if not item.get("crosswalk_status") == "VERIFIED":
            raise DailyPanelError(
                f"{source_id}: station-to-plant/river-basin crosswalk is not VERIFIED."
            )
        source = covariates.get(source_id)
        if source is None:
            if item.get("required", True):
                raise DailyPanelError(f"{source_id}: required source data file is missing.")
            continue
        panel = attach_daily_past_covariate(
            panel,
            source,
            source_id=source_id,
            value_columns=list(item["value_columns"]),
            max_event_age=str(item["max_event_age"]),
            timezone=timezone,
        )

    # Deterministic known-future calendar covariates are generated for every
    # daily row, including dates later used as forecast timestamps.
    known = build_daily_known_covariates(
        panel[["entity_id", "interval_start"]].rename(
            columns={"interval_start": "timestamp"}
        ),
        timezone=timezone,
    )
    panel = panel.merge(
        known.rename(columns={"timestamp": "interval_start"}),
        on=["entity_id", "interval_start"],
        how="left",
        validate="one_to_one",
    )

    report = {
        "status": "BUILT_WITH_MISSINGNESS_PRESERVED",
        "frequency": "1D",
        "timezone": timezone,
        "rows": int(len(panel)),
        "entities": int(panel["entity_id"].nunique()),
        "date_min": panel["interval_start"].min().isoformat(),
        "date_max": panel["interval_start"].max().isoformat(),
        "target_missing_rows": int(panel["generation_energy_mwh"].isna().sum()),
        "target_coverage_fraction": float(panel["target_coverage_fraction"].mean()),
        "missing_fraction_by_column": panel.isna().mean().to_dict(),
        "rows_dropped": 0,
        "target_imputation_applied": False,
        "covariate_imputation_applied": False,
        "temporal_rule": (
            "Only source observations with event_time <= forecast_origin and "
            "available_at <= forecast_origin are joined to each daily target row."
        ),
    }
    return panel, report
