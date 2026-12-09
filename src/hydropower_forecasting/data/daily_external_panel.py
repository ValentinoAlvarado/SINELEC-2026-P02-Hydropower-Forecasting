"""Build an origin-aware daily candidate panel from static and temporal covariates.

Static attributes are joined by entity and validity period. Observations are
selected by event/availability timestamps. Forecasts are selected by issue
vintage and operational availability. This module never authorizes Gold/training.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json
import re

import pandas as pd
import yaml


COMMON_REQUIRED = {
    "dataset_id", "source_id", "source_record_id", "entity_key", "entity_id",
    "spatial_id", "spatial_id_type", "source_spatial_id_type", "source_spatial_ids",
    "crosswalk_id", "crosswalk_version", "crosswalk_evidence_ref",
    "entity_mapping_method", "variable", "value", "unit",
}
STATIC_REQUIRED = COMMON_REQUIRED | {"valid_from", "valid_to", "available_at"}
OBSERVATION_REQUIRED = COMMON_REQUIRED | {"observed_at", "available_at"}
FORECAST_REQUIRED = COMMON_REQUIRED | {
    "forecast_issue_at", "available_at", "ensemble_member", "valid_time", "valid_date",
}


class DailyExternalPanelError(ValueError):
    """External source contract violation."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _input_record(kind: str, path: Path) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    return {
        "kind": kind,
        "path": str(resolved),
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def _feature_prefix(dataset_id: str, variable: str, unit: str) -> str:
    return f"{_slug(dataset_id)}__{_slug(variable)}__{_slug(unit)}"


def _load_registry(path: str | Path | None) -> tuple[dict[str, dict[str, Any]], str | None]:
    if path is None:
        return {}, None
    registry_path = Path(path).expanduser().resolve()
    payload = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("sources"), dict):
        raise DailyExternalPanelError("External source registry must contain a sources mapping.")
    entries: dict[str, dict[str, Any]] = {}
    for source_key, source in payload["sources"].items():
        if not isinstance(source, dict) or not source.get("dataset_id"):
            raise DailyExternalPanelError(f"Invalid source registry entry: {source_key}")
        dataset_id = str(source["dataset_id"])
        if dataset_id in entries:
            raise DailyExternalPanelError(f"Duplicate dataset_id in registry: {dataset_id}")
        entries[dataset_id] = {"registry_key": source_key, **source}
    return entries, str(registry_path)


def validate_external_records(
    frame: pd.DataFrame,
    kind: str,
    *,
    registry: dict[str, dict[str, Any]] | None = None,
) -> pd.DataFrame:
    if kind not in {"static", "observation", "forecast"}:
        raise DailyExternalPanelError(f"Unsupported record kind: {kind}")
    required = {
        "static": STATIC_REQUIRED,
        "observation": OBSERVATION_REQUIRED,
        "forecast": FORECAST_REQUIRED,
    }[kind]
    missing = sorted(required - set(frame.columns))
    if missing:
        raise DailyExternalPanelError(f"{kind} records missing columns: {missing}")

    data = frame.copy()
    text_columns = (
        "dataset_id", "source_id", "source_record_id", "entity_key", "entity_id",
        "spatial_id", "spatial_id_type", "source_spatial_id_type", "source_spatial_ids",
        "crosswalk_id", "crosswalk_version", "crosswalk_evidence_ref",
        "entity_mapping_method", "variable", "unit",
    )
    for column in text_columns:
        data[column] = data[column].astype("string").str.strip()
        if data[column].isna().any() or data[column].eq("").any():
            raise DailyExternalPanelError(f"{column} contains empty identifiers/provenance.")

    data["value"] = pd.to_numeric(data["value"], errors="coerce")
    if data["value"].isna().any():
        raise DailyExternalPanelError("External covariate values must be numeric and non-null.")

    def valid_spatial_contributors(value: str) -> bool:
        try:
            contributors = json.loads(str(value))
        except (TypeError, json.JSONDecodeError):
            return False
        return (
            isinstance(contributors, list)
            and bool(contributors)
            and all(isinstance(item, str) and item.strip() for item in contributors)
        )

    if not data["source_spatial_ids"].map(valid_spatial_contributors).all():
        raise DailyExternalPanelError(
            "source_spatial_ids must be a non-empty JSON array of native spatial IDs."
        )
    if data.duplicated(["dataset_id", "source_record_id"]).any():
        raise DailyExternalPanelError("source_record_id must be unique within dataset_id.")

    if registry:
        unknown = sorted(set(data["dataset_id"]) - set(registry))
        if unknown:
            raise DailyExternalPanelError(f"dataset_id absent from registry: {unknown}")
        for dataset_id, group in data.groupby("dataset_id", sort=False):
            entry = registry[str(dataset_id)]
            if entry.get("panel_eligible") is not True:
                raise DailyExternalPanelError(
                    f"{dataset_id} is not cleared for panel use; review acquisition, rights, units, "
                    "coverage, product vintage and historical availability, then set panel_eligible: true."
                )
            if kind == "observation" and not entry.get("max_event_age"):
                raise DailyExternalPanelError(
                    f"{dataset_id} requires an explicit max_event_age before panel use; "
                    "do not carry stale observations forward indefinitely."
                )
            if str(entry.get("temporal_kind")) != kind:
                raise DailyExternalPanelError(
                    f"{dataset_id} is registered as {entry.get('temporal_kind')}, not {kind}."
                )
            expected_class = "static" if kind == "static" else "time_varying"
            if str(entry.get("data_class")) not in {expected_class, "static_snapshot" if kind == "static" else expected_class}:
                raise DailyExternalPanelError(
                    f"{dataset_id} has data_class={entry.get('data_class')!r}; expected {expected_class!r}."
                )
            if group["source_id"].nunique() != 1 or group["source_id"].iloc[0] != str(entry["source_id"]):
                raise DailyExternalPanelError(f"source_id does not match registry for {dataset_id}.")
            if (
                group["source_spatial_id_type"].nunique() != 1
                or group["source_spatial_id_type"].iloc[0] != str(entry["spatial_id"])
            ):
                raise DailyExternalPanelError(f"source_spatial_id_type does not match registry for {dataset_id}.")
            allowed_panel_types = set(map(
                str, entry.get("panel_spatial_id_types", [entry["spatial_id"]])
            ))
            unexpected_types = sorted(set(group["spatial_id_type"]) - allowed_panel_types)
            if unexpected_types:
                raise DailyExternalPanelError(
                    f"spatial_id_type not allowed for {dataset_id}: {unexpected_types}"
                )
            if (
                group["entity_key"].nunique() != 1
                or group["entity_key"].iloc[0] != str(entry["entity_link_id"])
            ):
                raise DailyExternalPanelError(f"entity_key does not match registry for {dataset_id}.")
            allowed_variables = set(map(str, entry.get("variables", [])))
            unexpected_variables = sorted(set(group["variable"]) - allowed_variables)
            if unexpected_variables:
                raise DailyExternalPanelError(
                    f"Variables not registered for {dataset_id}: {unexpected_variables}"
                )

    if registry and kind == "observation":
        data["max_event_age"] = data["dataset_id"].map(
            lambda dataset_id: str(registry[str(dataset_id)]["max_event_age"])
        )

    if kind == "static":
        data["valid_from"] = pd.to_datetime(data["valid_from"], errors="raise").dt.date
        # A null valid_to means the attribute has no declared end of validity.
        data["valid_to"] = pd.to_datetime(data["valid_to"], errors="coerce").dt.date
        data["available_at"] = pd.to_datetime(data["available_at"], utc=True, errors="raise")
        if data["valid_from"].isna().any():
            raise DailyExternalPanelError("Static attributes require valid_from.")
        invalid = data["valid_to"].notna() & (
            data["valid_to"] < data["valid_from"]
        )
        if invalid.any():
            raise DailyExternalPanelError("Static attribute valid_to precedes valid_from.")
    elif kind == "observation":
        data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True, errors="raise")
        data["available_at"] = pd.to_datetime(data["available_at"], utc=True, errors="raise")
        if (data["available_at"] < data["observed_at"]).any():
            raise DailyExternalPanelError(
                "available_at earlier than observed_at requires explicit source evidence and is rejected."
            )
    else:
        data["forecast_issue_at"] = pd.to_datetime(data["forecast_issue_at"], utc=True, errors="raise")
        data["available_at"] = pd.to_datetime(data["available_at"], utc=True, errors="raise")
        data["valid_time"] = pd.to_datetime(data["valid_time"], utc=True, errors="raise")
        data["valid_date"] = pd.to_datetime(data["valid_date"], errors="raise").dt.date
        data["ensemble_member"] = data["ensemble_member"].astype("string").str.strip()
        if data["ensemble_member"].isna().any() or data["ensemble_member"].eq("").any():
            raise DailyExternalPanelError("Forecast ensemble_member contains empty identifiers.")
        if (data["available_at"] < data["forecast_issue_at"]).any():
            raise DailyExternalPanelError("Forecast available_at cannot precede forecast_issue_at.")
    return data


def _read_and_combine(
    paths: list[Path],
    kind: str,
    registry: dict[str, dict[str, Any]],
) -> pd.DataFrame:
    frames = [
        validate_external_records(pd.read_csv(path, low_memory=False), kind, registry=registry)
        for path in paths
    ]
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    if combined.duplicated(["dataset_id", "source_record_id"]).any():
        raise DailyExternalPanelError(
            f"Duplicate source_record_id across {kind} files for the same dataset_id."
        )
    return combined


def _check_target_entity_key(
    result: pd.DataFrame,
    entity_key: str,
    dataset_id: str,
) -> int:
    if entity_key not in result.columns:
        raise DailyExternalPanelError(
            f"Target does not contain entity key '{entity_key}' required by {dataset_id}."
        )
    values = result[entity_key].astype("string").str.strip()
    return int((values.isna() | values.eq("")).sum())


def _attach_static(
    result: pd.DataFrame,
    static: pd.DataFrame,
    target_date_column: str,
    attached: list[dict[str, Any]],
) -> pd.DataFrame:
    if static.empty:
        return result
    groups = ["dataset_id", "source_id", "entity_key", "variable", "unit"]
    for (dataset_id, source_id, entity_key, variable, unit), group in static.groupby(groups, dropna=False):
        unmatched_entity_rows = _check_target_entity_key(result, entity_key, str(dataset_id))
        spatial_counts = group.groupby("entity_id")["spatial_id"].nunique()
        if spatial_counts.gt(1).any():
            raise DailyExternalPanelError(
                f"{dataset_id}/{variable} maps multiple spatial IDs to one entity; "
                "perform documented aggregation before the static merge."
            )

        prefix = _feature_prefix(str(dataset_id), str(variable), str(unit))
        provenance_columns = [
            prefix, f"{prefix}__available_at", f"{prefix}__valid_from",
            f"{prefix}__valid_to", f"{prefix}__spatial_id",
            f"{prefix}__source_spatial_ids", f"{prefix}__crosswalk_id",
            f"{prefix}__crosswalk_version", f"{prefix}__entity_mapping_method",
        ]
        if any(column in result.columns for column in provenance_columns):
            raise DailyExternalPanelError(f"Feature-name collision: {prefix}")

        rows = []
        for entity_id, left in result.groupby(entity_key, sort=False):
            right = group.loc[group["entity_id"].eq(str(entity_id))].copy()
            if right.empty:
                continue
            right = right.sort_values(["available_at", "valid_from", "source_record_id"])
            left = left[["_target_row_id", entity_key, target_date_column, "forecast_origin"]]
            candidates = left.merge(right, left_on=entity_key, right_on="entity_id", how="inner")
            eligible = candidates.loc[
                (candidates["available_at"] <= candidates["forecast_origin"])
                & (candidates["valid_from"] <= candidates[target_date_column])
                & (
                    candidates["valid_to"].isna()
                    | (candidates[target_date_column] <= candidates["valid_to"])
                )
            ].copy()
            if eligible.empty:
                continue
            eligible = eligible.sort_values(
                ["_target_row_id", "valid_from", "available_at", "source_record_id"]
            )
            chosen_rows = []
            for target_row_id, candidates in eligible.groupby("_target_row_id", sort=False):
                priority = candidates[["valid_from", "available_at"]].sort_values(
                    ["valid_from", "available_at"]
                ).iloc[-1]
                winners = candidates.loc[
                    candidates["valid_from"].eq(priority["valid_from"])
                    & candidates["available_at"].eq(priority["available_at"])
                ]
                if len(winners) != 1:
                    raise DailyExternalPanelError(
                        f"Overlapping static validity records for {dataset_id}/{variable} "
                        f"at target row {target_row_id}; resolve the version intervals before merging."
                    )
                chosen_rows.append(winners.iloc[0])
            chosen = pd.DataFrame(chosen_rows)
            chosen = chosen.rename(columns={
                "value": prefix,
                "available_at": f"{prefix}__available_at",
                "valid_from": f"{prefix}__valid_from",
                "valid_to": f"{prefix}__valid_to",
                "spatial_id": f"{prefix}__spatial_id",
                "source_spatial_ids": f"{prefix}__source_spatial_ids",
                "crosswalk_id": f"{prefix}__crosswalk_id",
                "crosswalk_version": f"{prefix}__crosswalk_version",
                "entity_mapping_method": f"{prefix}__entity_mapping_method",
            })
            rows.append(chosen[["_target_row_id", *provenance_columns]])
        if rows:
            result = result.merge(
                pd.concat(rows, ignore_index=True),
                on="_target_row_id", how="left", validate="one_to_one",
            )
        else:
            for column in provenance_columns:
                result[column] = pd.NA
        attached.append({
            "dataset_id": dataset_id, "source_id": source_id,
            "entity_key": entity_key, "variable": variable, "unit": unit,
            "kind": "static",
            "selection": "latest available static record whose validity covers target_date",
            "target_rows_missing_entity_key": unmatched_entity_rows,
        })
    return result


def _attach_observations(
    result: pd.DataFrame,
    observations: pd.DataFrame,
    target_date_column: str,
    attached: list[dict[str, Any]],
) -> pd.DataFrame:
    if observations.empty:
        return result
    groups = ["dataset_id", "source_id", "entity_key", "variable", "unit"]
    for (dataset_id, source_id, entity_key, variable, unit), group in observations.groupby(groups, dropna=False):
        unmatched_entity_rows = _check_target_entity_key(result, entity_key, str(dataset_id))
        spatial_counts = group.groupby("entity_id")["spatial_id"].nunique()
        if spatial_counts.gt(1).any():
            raise DailyExternalPanelError(
                f"{dataset_id}/{variable} maps multiple spatial IDs to one entity; "
                "perform documented spatial aggregation before this merge."
            )
        if group.duplicated(["entity_id", "available_at"]).any():
            raise DailyExternalPanelError(
                f"Duplicate entity/available_at for {dataset_id}/{variable}; aggregate explicitly first."
            )
        prefix = _feature_prefix(str(dataset_id), str(variable), str(unit))
        provenance_columns = [
            prefix, f"{prefix}__observed_at", f"{prefix}__available_at",
            f"{prefix}__spatial_id", f"{prefix}__source_spatial_ids",
            f"{prefix}__crosswalk_id", f"{prefix}__crosswalk_version",
            f"{prefix}__entity_mapping_method",
        ]
        if any(column in result.columns for column in provenance_columns):
            raise DailyExternalPanelError(f"Feature-name collision: {prefix}")
        rows = []
        for entity_id, left in result.groupby(entity_key, sort=False):
            right = group.loc[group["entity_id"].eq(str(entity_id))].sort_values("available_at")
            if right.empty:
                continue
            left = left.sort_values("forecast_origin")
            joined = pd.merge_asof(
                left[["_target_row_id", entity_key, "forecast_origin", target_date_column]],
                right[[
                    "observed_at", "available_at", "value", "spatial_id",
                    "source_spatial_ids", "crosswalk_id", "crosswalk_version",
                    "entity_mapping_method",
                ]].sort_values("available_at"),
                left_on="forecast_origin", right_on="available_at", direction="backward",
            )
            future_event = joined["observed_at"].notna() & (
                joined["observed_at"] > joined["forecast_origin"]
            )
            if future_event.any():
                raise DailyExternalPanelError(
                    f"Future observation selected for {dataset_id}/{variable}."
                )
            max_event_age = (
                pd.Timedelta(group["max_event_age"].iloc[0])
                if "max_event_age" in group.columns else None
            )
            stale_event = (
                joined["observed_at"].notna()
                & ((joined["forecast_origin"] - joined["observed_at"]) > max_event_age)
            ) if max_event_age is not None else pd.Series(False, index=joined.index)
            joined = joined.rename(columns={
                "value": prefix, "observed_at": f"{prefix}__observed_at",
                "available_at": f"{prefix}__available_at",
                "spatial_id": f"{prefix}__spatial_id",
                "source_spatial_ids": f"{prefix}__source_spatial_ids",
                "crosswalk_id": f"{prefix}__crosswalk_id",
                "crosswalk_version": f"{prefix}__crosswalk_version",
                "entity_mapping_method": f"{prefix}__entity_mapping_method",
            })
            if stale_event.any():
                joined.loc[stale_event, provenance_columns] = pd.NA
            rows.append(joined[["_target_row_id", *provenance_columns]])
        if rows:
            result = result.merge(
                pd.concat(rows, ignore_index=True),
                on="_target_row_id", how="left", validate="one_to_one",
            )
        else:
            for column in provenance_columns:
                result[column] = pd.NA
        attached.append({
            "dataset_id": dataset_id, "source_id": source_id,
            "entity_key": entity_key, "variable": variable, "unit": unit,
            "kind": "observation",
            "target_rows_missing_entity_key": unmatched_entity_rows,
        })
    return result


def _attach_forecasts(
    result: pd.DataFrame,
    forecasts: pd.DataFrame,
    target_date_column: str,
    attached: list[dict[str, Any]],
) -> pd.DataFrame:
    if forecasts.empty:
        return result
    groups = ["dataset_id", "source_id", "entity_key", "variable", "unit"]
    for (dataset_id, source_id, entity_key, variable, unit), group in forecasts.groupby(groups, dropna=False):
        unmatched_entity_rows = _check_target_entity_key(result, entity_key, str(dataset_id))
        spatial_counts = group.groupby("entity_id")["spatial_id"].nunique()
        if spatial_counts.gt(1).any():
            raise DailyExternalPanelError(
                f"{dataset_id}/{variable} maps multiple spatial IDs to one entity; "
                "perform documented spatial aggregation before this merge."
            )
        prefix = f"{_feature_prefix(str(dataset_id), str(variable), str(unit))}__forecast"
        provenance_columns = [
            prefix, f"{prefix}__ensemble_members", f"{prefix}__issue_at",
            f"{prefix}__available_at", f"{prefix}__spatial_id",
            f"{prefix}__source_spatial_ids", f"{prefix}__crosswalk_id",
            f"{prefix}__crosswalk_version", f"{prefix}__entity_mapping_method",
        ]
        if any(column in result.columns for column in provenance_columns):
            raise DailyExternalPanelError(f"Feature-name collision: {prefix}")
        forecast_rows = group.copy()
        # valid_date is normalized by the source adapter to the project's daily calendar.
        forecast_rows["_target_date"] = forecast_rows["valid_date"]
        selected = forecast_rows.merge(
            result[["_target_row_id", entity_key, target_date_column, "forecast_origin"]],
            left_on=["entity_id", "_target_date"],
            right_on=[entity_key, target_date_column],
            how="inner",
        )
        selected = selected.loc[
            (selected["forecast_issue_at"] <= selected["forecast_origin"])
            & (selected["available_at"] <= selected["forecast_origin"])
        ].copy()
        key = ["_target_row_id"]
        if not selected.empty:
            latest_issue = selected.groupby(key)["forecast_issue_at"].transform("max")
            selected = selected.loc[selected["forecast_issue_at"].eq(latest_issue)].copy()
            if selected.duplicated(key + ["ensemble_member"]).any():
                raise DailyExternalPanelError(
                    f"Duplicate ensemble member for latest issue in {dataset_id}/{variable}; "
                    "deduplicate source records explicitly."
                )
            selected[prefix] = selected["value"]
            member_rows = selected.groupby(key, as_index=False).agg(
                **{
                    prefix: (prefix, "mean"),
                    f"{prefix}__ensemble_members": ("ensemble_member", "nunique"),
                    f"{prefix}__issue_at": ("forecast_issue_at", "max"),
                    f"{prefix}__available_at": ("available_at", "max"),
                    f"{prefix}__spatial_id": ("spatial_id", "first"),
                    f"{prefix}__source_spatial_ids": ("source_spatial_ids", "first"),
                    f"{prefix}__crosswalk_id": ("crosswalk_id", "first"),
                    f"{prefix}__crosswalk_version": ("crosswalk_version", "first"),
                    f"{prefix}__entity_mapping_method": ("entity_mapping_method", "first"),
                }
            )
        else:
            member_rows = pd.DataFrame(columns=key + provenance_columns)
        result = result.merge(member_rows, on=key, how="left", validate="one_to_one")
        attached.append({
            "dataset_id": dataset_id, "source_id": source_id,
            "entity_key": entity_key, "variable": variable, "unit": unit,
            "kind": "forecast",
            "forecast_vintage_policy": "latest issue available at forecast_origin",
            "ensemble_aggregation": "mean of members from selected issue",
            "target_rows_missing_entity_key": unmatched_entity_rows,
        })
    return result


def build_daily_external_candidate_panel(
    target_path: str | Path,
    observation_paths: list[str | Path],
    forecast_paths: list[str | Path],
    output_path: str | Path,
    *,
    static_paths: list[str | Path] | None = None,
    registry_path: str | Path | None = None,
    target_entity_column: str = "canonical_unit_id",
    target_date_column: str = "target_date",
    target_value_column: str = "generation_energy_mwh",
) -> dict[str, Any]:
    """Assemble static, observed and forecast covariates at each forecast origin."""
    target_file = Path(target_path).expanduser().resolve()
    static_files = [Path(p).expanduser().resolve() for p in (static_paths or [])]
    observation_files = [Path(p).expanduser().resolve() for p in observation_paths]
    forecast_files = [Path(p).expanduser().resolve() for p in forecast_paths]
    all_inputs = [target_file, *static_files, *observation_files, *forecast_files]
    missing_files = [str(path) for path in all_inputs if not path.is_file()]
    if missing_files:
        raise FileNotFoundError(f"External panel input files are missing: {missing_files}")
    registry, registry_resolved = _load_registry(registry_path)
    target = pd.read_csv(target_file, low_memory=False)
    required_target = {target_entity_column, target_date_column, target_value_column, "forecast_origin"}
    missing = sorted(required_target - set(target.columns))
    if missing:
        raise DailyExternalPanelError(
            "Canonical daily target is not ready for entity-level merge; missing "
            f"{missing}. Do not substitute source_series_id or candidate MWh."
        )
    target[target_entity_column] = target[target_entity_column].astype("string").str.strip()
    target[target_date_column] = pd.to_datetime(target[target_date_column], errors="raise").dt.date
    target[target_value_column] = pd.to_numeric(target[target_value_column], errors="coerce")
    if target[target_value_column].isna().any():
        raise DailyExternalPanelError("Canonical daily target contains non-numeric or missing target values.")
    if target[target_entity_column].isna().any() or target[target_entity_column].eq("").any():
        raise DailyExternalPanelError(f"Target contains empty {target_entity_column} values.")
    target["forecast_origin"] = pd.to_datetime(target["forecast_origin"], utc=True, errors="raise")
    if not static_files and not observation_files and not forecast_files:
        raise DailyExternalPanelError("Configure at least one static, observation or forecast dataset.")
    if target.duplicated([target_entity_column, target_date_column, "forecast_origin"]).any():
        raise DailyExternalPanelError(
            "Target must be unique by entity, target date and forecast_origin; "
            "the same target date may have different forecast origins/horizons."
        )
    if not static_files and not observation_files and not forecast_files:
        raise DailyExternalPanelError("Configure at least one static, observation or forecast dataset.")
    origin_local_date = target["forecast_origin"].dt.tz_convert("America/Lima").dt.date
    if (origin_local_date >= target[target_date_column]).any():
        raise DailyExternalPanelError(
            "Every forecast_origin must precede its target_date in America/Lima."
        )

    static = _read_and_combine(static_files, "static", registry)
    observations = _read_and_combine(observation_files, "observation", registry)
    forecasts = _read_and_combine(forecast_files, "forecast", registry)
    result = target.copy()
    result["_target_row_id"] = range(len(result))
    attached: list[dict[str, Any]] = []
    result = _attach_static(result, static, target_date_column, attached)
    result = _attach_observations(result, observations, target_date_column, attached)
    result = _attach_forecasts(result, forecasts, target_date_column, attached)

    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    result.drop(columns=["_target_row_id"]).to_csv(output, index=False)
    input_files = [
        _input_record("target", target_file),
        *[_input_record("static", path) for path in static_files],
        *[_input_record("observation", path) for path in observation_files],
        *[_input_record("forecast", path) for path in forecast_files],
    ]
    if registry_resolved:
        input_files.append(_input_record("registry", Path(registry_resolved)))
    repository_root = Path(__file__).resolve().parents[3]
    input_files.extend([
        _input_record("builder_module", Path(__file__)),
        _input_record("builder_cli", repository_root / "scripts/build_daily_external_candidate_panel.py"),
    ])
    report = {
        "status": "CANDIDATE_PANEL_NOT_GOLD",
        "rows": int(len(result)),
        "target": str(target_file),
        "target_sha256": sha256_file(target_file),
        "static_files": [str(path) for path in static_files],
        "observations": [str(path) for path in observation_files],
        "forecasts": [str(path) for path in forecast_files],
        "input_files": input_files,
        "attached_sources": attached,
        "data_classes_attached": sorted({item["kind"] for item in attached}),
        "entity_keys_used": sorted({item["entity_key"] for item in attached}),
        "date_key": target_date_column,
        "causal_policy": (
            "static attributes require available_at <= forecast_origin and target_date within validity; "
            "observations require available_at and observed_at <= forecast_origin; "
            "forecasts require issue/availability <= origin and valid_time = target_date"
        ),
        "gold_authorized": False,
        "training_authorized": False,
        "output": str(output),
        "output_bytes": output.stat().st_size,
        "output_sha256": sha256_file(output),
    }
    output.with_suffix(output.suffix + ".manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report
