"""Build a strict long-format 15-minute COES generation-meter target dataset.

The script deliberately fails closed until the point crosswalk and unit semantics
are explicitly approved. It never treats the API's year parameter as a row date.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
SLOTS = [f"H{i}" for i in range(1, 97)]
ACTIVE_LABELS = {"POTENCIA ACTIVA GEN"}
SENTINEL_DATES = {"0001-01-01", "0001-01-01T00:00:00"}


def _get(row: dict[str, Any], field: str) -> Any:
    return next((v for k, v in row.items() if str(k).casefold() == field.casefold()), None)


def _parse_rows(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        folded = {str(k).casefold(): k for k in payload}
        for key in ("data", "value", "d"):
            if key in folded:
                payload = payload[folded[key]]
                break
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected a JSON array")
    return [r for r in payload if isinstance(r, dict) and "$ref" not in r]


def load_approved_crosswalk(path: Path, require_verified_unit: bool) -> dict[str, dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Approved COES point crosswalk not found: {path}")
    frame = pd.read_csv(path, dtype=str).fillna("")
    required = {"ptomedicodi", "entity_id", "plant_name", "technology", "approval_status", "measurement_boundary"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Crosswalk missing columns: {sorted(required - set(frame.columns))}")
    if require_verified_unit and "unit_status" not in frame.columns:
        raise ValueError("Crosswalk must include unit_status before MW target admission.")
    approved = frame.loc[frame["approval_status"].str.upper().eq("APPROVED")].copy()
    if require_verified_unit:
        approved = approved.loc[approved["unit_status"].str.upper().eq("VERIFIED")]
    approved = approved.loc[approved["technology"].str.casefold().str.contains("hydro")]
    approved = approved.loc[approved["measurement_boundary"].str.strip().ne("")]
    if approved.empty:
        raise ValueError(
            "No approved hydro point mappings with verified units and non-empty measurement boundaries."
        )
    if approved["ptomedicodi"].duplicated().any():
        raise ValueError("Crosswalk has duplicate approved point codes.")
    return {r["ptomedicodi"]: r.to_dict() for _, r in approved.iterrows()}


def _slot_timestamp(medifecha: pd.Timestamp, slot_index: int) -> pd.Timestamp:
    # COES H1 is 00:15 and H96 is 00:00 on the following day.
    local_date = medifecha.tz_convert("America/Lima").normalize()
    return local_date + pd.Timedelta(minutes=15 * (slot_index + 1))


def build_target(
    raw_paths: list[Path],
    crosswalk_path: Path,
    unit_status: str,
    availability_field: str | None = None,
    availability_semantics_status: str = "UNVERIFIED",
) -> tuple[pd.DataFrame, dict]:
    if unit_status != "VERIFIED":
        raise ValueError("MW unit is not verified. Refusing to label source-native values as MW.")
    if not availability_field or availability_semantics_status != "VERIFIED":
        raise ValueError(
            "Target publication time is not scientifically verified. Configure an official "
            "availability source field only after documenting its semantics; do not infer it "
            "from Medifecha, interval_end or local retrieval time."
        )
    crosswalk = load_approved_crosswalk(crosswalk_path, require_verified_unit=True)
    records: list[dict[str, Any]] = []
    source_audit = []
    for path in sorted(raw_paths):
        raw = path.read_bytes()
        rows = _parse_rows(path)
        source_audit.append({
            "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
            "sha256": hashlib.sha256(raw).hexdigest().upper(),
            "bytes": len(raw),
            "records": len(rows),
        })
        for row_index, row in enumerate(rows):
            label = str(_get(row, "Tipoinfocodidesc") or "").strip().upper()
            if label not in ACTIVE_LABELS:
                continue
            point = str(_get(row, "Ptomedicodi") or "").strip()
            mapping = crosswalk.get(point)
            if mapping is None:
                continue
            raw_date = _get(row, "Medifecha")
            if raw_date is None or str(raw_date).strip()[:10] in SENTINEL_DATES:
                raise ValueError(f"{path} row {row_index}: missing/sentinel Medifecha; no time-series date.")
            timestamp = pd.Timestamp(raw_date)
            if timestamp.tzinfo is None:
                timestamp = timestamp.tz_localize("America/Lima")
            else:
                timestamp = timestamp.tz_convert("America/Lima")
            raw_available = _get(row, availability_field)
            if raw_available is None or str(raw_available).strip()[:10] in SENTINEL_DATES:
                raise ValueError(
                    f"{path} row {row_index}: missing/sentinel {availability_field}; "
                    "cannot set target_available_at."
                )
            target_available_at = pd.Timestamp(raw_available)
            if target_available_at.tzinfo is None:
                target_available_at = target_available_at.tz_localize("America/Lima")
            else:
                target_available_at = target_available_at.tz_convert("America/Lima")
            for index, slot in enumerate(SLOTS):
                raw_value = _get(row, slot)
                if raw_value is None or str(raw_value).strip() == "":
                    value = math.nan
                else:
                    try:
                        value = float(str(raw_value).replace(",", "."))
                    except ValueError as exc:
                        raise ValueError(f"{path} row {row_index} {slot}: non-numeric value") from exc
                    if not math.isfinite(value):
                        value = math.nan
                interval_end = _slot_timestamp(timestamp, index)
                interval_start = interval_end - pd.Timedelta(minutes=15)
                if target_available_at < interval_end:
                    raise ValueError(
                        f"{path} row {row_index}: {availability_field} precedes interval end; "
                        "it cannot prove target publication availability."
                    )
                records.append({
                    "entity_id": mapping["entity_id"],
                    "plant_name": mapping["plant_name"],
                    "ptomedicodi": point,
                    "measurement_boundary": mapping["measurement_boundary"],
                    "interval_start": interval_start,
                    "interval_end": interval_end,
                    "forecast_origin": interval_start - pd.Timedelta(1, unit="ns"),
                    "observed_at": interval_end,
                    "target_available_at": target_available_at,
                    "active_power_mw_15min": value,
                    "measurement_type": label,
                    "source_file": path.name,
                })
    if not records:
        raise ValueError("No target rows: check COES raw files, active-power labels and approved crosswalk.")
    frame = pd.DataFrame(records).sort_values(["entity_id", "observed_at"]).reset_index(drop=True)
    if frame.duplicated(["entity_id", "observed_at"]).any():
        raise ValueError("Duplicate entity/interval target observations; refusing implicit aggregation.")
    manifest = {
        "dataset_id": "COES_HYDRO_ACTIVE_POWER_15MIN",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "target": "active_power_mw_15min",
        "unit": "MW",
        "unit_status": "VERIFIED_BY_CONFIG_AND_APPROVED_CROSSWALK",
        "interval_minutes": 15,
        "timestamp_semantics": "interval_end",
        "forecast_origin_semantics": "interval_start_minus_1ns",
        "target_availability": {
            "source_field": availability_field,
            "semantics_status": availability_semantics_status,
            "rule": "source-published value must be at or after the target interval end",
        },
        "temporal_columns": {
            "interval_start": "inclusive start of 15-minute target interval",
            "interval_end": "exclusive end of 15-minute target interval",
            "forecast_origin": "strict information cutoff immediately before interval_start; covariates must be available_at <= this timestamp",
            "target_available_at": "source publication timestamp for the target label; never inferred from interval timestamps",
            "observed_at": "backward-compatible alias of interval_end",
        },
        "row_count": len(frame),
        "entity_count": int(frame["entity_id"].nunique()),
        "point_codes": sorted(frame["ptomedicodi"].astype(str).unique().tolist()),
        "measurement_boundaries": sorted(
            frame["measurement_boundary"].astype(str).unique().tolist()
        ),
        "date_min": str(frame["observed_at"].min()),
        "date_max": str(frame["observed_at"].max()),
        "sources": source_audit,
        "target_dataset_status": "BUILT_WITH_SOURCE_GATED_TARGET",
        "training_authorized": False,
        "training_authorization_reason": "Target dataset construction does not approve station crosswalks, covariate vintages or the complete scientific gates.",
        "limitations": [
            "Only approved hydro point mappings are admitted.",
            "Source records must carry a valid Medifecha; the fechaInicio request parameter is not substituted for row dates.",
            "The unit must be verified in the approved crosswalk before values are labelled MW.",
        ],
    }
    return frame, manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/experiment_15min_multisource.yaml")
    parser.add_argument("--unit-status", default="UNVERIFIED", choices=("UNVERIFIED", "VERIFIED"))
    args = parser.parse_args()
    config = yaml.safe_load((ROOT / args.config).read_text(encoding="utf-8"))
    paths = [p for pattern in config["data"]["coes_meter_glob"].split(";")
             for p in ROOT.glob(pattern)]
    availability = config.get("target", {}).get("availability", {})
    try:
        frame, manifest = build_target(
            paths,
            ROOT / config["data"]["point_crosswalk"],
            args.unit_status,
            availability_field=availability.get("source_field"),
            availability_semantics_status=availability.get("semantics_status", "UNVERIFIED"),
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}, indent=2))
        return 2
    output = ROOT / "data" / "interim" / "coes_hydro_15min"
    output.mkdir(parents=True, exist_ok=True)
    dataset_path = output / "coes_hydro_active_power_15min.csv"
    frame.to_csv(dataset_path, index=False)
    manifest["dataset_sha256"] = hashlib.sha256(dataset_path.read_bytes()).hexdigest().upper()
    manifest["dataset_path"] = str(dataset_path.relative_to(ROOT))
    (output / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
