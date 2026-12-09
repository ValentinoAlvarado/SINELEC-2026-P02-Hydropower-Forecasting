"""Reconcile COES Bronze positional columns with Silver candidate mappings.

This is a lineage audit, not a physical-identity resolver. It reads only compact
catalogues and manifests; source CSVs and Silver data products remain untouched.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


BRONZE_REQUIRED = {
    "source_file",
    "source_column_position",
    "source_series_id",
    "source_series_label",
}
SILVER_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "normalised_header_candidate",
    "duplicate_label_occurrence",
    "source_column_mappings",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normalise_label(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _candidate_id(normalised_label: str, occurrence: int) -> str:
    payload = f"{normalised_label}\0{occurrence}".encode("utf-8")
    return "s_" + hashlib.sha256(payload).hexdigest()[:16]


def _read_mappings(value: Any, series_id: str) -> list[dict[str, Any]]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid source_column_mappings JSON for {series_id}: {exc}"
            ) from exc
    else:
        parsed = value
    if not isinstance(parsed, list):
        raise ValueError(
            f"source_column_mappings for {series_id} must be a JSON array."
        )
    mappings: list[dict[str, Any]] = []
    for index, item in enumerate(parsed):
        if not isinstance(item, dict):
            raise ValueError(
                f"Mapping {index} for {series_id} must be a JSON object."
            )
        required = {"source_file", "source_column_position", "source_header"}
        absent = required - set(item)
        if absent:
            raise ValueError(
                f"Mapping {index} for {series_id} is missing {sorted(absent)}."
            )
        mappings.append(item)
    return mappings


def _manifest_index(
    items: Any, *, file_key: str, manifest_name: str
) -> dict[str, dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError(f"{manifest_name} must contain a list of file records.")
    index: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict) or not item.get(file_key):
            raise ValueError(f"Invalid file record in {manifest_name}: {item!r}")
        name = str(item[file_key])
        if name in index:
            raise ValueError(f"Duplicate file {name!r} in {manifest_name}.")
        index[name] = item
    return index


def _audit_partition_provenance(
    bronze_manifest: dict[str, Any],
    silver_manifest: dict[str, Any],
) -> pd.DataFrame:
    bronze_files = _manifest_index(
        bronze_manifest.get("files"), file_key="source_file",
        manifest_name="Bronze manifest",
    )
    silver_files = _manifest_index(
        silver_manifest.get("input_files"), file_key="file",
        manifest_name="Silver manifest",
    )
    records: list[dict[str, Any]] = []
    for name in sorted(set(bronze_files) | set(silver_files)):
        bronze = bronze_files.get(name, {})
        silver = silver_files.get(name, {})
        bronze_hash = bronze.get("sha256")
        silver_hash = silver.get("sha256")
        bronze_bytes = bronze.get("bytes")
        silver_bytes = silver.get("bytes")
        hash_match = bool(bronze_hash and silver_hash and bronze_hash == silver_hash)
        bytes_match = (
            bronze_bytes is not None and silver_bytes is not None
            and int(bronze_bytes) == int(silver_bytes)
        )
        present_both = name in bronze_files and name in silver_files
        records.append({
            "source_file": name,
            "present_in_bronze_manifest": name in bronze_files,
            "present_in_silver_manifest": name in silver_files,
            "bronze_bytes": bronze_bytes,
            "silver_bytes": silver_bytes,
            "bytes_match": bytes_match,
            "bronze_sha256": bronze_hash,
            "silver_sha256": silver_hash,
            "sha256_match": hash_match,
            "status": (
                "MATCH" if present_both and hash_match and bytes_match
                else "HOLD_MISSING_OR_DIFFERENT_PROVENANCE"
            ),
        })
    return pd.DataFrame(records)


def reconcile_bronze_silver_catalogs(
    bronze_dir: str | Path,
    silver_dir: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Reconcile every Bronze file/column position against Silver source mappings."""
    bronze_root = Path(bronze_dir).expanduser().resolve()
    silver_root = Path(silver_dir).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    paths = {
        "bronze_catalog": bronze_root / "bronze_series_catalog.csv",
        "bronze_manifest": bronze_root / "bronze_manifest.json",
        "silver_catalog": silver_root / "silver_coes_series_catalog.csv",
        "silver_manifest": silver_root / "silver_manifest.json",
    }
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing reconciliation input(s): " + ", ".join(missing))

    bronze_catalog = pd.read_csv(paths["bronze_catalog"], low_memory=False, keep_default_na=False)
    silver_catalog = pd.read_csv(paths["silver_catalog"], low_memory=False, keep_default_na=False)
    for name, frame, required in (
        ("Bronze catalog", bronze_catalog, BRONZE_REQUIRED),
        ("Silver catalog", silver_catalog, SILVER_REQUIRED),
    ):
        absent = sorted(required - set(frame.columns))
        if absent:
            raise ValueError(f"{name} is missing required columns: {absent}")
    if bronze_catalog.duplicated(["source_file", "source_column_position"]).any():
        raise ValueError("Bronze catalog has duplicate file/column-position keys.")
    if silver_catalog["source_series_id"].duplicated().any():
        raise ValueError("Silver catalog has duplicate source_series_id values.")

    bronze_manifest = json.loads(paths["bronze_manifest"].read_text(encoding="utf-8"))
    silver_manifest = json.loads(paths["silver_manifest"].read_text(encoding="utf-8"))
    partition_audit = _audit_partition_provenance(
        bronze_manifest, silver_manifest
    )

    bronze_by_position: dict[tuple[str, int], dict[str, Any]] = {}
    for row in bronze_catalog.to_dict("records"):
        key = (str(row["source_file"]), int(row["source_column_position"]))
        bronze_by_position[key] = row

    silver_by_position: dict[tuple[str, int], list[dict[str, Any]]] = {}
    candidate_rows: list[dict[str, Any]] = []
    silver_mapping_count = 0
    for row in silver_catalog.to_dict("records"):
        series_id = str(row["source_series_id"])
        mappings = _read_mappings(row["source_column_mappings"], series_id)
        occurrence = int(row["duplicate_label_occurrence"])
        normalised = str(row["normalised_header_candidate"])
        expected_id = _candidate_id(normalised, occurrence)
        mapping_headers = set()
        mapping_files = set()
        malformed_mapping_positions = 0
        for mapping in mappings:
            source_file = str(mapping["source_file"])
            try:
                position = int(mapping["source_column_position"])
            except (TypeError, ValueError):
                malformed_mapping_positions += 1
                continue
            header = str(mapping["source_header"] or "").strip()
            mapping_headers.add(_normalise_label(header))
            mapping_files.add(source_file)
            key = (source_file, position)
            silver_by_position.setdefault(key, []).append({
                "source_series_id": series_id,
                "source_series_label_candidate": row["source_series_label_candidate"],
                "source_header": header,
                "duplicate_label_occurrence": occurrence,
            })
        silver_mapping_count += len(mappings)
        nonblank_headers = {value for value in mapping_headers if value}
        header_consistent = (
            not nonblank_headers or nonblank_headers == {normalised}
        )
        id_matches = series_id == expected_id
        candidate_rows.append({
            "source_series_id": series_id,
            "source_series_label_candidate": row["source_series_label_candidate"],
            "normalised_header_candidate": normalised,
            "duplicate_label_occurrence": occurrence,
            "expected_source_series_id": expected_id,
            "candidate_id_matches_hash": id_matches,
            "source_mapping_count": len(mappings),
            "source_file_count": len(mapping_files),
            "source_files": ";".join(sorted(mapping_files)),
            "distinct_normalised_mapping_headers": len(nonblank_headers),
            "mapping_headers_consistent_with_candidate": header_consistent,
            "malformed_mapping_positions": malformed_mapping_positions,
            "identity_audit_status": (
                "PASS_CANDIDATE_KEY_ONLY"
                if id_matches and header_consistent and malformed_mapping_positions == 0
                else "HOLD_CANDIDATE_KEY_OR_HEADER_MISMATCH"
            ),
        })

    column_records: list[dict[str, Any]] = []
    matched_exact = 0
    matched_normalised_only = 0
    missing_silver_mapping = 0
    duplicate_silver_mapping = 0
    for key, bronze in bronze_by_position.items():
        matches = silver_by_position.get(key, [])
        bronze_label = str(bronze["source_series_label"] or "").strip()
        if len(matches) == 0:
            status = "MISSING_IN_SILVER"
            silver_ids = []
            silver_headers = []
            exact_match = False
            normalised_match = False
            missing_silver_mapping += 1
        elif len(matches) > 1:
            status = "DUPLICATE_SILVER_MAPPINGS_FOR_POSITION"
            silver_ids = [item["source_series_id"] for item in matches]
            silver_headers = [item["source_header"] for item in matches]
            exact_match = False
            normalised_match = False
            duplicate_silver_mapping += 1
        else:
            match = matches[0]
            silver_header = str(match["source_header"])
            exact_match = bronze_label == silver_header
            normalised_match = (
                _normalise_label(bronze_label) == _normalise_label(silver_header)
            )
            silver_ids = [match["source_series_id"]]
            silver_headers = [silver_header]
            if exact_match:
                status = "MATCHED_EXACT_POSITION_AND_HEADER"
                matched_exact += 1
            elif normalised_match:
                status = "MATCHED_POSITION_NORMALISED_HEADER_ONLY"
                matched_normalised_only += 1
            else:
                status = "MATCHED_POSITION_HEADER_MISMATCH"
        column_records.append({
            "source_file": key[0],
            "source_column_position": key[1],
            "bronze_source_series_id": bronze["source_series_id"],
            "bronze_source_series_label": bronze_label,
            "silver_source_series_ids": ";".join(silver_ids),
            "silver_source_headers": " || ".join(silver_headers),
            "exact_header_match": exact_match,
            "normalised_header_match": normalised_match,
            "reconciliation_status": status,
        })

    bronze_positions = set(bronze_by_position)
    mapping_only_positions = sorted(set(silver_by_position) - bronze_positions)
    mapping_only_records = []
    for source_file, position in mapping_only_positions:
        for item in silver_by_position[(source_file, position)]:
            mapping_only_records.append({
                "source_file": source_file,
                "source_column_position": position,
                "source_series_id": item["source_series_id"],
                "source_header": item["source_header"],
                "status": "SILVER_MAPPING_WITHOUT_BRONZE_COLUMN",
            })

    columns = pd.DataFrame(column_records)
    candidates = pd.DataFrame(candidate_rows)
    mapping_only = pd.DataFrame(mapping_only_records, columns=[
        "source_file", "source_column_position", "source_series_id",
        "source_header", "status",
    ])
    outputs = {
        "column_reconciliation": output / "coes_bronze_silver_column_reconciliation.csv",
        "candidate_identity_audit": output / "coes_candidate_identity_audit.csv",
        "partition_provenance_audit": output / "coes_partition_provenance_audit.csv",
        "silver_mappings_without_bronze": output / "coes_silver_mappings_without_bronze.csv",
    }
    columns.to_csv(outputs["column_reconciliation"], index=False)
    candidates.to_csv(outputs["candidate_identity_audit"], index=False)
    partition_audit.to_csv(outputs["partition_provenance_audit"], index=False)
    mapping_only.to_csv(outputs["silver_mappings_without_bronze"], index=False)

    provenance_matches = int(
        partition_audit["status"].eq("MATCH").sum()
    ) if not partition_audit.empty else 0
    provenance_mismatches = int(len(partition_audit) - provenance_matches)
    id_mismatches = int((~candidates["candidate_id_matches_hash"]).sum())
    header_inconsistencies = int(
        (~candidates["mapping_headers_consistent_with_candidate"]).sum()
    )
    exact_column_coverage = (
        matched_exact == len(bronze_catalog)
        and silver_mapping_count == len(bronze_catalog)
        and not matched_normalised_only
        and not missing_silver_mapping
        and not duplicate_silver_mapping
        and not mapping_only_records
    )
    status = (
        "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY"
        if exact_column_coverage
        and provenance_mismatches == 0
        and id_mismatches == 0
        and header_inconsistencies == 0
        else "HOLD_LINEAGE_REVIEW_REQUIRED"
    )

    summary: dict[str, Any] = {
        "dataset_id": "P02_COES_BRONZE_SILVER_CATALOG_RECONCILIATION",
        "status": status,
        "bronze_measurement_columns": int(len(bronze_catalog)),
        "silver_candidate_series": int(len(silver_catalog)),
        "silver_source_mapping_count": int(silver_mapping_count),
        "matched_exact_position_and_header": int(matched_exact),
        "matched_position_normalised_header_only": int(matched_normalised_only),
        "missing_silver_mappings": int(missing_silver_mapping),
        "duplicate_silver_mapping_positions": int(duplicate_silver_mapping),
        "silver_mappings_without_bronze_column": int(len(mapping_only_records)),
        "candidate_id_hash_mismatches": id_mismatches,
        "candidate_mapping_header_inconsistencies": header_inconsistencies,
        "partition_manifest_matches": provenance_matches,
        "partition_manifest_mismatches": provenance_mismatches,
        "physical_series_identity_verified": False,
        "plant_or_unit_crosswalk_authorized": False,
        "daily_energy_derived": False,
        "gold_authorized": False,
        "training_authorized": False,
        "interpretation": (
            "A PASS validates Bronze-to-Silver file/column lineage and the deterministic "
            "candidate-key implementation only. It does not identify a COES meter, "
            "generating unit or plant, and does not validate MW semantics."
        ),
        "input_files": {
            name: {
                "path": str(path.relative_to(Path.cwd()))
                if path.is_relative_to(Path.cwd()) else str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in paths.items()
        },
        "outputs": {
            name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in outputs.items()
        },
        "limitations": [
            "Series IDs remain deterministic header candidates, not physical meter IDs.",
            "Header/position reconciliation does not verify COES export filters or source units.",
            "Timestamp boundaries, time zone semantics and interval statistic remain unverified.",
            "No zero, missing, negative or source observation is removed or imputed.",
        ],
    }
    summary_path = output / "coes_catalog_reconciliation_manifest.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
