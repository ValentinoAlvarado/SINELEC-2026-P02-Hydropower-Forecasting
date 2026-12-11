"""Point-in-time assembly of heterogeneous hydropower covariate tables.

The module keeps table families distinct:
- static dimensions: one verified, versioned row per entity;
- past observations: selected as-of each forecast origin;
- future forecast vintages: selected by issue/availability time and valid time;
- deterministic known features: supplied by an explicit complete forecast grid.

It returns a model frame plus an audit report. Audit/provenance columns are not
silently injected into AutoGluon features.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd


class CovariateAssemblyError(ValueError):
    """A covariate table violates its grain, type, or point-in-time contract."""


@dataclass(frozen=True)
class SourceSpec:
    source_id: str
    value_columns: tuple[str, ...]
    max_event_age: str
    key_columns: tuple[str, ...] = ("entity_id",)
    required: bool = False


def _utc(frame: pd.DataFrame, column: str, *, nullable: bool = False) -> pd.Series:
    if column not in frame:
        raise CovariateAssemblyError(f"Missing temporal field {column!r}.")
    values = frame[column].dropna()
    try:
        if not all(pd.Timestamp(value).tzinfo is not None for value in values):
            raise CovariateAssemblyError(f"{column} must be timezone-aware.")
    except (TypeError, ValueError) as exc:
        raise CovariateAssemblyError(f"{column} contains invalid timestamps.") from exc
    if values.empty and not nullable:
        raise CovariateAssemblyError(f"{column} contains no timestamps.")
    result = pd.to_datetime(frame[column], utc=True, errors="coerce")
    if not nullable and result.isna().any():
        raise CovariateAssemblyError(f"{column} contains null or invalid timestamps.")
    return result


def _validate_numeric(frame: pd.DataFrame, columns: tuple[str, ...], source_id: str) -> None:
    missing = set(columns) - set(frame.columns)
    if missing:
        raise CovariateAssemblyError(f"{source_id}: missing value columns {sorted(missing)}.")
    invalid = [c for c in columns if not pd.api.types.is_numeric_dtype(frame[c])]
    if invalid:
        raise CovariateAssemblyError(
            f"{source_id}: model values must be numeric; invalid columns: {invalid}."
        )


def attach_past_observation_table(
    origins: pd.DataFrame,
    source: pd.DataFrame,
    spec: SourceSpec,
) -> tuple[pd.DataFrame, dict]:
    """As-of join retrospective measurements using event and availability times."""
    keys = tuple(spec.key_columns)
    required = set(keys) | {"forecast_origin"}
    if missing := required - set(origins.columns):
        raise CovariateAssemblyError(f"Origins missing columns: {sorted(missing)}.")
    if not keys or not set(keys).issubset(origins.columns):
        raise CovariateAssemblyError(f"Origins missing join keys: {list(keys)}.")
    source_required = set(keys) | {"event_time", "available_at", *spec.value_columns}
    if missing := source_required - set(source.columns):
        raise CovariateAssemblyError(f"{spec.source_id}: missing columns {sorted(missing)}.")
    if not spec.value_columns:
        raise CovariateAssemblyError(f"{spec.source_id}: value_columns cannot be empty.")

    left = origins.copy()
    right = source.copy()
    left["forecast_origin"] = _utc(left, "forecast_origin")
    right["event_time"] = _utc(right, "event_time")
    right["available_at"] = _utc(right, "available_at")
    _validate_numeric(right, spec.value_columns, spec.source_id)

    if right[list(keys)].isna().any().any():
        raise CovariateAssemblyError(f"{spec.source_id}: null entity/join key.")
    if (right["event_time"] > right["available_at"]).any():
        raise CovariateAssemblyError(
            f"{spec.source_id}: available_at precedes event_time; verify source semantics."
        )
    if origins.duplicated([*keys, "forecast_origin"]).any():
        raise CovariateAssemblyError("Origins contain duplicate key/forecast_origin rows.")
    if right.duplicated([*keys, "available_at"]).any():
        raise CovariateAssemblyError(
            f"{spec.source_id}: duplicate key/available_at observations."
        )
    try:
        tolerance = pd.Timedelta(spec.max_event_age)
    except (TypeError, ValueError) as exc:
        raise CovariateAssemblyError(
            f"{spec.source_id}: max_event_age must be a valid fixed duration."
        ) from exc
    if tolerance <= pd.Timedelta(0):
        raise CovariateAssemblyError(f"{spec.source_id}: max_event_age must be positive.")

    value_names = {c: f"{spec.source_id}__{c}" for c in spec.value_columns}
    parts = []
    selected_rows = 0
    for key, group in left.groupby(list(keys), sort=False, dropna=False):
        key_values = key if isinstance(key, tuple) else (key,)
        mask = pd.Series(True, index=right.index)
        for column, value in zip(keys, key_values):
            mask &= right[column].astype(str).eq(str(value))
        candidates = right.loc[mask].sort_values("available_at")
        group = group.sort_values("forecast_origin")
        if candidates.empty:
            joined = group.copy()
            for output_column in value_names.values():
                joined[output_column] = pd.NA
            joined[f"{spec.source_id}__event_time"] = pd.NaT
            joined[f"{spec.source_id}__available_at"] = pd.NaT
        else:
            candidates = candidates.rename(columns={
                "event_time": f"{spec.source_id}__event_time",
                "available_at": f"{spec.source_id}__available_at",
                **value_names,
            })
            joined = pd.merge_asof(
                group,
                candidates[
                    [f"{spec.source_id}__event_time",
                     f"{spec.source_id}__available_at", *value_names.values()]
                ],
                left_on="forecast_origin",
                right_on=f"{spec.source_id}__available_at",
                direction="backward",
                tolerance=tolerance,
            )
            future_event = (
                joined[f"{spec.source_id}__event_time"].notna()
                & (joined[f"{spec.source_id}__event_time"] > joined["forecast_origin"])
            )
            if future_event.any():
                raise CovariateAssemblyError(
                    f"{spec.source_id}: selected observation has event_time after forecast_origin; "
                    "forecast products belong in future_vintages."
                )
        event_age = (
            joined["forecast_origin"] - joined[f"{spec.source_id}__event_time"]
        )
        stale_event = event_age > tolerance
        joined.loc[stale_event, list(value_names.values())] = pd.NA
        selected_rows += int((joined[f"{spec.source_id}__available_at"].notna() & ~stale_event).sum())
        joined[f"{spec.source_id}__event_age_hours"] = event_age.dt.total_seconds() / 3600.0
        joined[f"{spec.source_id}__availability_age_hours"] = (
            joined["forecast_origin"] - joined[f"{spec.source_id}__available_at"]
        ).dt.total_seconds() / 3600.0
        parts.append(joined)

    result = pd.concat(parts, ignore_index=True).sort_values(
        ["forecast_origin", *keys]
    ).reset_index(drop=True)
    audit = {
        "source_id": spec.source_id,
        "role": "past_observation",
        "rows": int(len(right)),
        "selected_origin_rows": selected_rows,
        "value_columns": list(value_names.values()),
        "max_event_age": spec.max_event_age,
        "temporal_rule": "event_time <= forecast_origin AND available_at <= forecast_origin",
        "join": "backward_asof_by_entity",
    }
    return result, audit


def attach_future_forecast_vintage(
    forecast_grid: pd.DataFrame,
    vintage_table: pd.DataFrame,
    *,
    source_id: str,
    value_columns: tuple[str, ...],
    valid_time_column: str = "valid_time",
    issue_time_column: str = "issue_time",
    available_at_column: str = "available_at",
    key_columns: tuple[str, ...] = ("entity_id",),
) -> tuple[pd.DataFrame, dict]:
    """Select the latest eligible forecast vintage for each future target timestamp."""
    required_grid = set(key_columns) | {"timestamp", "forecast_origin"}
    required_source = (
        set(key_columns) | {valid_time_column, issue_time_column, available_at_column}
        | set(value_columns)
    )
    if missing := required_grid - set(forecast_grid.columns):
        raise CovariateAssemblyError(f"Future grid missing columns: {sorted(missing)}.")
    if missing := required_source - set(vintage_table.columns):
        raise CovariateAssemblyError(f"{source_id}: vintage table missing columns: {sorted(missing)}.")
    if not value_columns:
        raise CovariateAssemblyError(f"{source_id}: value_columns cannot be empty.")

    grid, source = forecast_grid.copy(), vintage_table.copy()
    grid["forecast_origin"] = _utc(grid, "forecast_origin")
    grid["timestamp"] = _utc(grid, "timestamp")
    source[valid_time_column] = _utc(source, valid_time_column)
    source[issue_time_column] = _utc(source, issue_time_column)
    source[available_at_column] = _utc(source, available_at_column)
    _validate_numeric(source, value_columns, source_id)
    if (source[issue_time_column] > source[available_at_column]).any():
        raise CovariateAssemblyError(f"{source_id}: available_at precedes issue_time.")
    if source[list(key_columns)].isna().any().any():
        raise CovariateAssemblyError(f"{source_id}: null entity/join key.")
    if grid.duplicated([*key_columns, "timestamp", "forecast_origin"]).any():
        raise CovariateAssemblyError(f"{source_id}: duplicate entity/valid_time/origin grid rows.")
    if source.duplicated([*key_columns, valid_time_column, issue_time_column, available_at_column]).any():
        raise CovariateAssemblyError(f"{source_id}: duplicate forecast-vintage grain.")

    output_names = {c: f"{source_id}__{c}" for c in value_columns}
    outputs = []
    selected = 0
    for key, group in grid.groupby(list(key_columns), sort=False, dropna=False):
        key_values = key if isinstance(key, tuple) else (key,)
        mask = pd.Series(True, index=source.index)
        for column, value in zip(key_columns, key_values):
            mask &= source[column].astype(str).eq(str(value))
        candidates = source.loc[mask].copy()
        rows = []
        for target in group.to_dict(orient="records"):
            origin, timestamp = target["forecast_origin"], target["timestamp"]
            eligible = candidates.loc[
                (candidates[issue_time_column] <= origin)
                & (candidates[available_at_column] <= origin)
                & (candidates[valid_time_column] == timestamp)
            ].sort_values([issue_time_column, available_at_column])
            row = {**target}
            if eligible.empty:
                row.update({name: pd.NA for name in output_names.values()})
            else:
                latest = eligible.iloc[-1]
                row.update({output_names[c]: latest[c] for c in value_columns})
                selected += 1
            rows.append(row)
        outputs.append(pd.DataFrame(rows))
    result = pd.concat(outputs, ignore_index=True).sort_values(
        ["forecast_origin", *key_columns, "timestamp"]
    ).reset_index(drop=True)
    audit = {
        "source_id": source_id,
        "role": "future_forecast_vintage",
        "rows": int(len(source)),
        "selected_grid_rows": selected,
        "value_columns": list(output_names.values()),
        "temporal_rule": (
            "issue_time <= forecast_origin AND available_at <= forecast_origin "
            "AND valid_time == timestamp"
        ),
        "selection": "latest eligible issue_time/available_at per entity and valid_time",
    }
    return result, audit


def join_static_dimension(
    panel: pd.DataFrame,
    dimension: pd.DataFrame,
    *,
    dimension_name: str,
    value_columns: tuple[str, ...],
    entity_column: str = "entity_id",
    required_status_column: str | None = None,
    required_status: str = "VERIFIED",
) -> tuple[pd.DataFrame, dict]:
    """Many-to-one join for static dimension tables with explicit grain and status."""
    required = {entity_column, *value_columns}
    if required_status_column:
        required.add(required_status_column)
    if missing := required - set(dimension.columns):
        raise CovariateAssemblyError(
            f"{dimension_name}: dimension missing columns {sorted(missing)}."
        )
    if dimension.empty:
        raise CovariateAssemblyError(f"{dimension_name}: dimension is empty.")
    table = dimension.copy()
    if table[entity_column].isna().any() or table[entity_column].astype(str).str.strip().eq("").any():
        raise CovariateAssemblyError(f"{dimension_name}: null/empty entity keys.")
    if table[entity_column].astype(str).duplicated().any():
        raise CovariateAssemblyError(
            f"{dimension_name}: expected one row per entity; versioned dimensions need an explicit epoch key."
        )
    if required_status_column and not table[required_status_column].astype(str).str.upper().eq(
        required_status.upper()
    ).all():
        raise CovariateAssemblyError(f"{dimension_name}: all rows must have status={required_status}.")
    if panel[entity_column].isna().any():
        raise CovariateAssemblyError(f"{dimension_name}: panel has null entity keys.")
    unknown = set(panel[entity_column].astype(str)) - set(table[entity_column].astype(str))
    if unknown:
        raise CovariateAssemblyError(
            f"{dimension_name}: static dimension missing entities: {sorted(unknown)}."
        )
    if set(value_columns) & set(panel.columns):
        raise CovariateAssemblyError(
            f"{dimension_name}: static feature columns collide with panel columns."
        )
    temporal_fields = {"metadata_available_at", "metadata_valid_from", "metadata_valid_to"}
    present_temporal = temporal_fields & set(table.columns)
    joined = panel.merge(
        table[[entity_column, *value_columns, *(
            sorted(temporal_fields) if present_temporal else []
        )]],
        on=entity_column,
        how="left",
        validate="many_to_one",
        indicator=True,
    )
    if not joined["_merge"].eq("both").all():
        raise CovariateAssemblyError(
            f"{dimension_name}: static dimension join failed for one or more panel rows."
        )
    joined = joined.drop(columns="_merge")
    if present_temporal:
        missing_temporal = temporal_fields - set(table.columns)
        if missing_temporal:
            raise CovariateAssemblyError(
                f"{dimension_name}: incomplete static vintage fields {sorted(missing_temporal)}."
            )
        if "forecast_origin" not in joined or "timestamp" not in joined:
            raise CovariateAssemblyError(
                f"{dimension_name}: vintage-aware dimension requires forecast_origin and timestamp."
            )
        available = _utc(joined, "metadata_available_at")
        origin = _utc(joined, "forecast_origin")
        if (available > origin).any():
            raise CovariateAssemblyError(
                f"{dimension_name}: static metadata was published after forecast_origin."
            )
        target_dates = pd.to_datetime(joined["timestamp"], utc=True, errors="coerce").dt.date
        valid_from = pd.to_datetime(joined["metadata_valid_from"], errors="coerce").dt.date
        valid_to = pd.to_datetime(joined["metadata_valid_to"], errors="coerce").dt.date
        if target_dates.isna().any() or valid_from.isna().any() or valid_to.isna().any():
            raise CovariateAssemblyError(f"{dimension_name}: invalid static validity date.")
        if ((target_dates < valid_from) | (target_dates > valid_to)).any():
            raise CovariateAssemblyError(
                f"{dimension_name}: static metadata validity does not cover a panel timestamp."
            )
    return joined, {
        "dimension": dimension_name,
        "grain": f"one_row_per_{entity_column}",
        "entities": int(len(table)),
        "features": list(value_columns),
        "join": "left_many_to_one",
        "status_gate": required_status_column,
    }


def build_feature_matrix(
    target_panel: pd.DataFrame,
    *,
    static_dimensions: Mapping[str, tuple[pd.DataFrame, tuple[str, ...], str | None]] | None = None,
    past_sources: Mapping[str, tuple[pd.DataFrame, SourceSpec]] | None = None,
    future_sources: Mapping[str, tuple[pd.DataFrame, tuple[str, ...]]] | None = None,
    future_grid: pd.DataFrame | None = None,
    deterministic_known: pd.DataFrame | None = None,
    key_columns: tuple[str, ...] = ("entity_id", "timestamp"),
) -> tuple[pd.DataFrame, dict]:
    """Compose distinct source families, returning model features and a lineage report.

    Table specs are supplied separately; this function never guesses a variable's
    temporal role from column names.
    """
    if not key_columns or not set(key_columns).issubset(target_panel.columns):
        raise CovariateAssemblyError(f"Target panel requires key columns {list(key_columns)}.")
    result = target_panel.copy()
    if result.duplicated(list(key_columns)).any():
        raise CovariateAssemblyError("Target panel contains duplicate model grain keys.")
    report = {"status": "BUILT", "target_rows": int(len(result)), "families": {}, "feature_roles": {}}

    for name, (dimension, columns, status_column) in (static_dimensions or {}).items():
        if set(columns) & set(report["feature_roles"]):
            raise CovariateAssemblyError(f"{name}: feature-name collision.")
        result, audit = join_static_dimension(
            result, dimension, dimension_name=name, value_columns=tuple(columns),
            required_status_column=status_column,
        )
        report["families"][name] = audit
        for column in columns:
            report["feature_roles"][column] = "static_dimension"

    for source_id, (source, spec) in (past_sources or {}).items():
        if {f"{source_id}__{name}" for name in spec.value_columns} & set(report["feature_roles"]):
            raise CovariateAssemblyError(f"{source_id}: feature-name collision.")
        result, audit = attach_past_observation_table(result, source, spec)
        report["families"][source_id] = audit
        for column in audit["value_columns"]:
            report["feature_roles"][column] = "past_observation"

    if future_sources:
        if future_grid is None:
            raise CovariateAssemblyError("future_grid is required when future vintages are configured.")
        known = future_grid.copy()
        for source_id, (vintages, columns) in future_sources.items():
            known, audit = attach_future_forecast_vintage(
                known, vintages, source_id=source_id, value_columns=tuple(columns)
            )
            report["families"][source_id] = audit
            for column in audit["value_columns"]:
                if column in report["feature_roles"]:
                    raise CovariateAssemblyError(f"{source_id}: feature-name collision: {column}.")
                report["feature_roles"][column] = "known_future_vintage"
        future_feature_columns = [
            column for column, role in report["feature_roles"].items()
            if role == "known_future_vintage"
        ]
        result = result.merge(
            known[[*key_columns, *future_feature_columns]],
            on=list(key_columns), how="left", validate="one_to_one",
        )

    if deterministic_known is not None:
        required = set(key_columns)
        if missing := required - set(deterministic_known.columns):
            raise CovariateAssemblyError(f"Deterministic known table missing keys {sorted(missing)}.")
        if deterministic_known.duplicated(list(key_columns)).any():
            raise CovariateAssemblyError("Deterministic known table has duplicate model grain keys.")
        deterministic_columns = [c for c in deterministic_known.columns if c not in key_columns]
        collisions = set(deterministic_columns) & set(report["feature_roles"])
        if collisions:
            raise CovariateAssemblyError(f"Deterministic known feature-name collisions: {sorted(collisions)}.")
        result = result.merge(
            deterministic_known, on=list(key_columns), how="left", validate="one_to_one"
        )
        for column in deterministic_columns:
            report["feature_roles"][column] = "deterministic_known"

    missing_model_columns = [column for column in report["feature_roles"] if column not in result.columns]
    if missing_model_columns:
        raise CovariateAssemblyError(f"Feature assembly did not produce declared columns: {missing_model_columns}.")
    if result.duplicated(list(key_columns)).any():
        raise CovariateAssemblyError("Feature assembly changed the target panel grain.")

    feature_columns = list(report["feature_roles"])
    if len(feature_columns) != len(set(feature_columns)):
        raise CovariateAssemblyError("Feature names collide across source families.")
    report["model_feature_columns"] = feature_columns
    report["missing_fraction_by_feature"] = (
        result[feature_columns].isna().mean().to_dict() if feature_columns else {}
    )
    report["missingness_policy"] = "preserve_nan_no_imputation"
    report["target_rows_preserved"] = len(result) == len(target_panel)
    return result, report
