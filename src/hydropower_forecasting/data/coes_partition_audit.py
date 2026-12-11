"""Audit the five COES portal partitions as one ordered source set.

This module validates source-file completeness and temporal continuity, then
compares partition header schemas as candidate series keys. It never promotes
a header to a meter, generating unit, or plant identity.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd


CROSSWALK_TEMPLATE_COLUMNS = [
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
    "basin_id",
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
    "notes",
]


def _normalise_header(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    return " ".join(text.strip().casefold().split())


def _timestamp_key(value: Any) -> str:
    return pd.Timestamp(value).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _candidate_schema(catalog: pd.DataFrame, filename: str) -> tuple[set[tuple[str, int]], list[dict[str, Any]]]:
    subset = catalog.loc[catalog["source_file"].astype(str).eq(filename)].copy()
    if subset.empty:
        return set(), []
    subset["source_column_position"] = pd.to_numeric(
        subset["source_column_position"], errors="raise"
    ).astype(int)
    subset = subset.sort_values("source_column_position")
    occurrences: Counter[str] = Counter()
    keys: set[tuple[str, int]] = set()
    for row in subset.to_dict("records"):
        label = str(row["source_series_label"] or "").strip()
        normalised = _normalise_header(label)
        if not normalised:
            normalised = f"__unnamed_column_{int(row['source_column_position'])}"
        occurrences[normalised] += 1
        keys.add((normalised, occurrences[normalised]))
    duplicates = [
        {"normalised_header": label, "occurrences": count}
        for label, count in sorted(occurrences.items())
        if count > 1
    ]
    return keys, duplicates


def audit_partition_contract(
    bronze_report: dict[str, Any],
    bronze_catalog: pd.DataFrame,
    *,
    expected_partitions: list[dict[str, Any]],
    expected_total_rows: int,
    expected_first_timestamp: str,
    expected_last_timestamp: str,
    interval_minutes: int = 15,
) -> dict[str, Any]:
    """Compare a Bronze audit with the declared five-partition inventory."""
    expected_names = [str(item["file"]) for item in expected_partitions]
    actual_records = list(bronze_report.get("files", []))
    actual_names = [str(item.get("source_file", "")) for item in actual_records]
    actual_by_name = {str(item.get("source_file", "")): item for item in actual_records}
    duplicate_actual_names = sorted(
        name for name, count in Counter(actual_names).items() if count > 1
    )

    partition_rows: list[dict[str, Any]] = []
    for expected in expected_partitions:
        filename = str(expected["file"])
        actual = actual_by_name.get(filename)
        if actual is None:
            partition_rows.append({
                "file": filename,
                "status": "MISSING",
                "expected_rows": int(expected["rows"]),
                "actual_rows": None,
                "expected_first_timestamp": expected["first_timestamp"],
                "actual_first_timestamp": None,
                "expected_last_timestamp": expected["last_timestamp"],
                "actual_last_timestamp": None,
            })
            continue
        checks = {
            "rows_match": int(actual.get("rows", -1)) == int(expected["rows"]),
            "first_timestamp_match": _timestamp_key(actual.get("first_timestamp"))
            == _timestamp_key(expected["first_timestamp"]),
            "last_timestamp_match": _timestamp_key(actual.get("last_timestamp"))
            == _timestamp_key(expected["last_timestamp"]),
            "duplicate_timestamps_zero": int(actual.get("duplicate_timestamp_count", -1)) == 0,
            "cadence_errors_zero": int(actual.get("cadence_error_count", -1)) == 0,
            "contiguous_with_previous": bool(actual.get("contiguous_with_previous_file")),
            "non_numeric_cells_zero": int(actual.get("measurement_non_numeric_count", -1)) == 0,
        }
        partition_rows.append({
            "file": filename,
            "status": "PASS" if all(checks.values()) else "HOLD",
            "checks": checks,
            "expected_rows": int(expected["rows"]),
            "actual_rows": int(actual.get("rows", -1)),
            "expected_first_timestamp": expected["first_timestamp"],
            "actual_first_timestamp": actual.get("first_timestamp"),
            "expected_last_timestamp": expected["last_timestamp"],
            "actual_last_timestamp": actual.get("last_timestamp"),
            "bytes": actual.get("bytes"),
            "sha256": actual.get("sha256"),
            "measurement_columns": actual.get("measurement_columns"),
            "missing_measurement_cells": actual.get("measurement_missing_count"),
            "zero_measurement_cells": actual.get("measurement_zero_count"),
            "negative_measurement_cells": actual.get("measurement_negative_count"),
        })

    schema_rows: list[dict[str, Any]] = []
    previous_keys: set[tuple[str, int]] | None = None
    for filename in expected_names:
        keys, duplicates = _candidate_schema(bronze_catalog, filename)
        added = sorted(keys - previous_keys) if previous_keys is not None else []
        removed = sorted(previous_keys - keys) if previous_keys is not None else []
        schema_rows.append({
            "file": filename,
            "candidate_column_count": len(keys),
            "duplicate_header_groups": duplicates,
            "added_candidate_keys_vs_previous_partition": [
                {"normalised_header": label, "duplicate_occurrence": occurrence}
                for label, occurrence in added
            ],
            "removed_candidate_keys_vs_previous_partition": [
                {"normalised_header": label, "duplicate_occurrence": occurrence}
                for label, occurrence in removed
            ],
            "schema_drift_vs_previous_partition": bool(added or removed),
        })
        previous_keys = keys

    total_rows = int(bronze_report.get("rows_total", 0))
    first_actual = actual_records[0].get("first_timestamp") if actual_records else None
    last_actual = actual_records[-1].get("last_timestamp") if actual_records else None
    checks = {
        "expected_partition_inventory_matches_order": actual_names == expected_names,
        "no_duplicate_partition_names": not duplicate_actual_names,
        "all_expected_partitions_present": all(row["status"] != "MISSING" for row in partition_rows),
        "all_partition_contracts_pass": all(row["status"] == "PASS" for row in partition_rows),
        "expected_total_rows_match": total_rows == int(expected_total_rows),
        "global_first_timestamp_matches": bool(first_actual)
        and _timestamp_key(first_actual) == _timestamp_key(expected_first_timestamp),
        "global_last_timestamp_matches": bool(last_actual)
        and _timestamp_key(last_actual) == _timestamp_key(expected_last_timestamp),
        "bronze_integrity_pass": bronze_report.get("bronze_integrity") == "PASS",
        "period_contiguity_pass": bronze_report.get("period_contiguity_pass") is True,
    }
    status = "PASS_PARTITION_COVERAGE" if all(checks.values()) else "HOLD_PARTITION_COVERAGE"
    has_schema_drift = any(row["schema_drift_vs_previous_partition"] for row in schema_rows)
    has_duplicate_headers = any(row["duplicate_header_groups"] for row in schema_rows)
    return {
        "dataset_id": "P02_COES_FIVE_PARTITION_SOURCE_AUDIT",
        "status": status,
        "checks": checks,
        "expected_partition_count": len(expected_names),
        "actual_partition_count": len(actual_records),
        "expected_partition_order": expected_names,
        "actual_partition_order": actual_names,
        "duplicate_partition_names": duplicate_actual_names,
        "expected_rows_total": int(expected_total_rows),
        "actual_rows_total": total_rows,
        "expected_first_timestamp": expected_first_timestamp,
        "actual_first_timestamp": first_actual,
        "expected_last_timestamp": expected_last_timestamp,
        "actual_last_timestamp": last_actual,
        "interval_minutes": int(interval_minutes),
        "partition_results": partition_rows,
        "schema_comparison": schema_rows,
        "header_schema_drift_requires_manual_review": has_schema_drift,
        "duplicate_header_groups_require_manual_review": has_duplicate_headers,
        "cross_partition_header_keys_are_candidates_only": True,
        "physical_meter_identity_resolved": False,
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "A matching normalized header and duplicate occurrence are candidate keys, not physical meter identity.",
            "Schema drift is surfaced for manual review; no automatic series merge or split is authorized.",
            "Missing measurement cells and exact zeros are reported, never imputed or deleted.",
            "A structurally complete partition set does not verify unit, interval statistic, time zone, metering boundary, or available_at.",
        ],
    }


def resolve_partition_audit_status(
    partition_status: str,
    lineage_status: str,
    silver_integrity_pass: bool,
    raw_fingerprint_status: str,
) -> str:
    """Keep structural, lineage and current-RAW freshness blockers distinguishable."""
    structural_pass = partition_status == "PASS_PARTITION_COVERAGE"
    lineage_pass = lineage_status == "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY"
    if not structural_pass or not lineage_pass or not silver_integrity_pass:
        return "HOLD_BRONZE_SILVER_RECONCILIATION_REQUIRED"
    if raw_fingerprint_status != "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH":
        return "HOLD_RAW_FINGERPRINT_MISMATCH"
    return "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW"


def audit_raw_fingerprint_alignment(
    current_raw_inventory: list[dict[str, Any]],
    bronze_manifest: dict[str, Any],
    silver_manifest: dict[str, Any],
) -> dict[str, Any]:
    """Require current RAW bytes, Bronze and Silver to share the same SHA-256 set."""
    current: dict[str, dict[str, Any]] = {}
    duplicate_current_names: list[str] = []
    for item in current_raw_inventory:
        filename = Path(str(item.get("file") or "")).name
        if filename in current:
            duplicate_current_names.append(filename)
        current[filename] = item

    bronze: dict[str, dict[str, Any]] = {}
    duplicate_bronze_names: list[str] = []
    for item in bronze_manifest.get("files", []):
        filename = str(item.get("source_file") or Path(str(item.get("file") or "")).name)
        if filename in bronze:
            duplicate_bronze_names.append(filename)
        bronze[filename] = item

    silver: dict[str, dict[str, Any]] = {}
    duplicate_silver_names: list[str] = []
    for item in silver_manifest.get("input_files", []):
        filename = str(item.get("file") or Path(str(item.get("source_file") or "")).name)
        if filename in silver:
            duplicate_silver_names.append(filename)
        silver[filename] = item

    all_names = sorted(set(current) | set(bronze) | set(silver))
    rows = []
    for filename in all_names:
        current_item = current.get(filename, {})
        bronze_item = bronze.get(filename, {})
        silver_item = silver.get(filename, {})
        current_hash = str(current_item.get("sha256") or "").upper()
        bronze_hash = str(bronze_item.get("sha256") or "").upper()
        silver_hash = str(silver_item.get("sha256") or "").upper()
        current_bytes = current_item.get("bytes")
        bronze_bytes = bronze_item.get("bytes")
        silver_bytes = silver_item.get("bytes")
        rows.append({
            "file": filename,
            "present_in_current_raw": filename in current,
            "present_in_bronze_manifest": filename in bronze,
            "present_in_silver_manifest": filename in silver,
            "current_raw_sha256": current_hash or None,
            "bronze_sha256": bronze_hash or None,
            "silver_sha256": silver_hash or None,
            "current_raw_bytes": current_bytes,
            "bronze_bytes": bronze_bytes,
            "silver_bytes": silver_bytes,
            "hashes_match": bool(current_hash) and current_hash == bronze_hash == silver_hash,
            "bytes_match": (
                current_bytes is not None
                and bronze_bytes is not None
                and silver_bytes is not None
                and int(current_bytes) == int(bronze_bytes) == int(silver_bytes)
            ),
        })
    checks = {
        "current_raw_inventory_nonempty": bool(current),
        "bronze_manifest_inventory_nonempty": bool(bronze),
        "silver_manifest_inventory_nonempty": bool(silver),
        "current_raw_names_match_bronze": set(current) == set(bronze),
        "current_raw_names_match_silver": set(current) == set(silver),
        "no_duplicate_current_raw_names": not duplicate_current_names,
        "no_duplicate_bronze_manifest_names": not duplicate_bronze_names,
        "no_duplicate_silver_manifest_names": not duplicate_silver_names,
        "all_raw_hashes_match_bronze_and_silver": bool(rows) and all(row["hashes_match"] for row in rows),
        "all_raw_bytes_match_bronze_and_silver": bool(rows) and all(row["bytes_match"] for row in rows),
    }
    return {
        "status": "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH"
        if all(checks.values()) else "HOLD_RAW_FINGERPRINT_MISMATCH",
        "checks": checks,
        "current_raw_file_count": len(current),
        "bronze_manifest_file_count": len(bronze),
        "silver_manifest_file_count": len(silver),
        "duplicate_current_raw_names": sorted(set(duplicate_current_names)),
        "duplicate_bronze_manifest_names": sorted(set(duplicate_bronze_names)),
        "duplicate_silver_manifest_names": sorted(set(duplicate_silver_names)),
        "files": rows,
        "interpretation": (
            "PASS means current RAW bytes match both the Bronze and Silver source manifests. "
            "It does not validate physical meter identity, units or measurement semantics."
        ),
    }


def generate_identity_crosswalk_template(
    silver_catalog_path: str | Path,
    output_path: str | Path,
) -> dict[str, Any]:
    """Create a HOLD-only mapping queue with exact source-file/column lineage."""
    source = Path(silver_catalog_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Silver series catalogue not found: {source}")
    catalog = pd.read_csv(source, low_memory=False, keep_default_na=False)
    required = {"source_series_id", "source_series_label_candidate", "source_column_mappings"}
    absent = sorted(required - set(catalog.columns))
    if absent:
        raise ValueError(f"Silver series catalogue lacks required columns: {absent}")
    if catalog["source_series_id"].astype(str).duplicated().any():
        raise ValueError("Silver series catalogue contains duplicate source_series_id values.")

    records: list[dict[str, Any]] = []
    seen_positions: dict[tuple[str, int], str] = {}
    for row in catalog.to_dict("records"):
        series_id = str(row["source_series_id"]).strip()
        try:
            mappings = json.loads(row["source_column_mappings"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid source_column_mappings for {series_id}.") from exc
        if not isinstance(mappings, list) or not mappings:
            raise ValueError(f"Series {series_id} has no source-column mappings.")
        clean_mappings: list[dict[str, Any]] = []
        for mapping in mappings:
            if not isinstance(mapping, dict):
                raise ValueError(f"Invalid source-column mapping for {series_id}.")
            filename = str(mapping.get("source_file") or "").strip()
            try:
                position = int(mapping.get("source_column_position"))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid column position for {series_id}.") from exc
            header = str(mapping.get("source_header") or "").strip()
            if not filename or position < 2 or not header:
                raise ValueError(f"Incomplete source-column mapping for {series_id}.")
            key = (filename, position)
            previous = seen_positions.get(key)
            if previous is not None and previous != series_id:
                raise ValueError(
                    f"Source column {filename}:{position} maps to multiple candidate series."
                )
            seen_positions[key] = series_id
            clean_mappings.append({
                "source_file": filename,
                "source_column_position": position,
                "source_header": header,
            })
        clean_mappings.sort(key=lambda item: (item["source_file"], item["source_column_position"]))
        record = {column: "" for column in CROSSWALK_TEMPLATE_COLUMNS}
        record.update({
            "source_series_id": series_id,
            "source_series_label_candidate": str(row["source_series_label_candidate"]),
            "source_files": ";".join(item["source_file"] for item in clean_mappings),
            "source_column_positions": ";".join(
                str(item["source_column_position"]) for item in clean_mappings
            ),
            "source_column_mappings": json.dumps(
                clean_mappings, ensure_ascii=False, sort_keys=True
            ),
            "relationship": "coes_point_to_generator_unit",
            "status": "HOLD",
            "notes": "Unreviewed template. Populate only from dated COES evidence; never infer IDs from the series label.",
        })
        records.append(record)

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing identity crosswalk/template: {output}"
        )
    pd.DataFrame(records, columns=CROSSWALK_TEMPLATE_COLUMNS).to_csv(
        output, index=False, encoding="utf-8-sig"
    )
    return {
        "path": str(output),
        "rows": len(records),
        "columns": len(CROSSWALK_TEMPLATE_COLUMNS),
        "status": "HOLD_ONLY_REVIEW_TEMPLATE",
        "bytes": output.stat().st_size,
        "sha256": _sha256(output),
        "all_rows_hold": True,
        "gold_authorized": False,
        "training_authorized": False,
    }
