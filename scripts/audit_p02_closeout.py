"""Audit P02 closeout readiness from local source files and evidence manifests.

This audit is read-only with respect to acquired data. It distinguishes file
presence from scientific admission, verifies normalized Silver checksums and
availability fields, and never changes Gold/training authorization.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
REGISTER_RELATIVE = Path("data/reference/required_external_data_register.csv")
CROSSWALK_RELATIVE = Path("data/interim/institutional_crosswalk/institutional_crosswalk.csv")
SILVER_ROOT_RELATIVE = Path("data/interim/multisource")
TARGET_APPROVAL_RELATIVE = Path("data/manifests/coes_daily_energy_approval.json")
TARGET_APPROVAL_CHECKS = (
    "physical_identity_verified",
    "measurement_quantity_verified",
    "unit_verified",
    "boundary_verified",
    "daily_coverage_verified",
    "availability_verified",
    "rights_review_passed",
)

OBSERVATION_PROFILES = {
    "REQ-002": ("ana", ("streamflow", "discharge", "caudal", "aforo", "q_m3")),
    "REQ-003": ("ana", ("level", "nivel", "stage", "water_level", "cota")),
    "REQ-005": ("senamhi", ("precip", "rain", "lluvia", "precipitacion", "pp")),
    "REQ-006": ("senamhi", ("temperature", "temperatura", "tmax", "tmin")),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            return [], []
        return list(reader.fieldnames), list(reader)


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def resolve_manifest_path(root: Path, value: Any, fallback: Path) -> Path:
    raw = str(value or "").strip()
    candidate = Path(raw).expanduser() if raw else fallback
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        return candidate.resolve()
    fallback_path = fallback if fallback.is_absolute() else root / fallback
    return fallback_path.resolve()


def inspect_normalized_observations(
    root: Path, source_token: str, variable_tokens: Iterable[str]
) -> dict[str, Any]:
    """Count only normalized Silver assets with valid sidecar/output hashes.

    Raw CSVs, station inventories and manifests without a matching normalized
    output do not count as observations. Missing available_at values are held.
    """
    base = root / SILVER_ROOT_RELATIVE
    result: dict[str, Any] = {
        "source_token": source_token,
        "series_count": 0,
        "rows": 0,
        "files": [],
        "invalid_manifests": [],
        "available_at_missing_rows": 0,
        "observed_at_missing_rows": 0,
        "source_hash_verified": True,
        "usable_for_causal_panel": False,
    }
    if not base.is_dir():
        result["reason"] = "NORMALIZED_MULTISOURCE_DIRECTORY_MISSING"
        return result

    tokens = tuple(token.casefold() for token in variable_tokens)
    for sidecar_path in sorted(base.rglob("*.manifest.json")):
        manifest = load_json(sidecar_path)
        if not manifest:
            continue
        source_id = str(manifest.get("source_id") or "").casefold()
        dataset_id = str(manifest.get("dataset_id") or "").casefold()
        variable = str(manifest.get("variable") or "").casefold()
        if source_token.casefold() not in source_id and source_token.casefold() not in dataset_id:
            continue
        if tokens and not any(token in variable for token in tokens):
            continue

        output_value = manifest.get("output")
        output_path = resolve_manifest_path(
            root,
            output_value,
            sidecar_path.with_name(sidecar_path.name.removesuffix(".manifest.json") + ".csv"),
        )
        expected_sha = str(manifest.get("output_sha256") or "").strip().lower()
        entry: dict[str, Any] = {
            "manifest": sidecar_path.relative_to(root).as_posix(),
            "source_id": manifest.get("source_id"),
            "dataset_id": manifest.get("dataset_id"),
            "station_id": manifest.get("station_id"),
            "variable": manifest.get("variable"),
            "unit": manifest.get("unit"),
            "output": output_path.relative_to(root).as_posix() if output_path.is_relative_to(root) else str(output_path),
            "manifest_status": manifest.get("quality_status"),
        }
        if not output_path.is_file() or len(expected_sha) != 64:
            entry["status"] = "HOLD_OUTPUT_MISSING_OR_SHA_UNDECLARED"
            result["invalid_manifests"].append(entry)
            continue
        actual_sha = sha256_file(output_path)
        if actual_sha != expected_sha:
            entry["status"] = "HOLD_OUTPUT_SHA256_MISMATCH"
            entry["actual_sha256"] = actual_sha
            result["invalid_manifests"].append(entry)
            continue

        try:
            headers, rows = read_csv_rows(output_path)
        except (OSError, csv.Error, UnicodeError) as exc:
            entry["status"] = f"HOLD_OUTPUT_CSV_UNREADABLE:{type(exc).__name__}"
            result["invalid_manifests"].append(entry)
            continue
        required = {"value", "unit", "observed_at", "available_at", "station_id"}
        absent = sorted(required - set(headers))
        if absent:
            entry["status"] = "HOLD_REQUIRED_COLUMNS_MISSING"
            entry["missing_columns"] = absent
            result["invalid_manifests"].append(entry)
            continue
        missing_available = sum(not str(row.get("available_at") or "").strip() for row in rows)
        missing_observed = sum(not str(row.get("observed_at") or "").strip() for row in rows)
        entry.update({
            "status": "NORMALIZED_AVAILABLE_AT_COMPLETE" if rows and not missing_available and not missing_observed else "HOLD_AVAILABILITY_OR_EVENT_TIME_INCOMPLETE",
            "rows": len(rows),
            "available_at_missing_rows": missing_available,
            "observed_at_missing_rows": missing_observed,
            "output_sha256_verified": True,
        })
        result["files"].append(entry)
        result["series_count"] += 1
        result["rows"] += len(rows)
        result["available_at_missing_rows"] += missing_available
        result["observed_at_missing_rows"] += missing_observed

    result["source_hash_verified"] = not any(
        item.get("status", "").startswith("HOLD_OUTPUT_SHA256")
        for item in result["invalid_manifests"]
    )
    result["usable_for_causal_panel"] = bool(
        result["series_count"] > 0
        and result["rows"] > 0
        and result["available_at_missing_rows"] == 0
        and result["observed_at_missing_rows"] == 0
        and not result["invalid_manifests"]
    )
    if not result["files"] and not result["invalid_manifests"]:
        result["reason"] = "NO_MATCHING_NORMALIZED_OBSERVATION_SERIES"
    return result


def inspect_crosswalk(root: Path) -> dict[str, Any]:
    path = root / CROSSWALK_RELATIVE
    result: dict[str, Any] = {
        "path": CROSSWALK_RELATIVE.as_posix(),
        "present": path.is_file(),
        "rows": 0,
        "validated_rows": 0,
        "validated_by_relationship": {},
        "validator_status": "HOLD",
        "coes_point_unit_chain_validated": False,
        "basin_plant_link_validated": False,
        "ana_station_basin_links_validated": False,
        "senamhi_station_basin_links_validated": False,
    }
    if not path.is_file():
        return result
    try:
        _, rows = read_csv_rows(path)
    except (OSError, csv.Error, UnicodeError):
        result["validator_status"] = "INVALID_CSV"
        return result
    result["rows"] = len(rows)
    validated = [row for row in rows if str(row.get("status") or "").strip().upper() == "VALIDATED"]
    result["validated_rows"] = len(validated)
    by_relation: dict[str, int] = {}
    for row in validated:
        relation = str(row.get("relationship") or "").strip().lower()
        if relation:
            by_relation[relation] = by_relation.get(relation, 0) + 1
    result["validated_by_relationship"] = dict(sorted(by_relation.items()))

    # Reuse the repository's authoritative structural/documentary validator.
    try:
        sys.path.insert(0, str(root / "src"))
        from hydropower_forecasting.data.institutional_crosswalk import validate_rows

        validation = validate_rows(validated)
        result["validator_status"] = (
            "VALIDATED" if validated and validation["crosswalk_status"] == "VALIDATED" else "HOLD"
        )
        result["validator_errors"] = validation.get("errors", [])
    except (ImportError, OSError, ValueError, TypeError) as exc:
        result["validator_status"] = "VALIDATOR_UNAVAILABLE"
        result["validator_error"] = f"{type(exc).__name__}: {exc}"

    coes_relations = result["validated_by_relationship"]
    result["coes_point_unit_chain_validated"] = bool(
        coes_relations.get("coes_point_to_generator_unit", 0)
        and coes_relations.get("generator_unit_to_plant", 0)
        and result["validator_status"] == "VALIDATED"
    )
    result["basin_plant_link_validated"] = bool(
        coes_relations.get("basin_to_plant", 0)
        and result["validator_status"] == "VALIDATED"
    )
    result["ana_station_basin_links_validated"] = bool(
        coes_relations.get("ana_station_to_basin", 0)
        and result["validator_status"] == "VALIDATED"
    )
    result["senamhi_station_basin_links_validated"] = bool(
        coes_relations.get("senamhi_station_to_basin", 0)
        and result["validator_status"] == "VALIDATED"
    )
    return result


def inspect_target_approval(root: Path) -> dict[str, Any]:
    approval_path = root / TARGET_APPROVAL_RELATIVE
    result: dict[str, Any] = {
        "approval_manifest": TARGET_APPROVAL_RELATIVE.as_posix(),
        "manifest_present": approval_path.is_file(),
        "passed_checks": [],
        "failed_checks": list(TARGET_APPROVAL_CHECKS),
        "artifact_present": False,
        "artifact_sha256_verified": False,
        "reviewer_present": False,
        "reviewed_at_present": False,
        "approved": False,
    }
    approval = load_json(approval_path) if approval_path.is_file() else None
    if not approval:
        result["reason"] = "TARGET_APPROVAL_MANIFEST_MISSING_OR_INVALID"
        return result
    checks = approval.get("checks") or {}
    passed = [
        name for name in TARGET_APPROVAL_CHECKS
        if isinstance(checks.get(name), dict)
        and checks[name].get("passed") is True
        and bool(str(checks[name].get("evidence_reference") or "").strip())
    ]
    result["passed_checks"] = passed
    result["failed_checks"] = [name for name in TARGET_APPROVAL_CHECKS if name not in passed]
    artifact = approval.get("target_artifact") or {}
    artifact_path = resolve_manifest_path(root, artifact.get("path"), Path("__missing_target_artifact__"))
    result["artifact_present"] = artifact_path.is_file()
    expected_sha = str(artifact.get("sha256") or "").strip().lower()
    result["artifact_sha256_verified"] = bool(
        artifact_path.is_file() and len(expected_sha) == 64 and sha256_file(artifact_path) == expected_sha
    )
    result["reviewer_present"] = bool(str(approval.get("reviewer") or "").strip())
    result["reviewed_at_present"] = bool(str(approval.get("reviewed_at") or "").strip())
    result["target_contract_valid"] = bool(
        artifact.get("source") == "COES"
        and artifact.get("variable") == "generation_energy_mwh"
        and artifact.get("unit") == "MWh/day"
        and artifact.get("timezone") == "America/Lima"
        and artifact.get("temporal_support") == "[D 00:00, D+1 00:00)"
    )
    result["approved"] = bool(
        not result["failed_checks"]
        and result["artifact_present"]
        and result["artifact_sha256_verified"]
        and result["reviewer_present"]
        and result["reviewed_at_present"]
        and result["target_contract_valid"]
    )
    result["reason"] = "APPROVED" if result["approved"] else "TARGET_APPROVAL_EVIDENCE_INCOMPLETE"
    return result


def inspect_sicoes_profile(root: Path) -> dict[str, Any]:
    historical_dir = root / "data/interim/coes/sicoes_historical"
    historical_profiles = sorted(
        historical_dir.glob("*_daily_profiles.csv"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ) if historical_dir.is_dir() else []
    path = historical_profiles[0] if historical_profiles else (
        root / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"
    )
    result: dict[str, Any] = {
        "path": path.relative_to(root).as_posix(),
        "profile_kind": "HISTORICAL" if historical_profiles else "SNAPSHOT",
        "present": path.is_file(),
        "rows": 0,
        "distinct_points": 0,
        "total_positive": 0,
        "total_zero": 0,
        "total_negative": 0,
        "total_missing": 0,
        "target_admitted": False,
    }
    if not path.is_file():
        return result
    _, rows = read_csv_rows(path)
    result["rows"] = len(rows)
    points = set()
    for row in rows:
        point = str(row.get("measurement_point") or row.get("ptomedicodi") or "").strip()
        if point:
            points.add(point)
        raw = str(
            row.get("reported_total_energy_active_mwh")
            or row.get("total_energy_active_mwh")
            or ""
        ).strip()
        if not raw:
            result["total_missing"] += 1
            continue
        try:
            value = float(raw.replace(",", "."))
        except ValueError:
            result["total_missing"] += 1
            continue
        if value > 0:
            result["total_positive"] += 1
        elif value < 0:
            result["total_negative"] += 1
        else:
            result["total_zero"] += 1
    result["distinct_points"] = len(points)
    return result


def inspect_coes_hydrology(root: Path) -> dict[str, Any]:
    inventory_path = root / "data/interim/coes/hydrology_raw_inventory/coes_hydrology_raw_inventory.json"
    daily_manifest_path = root / "data/interim/coes/hydrology_daily/coes_hydrology_daily_build_manifest.json"
    inventory = load_json(inventory_path) if inventory_path.is_file() else None
    manifest = load_json(daily_manifest_path) if daily_manifest_path.is_file() else None
    csv_root = root / "data/interim/coes/hydrology_daily"
    reconciliation_root = csv_root / "duplicate_reconciliation"
    reports = sorted(reconciliation_root.glob("*.csv")) if reconciliation_root.is_dir() else []
    datasets = manifest.get("datasets", []) if manifest else []
    audit_links = [
        {
            "dataset": item.get("dataset_id"),
            "rows": item.get("rows"),
            "source_rows_deduplicated": item.get("source_rows_deduplicated"),
            "reconciliation_report": item.get("duplicate_reconciliation_report"),
            "reconciliation_report_sha256": item.get("duplicate_reconciliation_report_sha256"),
        }
        for item in datasets if isinstance(item, dict)
    ]
    return {
        "raw_inventory_present": bool(inventory),
        "daily_manifest_present": bool(manifest),
        "caudal_candidate_rows": int((inventory or {}).get("caudal_candidate_data_rows", 0) or 0),
        "volumen_candidate_rows": int((inventory or {}).get("volumen_candidate_data_rows", 0) or 0),
        "daily_output_csv_count": len(list(csv_root.glob("*.csv"))) if csv_root.is_dir() else 0,
        "duplicate_reconciliation_report_count": len(reports),
        "duplicate_reconciliation_reports": [p.relative_to(root).as_posix() for p in reports],
        "manifest_reconciliation_links": audit_links,
        "all_source_rows_preserved": bool(datasets) and all(
            int(item.get("source_rows_deduplicated", -1)) == 0
            for item in datasets if isinstance(item, dict)
        ),
        "gold_or_training_authorized": False,
    }


def inspect_static_and_gridded_assets(root: Path) -> dict[str, Any]:
    ficha_dir = root / "data/raw/coes/technical_sheets/json"
    pisco_manifest = root / "data/manifests/pisco/piscop_v3_daily.json"
    pisco_raw = root / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc"
    era5_dir = root / "data/manifests/era5_land"
    era5_manifests = [
        p for p in era5_dir.glob("*.json")
        if p.name not in {"acquisition_status.json", "acquisition_error.json"}
    ] if era5_dir.is_dir() else []
    network_audit = root / "outputs/p02_local_data_pipeline/pisco_arnovic_network/network_topology_audit.json"
    arnovic_raw_root = root / "data/raw"
    arnovic_geometry_count = _count_files(
        arnovic_raw_root, ("*arnovic*.gpkg", "*arnovic*.shp", "*arnovic*.nc")
    )
    return {
        "coes_technical_ficha_json_count": len(list(ficha_dir.glob("coes_hydro_*.json"))) if ficha_dir.is_dir() else 0,
        "piscop_manifest_present": pisco_manifest.is_file(),
        "piscop_raw_present": pisco_raw.is_file(),
        "piscop_licence_status": "EXPLICIT_FILE_LEVEL_LICENCE_NOT_VERIFIED",
        "era5_manifest_count": len(era5_manifests),
        "era5_raw_file_count": _count_era5_raw_files(root, era5_manifests),
        "nwp_vintage_archive_count": _count_files(root / "data/raw", ("*hindcast*", "*forecast_vintage*", "*nwp*")),
        "arnovic_network_audit_present": network_audit.is_file(),
        "arnovic_geometry_file_count": arnovic_geometry_count,
    }


def _count_files(base: Path, patterns: tuple[str, ...]) -> int:
    if not base.is_dir():
        return 0
    found: set[Path] = set()
    for pattern in patterns:
        found.update(path for path in base.rglob(pattern) if path.is_file())
    return len(found)


def _count_era5_raw_files(root: Path, manifests: list[Path]) -> int:
    count = 0
    for manifest_path in manifests:
        payload = load_json(manifest_path)
        raw = (payload or {}).get("raw") or {}
        candidate = resolve_manifest_path(root, raw.get("relative_path"), Path("__missing_era5_raw__"))
        if candidate.is_file():
            count += 1
    return count


def inspect_crosswalk_candidate_counts(root: Path) -> dict[str, int]:
    paths = {
        "unit_ficha_candidate_bridge": root / "data/processed/coes_series_static_bridge_2018_2026/P02_COES_series_unit_static_bridge.csv",
        "sicoes_point_candidate_bridge": root / "data/processed/coes_sicoes_unit_point_candidates_2018_2026",
        "station_basin_candidate_queue": root / "outputs/p02_local_data_pipeline/station_observation_requests",
    }
    unit_rows = 0
    if paths["unit_ficha_candidate_bridge"].is_file():
        _, unit_rows = read_csv_rows(paths["unit_ficha_candidate_bridge"])
    sicoes_rows = 0
    if paths["sicoes_point_candidate_bridge"].is_dir():
        sicoes_rows = sum(
            max(0, len(read_csv_rows(p)[1])) for p in paths["sicoes_point_candidate_bridge"].glob("*.csv")
        )
    queue_rows = 0
    if paths["station_basin_candidate_queue"].is_dir():
        queue_rows = sum(
            max(0, len(read_csv_rows(p)[1])) for p in paths["station_basin_candidate_queue"].glob("*.csv")
        )
    return {
        "unit_ficha_bridge_rows": unit_rows,
        "sicoes_point_candidate_rows": sicoes_rows,
        "station_observation_request_rows": queue_rows,
    }


def build_requirement_results(root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    register_path = root / REGISTER_RELATIVE
    if not register_path.is_file():
        raise FileNotFoundError(f"Required external-data register not found: {register_path}")
    _, register_rows = read_csv_rows(register_path)
    if not register_rows:
        raise ValueError(f"Required external-data register is empty: {register_path}")

    crosswalk = inspect_crosswalk(root)
    target = inspect_target_approval(root)
    sicoes = inspect_sicoes_profile(root)
    coes_hydrology = inspect_coes_hydrology(root)
    static_gridded = inspect_static_and_gridded_assets(root)
    candidates = inspect_crosswalk_candidate_counts(root)
    observations = {
        requirement_id: inspect_normalized_observations(root, *profile)
        for requirement_id, profile in OBSERVATION_PROFILES.items()
    }

    operational_files = _count_files(root / "data/raw/coes/operational", ("*.csv", "*.xlsx", "*.json", "*.parquet"))
    schedule_files = _count_files(root / "data/raw/coes/reservoir_schedules", ("*.csv", "*.xlsx", "*.json", "*.parquet"))

    results: list[dict[str, Any]] = []
    for row in register_rows:
        requirement_id = str(row.get("requirement_id") or "").strip()
        status = "REVIEW_REQUIRED"
        reason = "No specific evaluator is configured for this requirement."
        evidence: dict[str, Any] = {}

        if requirement_id == "REQ-001":
            status = "APPROVED" if target["approved"] else "HOLD_TARGET_METROLOGICAL_APPROVAL_INCOMPLETE"
            reason = target.get("reason", "Target approval unavailable")
            evidence = target
        elif requirement_id in observations:
            observation = observations[requirement_id]
            status = "NORMALIZED_OBSERVATIONS_CAUSALLY_AVAILABLE" if observation["usable_for_causal_panel"] else (
                "OBSERVATION_SERIES_PRESENT_BUT_AVAILABILITY_OR_INTEGRITY_HOLD"
                if observation["files"] or observation["invalid_manifests"]
                else "MISSING_NORMALIZED_OBSERVATION_SERIES"
            )
            reason = "Only checksum-verified normalized Silver counts; station inventories and raw exports do not count."
            evidence = observation
        elif requirement_id == "REQ-004":
            available = coes_hydrology["caudal_candidate_rows"] > 0 or coes_hydrology["volumen_candidate_rows"] > 0
            status = "CANDIDATE_EXPORTS_PRESENT_RECONCILIATION_AND_SEMANTICS_HOLD" if available else "MISSING_HISTORICAL_COES_HYDROLOGY_EXPORTS"
            reason = "Candidate rows are not admitted until duplicate lineage, variable type, measurement point, unit and availability are reviewed."
            evidence = coes_hydrology
        elif requirement_id == "REQ-007":
            status = "VALIDATED" if crosswalk["coes_point_unit_chain_validated"] else "NO_VALIDATED_POINT_UNIT_PLANT_CHAIN"
            reason = "Requires validator-approved COES point→unit and unit→plant relations."
            evidence = {**crosswalk, **candidates}
        elif requirement_id == "REQ-008":
            status = "VALIDATED" if crosswalk["basin_plant_link_validated"] else "NO_VALIDATED_BASIN_TO_PLANT_LINK"
            reason = "A basin polygon or spatial overlap is not a hydraulic plant crosswalk."
            evidence = crosswalk
        elif requirement_id == "REQ-009":
            status = "NO_VALIDATED_COMID_TO_BASIN_TO_PLANT_CHAIN"
            reason = "The current institutional crosswalk schema does not validate a COMID-specific hydraulic chain; retain modeled flow as sensitivity only."
            evidence = {
                "network_topology_audit_present": static_gridded["arnovic_network_audit_present"],
                "candidate_geometry_file_count": static_gridded["arnovic_geometry_file_count"],
                "comid_to_basin_validated": False,
                "basin_to_plant_validated": crosswalk["basin_plant_link_validated"],
            }
        elif requirement_id == "REQ-010":
            present = static_gridded["coes_technical_ficha_json_count"] > 0
            status = "CURRENT_SNAPSHOT_PRESENT_HISTORICAL_VINTAGE_HOLD" if present else "TECHNICAL_FICHAS_NOT_FOUND"
            reason = "Current ficha snapshots do not prove metadata availability at historical forecast origins."
            evidence = {"technical_ficha_json_count": static_gridded["coes_technical_ficha_json_count"]}
        elif requirement_id == "REQ-011":
            status = "RAW_PISCOP_PRESENT_EXPLICIT_LICENCE_AND_VINTAGE_HOLD" if static_gridded["piscop_raw_present"] and static_gridded["piscop_manifest_present"] else "PISCOP_RAW_OR_MANIFEST_MISSING"
            reason = "A Figshare platform default is not treated as a file-level licence or historical available_at." 
            evidence = {"manifest_present": static_gridded["piscop_manifest_present"], "raw_present": static_gridded["piscop_raw_present"], "licence_status": static_gridded["piscop_licence_status"]}
        elif requirement_id == "REQ-012":
            count = static_gridded["era5_raw_file_count"]
            status = "ERA5_RAW_PRESENT_REANALYSIS_VINTAGE_HOLD" if count else "ERA5_LAND_NOT_ACQUIRED_CDS_ACCESS_REQUIRED"
            reason = "ERA5-Land is optional retrospective sensitivity, not a forecast vintage."
            evidence = {"manifest_count": static_gridded["era5_manifest_count"], "raw_file_count": count}
        elif requirement_id == "REQ-013":
            status = "NWP_VINTAGE_ARCHIVE_PRESENT_REVIEW_REQUIRED" if static_gridded["nwp_vintage_archive_count"] else "NO_VINTAGE_COMPLETE_NWP_HINDCAST"
            reason = "Known-future meteorology requires issue_time, available_at and valid_time; reanalysis is not a substitute."
            evidence = {"candidate_archive_files": static_gridded["nwp_vintage_archive_count"]}
        elif requirement_id == "REQ-014":
            status = "OPERATIONAL_EXPORTS_PRESENT_REVIEW_REQUIRED" if operational_files else "NO_HISTORICAL_OPERATIONAL_EXPORTS"
            reason = "Do not infer outages or available capacity from dispatch or zero generation."
            evidence = {"files": operational_files}
        elif requirement_id == "REQ-015":
            status = "RESERVOIR_SCHEDULE_EXPORTS_PRESENT_VINTAGE_REVIEW_REQUIRED" if schedule_files else "NO_ARCHIVED_RESERVOIR_SCHEDULES"
            reason = "Use only schedules with issue_time/available_at no later than each forecast origin."
            evidence = {"files": schedule_files}

        result = dict(row)
        result.update({
            "audit_status": status,
            "audit_reason": reason,
            "audit_evidence_json": json.dumps(evidence, ensure_ascii=False, sort_keys=True),
        })
        results.append(result)

    context = {
        "target": target,
        "crosswalk": crosswalk,
        "sicoes_profile": sicoes,
        "coes_hydrology": coes_hydrology,
        "static_gridded": static_gridded,
        "candidate_bridges": candidates,
        "observations": observations,
        "operational_export_files": operational_files,
        "reservoir_schedule_files": schedule_files,
    }
    return results, context


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# P02 closeout readiness audit",
        "",
        f"Generated (UTC): `{report['generated_at_utc']}`",
        f"Repository root: `{report['repository_root']}`",
        f"Overall status: **{report['status']}**",
        "",
        "## Executive gates",
        "",
        f"- Target approval: **{'PASS' if report['gates']['target_approved'] else 'HOLD'}**",
        f"- COES point→unit→plant chain: **{'PASS' if report['gates']['coes_identity_chain_validated'] else 'HOLD'}**",
        f"- Basin→plant hydraulic link: **{'PASS' if report['gates']['basin_plant_link_validated'] else 'HOLD'}**",
        f"- Scenario A training preconditions: **{'PASS' if report['gates']['scenario_a_training_preconditions'] else 'HOLD'}**",
        f"- Scenario B training preconditions: **{'PASS' if report['gates']['scenario_b_training_preconditions'] else 'HOLD'}**",
        "",
        "Gold/training authorization is never written by this audit. A PASS means only that the enumerated evidence conditions were observed; the scientific reviewer still controls formal approval.",
        "",
        "## Requirement register",
        "",
        "| ID | Priority | Dataset | Status |",
        "|---|---|---|---|",
    ]
    for row in report["requirements"]:
        lines.append(f"| {row['requirement_id']} | {row['priority']} | {row['required_dataset']} | `{row['audit_status']}` |")
    lines.extend(["", "## Important local evidence", ""])
    sicoes = report["evidence"]["sicoes_profile"]
    lines.extend([
        f"- SICOES snapshot: {sicoes['rows']} profiles, {sicoes['distinct_points']} points; totals positive={sicoes['total_positive']}, zero={sicoes['total_zero']}, negative={sicoes['total_negative']}, missing={sicoes['total_missing']}.",
        f"- COES hydrology candidates: caudal={report['evidence']['coes_hydrology']['caudal_candidate_rows']:,} rows; volumen={report['evidence']['coes_hydrology']['volumen_candidate_rows']:,} rows.",
        f"- Duplicate reconciliation reports: {report['evidence']['coes_hydrology']['duplicate_reconciliation_report_count']}.",
        f"- Validated crosswalk rows: {report['evidence']['crosswalk']['validated_rows']} (validator status `{report['evidence']['crosswalk']['validator_status']}`).",
        f"- ANA normalized series: {report['evidence']['observations']['REQ-002']['series_count']} streamflow series; SENAMHI normalized series: precipitation={report['evidence']['observations']['REQ-005']['series_count']}, temperature={report['evidence']['observations']['REQ-006']['series_count']}.",
        "",
        "## Execution decision",
        "",
        "Do not run AutoGluon training while `scenario_a_training_preconditions` is false. Do not claim scenario B unless its observation and hydraulic crosswalk conditions are satisfied. See `docs/P02_CLOSEOUT_RUNBOOK.md` for the ordered commands and external acquisition requirements.",
        "",
    ])
    return "\n".join(lines)


def audit_project(root: Path) -> dict[str, Any]:
    root = root.expanduser().resolve()
    requirements, evidence = build_requirement_results(root)
    by_id = {row["requirement_id"]: row for row in requirements}
    p0 = [row for row in requirements if row.get("priority") == "P0"]
    p0_pass = all(row["audit_status"] in {"APPROVED", "VALIDATED", "NORMALIZED_OBSERVATIONS_CAUSALLY_AVAILABLE"} for row in p0)
    target_approved = bool(evidence["target"]["approved"])
    identity = bool(evidence["crosswalk"]["coes_point_unit_chain_validated"])
    ana_flow_ready = bool(evidence["observations"]["REQ-002"]["usable_for_causal_panel"])
    senamhi_precip_ready = bool(evidence["observations"]["REQ-005"]["usable_for_causal_panel"])
    station_links_ready = bool(
        evidence["crosswalk"]["ana_station_basin_links_validated"]
        and evidence["crosswalk"]["senamhi_station_basin_links_validated"]
    )
    hydraulic = bool(evidence["crosswalk"]["basin_plant_link_validated"])
    scenario_a = bool(target_approved and identity)
    scenario_b = bool(
        scenario_a and ana_flow_ready and senamhi_precip_ready
        and station_links_ready and hydraulic
    )
    gates = {
        "target_approved": target_approved,
        "coes_identity_chain_validated": identity,
        "basin_plant_link_validated": hydraulic,
        "scenario_a_training_preconditions": scenario_a,
        "scenario_b_training_preconditions": scenario_b,
        "all_p0_requirements_resolved": p0_pass,
        "gold_authorized": False,
        "training_authorized": False,
    }
    return {
        "report_version": "1.0.0",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "repository_root": str(root),
        "status": "READY_FOR_REVIEW" if p0_pass else "HOLD_EXTERNAL_DATA_OR_EVIDENCE_REQUIRED",
        "summary": {
            "requirements": len(requirements),
            "p0": sum(row.get("priority") == "P0" for row in requirements),
            "p1": sum(row.get("priority") == "P1" for row in requirements),
            "p2": sum(row.get("priority") == "P2" for row in requirements),
            "resolved": sum(row["audit_status"] in {"APPROVED", "VALIDATED", "NORMALIZED_OBSERVATIONS_CAUSALLY_AVAILABLE"} for row in requirements),
            "held": sum(row["audit_status"] not in {"APPROVED", "VALIDATED", "NORMALIZED_OBSERVATIONS_CAUSALLY_AVAILABLE"} for row in requirements),
        },
        "gates": gates,
        "requirements": requirements,
        "evidence": evidence,
    }


def persist_report(root: Path, output_dir: Path, report: dict[str, Any]) -> dict[str, str]:
    output_dir = output_dir if output_dir.is_absolute() else root / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "readiness.json"
    csv_path = output_dir / "requirements.csv"
    md_path = output_dir / "report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fields = list(report["requirements"][0])
    write_csv(csv_path, report["requirements"], fields)
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return {
        "json": json_path.relative_to(root).as_posix() if json_path.is_relative_to(root) else str(json_path),
        "csv": csv_path.relative_to(root).as_posix() if csv_path.is_relative_to(root) else str(csv_path),
        "markdown": md_path.relative_to(root).as_posix() if md_path.is_relative_to(root) else str(md_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="P02 repository root")
    parser.add_argument("--output-dir", default="outputs/p02_closeout_audit")
    parser.add_argument("--strict", action="store_true", help="Return exit code 2 when P0 gates remain on HOLD")
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    report = audit_project(root)
    outputs = persist_report(root, Path(args.output_dir), report)
    result = {
        "status": report["status"],
        "summary": report["summary"],
        "gates": report["gates"],
        "outputs": outputs,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if args.strict and not report["gates"]["all_p0_requirements_resolved"] else 0


if __name__ == "__main__":
    raise SystemExit(main())