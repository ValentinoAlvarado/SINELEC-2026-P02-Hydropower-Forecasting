"""Validate exact COES meter-point to canonical generating-unit mappings.

The validator checks documentary identity coverage for every shortlisted Silver
series. A successful crosswalk is necessary but not sufficient for Gold: source
quantity, measurement boundary, historical availability and data-quality gates
remain independent requirements.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from hydropower_forecasting.data.institutional_crosswalk import IDENTIFIER_METHODS

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {"CANDIDATE", "HOLD", "VALIDATED", "REJECTED"}
CROSSWALK_COLUMNS = {
    "source_series_id",
    "source_series_label_candidate",
    "source_files",
    "source_column_positions",
    "source_column_mappings",
    "measurement_point_id",
    "measurement_point_name",
    "parameter_id",
    "parameter_label",
    "information_type_id",
    "information_type_label",
    "company_id",
    "company_name",
    "coes_central_name",
    "coes_central_element_id",
    "equipment_unit_id",
    "equipment_unit_name",
    "coes_unit_element_id",
    "canonical_plant_id",
    "canonical_unit_id",
    "relationship",
    "method",
    "evidence_reference",
    "crosswalk_id",
    "crosswalk_version",
    "measurement_boundary",
    "measurement_boundary_evidence_ref",
    "parameter_definition_evidence_ref",
    "unit_definition_evidence_ref",
    "valid_from",
    "valid_to",
    "reviewer",
    "reviewed_at",
    "status",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(f"Required CSV does not exist: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{path.name}: CSV has no header.")
        return list(reader.fieldnames), list(reader)


def _is_aware_timestamp(value: str) -> bool:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _validity_dates(
    row: dict[str, str],
    row_number: int,
    errors: list[dict[str, Any]],
) -> tuple[date, date] | None:
    try:
        start = date.fromisoformat(row["valid_from"])
        end = date.fromisoformat(row["valid_to"])
    except (TypeError, ValueError):
        errors.append({"row": row_number, "error": "invalid_validity_dates"})
        return None
    if end < start:
        errors.append({"row": row_number, "error": "valid_to_before_valid_from"})
        return None
    return start, end


def _positive_coes_id(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text.isdigit() or int(text) <= 0:
        raise ValueError(f"{field} must be a positive numeric COES identifier.")
    return str(int(text))


def _normalise_label(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _parse_source_column_mappings(value: Any, series_id: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid source_column_mappings JSON for {series_id}.") from exc
    if not isinstance(parsed, list) or not parsed:
        raise ValueError(
            f"source_column_mappings for {series_id} must be a non-empty JSON array."
        )
    mappings: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for index, item in enumerate(parsed):
        if not isinstance(item, dict):
            raise ValueError(f"Mapping {index} for {series_id} must be an object.")
        filename = str(item.get("source_file") or "").strip()
        header = str(item.get("source_header") or "").strip()
        try:
            position = int(item.get("source_column_position"))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Mapping {index} for {series_id} has an invalid source_column_position."
            ) from exc
        if not filename or not header or position < 2:
            raise ValueError(f"Mapping {index} for {series_id} is incomplete.")
        key = (filename, position)
        if key in seen:
            raise ValueError(
                f"Duplicate source-file/column-position mapping for {series_id}: {key}."
            )
        seen.add(key)
        mappings.append({
            "source_file": filename,
            "source_column_position": position,
            "source_header": header,
        })
    return sorted(
        mappings,
        key=lambda item: (item["source_file"], item["source_column_position"]),
    )


def _intervals_overlap(
    left: tuple[date, date],
    right: tuple[date, date],
) -> bool:
    return left[0] <= right[1] and right[0] <= left[1]


def _register_temporal_identity(
    registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]],
    key: str,
    identity: tuple[str, ...],
    validity: tuple[date, date],
    series_id: str,
    row_number: int,
    errors: list[dict[str, Any]],
    conflict_code: str,
) -> None:
    for previous_validity, previous_identity, previous_series in registry.get(key, []):
        if (
            previous_series != series_id
            and previous_identity != identity
            and _intervals_overlap(previous_validity, validity)
        ):
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": conflict_code,
                "identifier": key,
                "conflicting_source_series_id": previous_series,
            })
        elif (
            previous_series != series_id
            and previous_identity == identity
            and _intervals_overlap(previous_validity, validity)
            and conflict_code == "measurement_point_maps_to_conflicting_plant_unit_or_parameter"
        ):
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "measurement_point_reused_by_multiple_source_series_with_overlapping_validity",
                "identifier": key,
                "conflicting_source_series_id": previous_series,
            })
    registry.setdefault(key, []).append((validity, identity, series_id))


def validate_crosswalk(
    candidates_path: str | Path,
    crosswalk_path: str | Path,
    *,
    point_catalog_bridge_path: str | Path | None = None,
) -> dict[str, Any]:
    candidates_file = Path(candidates_path).expanduser().resolve()
    crosswalk_file = Path(crosswalk_path).expanduser().resolve()
    point_bridge_file = (
        Path(point_catalog_bridge_path).expanduser().resolve()
        if point_catalog_bridge_path is not None else None
    )
    candidate_headers, candidates = _read_csv(candidates_file)
    required_candidate = {"source_series_id", "source_series_label_candidate"}
    missing_candidate = sorted(required_candidate - set(candidate_headers))
    if missing_candidate:
        raise ValueError(f"Candidate prioritization file lacks columns: {missing_candidate}")

    crosswalk_headers, rows = _read_csv(crosswalk_file)
    missing_crosswalk = sorted(CROSSWALK_COLUMNS - set(crosswalk_headers))
    if missing_crosswalk:
        raise ValueError(f"COES meter crosswalk lacks columns: {missing_crosswalk}")

    point_bridge_by_series: dict[str, dict[str, str]] | None = None
    if point_bridge_file is not None:
        point_bridge_headers, point_bridge_rows = _read_csv(point_bridge_file)
        required_point_bridge = {
            "source_series_id",
            "candidate_central_element_id",
            "candidate_unit_element_id",
            "candidate_equicodi_from_unit_bridge",
            "unit_equicodi_candidate",
            "unit_ptomedicodi_candidate",
            "series_to_ptomedicodi_link_status",
        }
        absent_point_bridge = sorted(required_point_bridge - set(point_bridge_headers))
        if absent_point_bridge:
            raise ValueError(
                f"COES point-catalogue bridge lacks columns: {absent_point_bridge}"
            )
        point_bridge_ids = [
            str(item.get("source_series_id") or "").strip()
            for item in point_bridge_rows
        ]
        if any(not value for value in point_bridge_ids):
            raise ValueError("COES point-catalogue bridge contains empty source_series_id.")
        if len(point_bridge_ids) != len(set(point_bridge_ids)):
            raise ValueError(
                "COES point-catalogue bridge contains duplicate source_series_id values."
            )
        point_bridge_by_series = {
            str(item["source_series_id"]).strip(): item
            for item in point_bridge_rows
        }

    candidate_ids = [str(row["source_series_id"]).strip() for row in candidates]
    if any(not value for value in candidate_ids):
        raise ValueError("Candidate prioritization contains an empty source_series_id.")
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("Candidate prioritization contains duplicate source_series_id values.")
    candidate_set = set(candidate_ids)
    candidate_by_id = {
        str(row["source_series_id"]).strip(): row
        for row in candidates
    }
    candidate_labels = {
        series_id: str(row["source_series_label_candidate"]).strip()
        for series_id, row in candidate_by_id.items()
    }
    candidate_has_source_mappings = (
        "source_column_mappings" in candidate_headers
    )

    errors: list[dict[str, Any]] = []
    crosswalk_ids = [str(row["source_series_id"]).strip() for row in rows]
    if any(not value for value in crosswalk_ids):
        errors.append({"error": "empty_source_series_id_in_crosswalk"})
    duplicated = sorted({
        value for value in crosswalk_ids if value and crosswalk_ids.count(value) > 1
    })
    if duplicated:
        errors.append({
            "error": "duplicate_source_series_id_in_crosswalk",
            "source_series_ids": duplicated[:50],
        })
    unknown = sorted(set(crosswalk_ids) - candidate_set)
    missing = sorted(candidate_set - set(crosswalk_ids))
    if unknown:
        errors.append({
            "error": "crosswalk_contains_unknown_series",
            "source_series_ids": unknown[:50],
        })
    if missing:
        errors.append({
            "error": "crosswalk_missing_candidate_series",
            "source_series_ids": missing[:50],
        })

    point_registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]] = {}
    equipment_registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]] = {}
    coes_unit_registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]] = {}
    canonical_unit_registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]] = {}
    central_registry: dict[str, list[tuple[tuple[date, date], tuple[str, ...], str]]] = {}
    source_position_owner: dict[tuple[str, int], str] = {}
    validated = 0
    held = 0
    status_counts: dict[str, int] = {}
    source_mapping_matched = 0
    source_mapping_comparison_unavailable = 0
    point_catalog_bridge_matched = 0
    point_catalog_bridge_unavailable = 0
    for row_number, row in enumerate(rows, start=2):
        series_id = str(row.get("source_series_id") or "").strip()
        status = str(row.get("status") or "HOLD").strip().upper()
        status_counts[status] = status_counts.get(status, 0) + 1
        if status not in STATUSES:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": f"invalid_status:{status}",
            })
            continue
        if status != "VALIDATED":
            held += 1
            continue

        required_values = [
            "source_series_label_candidate", "source_files", "source_column_positions",
            "source_column_mappings", "measurement_point_id", "measurement_point_name",
            "parameter_id", "parameter_label", "information_type_id",
            "information_type_label", "company_id", "company_name", "coes_central_name",
            "coes_central_element_id", "equipment_unit_id", "equipment_unit_name",
            "coes_unit_element_id", "canonical_plant_id", "canonical_unit_id",
            "evidence_reference", "crosswalk_id", "crosswalk_version",
            "measurement_boundary", "measurement_boundary_evidence_ref",
            "parameter_definition_evidence_ref", "unit_definition_evidence_ref",
            "valid_from", "valid_to", "reviewer", "reviewed_at",
        ]
        missing_values = [
            name for name in required_values
            if not str(row.get(name) or "").strip()
        ]
        if missing_values:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "validated_mapping_missing:" + ",".join(missing_values),
            })
            continue
        candidate_label = candidate_labels.get(series_id, "")
        if str(row["source_series_label_candidate"]).strip() != candidate_label:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "crosswalk_series_label_does_not_match_candidate",
            })
            continue

        try:
            mappings = _parse_source_column_mappings(
                row["source_column_mappings"], series_id
            )
        except ValueError as exc:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "invalid_source_column_mappings:" + str(exc),
            })
            continue
        if any(
            _normalise_label(item["source_header"]) != _normalise_label(candidate_label)
            for item in mappings
        ):
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "source_column_header_does_not_match_candidate_label",
            })
            continue
        expected_files = ";".join(item["source_file"] for item in mappings)
        expected_positions = ";".join(
            str(item["source_column_position"]) for item in mappings
        )
        if str(row["source_files"]).strip() != expected_files:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "source_files_do_not_match_source_column_mappings",
            })
            continue
        if str(row["source_column_positions"]).strip() != expected_positions:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "source_column_positions_do_not_match_source_column_mappings",
            })
            continue
        if candidate_has_source_mappings:
            try:
                candidate_mappings = _parse_source_column_mappings(
                    candidate_by_id[series_id]["source_column_mappings"], series_id
                )
            except ValueError as exc:
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "invalid_candidate_source_column_mappings:" + str(exc),
                })
                continue
            if mappings != candidate_mappings:
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "crosswalk_source_column_mappings_do_not_match_silver_candidate",
                })
                continue
            source_mapping_matched += 1
        else:
            source_mapping_comparison_unavailable += 1

        if str(row["relationship"]).strip().lower() != "coes_point_to_generator_unit":
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "relationship_must_be_coes_point_to_generator_unit",
            })
            continue
        method = str(row["method"]).strip().lower()
        if method not in IDENTIFIER_METHODS:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": f"unsupported_identifier_method:{method}",
            })
            continue
        if str(row["information_type_label"]).strip().casefold() not in {"active", "activa"}:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "target_information_type_must_be_active",
            })
            continue
        label = candidate_label.casefold()
        if "bess" in label:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "bess_candidate_cannot_be_promoted_to_hydro_generation_target",
            })
            continue
        if not _is_aware_timestamp(str(row["reviewed_at"])):
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "reviewed_at_must_be_timezone_aware",
            })
            continue
        validity = _validity_dates(row, row_number, errors)
        if validity is None:
            continue

        try:
            point_id = _positive_coes_id(row["measurement_point_id"], "measurement_point_id")
            parameter_id = _positive_coes_id(row["parameter_id"], "parameter_id")
            information_type_id = _positive_coes_id(row["information_type_id"], "information_type_id")
            company_id = _positive_coes_id(row["company_id"], "company_id")
            central_id = _positive_coes_id(row["coes_central_element_id"], "coes_central_element_id")
            equipment_id = _positive_coes_id(row["equipment_unit_id"], "equipment_unit_id")
            unit_element_id = _positive_coes_id(row["coes_unit_element_id"], "coes_unit_element_id")
        except ValueError as exc:
            errors.append({
                "row": row_number,
                "source_series_id": series_id,
                "error": "invalid_coes_hierarchy_identifier:" + str(exc),
            })
            continue

        if point_bridge_by_series is not None:
            point_bridge_row = point_bridge_by_series.get(series_id)
            if point_bridge_row is None:
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "validated_mapping_missing_from_point_catalogue_bridge",
                })
                continue
            bridge_status = str(
                point_bridge_row.get("series_to_ptomedicodi_link_status") or ""
            ).strip().upper()
            bridge_point = str(
                point_bridge_row.get("unit_ptomedicodi_candidate") or ""
            ).strip()
            if (
                bridge_status
                != "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED"
                or not bridge_point
            ):
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "point_catalogue_bridge_has_no_unique_unit_point_candidate",
                    "bridge_status": bridge_status,
                })
                continue
            try:
                bridge_central_id = _positive_coes_id(
                    point_bridge_row.get("candidate_central_element_id"),
                    "point_bridge.candidate_central_element_id",
                )
                bridge_unit_element_id = _positive_coes_id(
                    point_bridge_row.get("candidate_unit_element_id"),
                    "point_bridge.candidate_unit_element_id",
                )
                bridge_upstream_equicodi = _positive_coes_id(
                    point_bridge_row.get("candidate_equicodi_from_unit_bridge"),
                    "point_bridge.candidate_equicodi_from_unit_bridge",
                )
                bridge_catalog_equicodi = _positive_coes_id(
                    point_bridge_row.get("unit_equicodi_candidate"),
                    "point_bridge.unit_equicodi_candidate",
                )
                bridge_point_id = _positive_coes_id(
                    bridge_point, "point_bridge.unit_ptomedicodi_candidate"
                )
            except ValueError as exc:
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "invalid_point_catalogue_bridge_identifier:" + str(exc),
                })
                continue
            if (
                bridge_point_id != point_id
                or bridge_central_id != central_id
                or bridge_unit_element_id != unit_element_id
                or bridge_upstream_equicodi != equipment_id
                or bridge_catalog_equicodi != equipment_id
            ):
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "crosswalk_ids_conflict_with_point_catalogue_and_ficha_bridge",
                    "crosswalk_ids": {
                        "measurement_point_id": point_id,
                        "coes_central_element_id": central_id,
                        "coes_unit_element_id": unit_element_id,
                        "equipment_unit_id_equicodi": equipment_id,
                    },
                    "point_bridge_ids": {
                        "unit_ptomedicodi_candidate": bridge_point_id,
                        "candidate_central_element_id": bridge_central_id,
                        "candidate_unit_element_id": bridge_unit_element_id,
                        "candidate_equicodi_from_unit_bridge": bridge_upstream_equicodi,
                        "unit_equicodi_candidate": bridge_catalog_equicodi,
                    },
                })
                continue
            point_catalog_bridge_matched += 1
        else:
            point_catalog_bridge_unavailable += 1

        identity = (
            company_id,
            central_id,
            equipment_id,
            unit_element_id,
            str(row["canonical_plant_id"]).strip(),
            str(row["canonical_unit_id"]).strip(),
            parameter_id,
            information_type_id,
            str(row["measurement_boundary"]).strip(),
        )
        for mapping in mappings:
            position_key = (
                mapping["source_file"], mapping["source_column_position"]
            )
            previous_owner = source_position_owner.get(position_key)
            if previous_owner is not None and previous_owner != series_id:
                errors.append({
                    "row": row_number,
                    "source_series_id": series_id,
                    "error": "source_column_position_assigned_to_multiple_series",
                    "source_file": mapping["source_file"],
                    "source_column_position": mapping["source_column_position"],
                    "conflicting_source_series_id": previous_owner,
                })
            else:
                source_position_owner[position_key] = series_id

        _register_temporal_identity(
            point_registry, point_id, identity, validity, series_id, row_number,
            errors, "measurement_point_maps_to_conflicting_plant_unit_or_parameter",
        )
        _register_temporal_identity(
            equipment_registry, equipment_id,
            (company_id, central_id, unit_element_id,
             str(row["canonical_plant_id"]).strip(),
             str(row["canonical_unit_id"]).strip()),
            validity, series_id, row_number, errors,
            "coes_equipment_id_maps_to_conflicting_unit_or_plant",
        )
        _register_temporal_identity(
            coes_unit_registry, unit_element_id,
            (company_id, central_id, equipment_id,
             str(row["canonical_plant_id"]).strip(),
             str(row["canonical_unit_id"]).strip()),
            validity, series_id, row_number, errors,
            "coes_unit_element_id_maps_to_conflicting_equipment_or_plant",
        )
        _register_temporal_identity(
            canonical_unit_registry, str(row["canonical_unit_id"]).strip(),
            (str(row["canonical_plant_id"]).strip(),),
            validity, series_id, row_number, errors,
            "canonical_unit_id_maps_to_multiple_plants",
        )
        _register_temporal_identity(
            central_registry, central_id,
            (company_id, str(row["canonical_plant_id"]).strip()),
            validity, series_id, row_number, errors,
            "coes_central_id_maps_to_conflicting_company_or_plant",
        )
        validated += 1

    if errors:
        status = "INVALID"
    elif (
        len(rows) != len(candidate_set)
        or held
        or validated != len(candidate_set)
        or source_mapping_comparison_unavailable > 0
    ):
        status = "HOLD"
    else:
        status = "IDENTITY_CROSSWALK_VALIDATED"

    return {
        "dataset_id": "P02_COES_METER_IDENTITY_CROSSWALK",
        "status": status,
        "candidate_series_count": len(candidate_set),
        "crosswalk_rows": len(rows),
        "validated_rows": validated,
        "held_rows": held,
        "unique_measurement_points": len(point_registry),
        "source_column_mapping_matches": source_mapping_matched,
        "source_column_mapping_comparison_unavailable": source_mapping_comparison_unavailable,
        "source_column_mapping_unique": True if not errors else False,
        "point_catalogue_bridge_provided": point_bridge_file is not None,
        "point_catalogue_bridge_matches": point_catalog_bridge_matched,
        "point_catalogue_bridge_comparison_unavailable": point_catalog_bridge_unavailable,
        "status_counts": status_counts,
        "errors": errors,
        "gold_authorized": False,
        "training_authorized": False,
        "limitation": (
            "Identity validation is necessary but not sufficient for Gold. "
            "Quantity/unit semantics, measurement boundary, target availability, "
            "source completeness and data-quality gates remain independent."
        ),
        "inputs": {
            candidates_file.name: {
                "path": str(candidates_file),
                "bytes": candidates_file.stat().st_size,
                "sha256": sha256_file(candidates_file),
            },
            crosswalk_file.name: {
                "path": str(crosswalk_file),
                "bytes": crosswalk_file.stat().st_size,
                "sha256": sha256_file(crosswalk_file),
            },
            **({
                point_bridge_file.name: {
                    "path": str(point_bridge_file),
                    "bytes": point_bridge_file.stat().st_size,
                    "sha256": sha256_file(point_bridge_file),
                }
            } if point_bridge_file is not None else {}),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidates",
        type=Path,
        default=Path("data/processed/coes_series_audit_2018_2026/P02_COES_series_prioritization.csv"),
    )
    parser.add_argument(
        "--crosswalk",
        type=Path,
        default=Path("data/interim/coes_meter_identity_crosswalk.csv"),
    )
    parser.add_argument(
        "--point-bridge",
        type=Path,
        default=None,
        help=(
            "Optional exact Ptomedicodi/Equicodi candidate bridge from "
            "build_coes_measurement_point_bridge.py. If supplied, each VALIDATED "
            "row must match its unique unit-level point, central and unit IDs."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs/coes_meter_identity_crosswalk_validation.json"),
    )
    args = parser.parse_args(argv)
    report = validate_crosswalk(
        ROOT / args.candidates,
        ROOT / args.crosswalk,
        point_catalog_bridge_path=(ROOT / args.point_bridge if args.point_bridge else None),
    )
    output = ROOT / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "inputs"}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "IDENTITY_CROSSWALK_VALIDATED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
