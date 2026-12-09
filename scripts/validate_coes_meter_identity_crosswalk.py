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
    "measurement_point_id",
    "measurement_point_name",
    "parameter_id",
    "parameter_label",
    "information_type_label",
    "company_id",
    "company_name",
    "coes_central_name",
    "equipment_unit_id",
    "equipment_unit_name",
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


def _validity_dates(row: dict[str, str], row_number: int, errors: list[dict[str, Any]]) -> None:
    try:
        start = date.fromisoformat(row["valid_from"])
        end = date.fromisoformat(row["valid_to"])
    except ValueError:
        errors.append({"row": row_number, "error": "invalid_validity_dates"})
        return
    if end < start:
        errors.append({"row": row_number, "error": "valid_to_before_valid_from"})


def validate_crosswalk(
    candidates_path: str | Path,
    crosswalk_path: str | Path,
) -> dict[str, Any]:
    candidates_file = Path(candidates_path).expanduser().resolve()
    crosswalk_file = Path(crosswalk_path).expanduser().resolve()
    candidate_headers, candidates = _read_csv(candidates_file)
    required_candidate = {"source_series_id", "source_series_label_candidate"}
    missing_candidate = sorted(required_candidate - set(candidate_headers))
    if missing_candidate:
        raise ValueError(f"Candidate prioritization file lacks columns: {missing_candidate}")

    crosswalk_headers, rows = _read_csv(crosswalk_file)
    missing_crosswalk = sorted(CROSSWALK_COLUMNS - set(crosswalk_headers))
    if missing_crosswalk:
        raise ValueError(f"COES meter crosswalk lacks columns: {missing_crosswalk}")

    candidate_ids = [str(row["source_series_id"]).strip() for row in candidates]
    if any(not value for value in candidate_ids):
        raise ValueError("Candidate prioritization contains an empty source_series_id.")
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("Candidate prioritization contains duplicate source_series_id values.")
    candidate_set = set(candidate_ids)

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
        errors.append({"error": "crosswalk_contains_unknown_series", "source_series_ids": unknown[:50]})
    if missing:
        errors.append({"error": "crosswalk_missing_candidate_series", "source_series_ids": missing[:50]})

    candidate_labels = {
        str(row["source_series_id"]).strip(): str(row["source_series_label_candidate"]).strip()
        for row in candidates
    }
    point_mappings: dict[str, tuple[str, str, str]] = {}
    validated = 0
    held = 0
    status_counts: dict[str, int] = {}
    for row_number, row in enumerate(rows, start=2):
        series_id = str(row.get("source_series_id") or "").strip()
        status = str(row.get("status") or "HOLD").strip().upper()
        status_counts[status] = status_counts.get(status, 0) + 1
        if status not in STATUSES:
            errors.append({"row": row_number, "source_series_id": series_id, "error": f"invalid_status:{status}"})
            continue
        if status != "VALIDATED":
            held += 1
            continue

        required_values = [
            "measurement_point_id", "measurement_point_name", "parameter_id",
            "parameter_label", "information_type_label", "company_id", "company_name",
            "coes_central_name", "equipment_unit_id", "equipment_unit_name",
            "canonical_plant_id", "canonical_unit_id", "evidence_reference",
            "crosswalk_id", "crosswalk_version", "measurement_boundary",
            "measurement_boundary_evidence_ref", "parameter_definition_evidence_ref",
            "unit_definition_evidence_ref", "valid_from", "valid_to", "reviewer",
            "reviewed_at",
        ]
        missing_values = [name for name in required_values if not str(row.get(name) or "").strip()]
        if missing_values:
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "validated_mapping_missing:" + ",".join(missing_values),
            })
            continue
        if str(row["relationship"]).strip().lower() != "coes_point_to_generator_unit":
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "relationship_must_be_coes_point_to_generator_unit",
            })
            continue
        method = str(row["method"]).strip().lower()
        if method not in IDENTIFIER_METHODS:
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": f"unsupported_identifier_method:{method}",
            })
            continue
        if str(row["information_type_label"]).strip().casefold() not in {"active", "activa"}:
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "target_information_type_must_be_active",
            })
            continue
        label = candidate_labels.get(series_id, "").casefold()
        if "bess" in label:
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "bess_candidate_cannot_be_promoted_to_hydro_generation_target",
            })
            continue
        if not _is_aware_timestamp(str(row["reviewed_at"])):
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "reviewed_at_must_be_timezone_aware",
            })
            continue
        _validity_dates(row, row_number, errors)
        point_id = str(row["measurement_point_id"]).strip()
        identity = (
            str(row["canonical_plant_id"]).strip(),
            str(row["canonical_unit_id"]).strip(),
            str(row["parameter_id"]).strip(),
        )
        previous = point_mappings.get(point_id)
        if previous is not None and previous != identity:
            errors.append({
                "row": row_number, "source_series_id": series_id,
                "error": "measurement_point_maps_to_conflicting_plant_unit_or_parameter",
                "measurement_point_id": point_id,
            })
            continue
        point_mappings[point_id] = identity
        validated += 1

    if errors:
        status = "INVALID"
    elif len(rows) != len(candidate_set) or held or validated != len(candidate_set):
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
        "unique_measurement_points": len(point_mappings),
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
        "--output",
        type=Path,
        default=Path("outputs/coes_meter_identity_crosswalk_validation.json"),
    )
    args = parser.parse_args(argv)
    report = validate_crosswalk(ROOT / args.candidates, ROOT / args.crosswalk)
    output = ROOT / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "inputs"}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "IDENTITY_CROSSWALK_VALIDATED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
