"""Validate and assemble daily external covariates without temporal leakage.

This creates a candidate feature panel only. It does not approve target identity,
station/basin links, units, licences, or training readiness.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json
import re

import pandas as pd


OBSERVATION_REQUIRED = {
    "dataset_id", "source_id", "source_record_id", "entity_id", "spatial_id",
    "variable", "value", "unit", "observed_at", "available_at",
}
FORECAST_REQUIRED = {
    "dataset_id", "source_id", "source_record_id", "entity_id", "spatial_id",
    "variable", "value", "unit", "forecast_issue_at", "available_at",
    "ensemble_member", "valid_time",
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


def _feature_prefix(dataset_id: str, variable: str, unit: str) -> str:
    def slug(value: str) -> str:
        return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()

    return f"{slug(dataset_id)}__{slug(variable)}__{slug(unit)}"


def validate_external_records(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
    if kind not in {"observation", "forecast"}:
        raise DailyExternalPanelError(f"Unsupported record kind: {kind}")
    required = OBSERVATION_REQUIRED if kind == "observation" else FORECAST_REQUIRED
    missing = sorted(required - set(frame.columns))
    if missing:
        raise DailyExternalPanelError(f"{kind} records missing columns: {missing}")
    data = frame.copy()
    for col in ("dataset_id", "source_id", "source_record_id", "entity_id",
                "spatial_id", "variable", "unit"):
        data[col] = data[col].astype("string").str.strip()
        if data[col].isna().any() or data[col].eq("").any():
            raise DailyExternalPanelError(f"{col} contains empty identifiers.")
    data["value"] = pd.to_numeric(data["value"], errors="coerce")
    if data["value"].isna().any():
        raise DailyExternalPanelError("External covariate values must be numeric and non-null.")
    if kind == "observation":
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
        data["ensemble_member"] = data["ensemble_member"].astype("string").str.strip()
        if data["ensemble_member"].isna().any() or data["ensemble_member"].eq("").any():
            raise DailyExternalPanelError("Forecast ensemble_member contains empty identifiers.")
        if (data["available_at"] < data["forecast_issue_at"]).any():
            raise DailyExternalPanelError("Forecast available_at cannot precede forecast_issue_at.")
    if data.duplicated(["dataset_id", "source_record_id"]).any():
        raise DailyExternalPanelError("source_record_id must be unique within dataset_id.")
    return data


def _read_and_combine(
    paths: list[Path], kind: str
) -> pd.DataFrame:
    frames = [
        validate_external_records(pd.read_csv(path, low_memory=False), kind)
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


def build_daily_external_candidate_panel(
    target_path: str | Path,
    observation_paths: list[str | Path],
    forecast_paths: list[str | Path],
    output_path: str | Path,
    *,
    target_entity_column: str = "canonical_plant_id",
    target_date_column: str = "target_date",
    target_value_column: str = "generation_energy_mwh",
) -> dict[str, Any]:
    """Assemble an origin-aware daily panel from standardized Silver CSV files."""
    target_file = Path(target_path).expanduser().resolve()
    observation_files = [Path(p).expanduser().resolve() for p in observation_paths]
    forecast_files = [Path(p).expanduser().resolve() for p in forecast_paths]
    all_inputs = [target_file, *observation_files, *forecast_files]
    missing_files = [str(path) for path in all_inputs if not path.is_file()]
    if missing_files:
        raise FileNotFoundError(f"External panel input files are missing: {missing_files}")
    if not observation_files and not forecast_files:
        raise DailyExternalPanelError("At least one standardized observation or forecast file is required.")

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
    if target.duplicated([target_entity_column, target_date_column]).any():
        raise DailyExternalPanelError("Target must be unique by canonical plant and target date.")
    if target[target_entity_column].isna().any() or target[target_entity_column].eq("").any():
        raise DailyExternalPanelError("Target contains empty canonical_plant_id values.")
    target["forecast_origin"] = pd.to_datetime(target["forecast_origin"], utc=True, errors="raise")

    observations = _read_and_combine(observation_files, "observation")
    forecasts = _read_and_combine(forecast_files, "forecast")
    result = target.copy()
    attached: list[dict[str, Any]] = []

    if not observations.empty:
        for (dataset_id, source_id, variable, unit), group in observations.groupby(
            ["dataset_id", "source_id", "variable", "unit"], dropna=False
        ):
            spatial_counts = group.groupby("entity_id")["spatial_id"].nunique()
            if spatial_counts.gt(1).any():
                raise DailyExternalPanelError(
                    f"{dataset_id}/{variable} maps multiple spatial IDs to one entity; "
                    "apply and document a basin/plant aggregation before this merge."
                )
            if group.duplicated(["entity_id", "available_at"]).any():
                raise DailyExternalPanelError(
                    f"Duplicate entity/available_at for {dataset_id}/{variable}; aggregate explicitly first."
                )
            prefix = _feature_prefix(str(dataset_id), str(variable), str(unit))
            if prefix in result.columns:
                raise DailyExternalPanelError(f"Feature-name collision: {prefix}")
            rows = []
            for entity_id, left in result.groupby(target_entity_column, sort=False):
                right = group.loc[group["entity_id"].eq(str(entity_id))].sort_values("available_at")
                if right.empty:
                    continue
                left = left.sort_values("forecast_origin")
                joined = pd.merge_asof(
                    left[[target_entity_column, "forecast_origin", target_date_column]],
                    right[["observed_at", "available_at", "value"]].sort_values("available_at"),
                    left_on="forecast_origin", right_on="available_at", direction="backward",
                )
                future_event = joined["observed_at"].notna() & (
                    joined["observed_at"] > joined["forecast_origin"]
                )
                if future_event.any():
                    raise DailyExternalPanelError(
                        f"Future observation selected for {dataset_id}/{variable}."
                    )
                joined = joined.rename(columns={
                    "value": prefix, "observed_at": f"{prefix}__observed_at",
                    "available_at": f"{prefix}__available_at",
                })
                rows.append(joined[[target_entity_column, target_date_column, "forecast_origin", prefix,
                                    f"{prefix}__observed_at", f"{prefix}__available_at"]])
            if rows:
                feature = pd.concat(rows, ignore_index=True)
                result = result.merge(
                    feature,
                    on=[target_entity_column, target_date_column, "forecast_origin"],
                    how="left", validate="one_to_one",
                )
            else:
                result[prefix] = pd.NA
            attached.append({
                "dataset_id": dataset_id, "source_id": source_id,
                "variable": variable, "unit": unit, "kind": "observation",
            })

    if not forecasts.empty:
        for (dataset_id, source_id, variable, unit), group in forecasts.groupby(
            ["dataset_id", "source_id", "variable", "unit"], dropna=False
        ):
            spatial_counts = group.groupby("entity_id")["spatial_id"].nunique()
            if spatial_counts.gt(1).any():
                raise DailyExternalPanelError(
                    f"{dataset_id}/{variable} maps multiple spatial IDs to one entity; "
                    "apply and document a basin/plant aggregation before this merge."
                )
            prefix = f"{_feature_prefix(str(dataset_id), str(variable), str(unit))}__forecast"
            if prefix in result.columns:
                raise DailyExternalPanelError(f"Feature-name collision: {prefix}")
            forecast_rows = group.copy()
            # Standardized daily forecast valid_time is interpreted as a UTC calendar date.
            forecast_rows["_target_date"] = forecast_rows["valid_time"].dt.date
            selected = forecast_rows.merge(
                result[[target_entity_column, target_date_column, "forecast_origin"]],
                left_on=["entity_id", "_target_date"],
                right_on=[target_entity_column, target_date_column],
                how="inner",
            )
            selected = selected.loc[
                (selected["forecast_issue_at"] <= selected["forecast_origin"])
                & (selected["available_at"] <= selected["forecast_origin"])
            ].copy()
            key = [target_entity_column, target_date_column, "forecast_origin"]
            if not selected.empty:
                latest_issue = selected.groupby(key)["forecast_issue_at"].transform("max")
                selected = selected.loc[selected["forecast_issue_at"].eq(latest_issue)].copy()
                if selected.duplicated(key + ["ensemble_member"]).any():
                    raise DailyExternalPanelError(
                        f"Duplicate ensemble member for latest issue in {dataset_id}/{variable}; "
                        "deduplicate/aggregate source records explicitly."
                    )
                selected[prefix] = selected["value"]
                member_rows = selected.groupby(key, as_index=False).agg(
                    **{
                        prefix: (prefix, "mean"),
                        f"{prefix}__ensemble_members": ("ensemble_member", "nunique"),
                        f"{prefix}__issue_at": ("forecast_issue_at", "max"),
                        f"{prefix}__available_at": ("available_at", "max"),
                    }
                )
            else:
                member_rows = pd.DataFrame(columns=key + [
                    prefix, f"{prefix}__ensemble_members",
                    f"{prefix}__issue_at", f"{prefix}__available_at",
                ])
            result = result.merge(member_rows, on=key, how="left", validate="one_to_one")
            attached.append({
                "dataset_id": dataset_id, "source_id": source_id,
                "variable": variable, "unit": unit, "kind": "forecast",
                "forecast_vintage_policy": "latest_issue_available_at_forecast_origin",
                "ensemble_aggregation": "mean_of_members_from_selected_issue",
            })

    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    input_files = [
        _input_record("target", target_file),
        *[_input_record("observation", path) for path in observation_files],
        *[_input_record("forecast", path) for path in forecast_files],
    ]
    report = {
        "status": "CANDIDATE_PANEL_NOT_GOLD",
        "rows": int(len(result)),
        "target": str(target_file),
        "target_sha256": sha256_file(target_file),
        "observations": [str(path) for path in observation_files],
        "forecasts": [str(path) for path in forecast_files],
        "input_files": input_files,
        "attached_sources": attached,
        "entity_key": target_entity_column,
        "date_key": target_date_column,
        "causal_policy": (
            "observations selected by latest available_at <= forecast_origin and observed_at <= forecast_origin; "
            "forecasts selected by latest issue available at origin, latest issue's ensemble mean, "
            "valid_time interpreted as UTC calendar date"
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
