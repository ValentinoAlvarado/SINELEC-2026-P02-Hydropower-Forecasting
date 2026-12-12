"""Run the P02 local data-preparation pipeline from restored source artifacts.

This command restores the latest successful GitHub Actions artifacts (unless
--skip-restore), builds candidate basin/station relations, processes large
NetCDFs into year-partitioned Parquet, audits SICOES and network topology, and
writes a machine-readable list of genuinely missing external observations.

It never trains models, reconstructs untyped SICOES intervals, fabricates
station observations, or upgrades candidate crosswalks to VALIDATED.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting"
BRANCH = "feature/coes-meter-export-ingestion-gate"
OUTPUT = ROOT / "outputs" / "p02_local_data_pipeline"
PROFILE = ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"
REGISTER = ROOT / "data/reference/required_external_data_register.csv"
COES_HYDRO_CONFIG = ROOT / "configs/coes_hydrology_manual_exports.yaml"
COES_HYDRO_EXPECTED_STEMS = (
    "2018-2021_Caudal",
    "2022-2026_Caudal",
    "2018-2020_Volumen",
    "2021-2023_Volumen",
    "2024-2026_Volumen",
)
COES_HYDRO_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb"}
ERA5_VARIABLE_MODES = {
    "2m_temperature": "hourly_mean",
    "10m_u_component_of_wind": "hourly_mean",
    "10m_v_component_of_wind": "hourly_mean",
    "total_precipitation": "accumulation_at_00utc",
    "total_evaporation": "accumulation_at_00utc",
    "potential_evaporation": "accumulation_at_00utc",
    "runoff": "accumulation_at_00utc",
}


def _json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _last_lines(path: Path, count: int = 30) -> list[str]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-count:]


def run_stage(
    name: str,
    command: list[str],
    *,
    timeout_seconds: int = 21_600,
    environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    log_path = OUTPUT / "logs" / f"{name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    stage: dict[str, Any] = {
        "name": name,
        "command": command,
        "started_at_utc": datetime.now(UTC).isoformat(),
        "log": str(log_path.relative_to(ROOT)),
    }
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    if environment:
        env.update(environment)

    process: subprocess.Popen[str] | None = None
    try:
        with log_path.open("w", encoding="utf-8", newline="") as log:
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            output_queue: queue.Queue[str | None] = queue.Queue()

            def forward_output() -> None:
                assert process is not None and process.stdout is not None
                try:
                    for output_line in process.stdout:
                        output_queue.put(output_line)
                finally:
                    output_queue.put(None)

            reader = threading.Thread(
                target=forward_output,
                name=f"p02-log-{name}",
                daemon=True,
            )
            reader.start()
            deadline = started + timeout_seconds
            stream_closed = False
            timed_out = False

            while not stream_closed:
                if (
                    not timed_out
                    and time.monotonic() >= deadline
                    and process.poll() is None
                ):
                    timed_out = True
                    process.kill()

                try:
                    output_line = output_queue.get(timeout=0.2)
                except queue.Empty:
                    if process.poll() is not None and not reader.is_alive():
                        break
                    continue

                if output_line is None:
                    stream_closed = True
                    continue

                log.write(output_line)
                log.flush()
                print(f"[{name}] {output_line.rstrip()}", flush=True)

            process.wait()
            reader.join(timeout=1)
            if process.stdout is not None:
                process.stdout.close()

        stage["return_code"] = 124 if timed_out else process.returncode
        stage["status"] = (
            "TIMEOUT"
            if timed_out
            else "SUCCESS" if process.returncode == 0 else "FAILED"
        )
    except OSError as exc:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        stage["return_code"] = 127
        stage["status"] = "FAILED_TO_START"
        stage["error"] = f"{type(exc).__name__}: {exc}"

    stage["elapsed_seconds"] = round(time.monotonic() - started, 3)
    stage["finished_at_utc"] = datetime.now(UTC).isoformat()
    stage["log_tail"] = _last_lines(log_path)
    print(
        f"[{stage['status']}] {name} ({stage['elapsed_seconds']:.1f}s) "
        f"-> {stage['log']}",
        flush=True,
    )
    return stage


def skipped_stage(name: str, reason: str) -> dict[str, Any]:
    print(f"[SKIPPED] {name}: {reason}", flush=True)
    return {"name": name, "status": "SKIPPED", "reason": reason}


def _latest(pattern: str, directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    matches = sorted(
        directory.glob(pattern),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return matches[0] if matches else None




def _current_sicoes_profile() -> Path:
    """Prefer an explicitly built wider historical profile; keep the acquired snapshot as fallback."""
    historical_dir = ROOT / "data/interim/coes/sicoes_historical"
    candidates = (
        sorted(
            historical_dir.glob("*_daily_profiles.csv"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if historical_dir.is_dir()
        else []
    )
    return candidates[0] if candidates else PROFILE


def assess_missing_data() -> dict[str, Any]:
    with REGISTER.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, restkey="__extra_fields__", restval="")
        required_columns = {
            "requirement_id", "priority", "variable_family", "required_dataset",
            "source_owner", "expected_grain", "expected_unit", "temporal_resolution",
            "required_period", "minimum_native_fields", "current_evidence",
            "status_when_missing", "access_dependency", "hard_rule",
        }
        if reader.fieldnames is None:
            raise ValueError(f"Required-data register has no header: {REGISTER}")
        missing_columns = sorted(required_columns - set(reader.fieldnames))
        if missing_columns:
            raise ValueError(
                f"Required-data register is missing columns {missing_columns}: {REGISTER}"
            )
        requirements = []
        malformed_rows = []
        for line_number, row in enumerate(reader, start=2):
            extra_fields = row.pop("__extra_fields__", None)
            if extra_fields:
                malformed_rows.append({
                    "line": line_number,
                    "requirement_id": row.get("requirement_id", ""),
                    "extra_fields": extra_fields,
                })
            requirements.append(row)
        if malformed_rows:
            locations = ", ".join(
                f"line {item['line']} ({item['requirement_id']})"
                for item in malformed_rows
            )
            raise ValueError(
                "Required-data register contains rows with extra CSV fields at "
                + locations
                + ": "
                + json.dumps(malformed_rows, ensure_ascii=False)
            )

    ana_root = ROOT / "data/raw/external/ana_snirh"
    sen_root = ROOT / "data/raw/external/senamhi_hydrometeorology"
    ana_obs = list(ana_root.glob("**/*.csv")) if ana_root.exists() else []
    senamhi_obs = list(sen_root.glob("**/*.csv")) if sen_root.exists() else []
    coes_hydro_root = ROOT / "data/interim/coes/hydrology_daily"
    coes_hydro = [
        path for path in coes_hydro_root.glob("**/*")
        if path.is_file()
    ] if coes_hydro_root.exists() else []
    coes_hydro_inventory_path = (
        ROOT / "data/interim/coes/hydrology_raw_inventory/coes_hydrology_raw_inventory.json"
    )
    coes_hydro_inventory: dict[str, Any] = {}
    if coes_hydro_inventory_path.is_file():
        try:
            coes_hydro_inventory = json.loads(
                coes_hydro_inventory_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError, json.JSONDecodeError):
            coes_hydro_inventory = {}
    caudal_candidate_rows = int(coes_hydro_inventory.get("caudal_candidate_data_rows", 0) or 0)
    volumen_candidate_rows = int(coes_hydro_inventory.get("volumen_candidate_data_rows", 0) or 0)

    era5_manifest_dir = ROOT / "data/manifests/era5_land"
    era5_manifests = sorted(
        path for path in era5_manifest_dir.glob("*.json")
        if path.name not in {"acquisition_status.json", "acquisition_error.json"}
    ) if era5_manifest_dir.is_dir() else []
    era5_raw_present = 0
    for manifest_path in era5_manifests:
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            raw_record = payload.get("raw") or {}
            relative = str(raw_record.get("relative_path") or "").strip()
            candidate = Path(relative).expanduser() if relative else Path("")
            if not candidate.is_file():
                filename = str(raw_record.get("filename") or "")
                candidate = ROOT / "data/raw/era5_land" / filename
            if candidate.is_file():
                era5_raw_present += 1
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    ana_inventory = _latest("ana_station_candidates_*.csv", ROOT / "data/interim/ana")
    sen_inventory = _latest("senamhi_station_candidates_*.csv", ROOT / "data/interim/senamhi")
    coes_ficha_json_dir = ROOT / "data/raw/coes/technical_sheets/json"
    coes_ficha_json_count = len(list(coes_ficha_json_dir.glob("coes_hydro_*.json"))) if coes_ficha_json_dir.is_dir() else 0
    selected_profile = _current_sicoes_profile()
    profile_exists = selected_profile.is_file()
    crosswalk = ROOT / "data/interim/institutional_crosswalk/institutional_crosswalk.csv"
    validated_crosswalks = 0
    validated_coes_links = 0
    validated_station_basin_links = 0
    validated_basin_plant_links = 0
    if crosswalk.is_file():
        try:
            with crosswalk.open("r", encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    if str(row.get("status", "")).strip().upper() != "VALIDATED":
                        continue
                    validated_crosswalks += 1
                    relationship = str(row.get("relationship", "")).strip().lower()
                    if relationship in {"coes_point_to_generator_unit", "generator_unit_to_plant", "coes_point_to_plant"}:
                        validated_coes_links += 1
                    elif relationship in {"ana_station_to_basin", "senamhi_station_to_basin"}:
                        validated_station_basin_links += 1
                    elif relationship == "basin_to_plant":
                        validated_basin_plant_links += 1
        except (OSError, csv.Error):
            validated_crosswalks = 0
            validated_coes_links = 0
            validated_station_basin_links = 0
            validated_basin_plant_links = 0

    has_coes_session_cookie = bool(os.getenv("COES_COOKIE", "").strip())
    company_tokens = [
        token.strip()
        for token in os.getenv("COES_COMPANIES", "").replace(";", ",").split(",")
        if token.strip()
    ]
    coes_companies = bool(company_tokens) and all(token.isdigit() for token in company_tokens)
    cds_credentials = bool(
        (os.getenv("CDSAPI_URL", "").strip() and os.getenv("CDSAPI_KEY", "").strip())
        or (Path.home() / ".cdsapirc").is_file()
    )
    status_overrides = {
        "REQ-001": (
            "SICOES_PROFILE_CANDIDATES_PRESENT_TARGET_SEMANTICS_UNVERIFIED"
            if profile_exists else "MISSING"
        ),
        "REQ-002": "ANA_EXPORT_FILES_PRESENT_VARIABLE_AND_STATION_REVIEW_REQUIRED" if ana_obs else (
            "STATION_INVENTORY_ONLY_NO_OBSERVED_SERIES"
        ),
        "REQ-003": "ANA_EXPORT_FILES_PRESENT_VARIABLE_AND_DATUM_REVIEW_REQUIRED" if ana_obs else (
            "STATION_INVENTORY_ONLY_NO_LEVEL_SERIES"
        ),
        "REQ-004": (
            "COES_HYDROLOGY_CAUDAL_AND_VOLUME_CANDIDATES_FOUND_UNIT_POINT_AND_VARIABLE_REVIEW_REQUIRED"
            if caudal_candidate_rows > 0 and volumen_candidate_rows > 0
            else "COES_HYDROLOGY_CAUDAL_CANDIDATES_FOUND_UNIT_AND_POINT_REVIEW_REQUIRED"
            if caudal_candidate_rows > 0
            else "COES_HYDROLOGY_VOLUME_CANDIDATES_FOUND_UNIT_AND_POINT_REVIEW_REQUIRED"
            if volumen_candidate_rows > 0
            else "HYDROLOGY_DAILY_FILES_PRESENT_SCHEMA_AND_MEASUREMENT_REVIEW_REQUIRED"
            if coes_hydro
            else "NO_HISTORICAL_HYDROLOGY_EXPORT"
        ),
        "REQ-005": "SENAMHI_EXPORT_FILES_PRESENT_VARIABLE_AND_STATION_REVIEW_REQUIRED" if senamhi_obs else (
            "STATION_INVENTORY_ONLY_NO_OBSERVED_SERIES"
        ),
        "REQ-006": "SENAMHI_EXPORT_FILES_PRESENT_VARIABLE_AND_STATION_REVIEW_REQUIRED" if senamhi_obs else (
            "STATION_INVENTORY_ONLY_NO_TEMPERATURE_SERIES"
        ),
        "REQ-007": "COES_POINT_IDENTITY_LINKS_PRESENT_REVIEW_REQUIRED" if validated_coes_links else (
            "CANDIDATE_IDENTITIES_ONLY_NO_VALIDATED_POINT_TO_UNIT_TO_PLANT_LINK"
        ),
        "REQ-008": "BASIN_TO_PLANT_LINKS_PRESENT_REVIEW_REQUIRED" if validated_basin_plant_links else (
            "OFFICIAL_BASIN_POLYGONS_ONLY_NO_PLANT_LINK"
        ),
        "REQ-009": "NETWORK_AUDITED_COMID_TO_BASIN_CROSSWALK_STILL_REQUIRED" if (
            OUTPUT / "pisco_arnovic_network/network_topology_audit.json"
        ).is_file() else "NETWORK_AUDIT_NOT_BUILT_NO_COMID_CROSSWALK",
        "REQ-010": "COES_STATIC_FICHAS_ACQUIRED_CURRENT_SNAPSHOT_HISTORICAL_VINTAGE_HOLD" if coes_ficha_json_count >= 70 else (
            "COES_TECHNICAL_FICHA_SNAPSHOT_MISSING_OR_PARTIAL"
        ),
        "REQ-011": "PISCO_RAW_ACQUIRED_LICENCE_AND_VINTAGE_HOLD" if (
            (ROOT / "data/manifests/pisco/piscop_v3_daily.json").is_file()
            and (ROOT / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc").is_file()
        ) else "PISCO_RAW_OR_MANIFEST_MISSING",
        "REQ-012": (
            "ERA5_LAND_MONTHLY_NETCDF_MANIFESTS_PRESENT_REANALYSIS_VINTAGE_HOLD"
            if era5_raw_present > 0
            else "ERA5_LAND_MANIFESTS_PRESENT_RAW_MISSING"
            if era5_manifests
            else "CDS_CREDENTIALS_AVAILABLE_TERMS_AND_AOI_REVIEW_REQUIRED"
            if cds_credentials
            else "CDS_TOKEN_AND_TERMS_REQUIRED"
        ),
        "REQ-014": "OPERATIONAL_EXPORT_FILES_PRESENT_REQUIRES_VALIDATION" if any(
            path.is_file() for path in (ROOT / "data/raw/coes/operational").rglob("*")
        ) else "NO_HISTORICAL_OPERATIONAL_EXPORT",
        "REQ-015": "RESERVOIR_SCHEDULE_FILES_PRESENT_REQUIRES_VALIDATION" if any(
            path.is_file() for path in (ROOT / "data/raw/coes/reservoir_schedules").rglob("*")
        ) else "NO_ARCHIVED_RESERVOIR_SCHEDULE",
    }
    if not has_coes_session_cookie:
        status_overrides["REQ-001"] = (
            "SICOES_PROFILE_CANDIDATES_PRESENT_REFRESH_REQUIRES_COES_COOKIE"
            if profile_exists else "COES_COOKIE_REQUIRED"
        )
    elif not coes_companies:
        status_overrides["REQ-001"] = "COES_COOKIE_PRESENT_NUMERIC_COMPANY_FILTER_STILL_REQUIRED"
    for row in requirements:
        row["local_status"] = status_overrides.get(row["requirement_id"], "REVIEW_REQUIRED")
        row["local_evidence"] = json.dumps({
            "ANA_station_inventory": str(ana_inventory) if ana_inventory else None,
            "SENAMHI_station_inventory": str(sen_inventory) if sen_inventory else None,
            "COES_SICOES_profile_file": str(selected_profile) if profile_exists else None,
            "COES_technical_ficha_json_count": coes_ficha_json_count,
            "validated_crosswalk_rows": validated_crosswalks,
            "validated_coes_point_identity_links": validated_coes_links,
            "validated_station_to_basin_links": validated_station_basin_links,
            "validated_basin_to_plant_links": validated_basin_plant_links,
            "ANA_observation_csv_count": len(ana_obs),
            "SENAMHI_observation_csv_count": len(senamhi_obs),
            "COES_hydrology_daily_file_count": len(coes_hydro),
            "COES_caudal_candidate_rows": caudal_candidate_rows,
            "COES_volumen_candidate_rows": volumen_candidate_rows,
            "COES_hydrology_inventory_status": coes_hydro_inventory.get("status"),
            "COES_hydrology_inventory_report": (
                str(coes_hydro_inventory_path) if coes_hydro_inventory else None
            ),
            "ERA5_Land_manifest_count": len(era5_manifests),
            "ERA5_Land_raw_files_present": era5_raw_present,
        }, ensure_ascii=False)
    return {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "requirements": requirements,
        "ana_observation_export_count": len(ana_obs),
        "senamhi_observation_export_count": len(senamhi_obs),
        "coes_hydrology_export_count": len(coes_hydro),
        "coes_caudal_candidate_rows": caudal_candidate_rows,
        "coes_volumen_candidate_rows": volumen_candidate_rows,
        "coes_hydrology_inventory_status": coes_hydro_inventory.get("status"),
        "era5_land_manifest_count": len(era5_manifests),
        "era5_land_raw_files_present": era5_raw_present,
        "ana_station_inventory_present": ana_inventory is not None,
        "senamhi_station_inventory_present": sen_inventory is not None,
        "sicoes_profiles_present": profile_exists,
        "selected_sicoes_profile": str(selected_profile) if profile_exists else None,
        "coes_technical_ficha_json_count": coes_ficha_json_count,
        "validated_crosswalk_rows": validated_crosswalks,
        "validated_coes_point_identity_links": validated_coes_links,
        "validated_station_to_basin_links": validated_station_basin_links,
        "validated_basin_to_plant_links": validated_basin_plant_links,
        "has_coes_session_cookie_configured": has_coes_session_cookie,
        "coes_company_filter_configured": coes_companies,
        "cds_credentials_configured": cds_credentials,
        "gold_authorized": False,
        "training_authorized": False,
    }




def _resolve_config_path(root: Path, value: str | Path) -> Path:
    candidate = Path(value).expanduser()
    return candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()


def _coes_hydrology_readiness() -> dict[str, Any]:
    """Reuse an existing manifest or discover all five originals in configured/raw folders."""
    if not COES_HYDRO_CONFIG.is_file():
        return {
            "status": "CONFIG_NOT_FOUND",
            "config_path": str(COES_HYDRO_CONFIG),
            "missing_workbooks": list(COES_HYDRO_EXPECTED_STEMS),
            "ready": False,
        }
    try:
        config = yaml.safe_load(COES_HYDRO_CONFIG.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError("COES hydrology config must be a YAML mapping.")
        configured_dir = _resolve_config_path(ROOT, config["source_dir"])
        conversion_manifest = _resolve_config_path(ROOT, config["conversion_manifest"])
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        return {
            "status": "CONFIG_INVALID",
            "config_path": str(COES_HYDRO_CONFIG),
            "error": f"{type(exc).__name__}: {exc}",
            "ready": False,
        }

    manifest_invalid_reason = None
    if conversion_manifest.is_file():
        try:
            manifest_doc = json.loads(conversion_manifest.read_text(encoding="utf-8"))
            manifest_valid = (
                isinstance(manifest_doc, dict)
                and isinstance(manifest_doc.get("files"), list)
                and all(
                    any(
                        Path(str(item.get("source_filename") or "")).stem.casefold()
                        == stem.casefold()
                        for item in manifest_doc["files"]
                    )
                    for stem in COES_HYDRO_EXPECTED_STEMS
                )
            )
            if not manifest_valid:
                manifest_invalid_reason = (
                    "Existing conversion manifest does not contain the five canonical workbook names."
                )
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            manifest_valid = False
            manifest_invalid_reason = f"{type(exc).__name__}: {exc}"
        if manifest_valid:
            return {
                "status": "REUSE_EXISTING_CONVERSION_MANIFEST",
                "config_path": str(COES_HYDRO_CONFIG),
                "source_dir": str(configured_dir),
                "conversion_manifest": str(conversion_manifest),
                "conversion_manifest_exists": True,
                "manifest_sha256": _sha256_local(conversion_manifest),
                "source_workbook_count": 5,
                "source_workbooks": {},
                "missing_workbooks": [],
                "ready": True,
            }
        # Do not stop yet: a stale manifest may be repairable from the five
        # immutable XLSX originals already present in the configured/raw folder.

    preserved_dir = ROOT / "data/raw/coes/hydrology/xlsx"
    candidate_dirs = list(dict.fromkeys([
        configured_dir.resolve(),
        preserved_dir.resolve(),
    ]))
    inventories: dict[Path, dict[str, Path]] = {}
    for directory in candidate_dirs:
        found: dict[str, Path] = {}
        if directory.is_dir():
            for candidate in directory.iterdir():
                if (
                    candidate.is_file()
                    and candidate.suffix.casefold() in COES_HYDRO_EXTENSIONS
                    and not candidate.name.startswith("~$")
                ):
                    key = candidate.stem.casefold()
                    if key in found:
                        return {
                            "status": "AMBIGUOUS_DUPLICATE_SOURCE_BASENAME",
                            "source_dir": str(directory),
                            "conflict": key,
                            "ready": False,
                        }
                    found[key] = candidate.resolve()
        inventories[directory] = found

    complete_dirs = [
        directory for directory, found in inventories.items()
        if all(stem.casefold() in found for stem in COES_HYDRO_EXPECTED_STEMS)
    ]
    selected_dir: Path | None = None
    if len(complete_dirs) == 1:
        selected_dir = complete_dirs[0]
    elif len(complete_dirs) > 1:
        primary, secondary = complete_dirs[:2]
        differing = []
        for stem in COES_HYDRO_EXPECTED_STEMS:
            left = inventories[primary][stem.casefold()]
            right = inventories[secondary][stem.casefold()]
            if _sha256_local(left) != _sha256_local(right):
                differing.append(stem)
        if differing:
            return {
                "status": "AMBIGUOUS_CONFLICTING_SOURCE_DIRECTORIES",
                "source_directories": [str(primary), str(secondary)],
                "conflicting_workbooks": differing,
                "ready": False,
            }
        selected_dir = primary
    else:
        selected_dir = max(
            candidate_dirs,
            key=lambda directory: len(inventories[directory]),
        )

    found = inventories[selected_dir]
    missing = [
        stem for stem in COES_HYDRO_EXPECTED_STEMS
        if stem.casefold() not in found
    ]
    status = (
        "ALL_FIVE_SOURCE_WORKBOOKS_PRESENT"
        if not missing
        else "SOURCE_WORKBOOKS_PARTIAL_OR_MISSING"
    )
    return {
        "status": (
            "SOURCE_WORKBOOKS_PRESENT_MANIFEST_REBUILD_REQUIRED"
            if not missing and manifest_invalid_reason
            else status
        ),
        "config_path": str(COES_HYDRO_CONFIG),
        "configured_source_dir": str(configured_dir),
        "preserved_raw_source_dir": str(preserved_dir),
        "source_dir": str(selected_dir),
        "conversion_manifest": str(conversion_manifest),
        "conversion_manifest_exists": conversion_manifest.is_file(),
        "manifest_invalid_reason": manifest_invalid_reason,
        "source_workbook_count": len(found),
        "source_workbooks": {
            Path(path).stem: str(path) for path in found.values()
        },
        "missing_workbooks": missing,
        "ready": not missing,
    }


def _sha256_local(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-restore", action="store_true")
    parser.add_argument("--skip-heavy", action="store_true", help="Skip full-resolution PISCO/ARNOVIC Parquet materialization.")
    parser.add_argument("--skip-network", action="store_true")
    parser.add_argument("--skip-sicoes-audits", action="store_true")
    parser.add_argument(
        "--acquire-coes-sicoes-history",
        action="store_true",
        help="Explicitly request missing COES generation-meter months; requires COES_COOKIE and numeric COES_COMPANIES.",
    )
    parser.add_argument("--coes-date-from", default="2018-01-01")
    parser.add_argument("--coes-date-to", default="2026-11-30")
    parser.add_argument("--coes-max-pages", type=int, default=500)
    parser.add_argument(
        "--include-era5-land",
        action="store_true",
        help="Build candidate Silver for already-acquired ERA5-Land manifests. Never downloads ERA5 data.",
    )
    parser.add_argument("--keep-artifact-archives", action="store_true")
    parser.add_argument("--overwrite-conflicting-raw", action="store_true")
    parser.add_argument("--chunk-days", type=int, default=64)
    parser.add_argument("--minimum-free-gb", type=float, default=10.0)
    parser.add_argument("--allow-low-disk", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=21600)
    args = parser.parse_args(argv)
    try:
        coes_start = datetime.strptime(args.coes_date_from, "%Y-%m-%d").date()
        coes_end = datetime.strptime(args.coes_date_to, "%Y-%m-%d").date()
    except ValueError:
        parser.error("--coes-date-from and --coes-date-to must use YYYY-MM-DD.")
    if coes_end < coes_start:
        parser.error("--coes-date-to must be on or after --coes-date-from.")
    if args.coes_max_pages < 1:
        parser.error("--coes-max-pages must be positive.")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(ROOT)
    free_gb = disk.free / (1024 ** 3)
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "repository": REPOSITORY,
        "branch": BRANCH,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "disk": {
            "free_gb_at_start": round(free_gb, 2),
            "minimum_recommended_gb": args.minimum_free_gb,
        },
        "stages": [],
        "gold_authorized": False,
        "training_authorized": False,
    }
    if free_gb < args.minimum_free_gb:
        warning = (
            f"Only {free_gb:.2f} GB free; {args.minimum_free_gb:.2f} GB recommended for artifact "
            "restore plus full Parquet materialization."
        )
        report["disk"]["warning"] = warning
        print(f"[WARNING] {warning}", file=sys.stderr)
        if not args.allow_low_disk:
            report["stages"].append(skipped_stage(
                "preflight_low_disk",
                "Use --allow-low-disk only after ensuring sufficient scratch and output storage.",
            ))
            report["status"] = "BLOCKED_LOW_DISK"
            _json_write(OUTPUT / "pipeline_report.json", report)
            return 2

    python = sys.executable
    common_timeout = args.timeout_seconds
    has_coes_session_cookie = bool(os.getenv("COES_COOKIE", "").strip())
    company_tokens = [
        token.strip()
        for token in os.getenv("COES_COMPANIES", "").replace(";", ",").split(",")
        if token.strip()
    ]
    coes_companies = bool(company_tokens) and all(token.isdigit() for token in company_tokens)
    if not args.skip_restore:
        restore_cmd = [
            python, "scripts/restore_p02_action_artifacts.py",
            "--repository", REPOSITORY, "--branch", BRANCH, "--root", str(ROOT),
            "--timeout", "180",
        ]
        if args.keep_artifact_archives:
            restore_cmd.append("--keep-archives")
        if args.overwrite_conflicting_raw:
            restore_cmd.append("--overwrite")
        restore_stage = run_stage(
            "restore_github_action_artifacts", restore_cmd, timeout_seconds=3600
        )
        restore_report_path = OUTPUT / "artifact_restore_manifest.json"
        if restore_report_path.is_file():
            try:
                restore_report = json.loads(
                    restore_report_path.read_text(encoding="utf-8")
                )
                report["artifact_restore"] = restore_report
                restore_status = str(restore_report.get("status") or "")
                if restore_status in {
                    "RESTORED_WITH_LOCAL_CONFLICTS", "RESTORED_WITH_BACKUPS"
                }:
                    restore_stage["status"] = "WARNING"
                    restore_stage["warning"] = (
                        "Artifact restore preserved other local conflicts and/or backed up "
                        "known derived ANA outputs before refreshing them; inspect "
                        "artifact_restore_manifest.json and artifact_conflict_backups."
                    )
                elif restore_status == "PARTIAL_FAILURES":
                    restore_stage["warning"] = (
                        "One or more source artifacts could not be restored; "
                        "inspect artifact_restore_manifest.json. Any RAW conflicts were preserved."
                    )
            except (OSError, ValueError, TypeError):
                restore_stage["status"] = "WARNING"
                restore_stage["warning"] = (
                    "Artifact restore manifest could not be parsed; inspect its file directly."
                )
        report["stages"].append(restore_stage)
    else:
        report["stages"].append(skipped_stage("restore_github_action_artifacts", "--skip-restore"))

    def stage_if(
        name: str,
        script: str,
        *,
        prerequisites: list[Path] | None = None,
        extra_args: list[str] | None = None,
        timeout: int | None = None,
    ) -> None:
        missing = [str(path.relative_to(ROOT)) for path in (prerequisites or []) if not path.exists()]
        if missing:
            report["stages"].append(skipped_stage(name, f"missing prerequisites: {missing}"))
            return
        command = [python, script, *(extra_args or [])]
        report["stages"].append(run_stage(
            name, command, timeout_seconds=timeout or common_timeout
        ))

    layer8_source = ROOT / "data/interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_aois.geojson"
    ana_manifest = ROOT / "data/manifests/ana/ana_hydrographic_units_manifest.json"
    stage_if(
        "prepare_ana_layer8_basin_aois",
        "scripts/build_ana_pfafstetter_basin_aois.py",
        prerequisites=[layer8_source, ana_manifest],
    )
    basin_aois = ROOT / "data/interim/ana/hydrographic_units/ana_pfafstetter_layer8_basin_aois.geojson"
    ana_station_csv = _latest("ana_station_candidates_*.csv", ROOT / "data/interim/ana")
    sen_station_csv = _latest("senamhi_station_candidates_*.csv", ROOT / "data/interim/senamhi")
    candidate_prerequisites = [
        basin_aois,
        ana_station_csv or ROOT / "__missing_ana__.csv",
        sen_station_csv or ROOT / "__missing_senamhi__.csv",
    ]
    stage_if(
        "build_ana_senamhi_station_basin_candidates",
        "scripts/build_station_basin_candidates.py",
        prerequisites=candidate_prerequisites,
        extra_args=["--output-dir", str(OUTPUT / "station_basin_candidates")],
    )
    stage_if(
        "build_station_observation_acquisition_queue",
        "scripts/build_station_observation_acquisition_queue.py",
        prerequisites=[
            OUTPUT / "station_basin_candidates/ana_station_basin_spatial_candidates.csv",
            OUTPUT / "station_basin_candidates/senamhi_station_basin_spatial_candidates.csv",
        ],
        extra_args=[
            "--ana", str(OUTPUT / "station_basin_candidates/ana_station_basin_spatial_candidates.csv"),
            "--senamhi", str(OUTPUT / "station_basin_candidates/senamhi_station_basin_spatial_candidates.csv"),
            "--output-dir", str(OUTPUT / "station_observation_requests"),
        ],
    )

    if args.skip_heavy:
        report["stages"].append(skipped_stage("build_piscop_basin_silver", "--skip-heavy"))
        report["stages"].append(skipped_stage("build_pisco_arnovic_silver", "--skip-heavy"))
    else:
        stage_if(
            "build_piscop_basin_silver",
            "scripts/build_piscop_basin_silver_parquet.py",
            prerequisites=[
                ROOT / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc",
                ROOT / "data/manifests/pisco/piscop_v3_daily.json",
                basin_aois,
            ],
            extra_args=["--root", str(ROOT), "--chunk-days", str(args.chunk_days)],
        )
        stage_if(
            "build_pisco_arnovic_silver",
            "scripts/build_pisco_arnovic_silver.py",
            prerequisites=[
                ROOT / "data/raw/pisco_arnovic_v1_1/PISCO_ARNOVIC_v1.1.nc",
                ROOT / "data/manifests/pisco_arnovic/pisco_arnovic_daily.json",
            ],
            extra_args=["--root", str(ROOT), "--chunk-days", str(args.chunk_days)],
        )

    if args.skip_network:
        report["stages"].append(skipped_stage("audit_pisco_arnovic_network", "--skip-network"))
    else:
        stage_if(
            "audit_pisco_arnovic_network",
            "scripts/audit_pisco_arnovic_network.py",
            prerequisites=[
                ROOT / "data/raw/pisco_arnovic_v1_1/riv_pisco_arnovic_v1.1.gpkg",
                ROOT / "data/raw/pisco_arnovic_v1_1/cat_pisco_arnovic_v1.1.gpkg",
            ],
            extra_args=["--output-dir", str(OUTPUT / "pisco_arnovic_network")],
        )

    stage_if(
        "audit_coes_static_fichas",
        "scripts/run_coes_static_ficha_audit.py",
        prerequisites=[ROOT / "data/raw/coes/technical_sheets"],
    )

    coes_hydro_state = _coes_hydrology_readiness()
    report["coes_hydrology_source_readiness"] = coes_hydro_state
    if coes_hydro_state.get("ready"):
        coes_stage = run_stage(
            "ingest_coes_hydrology_caudal_and_volume_exports",
            [
                python, "scripts/run_coes_hydrology_ingestion.py",
                "--root", str(ROOT),
                "--config", str(COES_HYDRO_CONFIG),
                "--source-dir", str(coes_hydro_state["source_dir"]),
            ],
            timeout_seconds=common_timeout,
        )
        coes_workflow_report = ROOT / "outputs/coes_hydrology_ingestion/workflow_report.json"
        if coes_stage["status"] == "SUCCESS" and coes_workflow_report.is_file():
            try:
                coes_doc = json.loads(
                    coes_workflow_report.read_text(encoding="utf-8")
                )
                coes_status = str(coes_doc.get("status") or "")
                if coes_status.startswith("BUILT_WITH_") or coes_status == "HOLD":
                    coes_stage["status"] = "WARNING"
                    coes_stage["warning"] = (
                        f"COES candidate workflow completed with reconciliation status {coes_status}; "
                        "review workflow_report.json and daily-build manifest. Gold/training remain HOLD."
                    )
                coes_stage["workflow_status"] = coes_status
            except (OSError, ValueError, TypeError):
                coes_stage["status"] = "WARNING"
                coes_stage["warning"] = (
                    "COES workflow completed but its workflow report could not be parsed."
                )
        report["stages"].append(coes_stage)
    else:
        report["stages"].append(skipped_stage(
            "ingest_coes_hydrology_caudal_and_volume_exports",
            (
                f"Conversion manifest absent and required original workbooks are missing: "
                f"{coes_hydro_state.get('missing_workbooks', [])}; "
                f"configured source directory: {coes_hydro_state.get('source_dir')}"
            ),
        ))

    coes_filter_fingerprint = hashlib.sha256(
        ",".join(company_tokens).encode("utf-8")
    ).hexdigest()[:10] if company_tokens else "no_company_filter"
    historical_staging = (
        ROOT / "data/interim/coes/sicoes_historical"
        / (
            f"sicoes_meter_intervals_{coes_start:%Y%m%d}_{coes_end:%Y%m%d}_"
            f"{coes_filter_fingerprint}_p{args.coes_max_pages}.csv"
        )
    )
    historical_profile = historical_staging.with_name(
        f"{historical_staging.stem}_daily_profiles.csv"
    )
    historical_acquisition_manifest = (
        ROOT / "data/raw/coes/sicoes_meter_list/historical_acquisition_manifest.json"
    )
    if args.acquire_coes_sicoes_history:
        if not has_coes_session_cookie:
            report["stages"].append(skipped_stage(
                "acquire_coes_sicoes_generation_history",
                "COES_COOKIE is not configured in the local process environment.",
            ))
        elif not coes_companies:
            report["stages"].append(skipped_stage(
                "acquire_coes_sicoes_generation_history",
                "COES_COMPANIES must contain explicit numeric company IDs, comma-separated.",
            ))
        else:
            report["stages"].append(run_stage(
                "acquire_coes_sicoes_generation_history",
                [
                    python, "scripts/acquire_coes_hydro_history.py",
                    "--date-from", coes_start.isoformat(),
                    "--date-to", coes_end.isoformat(),
                    "--companies", ",".join(company_tokens),
                    "--output-dir", str(ROOT / "data/raw/coes/sicoes_meter_list"),
                    "--max-pages", str(args.coes_max_pages),
                ],
                timeout_seconds=common_timeout,
            ))
            history_ready = False
            if historical_acquisition_manifest.is_file():
                try:
                    history_doc = json.loads(
                        historical_acquisition_manifest.read_text(encoding="utf-8")
                    )
                    history_ready = (
                        history_doc.get("requested_start") == coes_start.isoformat()
                        and history_doc.get("requested_end") == coes_end.isoformat()
                    )
                except (OSError, ValueError, json.JSONDecodeError):
                    history_ready = False
            if history_ready:
                report["stages"].append(run_stage(
                    "build_sicoes_profiles_from_preserved_html",
                    [
                        python, "scripts/prepare_sicoes_hydro_intervals.py",
                        "--date-from", coes_start.isoformat(),
                        "--date-to", coes_end.isoformat(),
                        "--companies", ",".join(company_tokens),
                        "--output-dir", str(ROOT / "data/raw/coes/sicoes_meter_list"),
                        "--staging-file", str(historical_staging),
                        "--max-pages", str(args.coes_max_pages),
                    ],
                    timeout_seconds=common_timeout,
                ))
            else:
                report["stages"].append(skipped_stage(
                    "build_sicoes_profiles_from_preserved_html",
                    "The just-requested date-range acquisition manifest was not produced or did not match this run.",
                ))
    else:
        report["stages"].append(skipped_stage(
            "acquire_coes_sicoes_generation_history",
            "Explicit opt-in required: --acquire-coes-sicoes-history. Existing central-plan profiles remain reused.",
        ))
        report["stages"].append(skipped_stage(
            "build_sicoes_profiles_from_preserved_html",
            "No new SICOES history requested; no profile output is overwritten.",
        ))

    if args.skip_sicoes_audits:
        for name in ("audit_sicoes_availability", "audit_sicoes_interval_semantics", "audit_sicoes_missingness"):
            report["stages"].append(skipped_stage(name, "--skip-sicoes-audits"))
    elif not _current_sicoes_profile().is_file():
        for name in ("audit_sicoes_availability", "audit_sicoes_interval_semantics", "audit_sicoes_missingness"):
            report["stages"].append(skipped_stage(name, f"missing SICOES profile: {_current_sicoes_profile()}"))
    else:
        sicoes_profile = _current_sicoes_profile()
        report["sicoes_profile_audited"] = str(sicoes_profile)
        row_audit = OUTPUT / "sicoes_daily_target_availability"
        report["stages"].append(run_stage(
            "audit_sicoes_availability",
            [
                python, "scripts/audit_sicoes_daily_target_availability.py",
                "--input", str(sicoes_profile), "--output-dir", str(row_audit),
            ],
        ))
        report["stages"].append(run_stage(
            "audit_sicoes_interval_semantics",
            [
                python, "scripts/audit_sicoes_interval_semantics.py",
                "--input", str(sicoes_profile),
                "--output-dir", str(OUTPUT / "sicoes_interval_semantics"),
            ],
        ))
        row_file = row_audit / "sicoes_daily_target_row_audit.csv"
        stage_if(
            "audit_sicoes_missingness",
            "scripts/audit_sicoes_daily_target_missingness.py",
            prerequisites=[row_file],
            extra_args=[
                "--input", str(row_file),
                "--output-dir", str(OUTPUT / "sicoes_missingness"),
            ],
        )


    if args.skip_heavy:
        report["stages"].append(skipped_stage(
            "build_era5_land_candidate_silver",
            "--skip-heavy",
        ))
    elif not args.include_era5_land:
        report["stages"].append(skipped_stage(
            "build_era5_land_candidate_silver",
            "No implicit ERA5 download/materialization; pass --include-era5-land to process already-acquired monthly manifests.",
        ))
    elif not basin_aois.is_file():
        report["stages"].append(skipped_stage(
            "build_era5_land_candidate_silver",
            f"Official ANA basin AOIs are missing: {basin_aois}",
        ))
    else:
        era5_manifest_dir = ROOT / "data/manifests/era5_land"
        era5_files = [
            path for path in sorted(era5_manifest_dir.glob("*.json"))
            if path.name not in {"acquisition_status.json", "acquisition_error.json"}
        ] if era5_manifest_dir.is_dir() else []
        if not era5_files:
            report["stages"].append(skipped_stage(
                "build_era5_land_candidate_silver",
                f"No monthly ERA5-Land manifests found in {era5_manifest_dir}; acquisition is a separate credential/terms-controlled task.",
            ))
        else:
            for variable, temporal_mode in ERA5_VARIABLE_MODES.items():
                stage_if(
                    f"build_era5_land_{variable}_basin_silver",
                    "scripts/build_gridded_hydromet_silver.py",
                    prerequisites=[basin_aois],
                    extra_args=[
                        "--source-type", "era5_land",
                        "--manifest-dir", str(era5_manifest_dir),
                        "--aoi", str(basin_aois),
                        "--variable", variable,
                        "--temporal-mode", temporal_mode,
                        "--minimum-spatial-coverage", "0.95",
                        "--output-dir", str(
                            ROOT / "data/interim/external/gridded_silver/era5_land" / variable
                        ),
                    ],
                    timeout=common_timeout,
                )

    report["stages"].append(run_stage(
        "summarize_hydromet_acquisition",
        [
            python, "scripts/summarize_hydromet_acquisition.py",
            "--root", str(ROOT),
            "--output", str(ROOT / "data/manifests/external/hydromet_acquisition_summary.json"),
        ],
    ))
    report["stages"].append(run_stage(
        "inventory_local_hydromet_assets",
        [
            python, "scripts/inventory_local_hydromet_assets.py",
            "--root", str(ROOT / "data"),
            "--root", str(ROOT / "outputs/p02_local_data_pipeline"),
            "--output", str(OUTPUT / "local_asset_inventory.json"),
        ],
    ))

    try:
        requirements = assess_missing_data()
    except (OSError, csv.Error, ValueError, TypeError) as exc:
        report["stages"].append({
            "name": "assess_missing_data_register",
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
        })
        report["status"] = "FAILED_DATA_REGISTER_VALIDATION"
        report["failure"] = {
            "stage": "assess_missing_data_register",
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        report["summary"] = {
            "stage_count": len(report["stages"]),
            "successful_stages": sum(stage["status"] == "SUCCESS" for stage in report["stages"]),
            "failed_stages": sum(stage["status"] in {"FAILED", "TIMEOUT", "FAILED_TO_START"} for stage in report["stages"]),
            "warning_stages": sum(stage["status"] == "WARNING" for stage in report["stages"]),
            "skipped_stages": sum(stage["status"] == "SKIPPED" for stage in report["stages"]),
            "observation_requirements": 0,
        }
        report["next_actions"] = [
            "Correct the source register schema; no requirement rows were discarded.",
            "Inspect logs for earlier successful and failed acquisition stages.",
            "Do not run Gold panel construction or model training.",
        ]
        _json_write(OUTPUT / "pipeline_report.json", report)
        print(json.dumps({
            "status": report["status"],
            "report": str((OUTPUT / "pipeline_report.json").relative_to(ROOT)),
            "summary": report["summary"],
            "failure": report["failure"],
            "gold_authorized": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2

    _json_write(OUTPUT / "missing_data_requirements.json", requirements)
    with (OUTPUT / "missing_data_requirements.csv").open(
        "w", newline="", encoding="utf-8-sig"
    ) as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "requirement_id", "priority", "variable_family", "required_dataset",
                "source_owner", "expected_grain", "expected_unit", "temporal_resolution",
                "required_period", "minimum_native_fields", "current_evidence",
                "status_when_missing", "access_dependency", "hard_rule", "local_status",
                "local_evidence",
            ],
        )
        writer.writeheader()
        writer.writerows(requirements["requirements"])

    succeeded = sum(stage["status"] == "SUCCESS" for stage in report["stages"])
    failed = [stage for stage in report["stages"] if stage["status"] in {
        "FAILED", "TIMEOUT", "FAILED_TO_START"
    }]
    skipped = [stage for stage in report["stages"] if stage["status"] == "SKIPPED"]
    warnings = [stage for stage in report["stages"] if stage["status"] == "WARNING"]
    report["summary"] = {
        "stage_count": len(report["stages"]),
        "successful_stages": succeeded,
        "failed_stages": len(failed),
        "warning_stages": len(warnings),
        "skipped_stages": len(skipped),
        "observation_requirements": len(requirements["requirements"]),
        "validated_crosswalk_rows": requirements["validated_crosswalk_rows"],
        "validated_coes_point_identity_links": requirements["validated_coes_point_identity_links"],
        "validated_station_to_basin_links": requirements["validated_station_to_basin_links"],
        "validated_basin_to_plant_links": requirements["validated_basin_to_plant_links"],
        "ana_observation_exports": requirements["ana_observation_export_count"],
        "senamhi_observation_exports": requirements["senamhi_observation_export_count"],
        "coes_hydrology_exports": requirements["coes_hydrology_export_count"],
        "coes_caudal_candidate_rows": requirements["coes_caudal_candidate_rows"],
        "coes_volumen_candidate_rows": requirements["coes_volumen_candidate_rows"],
        "era5_land_manifest_count": requirements["era5_land_manifest_count"],
        "era5_land_raw_files_present": requirements["era5_land_raw_files_present"],
    }
    report["status"] = (
        "PROCESSING_PARTIAL_CHECK_STAGE_LOGS"
        if failed
        else "PROCESSING_COMPLETED_WITH_WARNINGS"
        if warnings
        else "PROCESSING_COMPLETED_EXTERNAL_DATA_REQUIRED"
    )
    report["next_actions"] = [
        "Review missing_data_requirements.csv and obtain source-native ANA/SENAMHI/COES observations where access is available.",
        "Complete source-specific unit, event_time, available_at and revision metadata before building predictor panels.",
        "Review station-basin candidates and confirm hydraulic links with official catchment, river, reservoir or engineering evidence.",
        "Review artifact_restore_manifest.json; differing local interim artefacts are preserved and are not silently overwritten.",
        "Review COES daily-long duplicate/period/integrity holds before promoting any hydrology candidate.",
        "Do not run Gold panel construction or model training until the official daily target and the required scientific gates are approved.",
    ]
    _json_write(OUTPUT / "pipeline_report.json", report)
    print(json.dumps({
        "status": report["status"],
        "report": str((OUTPUT / "pipeline_report.json").relative_to(ROOT)),
        "summary": report["summary"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if not failed else 2


if __name__ == "__main__":
    raise SystemExit(main())
