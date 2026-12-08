"""Validate physical evidence before promoting institutional crosswalk links."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_STATUS = {"CANDIDATE", "HOLD", "VALIDATED", "REJECTED"}
HYDRO_METHODS = {
    "official_basin_membership",
    "river_network_connectivity",
    "reservoir_intake_document",
    "engineering_document",
}
IDENTIFIER_METHODS = {
    "exact_official_identifier",
    "official_register_identifier",
    "documented_parent_unit_mapping",
    "engineering_document",
}
STATION_RELATIONSHIPS = {
    "ana_station_to_plant",
    "senamhi_station_to_plant",
    "ana_station_to_basin",
    "senamhi_station_to_basin",
    "basin_to_plant",
}
COES_RELATIONSHIPS = {"coes_point_to_generator_unit", "generator_unit_to_plant", "coes_point_to_plant"}
ASSET_RELATIONSHIPS = {"minem_plant_to_canonical", "osinergmin_plant_to_canonical"}
ALL_RELATIONSHIPS = STATION_RELATIONSHIPS | COES_RELATIONSHIPS | ASSET_RELATIONSHIPS


def _valid_coordinate(value: str, minimum: float, maximum: float) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return minimum <= number <= maximum


def validate_rows(rows: list[dict[str, str]]) -> dict[str, Any]:
    errors = []
    validated = 0
    for index, row in enumerate(rows, start=2):
        status = (row.get("status") or "HOLD").strip().upper()
        relation = (row.get("relationship") or "").strip().lower()
        method = (row.get("method") or "").strip().lower()
        if status not in ALLOWED_STATUS:
            errors.append({"row": index, "error": f"invalid_status:{status}"})
            continue
        if status != "VALIDATED":
            continue

        required = [
            "source_system", "source_entity_id", "relationship",
            "evidence_reference", "method", "reviewer", "reviewed_at",
        ]
        if relation not in {"ana_station_to_basin", "senamhi_station_to_basin", "coes_point_to_generator_unit"}:
            required.append("canonical_plant_id")
        if relation in {"generator_unit_to_plant", "coes_point_to_plant"}:
            required.append("generator_unit_id")
        missing = [name for name in required if not (row.get(name) or "").strip()]
        if relation not in ALL_RELATIONSHIPS:
            errors.append({"row": index, "error": f"unsupported_relationship:{relation or '<empty>'}"})
            continue
        if missing:
            errors.append({"row": index, "error": "missing_validated_evidence:" + ",".join(missing)})
            continue

        if relation in STATION_RELATIONSHIPS:
            required_station = ("basin_id", "hydrographic_evidence_reference")
            missing_station = [
                name for name in required_station if not (row.get(name) or "").strip()
            ]
            if missing_station:
                errors.append({
                    "row": index,
                    "error": "station_link_lacks_basin_evidence:" + ",".join(missing_station),
                })
                continue
            if method not in HYDRO_METHODS:
                errors.append({
                    "row": index,
                    "error": "station_link_method_not_hydrographic_or_documentary",
                })
                continue
            if relation not in {"basin_to_plant"}:
                coordinates = (
                    ("source_latitude", -90.0, 90.0),
                    ("source_longitude", -180.0, 180.0),
                )
                bad = [
                    name for name, low, high in coordinates
                    if not _valid_coordinate(row.get(name, ""), low, high)
                ]
                if bad:
                    errors.append({
                        "row": index,
                        "error": "station_link_missing_or_invalid_source_coordinates:" + ",".join(bad),
                    })
                    continue
            if relation in {"ana_station_to_plant", "senamhi_station_to_plant"}:
                plant_coords = (
                    ("plant_latitude", -90.0, 90.0),
                    ("plant_longitude", -180.0, 180.0),
                )
                bad = [
                    name for name, low, high in plant_coords
                    if not _valid_coordinate(row.get(name, ""), low, high)
                ]
                if bad:
                    errors.append({
                        "row": index,
                        "error": "station_link_missing_or_invalid_plant_coordinates:" + ",".join(bad),
                    })
                    continue

        if relation in COES_RELATIONSHIPS:
            if relation in {"coes_point_to_generator_unit", "coes_point_to_plant", "generator_unit_to_plant"}:
                if not (row.get("generator_unit_id") or "").strip():
                    errors.append({"row": index, "error": "coes_link_missing_generator_unit_id"})
                    continue
            if method not in IDENTIFIER_METHODS:
                errors.append({"row": index, "error": "coes_link_requires_documented_identifier_method"})
                continue

        if relation in ASSET_RELATIONSHIPS and method not in IDENTIFIER_METHODS:
            errors.append({"row": index, "error": "plant_asset_link_requires_official_identifier_evidence"})
            continue

        if method == "nearest_distance":
            errors.append({"row": index, "error": "nearest_distance_is_not_validation_evidence"})
            continue
        try:
            distance = (row.get("distance_m") or "").strip()
            if distance and float(distance) < 0:
                raise ValueError
        except ValueError:
            errors.append({"row": index, "error": "invalid_distance_m"})
            continue
        validated += 1

    return {
        "crosswalk_status": "VALIDATED" if rows and not errors and validated == len(rows) else "HOLD",
        "rows": len(rows),
        "validated_links": validated,
        "errors": errors,
        "nearest_distance_only_links_promoted": False,
        "relationship_types_supported": sorted(
            STATION_RELATIONSHIPS | COES_RELATIONSHIPS | ASSET_RELATIONSHIPS
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="data/interim/institutional_crosswalk/institutional_crosswalk.csv")
    parser.add_argument("--output", default="outputs/institutional_crosswalk_audit.json")
    args = parser.parse_args(argv)
    source_path = ROOT / args.input
    rows = []
    if source_path.is_file():
        with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    report = validate_rows(rows)
    report["input"] = args.input
    report["crosswalk_file_present"] = source_path.is_file()
    destination = ROOT / args.output
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["crosswalk_status"] == "VALIDATED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
