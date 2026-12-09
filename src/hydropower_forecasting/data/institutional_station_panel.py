"""Standardize ANA/SENAMHI station observations with explicit basin crosswalks."""
from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from hydropower_forecasting.data.institutional_crosswalk import validate_rows


class InstitutionalStationPanelError(ValueError):
    """Station observations or crosswalk do not meet the documented contract."""


DATASET_SOURCE_SYSTEM = {
    "ana_snirh_station_observations": ("ana_snirh", "ANA", "ana_station_to_basin"),
    "senamhi_station_observations": (
        "senamhi_hydrometeorology", "SENAMHI", "senamhi_station_to_basin"
    ),
}

OUTPUT_COLUMNS = [
    "dataset_id", "source_id", "source_record_id", "entity_key", "entity_id",
    "spatial_id", "spatial_id_type", "source_spatial_id_type", "source_spatial_ids",
    "crosswalk_id", "crosswalk_version", "crosswalk_evidence_ref",
    "entity_mapping_method", "variable", "value", "unit", "observed_at", "available_at",
    "quality_flag", "source_sha256", "crosswalk_valid_from", "crosswalk_valid_to",
]


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(kind: str, path: Path) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"{kind} file does not exist: {resolved}")
    return {
        "kind": kind,
        "path": str(resolved),
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _resolve_sidecar_output(value: str, root: Path) -> Path:
    candidate = Path(value)
    return candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()


def _load_silver(
    normalized_path: Path, sidecar_path: Path, root: Path
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if not normalized_path.is_file():
        raise FileNotFoundError(normalized_path)
    if not sidecar_path.is_file():
        raise FileNotFoundError(f"Normalizer sidecar is required: {sidecar_path}")
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    expected_output = sidecar.get("output")
    if not expected_output or _resolve_sidecar_output(str(expected_output), root) != normalized_path.resolve():
        raise InstitutionalStationPanelError(
            "Normalizer sidecar does not refer to the selected normalized CSV."
        )
    if (
        sidecar.get("output_bytes") != normalized_path.stat().st_size
        or sidecar.get("output_sha256") != sha256_file(normalized_path)
    ):
        raise InstitutionalStationPanelError(
            "Normalized CSV differs from the checksum/byte size in its sidecar."
        )
    required = {
        "dataset_id", "source_id", "source_record_id", "station_id", "variable",
        "value", "unit", "observed_at", "available_at", "quality_flag", "source_sha256",
    }
    frame = pd.read_csv(normalized_path, dtype=str, keep_default_na=False)
    missing = sorted(required - set(frame.columns))
    if missing:
        raise InstitutionalStationPanelError(
            f"Normalized station Silver is missing required columns: {missing}"
        )
    if frame.empty:
        raise InstitutionalStationPanelError("Normalized station Silver has no records.")
    if frame["dataset_id"].nunique() != 1 or frame["source_id"].nunique() != 1:
        raise InstitutionalStationPanelError(
            "One normalized input file must contain one dataset_id/source_id."
        )
    dataset_id = str(sidecar.get("dataset_id") or "")
    source_id = str(sidecar.get("source_id") or "")
    if frame["dataset_id"].iloc[0] != dataset_id or frame["source_id"].iloc[0] != source_id:
        raise InstitutionalStationPanelError(
            "Normalized CSV dataset/source IDs do not match the normalizer sidecar."
        )
    if dataset_id not in DATASET_SOURCE_SYSTEM:
        raise InstitutionalStationPanelError(f"Unsupported institutional dataset_id: {dataset_id!r}")
    expected_source_id, _, _ = DATASET_SOURCE_SYSTEM[dataset_id]
    if source_id != expected_source_id:
        raise InstitutionalStationPanelError(
            f"{dataset_id} requires source_id={expected_source_id!r}, not {source_id!r}."
        )
    if frame["source_record_id"].str.strip().eq("").any():
        raise InstitutionalStationPanelError(
            "Normalized station records require persistent source_record_id."
        )
    if frame["source_record_id"].duplicated().any():
        raise InstitutionalStationPanelError(
            "source_record_id is not unique in normalized station Silver."
        )
    timezone = str(sidecar.get("timezone_used") or "")
    if not timezone:
        raise InstitutionalStationPanelError("Normalizer sidecar has no source timezone.")
    return frame, sidecar


def _load_validated_station_edges(
    crosswalk_path: Path, source_system: str, relationship: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    with crosswalk_path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    required_header = {
        "source_system", "source_entity_id", "relationship", "basin_id", "crosswalk_id",
        "crosswalk_version", "method", "evidence_reference", "hydrographic_evidence_reference",
        "valid_from", "valid_to", "reviewer", "reviewed_at", "status",
    }
    header = set(rows[0]) if rows else set()
    missing_header = sorted(required_header - header)
    if missing_header:
        raise InstitutionalStationPanelError(
            f"Institutional crosswalk is missing columns: {missing_header}"
        )

    station_rows = [
        row for row in rows
        if str(row.get("source_system", "")).strip().upper() == source_system
        and str(row.get("relationship", "")).strip().lower() == relationship
    ]
    validated_rows = [
        row for row in station_rows
        if str(row.get("status", "")).strip().upper() == "VALIDATED"
    ]
    if not validated_rows:
        return [], {
            "status": "HOLD_NO_VALIDATED_STATION_BASIN_LINK",
            "source_system": source_system,
            "relationship": relationship,
            "candidate_or_held_edges": len(station_rows),
            "validated_edges": 0,
            "validation_errors": [],
        }

    report = validate_rows(validated_rows)
    errors = list(report.get("errors") or [])
    for index, row in enumerate(validated_rows, start=2):
        if not str(row.get("crosswalk_id") or "").strip():
            errors.append({"row": index, "error": "crosswalk_id_missing"})
        if not str(row.get("crosswalk_version") or "").strip():
            errors.append({"row": index, "error": "crosswalk_version_missing"})
        try:
            start = pd.Timestamp(row.get("valid_from"))
            end = pd.Timestamp(row.get("valid_to"))
            if pd.isna(start) or pd.isna(end) or start > end:
                raise ValueError
        except (TypeError, ValueError):
            errors.append({"row": index, "error": "station_basin_link_requires_valid_from_valid_to"})
        if not str(row.get("evidence_reference") or "").strip() or not str(
            row.get("hydrographic_evidence_reference") or ""
        ).strip():
            errors.append({"row": index, "error": "crosswalk_evidence_reference_missing"})

    if errors or report.get("validated_links") != len(validated_rows):
        raise InstitutionalStationPanelError(
            "Validated station-to-basin crosswalk rows fail evidence/validity checks: "
            + json.dumps(errors, ensure_ascii=False)
        )

    station_edges: dict[str, list[dict[str, Any]]] = {}
    for row in validated_rows:
        station_id = str(row["source_entity_id"]).strip()
        if not station_id:
            raise InstitutionalStationPanelError(
                "Validated station crosswalk has an empty source_entity_id."
            )
        edge = {
            "basin_id": str(row["basin_id"]).strip(),
            "crosswalk_id": str(row["crosswalk_id"]).strip(),
            "crosswalk_version": str(row["crosswalk_version"]).strip(),
            "crosswalk_evidence_ref": (
                f"{str(row['evidence_reference']).strip()} | "
                f"{str(row['hydrographic_evidence_reference']).strip()}"
            ),
            "method": str(row["method"]).strip(),
            "valid_from": pd.Timestamp(row["valid_from"]).date(),
            "valid_to": pd.Timestamp(row["valid_to"]).date(),
        }
        station_edges.setdefault(station_id, []).append(edge)

    for station_id, edges in station_edges.items():
        ordered = sorted(edges, key=lambda item: item["valid_from"])
        for left, right in zip(ordered, ordered[1:]):
            if right["valid_from"] <= left["valid_to"]:
                raise InstitutionalStationPanelError(
                    f"Overlapping validated basin links for station {station_id!r}; "
                    "resolve the historical crosswalk before standardization."
                )
        station_edges[station_id] = ordered

    flattened = [
        {"station_id": station_id, **edge}
        for station_id, edges in station_edges.items()
        for edge in edges
    ]
    return flattened, {
        "status": "VALIDATED",
        "source_system": source_system,
        "relationship": relationship,
        "candidate_or_held_edges": len(station_rows) - len(validated_rows),
        "validated_edges": len(validated_rows),
        "validated_station_count": len(station_edges),
        "validation_errors": [],
    }


def standardize_institutional_station_observations(
    normalized_silver_path: str | Path,
    crosswalk_path: str | Path,
    *,
    output_dir: str | Path | None = None,
    normalizer_sidecar_path: str | Path | None = None,
    repo_root: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[3]
    normalized_path = Path(normalized_silver_path).expanduser().resolve()
    sidecar_path = (
        Path(normalizer_sidecar_path).expanduser().resolve()
        if normalizer_sidecar_path
        else normalized_path.with_suffix(".manifest.json")
    )
    crosswalk_file = Path(crosswalk_path).expanduser().resolve()
    if not crosswalk_file.is_file():
        raise FileNotFoundError(crosswalk_file)

    frame, source_manifest = _load_silver(normalized_path, sidecar_path, root)
    dataset_id = str(source_manifest["dataset_id"])
    source_id, source_system, relationship = DATASET_SOURCE_SYSTEM[dataset_id]
    edges, crosswalk_report = _load_validated_station_edges(
        crosswalk_file, source_system, relationship
    )

    validator_file = Path(__file__).with_name("institutional_crosswalk.py")
    inputs = [
        _fingerprint("normalized_silver", normalized_path),
        _fingerprint("normalizer_sidecar", sidecar_path),
        _fingerprint("institutional_crosswalk", crosswalk_file),
        _fingerprint("builder_module", Path(__file__)),
        _fingerprint("crosswalk_validator", validator_file),
    ]
    recipe = {
        "contract_version": "1.0.0",
        "dataset_id": dataset_id,
        "source_id": source_id,
        "source_system": source_system,
        "relationship": relationship,
        "source_timezone": source_manifest["timezone_used"],
        "crosswalk_status": crosswalk_report["status"],
        "inputs": inputs,
    }
    signature = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    destination_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir else root / "data/interim/external/silver/institutional_stations"
    )
    destination_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{dataset_id}_{signature[:12]}"
    output_path = destination_dir / f"{stem}.csv"
    unresolved_path = destination_dir / f"{stem}.unresolved.csv"
    manifest_path = destination_dir / f"{stem}.manifest.json"

    if output_path.exists() or unresolved_path.exists() or manifest_path.exists():
        if output_path.is_file() and unresolved_path.is_file() and manifest_path.is_file():
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
            outputs = cached.get("outputs") or {}
            cache_ok = cached.get("recipe_signature") == signature
            for key, path in (
                ("standardized_silver", output_path), ("unresolved", unresolved_path)
            ):
                record = outputs.get(key) or {}
                cache_ok = cache_ok and (
                    record.get("bytes") == path.stat().st_size
                    and record.get("sha256") == sha256_file(path)
                )
            if cache_ok:
                cached["execution_status"] = "REUSED_VALID_CACHE"
                return cached
        raise FileExistsError(
            "Institutional station Silver exists with a different recipe or invalid checksum; "
            "preserve it and review the signature before changing output_dir."
        )

    standard_rows: list[dict[str, Any]] = []
    unresolved_rows: list[dict[str, Any]] = []
    event_times = pd.to_datetime(frame["observed_at"], utc=True, errors="coerce")
    if event_times.isna().any():
        raise InstitutionalStationPanelError("Normalized Silver has invalid observed_at timestamps.")
    timezone = str(source_manifest["timezone_used"])

    for position, (_, row) in enumerate(frame.iterrows(), start=2):
        station_id = str(row["station_id"]).strip()
        observed_at = pd.Timestamp(row["observed_at"])
        event_date = observed_at.tz_convert(timezone).date()
        candidates = [
            edge for edge in edges
            if edge["station_id"] == station_id
            and edge["valid_from"] <= event_date <= edge["valid_to"]
        ]
        if len(candidates) != 1:
            unresolved = row.to_dict()
            unresolved["resolution_status"] = (
                "NO_VALIDATED_STATION_BASIN_LINK" if not candidates
                else "AMBIGUOUS_VALIDATED_STATION_BASIN_LINK"
            )
            unresolved_rows.append(unresolved)
            if len(candidates) > 1:
                raise InstitutionalStationPanelError(
                    f"Multiple validated basin links selected for station {station_id!r} "
                    f"at {event_date}."
                )
            continue

        edge = candidates[0]
        available_at = str(row["available_at"]).strip()
        if available_at:
            available_stamp = pd.to_datetime(available_at, utc=True, errors="raise")
            if available_stamp < observed_at.tz_convert("UTC"):
                raise InstitutionalStationPanelError(
                    f"available_at precedes observed_at at normalized source row {position}."
                )
            available_value = available_stamp.isoformat()
        else:
            # Do not replace missing historical release time with retrieval time.
            available_value = ""

        numeric_value = pd.to_numeric(row["value"], errors="coerce")
        standard_rows.append({
            "dataset_id": dataset_id,
            "source_id": source_id,
            "source_record_id": str(row["source_record_id"]),
            "entity_key": "basin_id",
            "entity_id": edge["basin_id"],
            "spatial_id": station_id,
            "spatial_id_type": "station_id",
            "source_spatial_id_type": "station_id",
            "source_spatial_ids": json.dumps([station_id], separators=(",", ":")),
            "crosswalk_id": edge["crosswalk_id"],
            "crosswalk_version": edge["crosswalk_version"],
            "crosswalk_evidence_ref": edge["crosswalk_evidence_ref"],
            "entity_mapping_method": edge["method"],
            "variable": str(row["variable"]),
            "value": float(numeric_value) if pd.notna(numeric_value) else float("nan"),
            "unit": str(row["unit"]),
            "observed_at": observed_at.tz_convert("UTC").isoformat(),
            "available_at": available_value,
            "quality_flag": str(row["quality_flag"]),
            "source_sha256": str(row["source_sha256"]),
            "crosswalk_valid_from": edge["valid_from"].isoformat(),
            "crosswalk_valid_to": edge["valid_to"].isoformat(),
        })

    standard = pd.DataFrame.from_records(standard_rows, columns=OUTPUT_COLUMNS)
    unresolved = pd.DataFrame.from_records(unresolved_rows)
    temporary_standard = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_unresolved = unresolved_path.with_suffix(unresolved_path.suffix + ".tmp")
    standard.to_csv(temporary_standard, index=False, na_rep="")
    unresolved.to_csv(temporary_unresolved, index=False, na_rep="")
    os.replace(temporary_standard, output_path)
    os.replace(temporary_unresolved, unresolved_path)

    outputs = {
        "standardized_silver": {
            "path": str(output_path.resolve()),
            "bytes": output_path.stat().st_size,
            "sha256": sha256_file(output_path),
        },
        "unresolved": {
            "path": str(unresolved_path.resolve()),
            "bytes": unresolved_path.stat().st_size,
            "sha256": sha256_file(unresolved_path),
        },
    }
    report = {
        "dataset_id": dataset_id,
        "source_id": source_id,
        "status": "BUILT_CANDIDATE_SILVER" if standard_rows else "HOLD_NO_RESOLVED_STATION_RECORDS",
        "execution_status": "BUILT",
        "source_system": source_system,
        "crosswalk": crosswalk_report,
        "input_files": inputs,
        "recipe": recipe,
        "recipe_signature": signature,
        "rows_input": int(len(frame)),
        "rows_standardized": int(len(standard)),
        "rows_unresolved": int(len(unresolved)),
        "rows_missing_value_preserved": int(
            pd.to_numeric(standard["value"], errors="coerce").isna().sum()
        ) if not standard.empty else 0,
        "rows_missing_available_at_preserved": int(
            standard["available_at"].astype(str).str.strip().eq("").sum()
        ) if not standard.empty else 0,
        "crosswalk_edge_used": relationship,
        "outputs": outputs,
        "gold_authorized": False,
        "training_authorized": False,
        "panel_use_note": (
            "Only VALIDATED station-to-basin edges covering the observation event date "
            "are applied. Missing available_at/value remain missing. Dataset rights, "
            "panel_eligible and max_event_age gates are independent."
        ),
    }
    temporary_manifest = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    temporary_manifest.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary_manifest, manifest_path)
    return report
