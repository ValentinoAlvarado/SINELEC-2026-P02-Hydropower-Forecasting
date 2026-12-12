"""Build exact COES measurement-point catalogue candidates for selected hydropower assets.

The catalogue's Equicodi is matched exactly to COES central/unit equipment IDs.
A point-to-equipment code match is not proof of metering boundary, measurement
statistic, engineering unit, temporal availability, or research-use permission.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

POINT_CATALOG_API = "https://appserver.coes.org.pe/waMediciones/api/Mediciones"
POINT_CATALOG_DOC = "https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones"

CENTRAL_ATTACHED = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
UNIT_ATTACHED = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"

CENTRAL_BRIDGE_REQUIRED = {
    "source_series_id", "static_bridge_status", "candidate_central_element_id",
}
UNIT_BRIDGE_REQUIRED = {
    "source_series_id", "unit_static_bridge_status",
    "candidate_central_element_id", "candidate_unit_element_id",
    "candidate_equicodi", "candidate_unit_ficha_id",
}
METADATA_REQUIRED = {
    "entity_type", "entity_id", "entity_name", "company", "ficha_id",
}


def _read_csv(path: str | Path, required: set[str], label: str) -> list[dict[str, str]]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Missing {label}: {source}")
    with source.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{label} has no header: {source}")
        missing = sorted(required - set(reader.fieldnames))
        if missing:
            raise ValueError(f"{label} missing required columns: {missing}")
        return list(reader)


def _read_point_catalog(path: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Missing COES point catalogue RAW: {source}")
    raw = source.read_bytes()
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, list):
        raise ValueError("COES point catalogue must be a JSON array.")

    rows: list[dict[str, Any]] = []
    for index, raw_row in enumerate(payload):
        if not isinstance(raw_row, dict) or "$ref" in raw_row:
            continue
        folded = {str(key).casefold(): value for key, value in raw_row.items()}
        point_value = folded.get("ptomedicodi")
        equipment_value = folded.get("equicodi")
        if point_value in (None, "") or equipment_value in (None, ""):
            raise ValueError(
                f"COES point catalogue row {index} is missing Ptomedicodi or Equicodi."
            )
        try:
            point_id = int(str(point_value).strip())
            equipment_id = int(str(equipment_value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"COES point catalogue row {index} has non-integer point/equipment IDs."
            ) from exc
        if point_id <= 0 or equipment_id < 0:
            raise ValueError(
                f"COES point catalogue row {index} has invalid IDs: "
                f"Ptomedicodi={point_id}, Equicodi={equipment_id}."
            )
        rows.append({
            "ptomedicodi": str(point_id),
            "equicodi": equipment_id,
            "point_name": str(folded.get("ptomedielenomb") or "").strip(),
            "point_description": str(folded.get("ptomedidesc") or "").strip(),
            "last_modified_raw": str(folded.get("lastdate") or "").strip(),
            "source_row_index": index,
        })

    if not rows:
        raise ValueError("COES point catalogue contains no usable records.")
    point_ids = [row["ptomedicodi"] for row in rows]
    duplicate_points = sorted(
        point for point, count in Counter(point_ids).items() if count > 1
    )
    if duplicate_points:
        raise ValueError(
            "COES point catalogue contains duplicate Ptomedicodi values: "
            f"{duplicate_points[:20]}"
        )

    audit = {
        "raw_path": str(source),
        "raw_bytes": len(raw),
        "raw_sha256": hashlib.sha256(raw).hexdigest().upper(),
        "raw_array_items": len(payload),
        "usable_catalog_rows": len(rows),
        "unique_ptomedicodi": len(set(point_ids)),
        "unique_equicodi": len({row["equicodi"] for row in rows}),
        "field_names": sorted({key for row in payload if isinstance(row, dict) for key in row}),
    }
    return rows, audit


def _as_int(value: Any, label: str) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer in {label}: {value!r}") from exc
    return parsed


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("\n", encoding="utf-8")
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _file_fingerprint(path: Path) -> dict[str, Any]:
    source = path.expanduser().resolve()
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "path": str(source),
        "bytes": source.stat().st_size,
        "sha256": digest.hexdigest().upper(),
    }


def _bridge_cache_valid(
    manifest_path: Path,
    output_dir: Path,
    input_fingerprints: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if manifest.get("input_fingerprints") != input_fingerprints:
        return None
    fingerprints = manifest.get("output_fingerprints")
    expected_names = {
        "P02_COES_central_point_catalog_candidates.csv",
        "P02_COES_unit_point_catalog_candidates.csv",
        "P02_COES_series_unit_point_candidate_bridge.csv",
        "P02_COES_measurement_point_catalog_bridge_report.md",
    }
    if not isinstance(fingerprints, dict) or set(fingerprints) != expected_names:
        return None
    for name, record in fingerprints.items():
        path = output_dir / name
        if (
            not path.is_file()
            or int(record.get("bytes", -1)) != path.stat().st_size
            or str(record.get("sha256", "")).upper()
            != _file_fingerprint(path)["sha256"]
        ):
            return None
    return manifest


def _point_rows_by_equipment(
    point_rows: list[dict[str, Any]],
) -> dict[int, list[dict[str, Any]]]:
    output: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in point_rows:
        output[int(row["equicodi"])].append(row)
    return dict(output)


def build_measurement_point_bridge(
    point_catalog_path: str | Path,
    central_bridge_path: str | Path,
    unit_bridge_path: str | Path,
    fiche_metadata_path: str | Path,
    output_dir: str | Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Crosswalk catalogue point IDs to central/unit equipment IDs by exact integer key."""
    repository_root = Path(__file__).resolve().parents[3]
    source_paths = {
        "point_catalog": Path(point_catalog_path).expanduser().resolve(),
        "central_bridge": Path(central_bridge_path).expanduser().resolve(),
        "unit_bridge": Path(unit_bridge_path).expanduser().resolve(),
        "fiche_metadata": Path(fiche_metadata_path).expanduser().resolve(),
        "builder_module": Path(__file__).resolve(),
        "builder_cli": repository_root / "scripts/build_coes_measurement_point_bridge.py",
    }
    missing = [str(path) for path in source_paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Measurement-point bridge inputs are missing: {missing}")
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "P02_COES_measurement_point_catalog_bridge_manifest.json"
    input_fingerprints = {
        name: _file_fingerprint(path) for name, path in source_paths.items()
    }
    if not force:
        cached = _bridge_cache_valid(manifest_path, output, input_fingerprints)
        if cached is not None:
            return {
                **cached,
                "execution_status": "REUSED_VALID_CACHE",
                "cache_hit": True,
                "output_dir": str(output),
                "manifest_path": str(manifest_path),
                "report_path": str(output / "P02_COES_measurement_point_catalog_bridge_report.md"),
            }

    point_rows, point_audit = _read_point_catalog(source_paths["point_catalog"])
    central_bridge = _read_csv(
        source_paths["central_bridge"], CENTRAL_BRIDGE_REQUIRED, "COES central static bridge"
    )
    unit_bridge = _read_csv(
        source_paths["unit_bridge"], UNIT_BRIDGE_REQUIRED, "COES unit static bridge"
    )
    metadata = _read_csv(
        source_paths["fiche_metadata"], METADATA_REQUIRED, "COES ficha metadata"
    )

    for frame, label in (
        (central_bridge, "central bridge"),
        (unit_bridge, "unit bridge"),
    ):
        ids = [str(row["source_series_id"]).strip() for row in frame]
        duplicates = sorted(
            value for value, count in Counter(ids).items() if count > 1
        )
        if duplicates:
            raise ValueError(f"{label} contains duplicate source_series_id: {duplicates[:10]}")

    central_series = {
        str(row["source_series_id"]).strip(): row for row in central_bridge
    }
    unit_series = {
        str(row["source_series_id"]).strip(): row for row in unit_bridge
    }
    if set(central_series) != set(unit_series):
        raise ValueError(
            "Central and unit bridge populations differ: "
            f"missing unit={sorted(set(central_series) - set(unit_series))[:10]}, "
            f"missing central={sorted(set(unit_series) - set(central_series))[:10]}"
        )

    central_metadata: dict[int, dict[str, str]] = {}
    unit_metadata: dict[int, dict[str, str]] = {}
    for row in metadata:
        if str(row["entity_type"]).strip().casefold() not in {"central", "unit"}:
            continue
        entity_id = _as_int(row["entity_id"], "fiche_metadata.entity_id")
        target = central_metadata if str(row["entity_type"]).strip().casefold() == "central" else unit_metadata
        if entity_id in target:
            raise ValueError(
                f"Duplicate {row['entity_type']} ficha metadata for entity_id={entity_id}."
            )
        target[entity_id] = row

    by_equipment = _point_rows_by_equipment(point_rows)
    attached_centrals: dict[int, set[str]] = defaultdict(set)
    attached_units: dict[int, dict[str, Any]] = {}
    attached_unit_equicodis: dict[int, int] = {}
    for series_id, central_row in central_series.items():
        if str(central_row["static_bridge_status"]).strip() != CENTRAL_ATTACHED:
            continue
        central_id = _as_int(
            central_row["candidate_central_element_id"],
            "central_bridge.candidate_central_element_id",
        )
        attached_centrals[central_id].add(series_id)

    for series_id, unit_row in unit_series.items():
        if str(unit_row["unit_static_bridge_status"]).strip() != UNIT_ATTACHED:
            continue
        unit_id = _as_int(
            unit_row["candidate_unit_element_id"],
            "unit_bridge.candidate_unit_element_id",
        )
        equicodi = _as_int(
            unit_row["candidate_equicodi"],
            "unit_bridge.candidate_equicodi",
        )
        central_id = _as_int(
            unit_row["candidate_central_element_id"],
            "unit_bridge.candidate_central_element_id",
        )
        if unit_id in attached_units:
            raise ValueError(
                f"One COES unit ficha element is attached to multiple source series: {unit_id}."
            )
        if equicodi in attached_unit_equicodis:
            raise ValueError(
                "One COES Equicodi is attached to multiple source series: "
                f"{equicodi} ({attached_unit_equicodis[equicodi]} and {series_id})."
            )
        attached_unit_equicodis[equicodi] = unit_id
        attached_units[unit_id] = {
            "source_series_id": series_id,
            "central_id": central_id,
            "equicodi": equicodi,
            "unit_ficha_id": _as_int(
                unit_row["candidate_unit_ficha_id"],
                "unit_bridge.candidate_unit_ficha_id",
            ),
        }

    if not attached_centrals:
        raise ValueError("No attached central candidates found in the central static bridge.")
    if not attached_units:
        raise ValueError("No attached unit candidates found in the unit static bridge.")

    central_point_rows: list[dict[str, Any]] = []
    central_point_lookup: dict[int, dict[str, Any]] = {}
    for central_id in sorted(attached_centrals):
        metadata_row = central_metadata.get(central_id, {})
        matches = by_equipment.get(central_id, [])
        status = "HOLD_NO_POINT_CATALOG_RECORD"
        point_id = ""
        point_name = ""
        point_description = ""
        last_modified = ""
        reason = "No point catalogue row has Equicodi equal to this central equipment ID."
        if len(matches) > 1:
            status = "HOLD_MULTIPLE_POINT_CATALOG_RECORDS"
            reason = (
                f"{len(matches)} point catalogue rows share the central Equicodi; "
                "do not select one without further source evidence."
            )
        elif len(matches) == 1:
            match = matches[0]
            status = "CANDIDATE_CENTRAL_EQUIPMENT_POINT_BOUNDARY_UNVERIFIED"
            point_id = str(match["ptomedicodi"])
            point_name = str(match["point_name"])
            point_description = str(match["point_description"])
            last_modified = str(match["last_modified_raw"])
            reason = (
                "Exact Ptomedicodi catalogue row with Equicodi equal to the selected "
                "central ficha ID. The catalogue relation does not prove meter boundary, "
                "data-series linkage, engineering unit or historical validity."
            )
            central_point_lookup[central_id] = {
                "ptomedicodi": point_id,
                "status": status,
                "point_name": point_name,
                "point_description": point_description,
            }
        central_point_rows.append({
            "central_element_id": central_id,
            "central_name_from_ficha": metadata_row.get("entity_name", ""),
            "company_from_ficha": metadata_row.get("company", ""),
            "candidate_ptomedicodi": point_id,
            "catalog_equicodi": central_id if len(matches) == 1 else "",
            "catalog_point_name": point_name,
            "catalog_point_description": point_description,
            "catalog_last_modified_raw": last_modified,
            "catalog_match_count": len(matches),
            "central_point_catalog_status": status,
            "central_point_catalog_reason": reason,
            "measurement_boundary_verified": False,
            "temporal_series_point_link_verified": False,
        })

    unit_point_rows: list[dict[str, Any]] = []
    unit_point_lookup: dict[int, dict[str, Any]] = {}
    for unit_id, unit_info in sorted(attached_units.items()):
        central_id = int(unit_info["central_id"])
        equicodi = int(unit_info["equicodi"])
        metadata_row = unit_metadata.get(unit_id, {})
        matches = by_equipment.get(equicodi, [])
        status = "HOLD_NO_UNIT_POINT_CATALOG_RECORD"
        point_id = ""
        point_name = ""
        point_description = ""
        last_modified = ""
        reason = "No point catalogue row has Equicodi equal to candidate_equicodi from ListaEquipo."
        if len(matches) > 1:
            status = "HOLD_MULTIPLE_POINT_CATALOG_RECORDS"
            reason = (
                f"{len(matches)} point catalogue rows share the unit Equicodi; "
                "do not select one without further source evidence."
            )
        elif len(matches) == 1:
            match = matches[0]
            status = "CANDIDATE_UNIT_EQUIPMENT_POINT_BOUNDARY_UNVERIFIED"
            point_id = str(match["ptomedicodi"])
            point_name = str(match["point_name"])
            point_description = str(match["point_description"])
            last_modified = str(match["last_modified_raw"])
            reason = (
                "Exact Ptomedicodi catalogue row with Equicodi equal to candidate_equicodi "
                "from the upstream COES ListaEquipo identity bridge. The catalogue relation "
                "does not prove meter "
                "boundary, active-power channel or historical validity."
            )
            unit_point_lookup[unit_id] = {
                "ptomedicodi": point_id,
                "equicodi": int(match["equicodi"]),
                "candidate_equicodi": equicodi,
                "status": status,
                "point_name": point_name,
                "point_description": point_description,
            }
        unit_point_rows.append({
            "unit_element_id": unit_id,
            "unit_ficha_id": unit_info["unit_ficha_id"],
            "central_element_id": central_id,
            "source_series_id": unit_info["source_series_id"],
            "candidate_equicodi_from_unit_bridge": equicodi,
            "unit_name_from_ficha": metadata_row.get("entity_name", ""),
            "company_from_ficha": metadata_row.get("company", ""),
            "candidate_ptomedicodi": point_id,
            "catalog_equicodi": int(matches[0]["equicodi"]) if len(matches) == 1 else "",
            "catalog_point_name": point_name,
            "catalog_point_description": point_description,
            "catalog_last_modified_raw": last_modified,
            "catalog_match_count": len(matches),
            "unit_point_catalog_status": status,
            "unit_point_catalog_reason": reason,
            "measurement_boundary_verified": False,
            "temporal_series_point_link_verified": False,
        })

    series_rows: list[dict[str, Any]] = []
    for series_id, unit_row in unit_series.items():
        central_row = central_series[series_id]
        if str(unit_row["unit_static_bridge_status"]).strip() != UNIT_ATTACHED:
            continue
        central_id = _as_int(
            unit_row["candidate_central_element_id"],
            "unit_bridge.candidate_central_element_id",
        )
        unit_id = _as_int(
            unit_row["candidate_unit_element_id"],
            "unit_bridge.candidate_unit_element_id",
        )
        central_point = central_point_lookup.get(central_id, {})
        unit_point = unit_point_lookup.get(unit_id, {})
        series_rows.append({
            "source_series_id": series_id,
            "source_series_label_candidate": central_row.get(
                "source_series_label_candidate", ""
            ),
            "candidate_central_element_id": central_id,
            "candidate_unit_element_id": unit_id,
            "candidate_equicodi_from_unit_bridge": int(unit_row["candidate_equicodi"]),
            "unit_equicodi_candidate": unit_point.get("equicodi", ""),
            "candidate_unit_ficha_id": _as_int(
                unit_row["candidate_unit_ficha_id"],
                "unit_bridge.candidate_unit_ficha_id",
            ),
            "parent_central_ptomedicodi_candidate": central_point.get("ptomedicodi", ""),
            "unit_ptomedicodi_candidate": unit_point.get("ptomedicodi", ""),
            "unit_point_catalog_status": unit_point.get(
                "status", "HOLD_NO_UNIT_POINT_CATALOG_RECORD"
            ),
            "central_point_catalog_status": central_point.get(
                "status", "HOLD_NO_POINT_CATALOG_RECORD"
            ),
            "series_to_ptomedicodi_link_status": (
                "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED"
                if unit_point else
                "HOLD_NO_UNIT_POINT_EQUICODI_MATCH"
            ),
            "note": (
                "The parent central point is contextual metadata only; it is not "
                "substituted for this unit's point ID."
            ),
        })

    central_path = output / "P02_COES_central_point_catalog_candidates.csv"
    unit_path = output / "P02_COES_unit_point_catalog_candidates.csv"
    series_path = output / "P02_COES_series_unit_point_candidate_bridge.csv"
    _write_csv(central_path, central_point_rows)
    _write_csv(unit_path, unit_point_rows)
    _write_csv(series_path, series_rows)

    central_matches = [
        row for row in central_point_rows
        if row["central_point_catalog_status"] ==
        "CANDIDATE_CENTRAL_EQUIPMENT_POINT_BOUNDARY_UNVERIFIED"
    ]
    unit_matches = [
        row for row in unit_point_rows
        if row["unit_point_catalog_status"] ==
        "CANDIDATE_UNIT_EQUIPMENT_POINT_BOUNDARY_UNVERIFIED"
    ]
    series_matches = [
        row for row in series_rows
        if row["series_to_ptomedicodi_link_status"] ==
        "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED"
    ]
    status = (
        "CENTRAL_POINT_CANDIDATES_FOUND_UNIT_POINT_RECONCILIATION_PENDING"
        if central_matches else
        "NO_EXACT_CENTRAL_POINT_CATALOG_MATCHES"
    )
    manifest = {
        "dataset_id": "P02_COES_MEASUREMENT_POINT_CATALOG_BRIDGE",
        "status": status,
        "point_catalog": point_audit,
        "selected_centrals": len(central_point_rows),
        "central_exact_equicodi_matches": len(central_matches),
        "unit_equipment_ids": len(unit_point_rows),
        "unit_exact_equicodi_matches": len(unit_matches),
        "attached_temporal_series": len(series_rows),
        "series_with_unit_point_candidate": len(series_matches),
        "central_point_codes": sorted(
            row["candidate_ptomedicodi"] for row in central_matches
        ),
        "unit_point_codes": sorted(
            row["candidate_ptomedicodi"] for row in unit_matches
        ),
        "matching_policy": (
            "EXACT_INTEGER_MATCH: point_catalog.Equicodi == COES central/unit ficha "
            "equipment ID; NO NAME/FUZZY MATCHING"
        ),
        "interpretation": (
            "The catalogue match links a Ptomedicodi candidate to a central or unit "
            "equipment code. It does not link a temporal export column to that point, "
            "prove the electrical metering boundary, establish MW/MWh, define interval "
            "statistic, or establish historical validity."
        ),
        "measurement_boundary_verified": False,
        "engineering_unit_verified": False,
        "interval_statistic_verified": False,
        "target_availability_verified": False,
        "daily_energy_derived": False,
        "gold_authorized": False,
        "training_authorized": False,
        "input_files": {
            "point_catalog": point_audit,
            "central_bridge": str(source_paths["central_bridge"]),
            "unit_bridge": str(source_paths["unit_bridge"]),
            "fiche_metadata": str(source_paths["fiche_metadata"]),
            "builder_module": str(source_paths["builder_module"]),
            "builder_cli": str(source_paths["builder_cli"]),
        },
        "input_fingerprints": input_fingerprints,
        "outputs": {
            central_path.name: {"rows": len(central_point_rows), "path": str(central_path)},
            unit_path.name: {"rows": len(unit_point_rows), "path": str(unit_path)},
            series_path.name: {"rows": len(series_rows), "path": str(series_path)},
        },
    }
    report_lines = [
        "# P02 — COES point catalogue to central/unit equipment bridge",
        "",
        f"**Status:** {status}",
        f"**Catalogue rows:** {point_audit['usable_catalog_rows']}",
        f"**Selected centrals:** {len(central_point_rows)}",
        f"**Exact central Equicodi matches:** {len(central_matches)}",
        f"**Selected generating units:** {len(unit_point_rows)}",
        f"**Exact unit Equicodi matches:** {len(unit_matches)}",
        f"**Temporal series with unit-point candidates:** {len(series_matches)}",
        "",
        "## Central point candidates",
        "",
        "| Central ID | Ficha name | Ptomedicodi | Catalogue name | Status |",
        "|---:|---|---:|---|---|",
    ]
    report_lines.extend(
        f"| {row['central_element_id']} | {row['central_name_from_ficha']} | "
        f"{row['candidate_ptomedicodi']} | {row['catalog_point_name']} | "
        f"{row['central_point_catalog_status']} |"
        for row in central_point_rows
    )
    report_lines.extend([
        "",
        "## Unit point candidates",
        "",
        "| Unit ID | Unit name | Central ID | Ptomedicodi | Status |",
        "|---:|---|---:|---:|---|",
    ])
    report_lines.extend(
        f"| {row['unit_element_id']} | {row['unit_name_from_ficha']} | "
        f"{row['central_element_id']} | {row['candidate_ptomedicodi']} | "
        f"{row['unit_point_catalog_status']} |"
        for row in unit_point_rows
    )
    report_lines.extend([
        "",
        "## Interpretation boundary",
        "",
        "Exact Equicodi matches are equipment-code links from the COES point catalogue.",
        "A central point candidate is not substituted for a unit point. The catalogue",
        "does not link the temporal export columns, verify measurement boundary, MW/MWh,",
        "interval statistic, or historical validity. Gold and training remain HOLD.",
    ])
    report_path = output / "P02_COES_measurement_point_catalog_bridge_report.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    manifest["outputs"][report_path.name] = {
        "rows": len(report_lines),
        "path": str(report_path),
    }
    output_paths = {
        central_path.name: central_path,
        unit_path.name: unit_path,
        series_path.name: series_path,
        report_path.name: report_path,
    }
    manifest["output_fingerprints"] = {
        name: _file_fingerprint(path) for name, path in output_paths.items()
    }
    manifest["cache_version"] = "1.0.0"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "execution_status": "BUILT",
        "cache_hit": False,
        "output_dir": str(output),
        "manifest_path": str(manifest_path),
        "report_path": str(report_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--point-catalog",
        type=Path,
        default=Path("data/raw/coes/measurement_points/coes_measurement_points.json"),
    )
    parser.add_argument(
        "--central-bridge",
        type=Path,
        default=Path(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_central_static_bridge.csv"
        ),
    )
    parser.add_argument(
        "--unit-bridge",
        type=Path,
        default=Path(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_unit_static_bridge.csv"
        ),
    )
    parser.add_argument(
        "--fiche-metadata",
        type=Path,
        default=Path("data/interim/coes/technical_sheets/coes_hydro_ficha_metadata.csv"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/processed/coes_measurement_point_bridge_2018_2026"),
    )
    args = parser.parse_args()
    result = build_measurement_point_bridge(
        args.point_catalog,
        args.central_bridge,
        args.unit_bridge,
        args.fiche_metadata,
        args.output_dir,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
