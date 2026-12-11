"""Build a station-observation acquisition queue from ANA/SENAMHI spatial candidates.

This produces review requests, not station observations. No source unit, variable,
active period, basin-to-plant relationship or licence is inferred from geometry.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _variable_candidate(row: dict[str, str]) -> tuple[str, str, str]:
    source = row.get("source_system", "")
    station_type = str(row.get("source_station_type") or "").strip().upper()
    subtype = str(row.get("source_station_subtype") or "").strip().upper()
    if source == "ANA":
        if subtype in {"LIMNIMETRICA", "LIMNIGRAFICA"}:
            return "water_level", "UNRESOLVED", "VERIFY_VERTICAL_DATUM_AND_NATIVE_UNIT"
        if subtype in {"PLUVIOMETRICA", "PLUVIOGRAFICA"}:
            return "precipitation", "UNRESOLVED", "VERIFY_NATIVE_UNIT_ACCUMULATION_PERIOD_AND_TRACE_CODES"
        if station_type == "HIDROMETRICA":
            return "streamflow_or_stage", "UNRESOLVED", "VERIFY_AFORO_OR_LIMNIMETRY_PARAMETER"
        if station_type == "CLIMATICA":
            return "climatic_variables", "UNRESOLVED", "VERIFY_NATIVE_VARIABLES_IN_STATION_METADATA"
        return "UNRESOLVED", "UNRESOLVED", "REVIEW_ANA_STATION_TYPE_AND_SUBTYPE"
    return (
        "UNRESOLVED_FROM_WFS_INVENTORY",
        "UNRESOLVED",
        "REVIEW_SENAMHI_LAYER_SCHEMA_STATION_TYPE_AND_AVAILABLE_VARIABLES",
    )


def _station_activity(status: str) -> str:
    normalized = str(status or "").strip().casefold()
    if any(token in normalized for token in ("cerrado", "inactivo", "fuera de servicio", "suspendido")):
        return "HOLD_STATION_CLOSED_OR_INACTIVE"
    if any(token in normalized for token in ("activo", "activa", "operativo", "operativa", "funcionando", "vigente")):
        return "ACTIVE_STATUS_CANDIDATE_VERIFY_PERIOD"
    return "HOLD_STATION_STATUS_UNRESOLVED"


def build_queue(
    *,
    ana_candidates: Path,
    senamhi_candidates: Path,
    output_dir: Path,
    period_start: str = "2018-01-01",
    period_end: str = "2026-11-30",
) -> dict[str, Any]:
    import pandas as pd

    start = pd.Timestamp(period_start).date().isoformat()
    end = pd.Timestamp(period_end).date().isoformat()
    if end < start:
        raise ValueError("period_end precedes period_start.")

    items: list[dict[str, Any]] = []
    source_counts: Counter[str] = Counter()
    spatial_counts: Counter[str] = Counter()
    readiness_counts: Counter[str] = Counter()

    for source, path in (("ANA", ana_candidates), ("SENAMHI", senamhi_candidates)):
        if not path.is_file():
            raise FileNotFoundError(path)
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if not rows:
            raise ValueError(f"{source} station-to-basin spatial candidate file is empty.")
        for row in rows:
            status = str(row.get("spatial_match_status") or "")
            activity = _station_activity(row.get("station_status_source", ""))
            variable, unit, review = _variable_candidate(row)
            unique_basin = status == "UNIQUE_INTERIOR_CONTAINMENT_CANDIDATE"
            request_readiness = (
                "HOLD_STATION_STATUS_REVIEW"
                if activity != "ACTIVE_STATUS_CANDIDATE_VERIFY_PERIOD"
                else "HOLD_BASIN_CANDIDATE_REQUIRES_HYDROLOGICAL_REVIEW"
                if not unique_basin
                else "HOLD_SOURCE_METADATA_AND_PERIOD_REVIEW"
            )
            record = {
                "source_system": source,
                "station_id_candidate": row.get("station_id", ""),
                "station_name_candidate": row.get("station_name", ""),
                "candidate_basin_id": row.get("candidate_basin_id", ""),
                "candidate_basin_name": row.get("candidate_basin_name", ""),
                "spatial_match_status": status,
                "crosswalk_status": "CANDIDATE_NOT_VALIDATED",
                "station_activity_review": activity,
                "station_type": row.get("source_station_type", ""),
                "station_subtype": row.get("source_station_subtype", ""),
                "station_source_status": row.get("station_status_source", ""),
                "source_layer": row.get("source_layer", ""),
                "source_feature_id": row.get("source_feature_id", ""),
                "latitude_wgs84": row.get("latitude_wgs84", ""),
                "longitude_wgs84": row.get("longitude_wgs84", ""),
                "variable_candidate": variable,
                "unit_candidate": unit,
                "frequency_candidate": "VERIFY_DAILY_OR_NATIVE",
                "request_period_start": start,
                "request_period_end": end,
                "request_readiness": request_readiness,
                "required_review": (
                    f"{review}; VERIFY_EXACT_STATION_CODE; VERIFY_AVAILABILITY_PERIOD; "
                    "VERIFY_LICENSE_AND_REUSE; VERIFY_EVENT_TIME_AND_AVAILABLE_AT; "
                    "NO_PLANT_LINK_CREATED"
                ),
                "source_inventory_row": row.get("source_id", ""),
                "source_properties_json": row.get("source_properties_json", ""),
            }
            items.append(record)
            source_counts[source] += 1
            spatial_counts[f"{source}:{status}"] += 1
            readiness_counts[request_readiness] += 1

    items.sort(key=lambda item: (
        item["request_readiness"],
        item["source_system"],
        item["candidate_basin_id"],
        item["station_id_candidate"],
    ))
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "station_observation_acquisition_queue.csv"
    fieldnames = list(items[0])
    with output_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(items)

    report = {
        "schema_version": "1.0.0",
        "status": "BUILT_SOURCE_REQUEST_QUEUE_NOT_OBSERVATIONS",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "requested_period": {"start": start, "end": end},
        "queue_csv": str(output_path),
        "total_station_requests": len(items),
        "source_counts": dict(source_counts),
        "spatial_match_counts": dict(spatial_counts),
        "readiness_counts": dict(readiness_counts),
        "ready_for_download_count": 0,
        "validated_station_to_basin_links": 0,
        "validated_station_to_plant_links": 0,
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "Point-in-polygon remains a spatial candidate; it is not a station-basin crosswalk approval.",
            "ANA station type/subtype suggests possible variables but each native parameter and unit must be checked.",
            "SENAMHI WFS station geometry inventory does not prove which data variables or units the station publishes.",
            "Station operational status and historical active period must be verified independently.",
            "No output record represents a downloaded observation or an approved model feature.",
        ],
    }
    report_path = output_dir / "station_observation_acquisition_queue.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ana",
        type=Path,
        default=ROOT / "outputs/p02_local_data_pipeline/station_basin_candidates/ana_station_basin_spatial_candidates.csv",
    )
    parser.add_argument(
        "--senamhi",
        type=Path,
        default=ROOT / "outputs/p02_local_data_pipeline/station_basin_candidates/senamhi_station_basin_spatial_candidates.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs/p02_local_data_pipeline/station_observation_requests",
    )
    parser.add_argument("--period-start", default="2018-01-01")
    parser.add_argument("--period-end", default="2026-11-30")
    args = parser.parse_args(argv)
    try:
        result = build_queue(
            ana_candidates=args.ana,
            senamhi_candidates=args.senamhi,
            output_dir=args.output_dir,
            period_start=args.period_start,
            period_end=args.period_end,
        )
    except Exception as exc:
        print(json.dumps({
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
