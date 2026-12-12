"""Audit COES header-schema evolution without changing RAW, Bronze or Silver.

This is a review-stage diagnostic. It preserves exact source labels and physical
column positions, reports duplicate headers and mojibake repair candidates, and
reconciles each Bronze source column with exactly one Silver candidate mapping.
No automatic header correction or cross-partition identity promotion is allowed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import csv
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
MOJIBAKE_MARKERS = ("Ã", "Â", "â€", "ï»¿", "�", "ðŸ")
BRONZE_REQUIRED = {
    "source_file",
    "source_column_position",
    "source_series_id",
    "source_series_label",
}
SILVER_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "source_column_mappings",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalise_header(value: Any) -> str:
    return " ".join(
        unicodedata.normalize("NFKC", str(value or "")).strip().casefold().split()
    )


def _repair_candidate(value: str) -> tuple[str, str] | None:
    """Suggest a one-pass mojibake repair; never modify the source label."""
    original_score = sum(value.count(marker) for marker in MOJIBAKE_MARKERS)
    if original_score == 0:
        return None
    for encoding in ("cp1252", "latin-1"):
        try:
            candidate = value.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        candidate_score = sum(candidate.count(marker) for marker in MOJIBAKE_MARKERS)
        if candidate_score < original_score and "\ufffd" not in candidate:
            return candidate, encoding
    return None


def _write_csv(frame: pd.DataFrame, path: Path, columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if frame.empty:
        frame = pd.DataFrame(columns=columns)
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")


def _compare_duplicate_header_values(
    duplicate_rows: list[dict[str, Any]],
    raw_files: list[str | Path] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, list[str]]:
    """Compare raw physical columns that share a normalized header."""
    if not duplicate_rows:
        return [], [], "NO_DUPLICATE_HEADER_GROUPS", []
    if not raw_files:
        return [], [], "SKIPPED_RAW_FILES_NOT_PROVIDED", []

    raw_by_name = {Path(path).name: Path(path).expanduser().resolve() for path in raw_files}
    results: list[dict[str, Any]] = []
    difference_samples: list[dict[str, Any]] = []
    missing_raw_files: set[str] = set()

    for group in duplicate_rows:
        filename = str(group["source_file"])
        raw_path = raw_by_name.get(filename)
        positions = [int(value) for value in str(group["source_column_positions"]).split(";") if value]
        if raw_path is None or not raw_path.is_file():
            missing_raw_files.add(filename)
            for left_position, right_position in combinations(positions, 2):
                results.append({
                    "source_file": filename,
                    "normalised_header": group["normalised_header"],
                    "left_column_position": left_position,
                    "right_column_position": right_position,
                    "rows_compared": 0,
                    "exact_raw_value_equal_rows": 0,
                    "both_missing_rows": 0,
                    "left_only_missing_rows": 0,
                    "right_only_missing_rows": 0,
                    "different_nonempty_rows": 0,
                    "exact_raw_value_equal_ratio": None,
                    "all_raw_values_identical": False,
                    "comparison_status": "RAW_FILE_MISSING",
                })
            continue

        try:
            with raw_path.open("r", encoding="utf-8-sig", newline="") as stream:
                sample = stream.read(32768)
                try:
                    delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    delimiter = ","
                stream.seek(0)
                for left_position, right_position in combinations(positions, 2):
                    stream.seek(0)
                    reader = csv.reader(stream, delimiter=delimiter)
                    header = next(reader)
                    if min(left_position, right_position) < 1 or max(left_position, right_position) > len(header):
                        raise ValueError(
                            f"{filename}: duplicate column position is outside the raw header: "
                            f"{left_position}, {right_position}"
                        )
                    counts = Counter()
                    sample_count = 0
                    for line_number, row in enumerate(reader, start=2):
                        if not row or all(not cell.strip() for cell in row):
                            continue
                        if len(row) != len(header):
                            raise ValueError(
                                f"{filename}:{line_number}: {len(row)} fields; expected {len(header)}"
                            )
                        left_value = str(row[left_position - 1]).strip()
                        right_value = str(row[right_position - 1]).strip()
                        counts["rows_compared"] += 1
                        if left_value == right_value:
                            counts["exact_raw_value_equal_rows"] += 1
                        if not left_value and not right_value:
                            counts["both_missing_rows"] += 1
                        elif not left_value:
                            counts["left_only_missing_rows"] += 1
                        elif not right_value:
                            counts["right_only_missing_rows"] += 1
                        elif left_value != right_value:
                            counts["different_nonempty_rows"] += 1
                            if sample_count < 25:
                                difference_samples.append({
                                    "source_file": filename,
                                    "normalised_header": group["normalised_header"],
                                    "left_column_position": left_position,
                                    "right_column_position": right_position,
                                    "source_row_number": line_number,
                                    "timestamp_raw": row[0] if row else "",
                                    "left_value_raw": left_value,
                                    "right_value_raw": right_value,
                                })
                                sample_count += 1
                    # Rewind between pairs because csv.reader is a streaming iterator.
                    results.append({
                        "source_file": filename,
                        "normalised_header": group["normalised_header"],
                        "left_column_position": left_position,
                        "right_column_position": right_position,
                        "rows_compared": counts["rows_compared"],
                        "exact_raw_value_equal_rows": counts["exact_raw_value_equal_rows"],
                        "both_missing_rows": counts["both_missing_rows"],
                        "left_only_missing_rows": counts["left_only_missing_rows"],
                        "right_only_missing_rows": counts["right_only_missing_rows"],
                        "different_nonempty_rows": counts["different_nonempty_rows"],
                        "exact_raw_value_equal_ratio": (
                            counts["exact_raw_value_equal_rows"] / counts["rows_compared"]
                            if counts["rows_compared"] else None
                        ),
                        "all_raw_values_identical": (
                            counts["rows_compared"] > 0
                            and counts["exact_raw_value_equal_rows"] == counts["rows_compared"]
                        ),
                        "comparison_status": (
                            "IDENTICAL_RAW_VALUE_STREAMS"
                            if counts["rows_compared"] > 0
                            and counts["exact_raw_value_equal_rows"] == counts["rows_compared"]
                            else "DUPLICATE_HEADER_VALUES_DIFFER"
                        ),
                    })
        except (OSError, UnicodeError, csv.Error, StopIteration) as exc:
            raise ValueError(f"Cannot compare duplicate source columns in {raw_path}: {exc}") from exc

    status = (
        "HOLD_DUPLICATE_RAW_FILES_MISSING"
        if missing_raw_files else "COMPLETED"
    )
    return results, difference_samples, status, sorted(missing_raw_files)


def audit_coes_schema_evolution(
    bronze_catalog_path: str | Path,
    silver_catalog_path: str | Path,
    partition_order: list[str],
    output_dir: str | Path,
    *,
    raw_files: list[str | Path] | None = None,
) -> dict[str, Any]:
    bronze_path = Path(bronze_catalog_path).expanduser().resolve()
    silver_path = Path(silver_catalog_path).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if not bronze_path.is_file():
        raise FileNotFoundError(f"Bronze catalogue not found: {bronze_path}")
    if not silver_path.is_file():
        raise FileNotFoundError(f"Silver catalogue not found: {silver_path}")
    if not partition_order or len(partition_order) != len(set(partition_order)):
        raise ValueError("partition_order must contain unique ordered source filenames.")

    bronze = pd.read_csv(bronze_path, dtype=str, keep_default_na=False)
    silver = pd.read_csv(silver_path, dtype=str, keep_default_na=False)
    missing_bronze = sorted(BRONZE_REQUIRED - set(bronze.columns))
    missing_silver = sorted(SILVER_REQUIRED - set(silver.columns))
    if missing_bronze:
        raise ValueError(f"Bronze catalogue lacks columns: {missing_bronze}")
    if missing_silver:
        raise ValueError(f"Silver catalogue lacks columns: {missing_silver}")
    if silver["source_series_id"].astype(str).duplicated().any():
        raise ValueError("Silver catalogue contains duplicate source_series_id values.")
    if bronze.duplicated(["source_file", "source_column_position"]).any():
        raise ValueError("Bronze catalogue contains duplicate file/column positions.")

    expected_files = set(partition_order)
    observed_files = set(bronze["source_file"].astype(str))
    unexpected_files = sorted(observed_files - expected_files)
    missing_files = sorted(expected_files - observed_files)
    bronze_by_position: dict[tuple[str, int], dict[str, str]] = {}
    file_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in bronze.to_dict("records"):
        filename = str(row["source_file"])
        try:
            position = int(row["source_column_position"])
        except ValueError as exc:
            raise ValueError(f"Invalid Bronze column position: {row}") from exc
        if position < 2:
            raise ValueError(f"Measurement column position must be >=2: {row}")
        item = {
            "source_file": filename,
            "source_column_position": position,
            "source_series_id": str(row["source_series_id"]),
            "source_header": str(row["source_series_label"]),
            "normalised_header": _normalise_header(row["source_series_label"]),
        }
        bronze_by_position[(filename, position)] = item
        file_rows[filename].append(item)

    silver_by_position: dict[tuple[str, int], dict[str, Any]] = {}
    candidate_mappings: dict[str, list[dict[str, Any]]] = {}
    malformed_mappings: list[dict[str, Any]] = []
    for row in silver.to_dict("records"):
        series_id = str(row["source_series_id"]).strip()
        try:
            mappings = json.loads(row["source_column_mappings"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid source_column_mappings for {series_id}") from exc
        if not isinstance(mappings, list) or not mappings:
            raise ValueError(f"Silver series {series_id} has no source-column mappings.")
        clean = []
        for mapping in mappings:
            if not isinstance(mapping, dict):
                malformed_mappings.append({
                    "source_series_id": series_id,
                    "error": "mapping_not_object",
                    "mapping": repr(mapping),
                })
                continue
            filename = str(mapping.get("source_file") or "").strip()
            try:
                position = int(mapping.get("source_column_position"))
            except (TypeError, ValueError):
                malformed_mappings.append({
                    "source_series_id": series_id,
                    "source_file": filename,
                    "error": "invalid_source_column_position",
                })
                continue
            header = str(mapping.get("source_header") or "")
            key = (filename, position)
            if key in silver_by_position:
                raise ValueError(
                    f"Silver source column {filename}:{position} maps to more than one candidate."
                )
            mapping_row = {
                "source_series_id": series_id,
                "source_series_label_candidate": str(row["source_series_label_candidate"]),
                "source_file": filename,
                "source_column_position": position,
                "source_header": header,
                "normalised_header": _normalise_header(header),
            }
            silver_by_position[key] = mapping_row
            clean.append(mapping_row)
        candidate_mappings[series_id] = clean

    source_keys = set(bronze_by_position)
    silver_keys = set(silver_by_position)
    missing_silver_mappings = sorted(source_keys - silver_keys)
    extra_silver_mappings = sorted(silver_keys - source_keys)
    header_mismatches = []
    for key in sorted(source_keys & silver_keys):
        bronze_header = bronze_by_position[key]["source_header"]
        silver_header = silver_by_position[key]["source_header"]
        if bronze_header != silver_header:
            header_mismatches.append({
                "source_file": key[0],
                "source_column_position": key[1],
                "bronze_source_header": bronze_header,
                "silver_source_header": silver_header,
            })

    schema_keys_by_file: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
    duplicate_rows: list[dict[str, Any]] = []
    partition_rows: list[dict[str, Any]] = []
    encoding_rows: dict[tuple[str, int], dict[str, Any]] = {}
    for filename in partition_order:
        rows = sorted(
            file_rows.get(filename, []),
            key=lambda item: int(item["source_column_position"]),
        )
        occurrences: Counter[str] = Counter()
        schema: dict[tuple[str, int], dict[str, Any]] = {}
        exact_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in rows:
            normalised = item["normalised_header"]
            if not normalised:
                normalised = f"__unnamed_column_{item['source_column_position']}"
            occurrences[normalised] += 1
            key = (normalised, occurrences[normalised])
            schema[key] = item
            exact_groups[normalised].append(item)

            proposal = _repair_candidate(item["source_header"])
            if proposal is not None:
                candidate, method = proposal
                encoding_rows[(filename, int(item["source_column_position"]))] = {
                    "source_file": filename,
                    "source_column_position": item["source_column_position"],
                    "source_series_id": item["source_series_id"],
                    "source_header_original": item["source_header"],
                    "repair_candidate_only": candidate,
                    "candidate_decode_method": method,
                    "automatic_repair_applied": False,
                }

        for normalised, group in exact_groups.items():
            if len(group) > 1:
                duplicate_rows.append({
                    "source_file": filename,
                    "normalised_header": normalised,
                    "occurrences": len(group),
                    "source_column_positions": ";".join(
                        str(item["source_column_position"]) for item in group
                    ),
                    "source_series_ids": ";".join(
                        item["source_series_id"] for item in group
                    ),
                    "source_headers_original": " || ".join(
                        item["source_header"] for item in group
                    ),
                    "duplicate_positions_are_distinct_columns": True,
                    "identity_resolution": "HOLD_DUPLICATE_HEADER",
                })
        schema_keys_by_file[filename] = schema
        partition_rows.append({
            "source_file": filename,
            "measurement_columns": len(rows),
            "distinct_normalised_headers": len(exact_groups),
            "duplicate_header_groups": sum(len(group) > 1 for group in exact_groups.values()),
            "duplicate_header_columns": sum(
                len(group) for group in exact_groups.values() if len(group) > 1
            ),
            "mojibake_suspect_columns": sum(
                1 for key in encoding_rows if key[0] == filename
            ),
            "source_columns_missing_in_bronze_catalogue": int(filename in missing_files),
        })

    transitions: list[dict[str, Any]] = []
    for previous_file, current_file in zip(partition_order, partition_order[1:]):
        previous_schema = schema_keys_by_file[previous_file]
        current_schema = schema_keys_by_file[current_file]
        previous_keys = set(previous_schema)
        current_keys = set(current_schema)
        for event, keys, source_schema, destination_schema in (
            ("REMOVED_FROM_NEXT_PARTITION", previous_keys - current_keys, previous_schema, current_schema),
            ("ADDED_IN_CURRENT_PARTITION", current_keys - previous_keys, current_schema, previous_schema),
        ):
            for normalised, occurrence in sorted(keys):
                source_item = source_schema[(normalised, occurrence)]
                destination_item = destination_schema.get((normalised, occurrence), {})
                transitions.append({
                    "previous_partition": previous_file,
                    "current_partition": current_file,
                    "event": event,
                    "normalised_header": normalised,
                    "duplicate_occurrence": occurrence,
                    "source_file": source_item["source_file"],
                    "source_column_position": source_item["source_column_position"],
                    "source_series_id": source_item["source_series_id"],
                    "source_header_original": source_item["source_header"],
                    "counterpart_column_position": destination_item.get("source_column_position", ""),
                    "counterpart_source_series_id": destination_item.get("source_series_id", ""),
                    "counterpart_source_header": destination_item.get("source_header", ""),
                    "identity_interpretation": "SCHEMA_PRESENCE_CHANGE_ONLY_NOT_IDENTITY_CHANGE",
                })

    candidate_presence_rows: list[dict[str, Any]] = []
    for series_id, mappings in candidate_mappings.items():
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for mapping in mappings:
            grouped[mapping["source_file"]].append(mapping)
        row: dict[str, Any] = {
            "source_series_id": series_id,
            "source_series_label_candidate": str(
                silver.loc[silver["source_series_id"].astype(str).eq(series_id),
                           "source_series_label_candidate"].iloc[0]
            ),
            "source_column_mapping_count": len(mappings),
            "source_file_count": len(grouped),
            "partition_presence_pattern": "".join("1" if name in grouped else "0" for name in partition_order),
            "header_varies_exactly": len({m["source_header"] for m in mappings}) > 1,
            "header_varies_after_normalisation": len({m["normalised_header"] for m in mappings}) > 1,
            "multiple_positions_in_any_partition": any(
                len({int(m["source_column_position"]) for m in grouped[name]}) > 1
                for name in grouped
            ),
            "mojibake_suspect": any(
                (m["source_file"], int(m["source_column_position"])) in encoding_rows
                for m in mappings
            ),
        }
        for filename in partition_order:
            file_mappings = sorted(
                grouped.get(filename, []),
                key=lambda item: int(item["source_column_position"]),
            )
            safe_name = re.sub(r"[^A-Za-z0-9]+", "_", Path(filename).stem).strip("_").lower()
            row[f"present__{safe_name}"] = bool(file_mappings)
            row[f"positions__{safe_name}"] = ";".join(
                str(item["source_column_position"]) for item in file_mappings
            )
            row[f"headers__{safe_name}"] = " || ".join(
                item["source_header"] for item in file_mappings
            )
        candidate_presence_rows.append(row)

    inventory_pass = not missing_files and not unexpected_files
    mapping_pass = (
        inventory_pass
        and not missing_silver_mappings
        and not extra_silver_mappings
        and not header_mismatches
        and not malformed_mappings
        and len(source_keys) == len(silver_keys)
    )
    review_required = bool(transitions or duplicate_rows or encoding_rows)
    status = (
        "HOLD_SCHEMA_AUDIT_PARTITION_INVENTORY_MISMATCH"
        if not inventory_pass
        else "HOLD_BRONZE_SILVER_COLUMN_MAPPING_INCONSISTENCY"
        if not mapping_pass
        else "REVIEW_REQUIRED_SCHEMA_DRIFT_DUPLICATES_OR_ENCODING"
        if review_required
        else "PASS_SCHEMA_STABLE"
    )

    output.mkdir(parents=True, exist_ok=True)
    partition_frame = pd.DataFrame(partition_rows)
    transition_columns = [
        "previous_partition", "current_partition", "event", "normalised_header",
        "duplicate_occurrence", "source_file", "source_column_position", "source_series_id",
        "source_header_original", "counterpart_column_position",
        "counterpart_source_series_id", "counterpart_source_header", "identity_interpretation",
    ]
    duplicate_columns = [
        "source_file", "normalised_header", "occurrences", "source_column_positions",
        "source_series_ids", "source_headers_original",
        "duplicate_positions_are_distinct_columns", "identity_resolution",
    ]
    encoding_columns = [
        "source_file", "source_column_position", "source_series_id",
        "source_header_original", "repair_candidate_only", "candidate_decode_method",
        "automatic_repair_applied",
    ]
    presence_frame = pd.DataFrame(candidate_presence_rows)
    silver_series_ids = set(silver["source_series_id"].astype(str))
    presence_series_ids = {
        str(value) for value in presence_frame.get("source_series_id", pd.Series(dtype=str))
    }
    missing_presence_series = sorted(silver_series_ids - presence_series_ids)
    unexpected_presence_series = sorted(presence_series_ids - silver_series_ids)
    presence_pattern_counts = (
        Counter(presence_frame["partition_presence_pattern"].astype(str).tolist())
        if not presence_frame.empty else Counter()
    )
    presence_pattern_rows_total = int(sum(presence_pattern_counts.values()))
    presence_reconciliation_pass = (
        len(candidate_presence_rows) == len(silver)
        and not missing_presence_series
        and not unexpected_presence_series
        and presence_pattern_rows_total == len(silver)
    )
    if not presence_reconciliation_pass:
        status = "HOLD_CANDIDATE_PRESENCE_RECONCILIATION"
    transition_frame = pd.DataFrame(transitions, columns=transition_columns)
    duplicate_frame = pd.DataFrame(duplicate_rows, columns=duplicate_columns)
    encoding_frame = pd.DataFrame(list(encoding_rows.values()), columns=encoding_columns)
    duplicate_value_rows, duplicate_value_samples, duplicate_value_status, missing_duplicate_raw_files = (
        _compare_duplicate_header_values(duplicate_rows, raw_files)
    )
    if duplicate_value_status == "HOLD_DUPLICATE_RAW_FILES_MISSING":
        status = "HOLD_DUPLICATE_RAW_FILES_MISSING"
    duplicate_value_columns = [
        "source_file", "normalised_header", "left_column_position", "right_column_position",
        "rows_compared", "exact_raw_value_equal_rows", "both_missing_rows",
        "left_only_missing_rows", "right_only_missing_rows", "different_nonempty_rows",
        "exact_raw_value_equal_ratio", "all_raw_values_identical", "comparison_status",
    ]
    duplicate_value_sample_columns = [
        "source_file", "normalised_header", "left_column_position", "right_column_position",
        "source_row_number", "timestamp_raw", "left_value_raw", "right_value_raw",
    ]
    duplicate_value_frame = pd.DataFrame(duplicate_value_rows, columns=duplicate_value_columns)
    duplicate_value_sample_frame = pd.DataFrame(
        duplicate_value_samples, columns=duplicate_value_sample_columns
    )
    _write_csv(
        duplicate_value_frame,
        output / "duplicate_header_value_comparison.csv",
        duplicate_value_columns,
    )
    _write_csv(
        duplicate_value_sample_frame,
        output / "duplicate_header_value_difference_samples.csv",
        duplicate_value_sample_columns,
    )
    _write_csv(partition_frame, output / "schema_partition_summary.csv", list(partition_frame.columns))
    _write_csv(transition_frame, output / "schema_transition_events.csv", transition_columns)
    _write_csv(duplicate_frame, output / "duplicate_header_positions.csv", duplicate_columns)
    _write_csv(encoding_frame, output / "header_encoding_suspects.csv", encoding_columns)
    _write_csv(presence_frame, output / "candidate_series_partition_presence.csv", list(presence_frame.columns))

    input_paths = [bronze_path, silver_path]
    if raw_files:
        raw_input_paths = [
            Path(item).expanduser().resolve()
            for item in raw_files
        ]
        input_paths.extend(path for path in raw_input_paths if path.is_file())
    output_paths = [
        output / "schema_partition_summary.csv",
        output / "schema_transition_events.csv",
        output / "duplicate_header_positions.csv",
        output / "header_encoding_suspects.csv",
        output / "candidate_series_partition_presence.csv",
        output / "duplicate_header_value_comparison.csv",
        output / "duplicate_header_value_difference_samples.csv",
    ]
    report = {
        "dataset_id": "P02_COES_HEADER_SCHEMA_EVOLUTION_AUDIT",
        "status": status,
        "partition_order": partition_order,
        "partition_inventory_pass": inventory_pass,
        "missing_partition_files": missing_files,
        "unexpected_partition_files": unexpected_files,
        "bronze_measurement_columns": len(bronze),
        "silver_candidate_series": len(silver),
        "candidate_series_presence_rows": len(candidate_presence_rows),
        "candidate_presence_reconciliation_pass": presence_reconciliation_pass,
        "candidate_series_missing_from_presence_audit": missing_presence_series,
        "candidate_series_unexpected_in_presence_audit": unexpected_presence_series,
        "candidate_presence_pattern_rows_total": presence_pattern_rows_total,
        "candidate_partition_presence_pattern_counts": dict(sorted(presence_pattern_counts.items())),
        "candidate_series_with_no_known_partition": int(
            (presence_frame["partition_presence_pattern"].astype(str) == "00000").sum()
        ) if not presence_frame.empty else 0,
        "silver_source_mapping_count": len(silver_by_position),
        "exact_bronze_silver_source_columns": len(source_keys & silver_keys) - len(header_mismatches),
        "missing_silver_mappings": len(missing_silver_mappings),
        "extra_silver_mappings": len(extra_silver_mappings),
        "header_mismatches": len(header_mismatches),
        "malformed_silver_mappings": len(malformed_mappings),
        "schema_transition_events": len(transitions),
        "duplicate_header_groups": len(duplicate_rows),
        "duplicate_header_value_comparison_status": duplicate_value_status,
        "duplicate_header_value_pairs_compared": len([
            row for row in duplicate_value_rows
            if row["comparison_status"] != "RAW_FILE_MISSING"
        ]),
        "duplicate_header_pairs_identical_raw_values": int(sum(
            bool(row["all_raw_values_identical"]) for row in duplicate_value_rows
        )),
        "duplicate_header_pairs_with_different_values": int(sum(
            row["comparison_status"] == "DUPLICATE_HEADER_VALUES_DIFFER"
            for row in duplicate_value_rows
        )),
        "duplicate_header_raw_files_missing": missing_duplicate_raw_files,
        "mojibake_suspect_columns": len(encoding_rows),
        "automatic_header_repairs_applied": 0,
        "series_with_presence_in_all_partitions": int(
            sum(row["source_file_count"] == len(partition_order) for row in candidate_presence_rows)
        ),
        "series_present_in_one_partition_only": int(
            sum(row["source_file_count"] == 1 for row in candidate_presence_rows)
        ),
        "input_fingerprints": {
            path.name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for path in input_paths
        },
        "outputs": {
            path.name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for path in output_paths
        },
        "promotion": {
            "header_identity_verified": False,
            "physical_meter_identity_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
        "interpretation": (
            "This audit measures schema presence, duplicate physical columns, candidate "
            "series coverage and possible text-encoding corruption. Added/removed columns "
            "are not proof of plant commissioning, retirement, ownership transfer or meter "
            "replacement. A repair_candidate_only value is never written back to RAW/Bronze/Silver."
        ),
        "limitations": [
            "A normalized label and duplicate occurrence remain a technical candidate key, not a COES physical identity.",
            "A column appearing/disappearing between exports does not establish an asset entering/leaving service.",
            "A suggested cp1252/latin-1 to UTF-8 repair requires confirmation against the original export bytes or authoritative name.",
            "No similarity-based merge, fuzzy crosswalk, header rewrite, value transformation or training promotion is performed.",
        ],
    }
    report_path = output / "schema_evolution_audit.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--bronze-config", default="configs/coes_wide_exports_2018_2026.yaml")
    parser.add_argument("--silver-config", default="configs/coes_interval_silver_2018_2026.yaml")
    parser.add_argument("--output-dir", default="outputs/coes_schema_evolution_2018_2026")
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    bronze_config_path = root / args.bronze_config
    silver_config_path = root / args.silver_config
    bronze_config = yaml.safe_load(bronze_config_path.read_text(encoding="utf-8"))
    silver_config = yaml.safe_load(silver_config_path.read_text(encoding="utf-8"))
    bronze_catalog = root / bronze_config["output_dir"] / "bronze_series_catalog.csv"
    silver_catalog = root / silver_config["output_dir"] / "silver_coes_series_catalog.csv"
    partition_order = [Path(item).name for item in bronze_config["inputs"]]
    report = audit_coes_schema_evolution(
        bronze_catalog,
        silver_catalog,
        partition_order,
        root / args.output_dir,
    )
    summary = {
        "status": report["status"],
        "report": str((root / args.output_dir / "schema_evolution_audit.json").relative_to(root)),
        "partitions": len(partition_order),
        "bronze_measurement_columns": report["bronze_measurement_columns"],
        "silver_candidate_series": report["silver_candidate_series"],
        "exact_bronze_silver_source_columns": report["exact_bronze_silver_source_columns"],
        "schema_transition_events": report["schema_transition_events"],
        "duplicate_header_groups": report["duplicate_header_groups"],
        "mojibake_suspect_columns": report["mojibake_suspect_columns"],
        "automatic_header_repairs_applied": report["automatic_header_repairs_applied"],
        "gold_authorized": False,
        "training_authorized": False,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["status"] in {
        "PASS_SCHEMA_STABLE",
        "REVIEW_REQUIRED_SCHEMA_DRIFT_DUPLICATES_OR_ENCODING",
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
