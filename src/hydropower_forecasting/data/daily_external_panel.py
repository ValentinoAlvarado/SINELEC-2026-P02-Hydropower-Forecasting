"""Validate and assemble daily external covariates without temporal leakage.

This creates a candidate feature panel only. It does not approve target identity,
station/basin links, units, licences, or training readiness.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json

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


def validate_external_records(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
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
    if data["source_record_id"].duplicated().any():
        raise DailyExternalPanelError("source_record_id must be unique within an input dataset.")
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
        if (data["available_at"] < data["forecast_issue_at"]).any():
            raise DailyExternalPanelError("Forecast available_at cannot precede forecast_issue_at.")
    return data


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
    target_file = Path(target_path)
    target = pd.read_csv(target_file, low_memory=False)
    required_target = {target_entity_column, target_date_column, target_value_column}
    missing = sorted(required_target - set(target.columns))
    if missing:
        raise DailyExternalPanelError(
            "Canonical daily target is not ready for entity-level merge; missing "
            f"{missing}. Do not substitute source_series_id or candidate MWh."
        )
    target[target_entity_column] = target[target_entity_column].astype("string").str.strip()
    target[target_date_column] = pd.to_datetime(target[target_date_column], errors="raise").dt.date
    if target.duplicated([target_entity_column, target_date_column]).any():
        raise DailyExternalPanelError("Target must be unique by canonical plant and target date.")
    if target[target_entity_column].isna().any() or target[target_entity_column].eq("").any():
        raise DailyExternalPanelError("Target contains empty canonical_plant_id values.")

    # The origin is a first-class field. It must be supplied by the experiment design;
    # never infer it from target date or data retrieval time.
    if "forecast_origin" not in target:
        raise DailyExternalPanelError("Target must include explicit forecast_origin.")
    target["forecast_origin"] = pd.to_datetime(target["forecast_origin"], utc=True, errors="raise")

    observations: list[pd.DataFrame] = []
    for path in observation_paths:
        observations.append(validate_external_records(
            pd.read_csv(path, low_memory=False), "observation"
        ))
    forecasts: list[pd.DataFrame] = []
    for path in forecast_paths:
        forecasts.append(validate_external_records(
            pd.read_csv(path, low_memory=False), "forecast"
        ))

    result = target.copy()
    attached: list[dict[str, Any]] = []
    for frame in observations:
        for (dataset_id, source_id, variable, unit), group in frame.groupby(
            ["dataset_id", "source_id", "variable", "unit"], dropna=False
        ):
            # Inputs must already carry an evidence-backed canonical entity_id.
            if group["entity_id"].isna().any() or group["entity_id"].eq("").any():
                raise DailyExternalPanelError("Observation records contain empty entity_id.")
            if group.duplicated(["entity_id", "available_at"]).any():
                raise DailyExternalPanelError(
                    f"Duplicate entity/available_at for {dataset_id}/{variable}; aggregate explicitly first."
                )
            prefix = f"{source_id}__{variable}"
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
                result = result.merge(feature, on=[target_entity_column, target_date_column, "forecast_origin"],
                                      how="left", validate="one_to_one")
            else:
                result[prefix] = pd.NA
            attached.append({"dataset_id": dataset_id, "source_id": source_id,
                             "variable": variable, "unit": unit, "kind": "observation"})

    for frame in forecasts:
        for (dataset_id, source_id, variable, unit), group in frame.groupby(
            ["dataset_id", "source_id", "variable", "unit"], dropna=False
        ):
            prefix = f"{source_id}__forecast__{variable}"
            forecast_rows = group.copy()
            # Forecast valid_time is the timestamp for the target day; compare
            # calendar dates in UTC only after the source's daily convention is fixed.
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
            selected = selected.sort_values(
                ["forecast_origin", "forecast_issue_at", "ensemble_member"]
            )
            # Preserve ensemble dimension in the output instead of selecting a lucky member.
            selected[prefix] = selected["value"]
            member_rows = selected.groupby(
                [target_entity_column, target_date_column, "forecast_origin"], as_index=False
            ).agg(
                **{prefix: (prefix, "mean"),
                   f"{prefix}__ensemble_members": ("ensemble_member", "nunique"),
                   f"{prefix}__issue_at": ("forecast_issue_at", "max"),
                   f"{prefix}__available_at": ("available_at", "max")}
            )
            result = result.merge(
                member_rows, on=[target_entity_column, target_date_column, "forecast_origin"],
                how="left", validate="one_to_one"
            )
            attached.append({"dataset_id": dataset_id, "source_id": source_id,
                             "variable": variable, "unit": unit, "kind": "forecast",
                             "ensemble_aggregation": "mean_of_members_available_at_origin"})

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    report = {
        "status": "CANDIDATE_PANEL_NOT_GOLD",
        "rows": int(len(result)),
        "target": str(target_file),
        "target_sha256": sha256_file(target_file),
        "observations": [str(Path(p)) for p in observation_paths],
        "forecasts": [str(Path(p)) for p in forecast_paths],
        "attached_sources": attached,
        "entity_key": target_entity_column,
        "date_key": target_date_column,
        "causal_policy": "observation available_at and observed_at <= forecast_origin; forecasts issue_at and available_at <= forecast_origin and valid_time = target_date",
        "gold_authorized": False,
        "training_authorized": False,
        "output": str(output),
        "output_sha256": sha256_file(output),
    }
    output.with_suffix(output.suffix + ".manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report
