"""Attach multirate covariates to a 15-minute target without temporal leakage.

Target rows use interval_start, interval_end and forecast_origin. Covariates
must carry event_time (when the phenomenon was observed) and available_at
(when the value became usable by the forecasting system). Selection is based
on available_at <= forecast_origin; event_time is retained for audit.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def attach_covariates(target: pd.DataFrame, covariates: dict[str, pd.DataFrame],
                      max_age: dict[str, str]) -> pd.DataFrame:
    required_target = {"entity_id", "observed_at"}
    if not required_target.issubset(target.columns):
        raise ValueError(f"Target missing columns: {sorted(required_target - set(target.columns))}")
    result = target.copy()
    result["observed_at"] = pd.to_datetime(result["observed_at"], utc=True, errors="raise")
    # COES target timestamp is the interval end; prediction is issued at interval start.
    if "interval_end" not in result:
        result["interval_end"] = result["observed_at"]
    else:
        result["interval_end"] = pd.to_datetime(result["interval_end"], utc=True, errors="raise")
    if "interval_start" not in result:
        result["interval_start"] = result["interval_end"] - pd.Timedelta(minutes=15)
    else:
        result["interval_start"] = pd.to_datetime(result["interval_start"], utc=True, errors="raise")
    if "forecast_origin" not in result:
        result["forecast_origin"] = result["interval_start"] - pd.Timedelta(1, unit="ns")
    else:
        result["forecast_origin"] = pd.to_datetime(result["forecast_origin"], utc=True, errors="raise")
    if (result["interval_start"] >= result["interval_end"]).any():
        raise ValueError("Target interval_start must precede interval_end.")
    expected_origin = result["interval_start"] - pd.Timedelta(1, unit="ns")
    if not result["forecast_origin"].eq(expected_origin).all():
        raise ValueError("forecast_origin must be strictly before interval_start (interval_start - 1 ns).")
    result = result.sort_values(["forecast_origin", "entity_id"]).reset_index(drop=True)

    for source_id, source in covariates.items():
        frame = source.copy()
        required = {"entity_id", "event_time", "available_at"}
        if not required.issubset(frame.columns):
            raise ValueError(f"{source_id}: missing {sorted(required - set(frame.columns))}")
        frame["event_time"] = pd.to_datetime(frame["event_time"], utc=True, errors="raise")
        frame["available_at"] = pd.to_datetime(frame["available_at"], utc=True, errors="raise")
        features = [c for c in frame.columns
                    if c not in required | {"source_id"}]
        if not features:
            raise ValueError(f"{source_id}: no covariate columns found")
        if any(not pd.api.types.is_numeric_dtype(frame[c]) for c in features):
            raise ValueError(f"{source_id}: covariate values must be numeric")
        if frame.duplicated(["entity_id", "available_at"]).any():
            raise ValueError(f"{source_id}: duplicate entity/available_at records")
        frame = frame.rename(columns={
            "event_time": f"{source_id}__event_time",
            "available_at": f"{source_id}__available_at",
        })
        left_parts = []
        for entity_id, left in result.groupby("entity_id", sort=False):
            right = frame.loc[frame["entity_id"].astype(str).eq(str(entity_id))].copy()
            if right.empty:
                left_parts.append(left)
                continue
            left = left.sort_values("forecast_origin")
            right = right.sort_values(f"{source_id}__available_at")
            joined = pd.merge_asof(
                left,
                right.drop(columns=["entity_id"]),
                left_on="forecast_origin",
                right_on=f"{source_id}__available_at",
                direction="backward",
                tolerance=pd.Timedelta(max_age[source_id]),
            )
            event_column = f"{source_id}__event_time"
            available_column = f"{source_id}__available_at"
            future_event = (
                joined[event_column].notna()
                & (joined[event_column] > joined["forecast_origin"])
            )
            if future_event.any():
                raise ValueError(
                    f"{source_id}: selected past-only source contains event_time after "
                    "forecast_origin; separate forecast vintages into known covariates."
                )
            event_age = joined["forecast_origin"] - joined[event_column]
            stale_event = event_age > pd.Timedelta(max_age[source_id])
            if stale_event.any():
                joined.loc[stale_event, features] = pd.NA
            # merge_asof enforces available_at <= forecast_origin. event_time is
            # independently checked above, so retrospective observations cannot
            # masquerade as future-known weather/hydrology.
            left_parts.append(joined)
        result = pd.concat(left_parts, ignore_index=True).sort_values(
            ["forecast_origin", "entity_id"]
        ).reset_index(drop=True)
        result = result.rename(columns={c: f"{source_id}__{c}" for c in features})
        result[f"{source_id}__availability_age_minutes"] = (
            result["forecast_origin"] - result[f"{source_id}__available_at"]
        ).dt.total_seconds() / 60.0
        result[f"{source_id}__observation_age_minutes"] = (
            result["forecast_origin"] - result[f"{source_id}__event_time"]
        ).dt.total_seconds() / 60.0
        # A late-arriving observation can have event_time before origin but
        # available_at after origin; merge_asof correctly excludes it.
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/multisource_feature_store.yaml")
    args = parser.parse_args()
    config = yaml.safe_load((ROOT / args.config).read_text(encoding="utf-8"))
    target_path = ROOT / config["target_dataset"]
    target = pd.read_csv(target_path)
    sources = {}
    ages = {}
    for item in config["covariate_files"]:
        path = ROOT / item["path"]
        if path.is_file():
            sources[item["source_id"]] = pd.read_csv(path)
            ages[item["source_id"]] = item["max_age"]
        elif item.get("required", False):
            raise FileNotFoundError(f"Required covariate file missing: {path}")
    if not sources:
        raise ValueError("No covariate CSVs found; refusing to build a falsely multisource dataset.")
    output = attach_covariates(target, sources, ages)
    destination = ROOT / config["output"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.to_csv(destination, index=False)
    report = {
        "status": "BUILT_WITH_EXPLICIT_MISSINGNESS",
        "rows": len(output),
        "target": config["target"],
        "covariate_sources_attached": list(sources),
        "null_fraction_by_feature": output.isna().mean().to_dict(),
        "temporal_contract": {
            "target_interval": "[interval_start, interval_end]",
            "forecast_origin": "strictly_before_interval_start (interval_start - 1 ns)",
            "covariate_selection": "event_time retained; available_at <= forecast_origin",
            "join": "backward_asof with source-specific maximum availability age",
        },
        "future_covariate_leakage": False,
        "output": str(destination.relative_to(ROOT)),
    }
    (destination.parent / "multisource_feature_manifest.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
