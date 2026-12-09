"""Expand verified unit-day Gold facts into horizon-specific forecast-origin rows.

Gold remains one target fact per generating unit and operating day. This
long-form view creates one row per unit × target date × forecast origin ×
horizon so time-varying covariates can be joined without overwriting vintages.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


REQUIRED = {
    "date", "company_id", "plant_id", "unit_id", "canonical_unit_id",
    "canonical_plant_id", "generation_energy_mwh", "energy_unit",
    "quality_flag", "target_source", "available_at", "observed_at",
    "source_file", "source_sha256", "measurement_boundary",
    "identity_crosswalk_ref",
}


class ForecastOriginTargetError(ValueError):
    """Daily Gold cannot be safely expanded into forecast-origin rows."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _valid_cache(manifest_path: Path, output_path: Path, inputs: dict, parameters: dict) -> dict | None:
    if not manifest_path.is_file() or not output_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("inputs") != inputs or manifest.get("parameters") != parameters:
            return None
        if (
            output_path.stat().st_size != manifest.get("output_bytes")
            or sha256_file(output_path) != manifest.get("output_sha256")
        ):
            return None
        if manifest.get("status") != "BUILT":
            return None
        return manifest
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def build_forecast_origin_targets(
    gold_path: str | Path,
    output_path: str | Path,
    *,
    horizons: tuple[int, ...] = (1, 3, 7, 14),
    timezone: str = "America/Lima",
    force: bool = False,
) -> dict[str, Any]:
    source = Path(gold_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    if not source.is_file():
        raise FileNotFoundError(f"Verified daily Gold not found: {source}")
    if not horizons or any(value not in {1, 3, 7, 14} for value in horizons):
        raise ForecastOriginTargetError("Horizon set must contain values from {1, 3, 7, 14}.")
    if len(set(horizons)) != len(horizons):
        raise ForecastOriginTargetError("Duplicate horizons are not allowed.")

    inputs = {
        "daily_gold": _fingerprint(source),
        "builder_implementation": _fingerprint(Path(__file__).resolve()),
    }
    parameters = {"horizons_days": sorted(horizons), "timezone": timezone}
    if not force:
        cached = _valid_cache(manifest_path, output, inputs, parameters)
        if cached is not None:
            return {**cached, "execution_status": "REUSED_VALID_CACHE"}

    frame = pd.read_csv(source, low_memory=False, dtype={
        "company_id": "string", "plant_id": "string", "unit_id": "string",
        "canonical_unit_id": "string", "canonical_plant_id": "string",
    })
    missing = sorted(REQUIRED - set(frame.columns))
    if missing:
        raise ForecastOriginTargetError(
            f"Daily Gold is not ready for forecast-origin expansion; missing columns: {missing}. "
            "Do not infer canonical unit/plant IDs from labels."
        )
    if frame.empty:
        raise ForecastOriginTargetError("Daily Gold is empty.")
    if not frame["quality_flag"].astype(str).str.upper().eq("VERIFIED").all():
        raise ForecastOriginTargetError("Daily Gold includes non-VERIFIED target rows.")
    if not frame["target_source"].astype(str).eq("COES_OFFICIAL_DAILY_ENERGY").all():
        raise ForecastOriginTargetError("Target source must be COES_OFFICIAL_DAILY_ENERGY.")
    if not frame["energy_unit"].astype(str).str.upper().eq("MWH/DAY").all():
        raise ForecastOriginTargetError("Target unit must be MWh/day.")
    for column in ("canonical_unit_id", "canonical_plant_id"):
        frame[column] = frame[column].astype("string").str.strip()
        if frame[column].isna().any() or frame[column].eq("").any():
            raise ForecastOriginTargetError(f"{column} is required; identity cannot be guessed.")
    for column in ("company_id", "plant_id", "unit_id", "source_file",
                   "source_sha256", "measurement_boundary", "identity_crosswalk_ref"):
        if frame[column].isna().any() or frame[column].astype(str).str.strip().eq("").any():
            raise ForecastOriginTargetError(f"Required Gold provenance field {column} is empty.")

    frame["date"] = pd.to_datetime(frame["date"], errors="raise").dt.date
    frame["generation_energy_mwh"] = pd.to_numeric(
        frame["generation_energy_mwh"], errors="coerce"
    )
    if frame["generation_energy_mwh"].isna().any() or (frame["generation_energy_mwh"] < 0).any():
        raise ForecastOriginTargetError("Daily Gold target contains null or negative energy.")
    frame["available_at"] = pd.to_datetime(frame["available_at"], utc=True, errors="raise")
    frame["observed_at"] = pd.to_datetime(frame["observed_at"], utc=True, errors="raise")
    if frame.duplicated(["canonical_unit_id", "date"]).any():
        raise ForecastOriginTargetError("Daily Gold must be unique by canonical_unit_id × date.")

    # A basin link may be absent for some units. Such rows remain in the
    # forecast-origin target view and receive no basin covariate later.
    if "basin_id" not in frame.columns:
        frame["basin_id"] = pd.NA

    rows: list[dict[str, Any]] = []
    skipped_no_future_target = 0
    skipped_label_already_available = 0
    for unit_id, unit_frame in frame.groupby("canonical_unit_id", sort=False):
        ordered = unit_frame.sort_values("date").reset_index(drop=True)
        by_date = {row["date"]: row for row in ordered.to_dict("records")}
        for origin_row in ordered.to_dict("records"):
            origin_day: date = origin_row["date"]
            local_end = (
                pd.Timestamp(origin_day).tz_localize(timezone)
                + pd.Timedelta(days=1)
                - pd.Timedelta(nanoseconds=1)
            )
            forecast_origin = local_end.tz_convert("UTC")
            for horizon in sorted(horizons):
                target_day = origin_day + timedelta(days=int(horizon))
                target_row = by_date.get(target_day)
                if target_row is None:
                    skipped_no_future_target += 1
                    continue
                # A future label published by the origin is not a genuine
                # forecasting example. Drop it rather than allow label leakage.
                if target_row["available_at"] <= forecast_origin:
                    skipped_label_already_available += 1
                    continue
                record = {
                    "canonical_unit_id": str(unit_id),
                    "canonical_plant_id": str(target_row["canonical_plant_id"]),
                    "basin_id": target_row.get("basin_id"),
                    "company_id": str(target_row["company_id"]),
                    "plant_id": str(target_row["plant_id"]),
                    "unit_id": str(target_row["unit_id"]),
                    "origin_date": origin_day.isoformat(),
                    "target_date": target_day.isoformat(),
                    "forecast_origin": forecast_origin.isoformat(),
                    "horizon_days": int(horizon),
                    "generation_energy_mwh": float(target_row["generation_energy_mwh"]),
                    "energy_unit": "MWh/day",
                    "quality_flag": target_row["quality_flag"],
                    "target_source": target_row["target_source"],
                    "target_observed_at": target_row["observed_at"].isoformat(),
                    "target_available_at": target_row["available_at"].isoformat(),
                    "target_source_file": target_row["source_file"],
                    "target_source_sha256": target_row["source_sha256"],
                    "measurement_boundary": target_row["measurement_boundary"],
                    "identity_crosswalk_ref": target_row["identity_crosswalk_ref"],
                    "origin_static_attributes_json": origin_row.get("static_attributes_json", "{}"),
                }
                rows.append(record)

    result = pd.DataFrame(rows)
    if result.empty:
        raise ForecastOriginTargetError(
            "No forecast-origin examples were created; verify daily history, horizons, and target availability."
        )
    key = ["canonical_unit_id", "target_date", "forecast_origin", "horizon_days"]
    if result.duplicated(key).any():
        raise ForecastOriginTargetError("Expanded forecast-origin target contains duplicate keys.")
    if (pd.to_datetime(result["target_available_at"], utc=True)
            <= pd.to_datetime(result["forecast_origin"], utc=True)).any():
        raise ForecastOriginTargetError("Expanded target contains a label available at/before its origin.")

    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    report = {
        "dataset_id": "P02_COES_DAILY_FORECAST_ORIGIN_TARGETS",
        "status": "BUILT",
        "rows": int(len(result)),
        "unit_count": int(result["canonical_unit_id"].nunique()),
        "horizon_counts": {
            str(key): int(value)
            for key, value in result["horizon_days"].value_counts().sort_index().items()
        },
        "skipped_no_future_target": int(skipped_no_future_target),
        "skipped_label_already_available": int(skipped_label_already_available),
        "inputs": inputs,
        "parameters": parameters,
        "output": str(output),
        "output_bytes": output.stat().st_size,
        "output_sha256": sha256_file(output),
        "training_authorized": False,
        "gold_authorized": False,
    }
    manifest_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return {**report, "execution_status": "BUILT"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", default="data/processed/coes_gold_daily/gold_daily_generation.csv")
    parser.add_argument("--output", default="data/interim/multisource/daily_forecast_origin_targets.csv")
    parser.add_argument("--horizons", default="1,3,7,14")
    parser.add_argument("--timezone", default="America/Lima")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    horizons = tuple(int(item.strip()) for item in args.horizons.split(",") if item.strip())
    result = build_forecast_origin_targets(
        args.gold, args.output, horizons=horizons, timezone=args.timezone, force=args.force
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
