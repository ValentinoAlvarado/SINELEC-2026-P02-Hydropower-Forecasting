"""Summarize public and restricted hydrometeorological source acquisitions.

Only locally present bytes with a matching manifest and SHA-256 are marked
acquired. Inventory catalogues are distinguished from observations and model
simulations. Restricted sources remain explicit blockers until authenticated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_file_record(path: Path, record: dict[str, Any]) -> tuple[bool, str]:
    if not path.is_file():
        return False, "FILE_MISSING"
    expected_bytes = int(record.get("bytes", -1))
    expected_sha = str(record.get("sha256") or "")
    if path.stat().st_size != expected_bytes:
        return False, "BYTE_COUNT_MISMATCH"
    if not expected_sha or sha256_file(path) != expected_sha:
        return False, "SHA256_MISMATCH_OR_MISSING"
    return True, "PASS"


def latest_ana_station_manifest(manifest_dir: Path) -> tuple[Path | None, dict[str, Any] | None]:
    candidates = sorted(
        manifest_dir.glob("ana_station_catalog_*.json"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            return path, json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return None, None


def build_summary(root: Path) -> dict[str, Any]:
    manifests = root / "data" / "manifests"
    raw = root / "data" / "raw"
    records: dict[str, Any] = {}

    ana_manifest_dir = manifests / "ana"
    ana_station_path, ana_station_manifest = latest_ana_station_manifest(ana_manifest_dir)
    station_results = (ana_station_manifest or {}).get("results") or []
    station_successes = [
        item for item in station_results
        if item.get("status") == "ACQUIRED_CANDIDATE_INVENTORY"
    ]
    records["ana_station_catalogues"] = {
        "status": (
            "NOT_ACQUIRED"
            if not ana_station_manifest
            else (
                "ACQUIRED_CANDIDATE_INVENTORY"
                if len(station_successes) == len(station_results) and station_results
                else "PARTIAL_OR_NOT_ACQUIRED"
            )
        ),
        "manifest": str(ana_station_path.relative_to(root)) if ana_station_path else None,
        "requested_sources": (ana_station_manifest or {}).get("requested_sources", []),
        "source_success_count": len(station_successes),
        "source_count": len(station_results),
        "candidate_feature_count": (
            (ana_station_manifest or {}).get("candidate_feature_count_total_before_deduplication", 0)
        ),
        "historical_observations_acquired": False,
        "limitations": [
            "These are station inventories, not station observation time series.",
            "Reuse rights and station-to-basin/plant links remain under review.",
        ],
    }

    ana_units_manifest = ana_manifest_dir / "ana_hydrographic_units_manifest.json"
    ana_units_raw = raw / "ana" / "hydrographic_units" / "ana_unidades_hidrograficas_pfafstetter.zip"
    if ana_units_manifest.is_file():
        try:
            payload = json.loads(ana_units_manifest.read_text(encoding="utf-8"))
            output_status = {}
            for name, record in (payload.get("outputs") or {}).items():
                path = Path(str(record.get("path") or ""))
                if not path.is_absolute():
                    path = root / path
                output_status[name] = validate_file_record(path, record)

            if payload.get("raw_files"):
                raw_status = {}
                for record in payload.get("raw_files", []):
                    path = Path(str(record.get("path") or ""))
                    if not path.is_absolute():
                        path = root / path
                    raw_status[str(record.get("name") or path.name)] = validate_file_record(path, record)
                raw_valid = bool(raw_status) and all(ok for ok, _ in raw_status.values())
                raw_validation = {
                    name: {"valid": ok, "status": state}
                    for name, (ok, state) in raw_status.items()
                }
            else:
                raw_valid, raw_validation = validate_file_record(
                    ana_units_raw, payload.get("raw") or {}
                )

            outputs_valid = bool(output_status) and all(ok for ok, _ in output_status.values())
            acquired = raw_valid and outputs_valid and int(payload.get("feature_count", 0)) > 0
            records["ana_hydrographic_units"] = {
                "status": "ACQUIRED_CANDIDATE_AOI_GEOMETRY" if acquired else "INVALID_OR_INCOMPLETE",
                "manifest": str(ana_units_manifest.relative_to(root)),
                "raw_validation": raw_validation,
                "feature_count": payload.get("feature_count"),
                "unique_unit_codes": payload.get("unique_hydrographic_unit_codes"),
                "layer_feature_counts": payload.get("layer_feature_counts"),
                "outputs": {name: {"valid": ok, "status": state} for name, (ok, state) in output_status.items()},
                "crosswalk_status": payload.get("crosswalk_status", "NOT_LINKED_TO_COES_CENTRALS_OR_UNITS"),
                "observations_acquired": False,
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            records["ana_hydrographic_units"] = {"status": "INVALID_MANIFEST", "error": str(exc)}
    else:
        status_path = ana_manifest_dir / "ana_hydrographic_units_acquisition_status.json"
        status = None
        if status_path.is_file():
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                status = None
        records["ana_hydrographic_units"] = {
            "status": (status or {}).get("status", "NOT_ACQUIRED"),
            "error_type": (status or {}).get("error_type"),
            "acquisition_error": (status or {}).get("error"),
        }

    senamhi_manifest_path = manifests / "senamhi" / "senamhi_station_catalogue_wfs.json"
    if senamhi_manifest_path.is_file():
        try:
            payload = json.loads(senamhi_manifest_path.read_text(encoding="utf-8"))
            raw_status = {}
            for record in payload.get("raw_files", []):
                item_path = Path(str(record.get("path") or ""))
                if not item_path.is_absolute():
                    item_path = raw / "senamhi" / "station_catalogue_wfs" / item_path.name
                ok, validation = validate_file_record(item_path, record)
                raw_status[item_path.name] = {"valid": ok, "validation": validation}
            csv_record = payload.get("normalized_csv") or {}
            csv_path = Path(str(csv_record.get("path") or ""))
            if not csv_path.is_absolute():
                csv_path = root / "data" / "interim" / "senamhi" / csv_path.name
            csv_valid, csv_validation = validate_file_record(csv_path, csv_record)
            complete = bool(raw_status) and all(
                item["valid"] for item in raw_status.values()
            ) and csv_valid and int(payload.get("feature_count_downloaded", 0)) > 0
            records["senamhi_station_catalogue"] = {
                "status": "ACQUIRED_CANDIDATE_STATION_GEOMETRY" if complete else "INVALID_OR_INCOMPLETE",
                "manifest": str(senamhi_manifest_path.relative_to(root)),
                "feature_count_downloaded": payload.get("feature_count_downloaded"),
                "candidate_layer_count": payload.get("candidate_layer_count"),
                "raw_files": raw_status,
                "normalized_csv": {"valid": csv_valid, "validation": csv_validation},
                "historical_station_observations_acquired": False,
                "panel_eligible": False,
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            records["senamhi_station_catalogue"] = {"status": "INVALID_MANIFEST", "error": str(exc)}
    else:
        status_path = manifests / "senamhi" / "station_catalogue_acquisition_status.json"
        status = None
        if status_path.is_file():
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                status = None
        records["senamhi_station_catalogue"] = {
            "status": (status or {}).get("status", "NOT_ACQUIRED"),
            "acquisition_error": (status or {}).get("error"),
        }

    pisco_manifest_path = manifests / "pisco" / "piscop_v3_daily.json"
    pisco_raw = raw / "pisco" / "PISCOp_d_v3.0_1981-2025.nc"
    if pisco_manifest_path.is_file():
        try:
            payload = json.loads(pisco_manifest_path.read_text(encoding="utf-8"))
            valid, validation = validate_file_record(pisco_raw, payload.get("raw") or {})
            records["piscop_v3"] = {
                "status": "ACQUIRED_BRONZE" if valid else "INVALID_OR_INCOMPLETE",
                "manifest": str(pisco_manifest_path.relative_to(root)),
                "raw_validation": validation,
                "bytes": pisco_raw.stat().st_size if pisco_raw.exists() else None,
                "sha256": sha256_file(pisco_raw) if pisco_raw.exists() else None,
                "coverage": payload.get("coverage"),
                "license": payload.get("license"),
                "available_at_status": (
                    payload.get("temporal_availability") or {}
                ).get("availability_status", "NOT_ESTABLISHED"),
                "panel_eligible": False,
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            records["piscop_v3"] = {"status": "INVALID_MANIFEST", "error": str(exc)}
    else:
        status_path = manifests / "pisco" / "acquisition_status.json"
        status = None
        if status_path.is_file():
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                status = None
        records["piscop_v3"] = {
            "status": (status or {}).get("status", "NOT_ACQUIRED"),
            "acquisition_error": (status or {}).get("error"),
        }

    arno_manifest_path = manifests / "pisco_arnovic" / "pisco_arnovic_daily.json"
    if arno_manifest_path.is_file():
        try:
            payload = json.loads(arno_manifest_path.read_text(encoding="utf-8"))
            component_status = {}
            for name, record in (payload.get("components") or {}).items():
                component = Path(str(record.get("path") or ""))
                if not component.is_absolute():
                    component = root / component
                ok, validation = validate_file_record(component, record)
                component_status[name] = {
                    "valid": ok,
                    "validation": validation,
                    "bytes": component.stat().st_size if component.exists() else None,
                    "sha256": sha256_file(component) if component.exists() else None,
                }
            complete = (
                set(component_status) == {
                    "PISCO_ARNOVIC_v1.1_header_info.txt",
                    "PISCO_ARNOVIC_v1.1.nc",
                    "riv_pisco_arnovic_v1.1.gpkg",
                    "cat_pisco_arnovic_v1.1.gpkg",
                }
                and all(item["valid"] for item in component_status.values())
            )
            records["pisco_arnovic_v1_1"] = {
                "status": "ACQUIRED_BRONZE" if complete else "PARTIAL_OR_INVALID",
                "manifest": str(arno_manifest_path.relative_to(root)),
                "components": component_status,
                "validation": payload.get("validation"),
                "data_quality": payload.get("data_quality"),
                "data_quality_status": payload.get(
                    "data_quality_status",
                    (payload.get("data_quality") or {}).get("status", "NOT_REPORTED"),
                ),
                "product_class": payload.get("hydrology_product_class"),
                "variable": payload.get("variable"),
                "unit": payload.get("unit"),
                "coverage": payload.get("temporal_coverage_declared"),
                "available_at_status": payload.get("available_at_status"),
                "basin_crosswalk_status": payload.get("basin_crosswalk_status"),
                "panel_eligible": payload.get("panel_eligible", False),
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            records["pisco_arnovic_v1_1"] = {"status": "INVALID_MANIFEST", "error": str(exc)}
    else:
        status_path = manifests / "pisco_arnovic" / "acquisition_status.json"
        status = None
        if status_path.is_file():
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                status = None
        records["pisco_arnovic_v1_1"] = {
            "status": (status or {}).get("status", "NOT_ACQUIRED"),
            "acquisition_error": (status or {}).get("error"),
        }

    records["ana_historical_observations"] = {
        "status": "AUTHENTICATED_OR_ONRH_EXPORT_REQUIRED",
        "raw_files_present": False,
        "reason": (
            "The official ONRH exposes hydrological reports and SADHO operational series, "
            "but no reviewed bulk public observation endpoint/export contract is wired into "
            "the repository. Inventory and polygon layers are not observations."
        ),
    }
    records["senamhi_station_observations"] = {
        "status": "APPROVED_API_ACCOUNT_AND_API_KEY_REQUIRED",
        "raw_files_present": False,
        "reason": (
            "The SENAMHI Observatory REST API requires an approved account and API key; "
            "the public WFS is available without credentials but carries spatial layers, "
            "not historical observations. API access also restricts caller public IPs."
        ),
    }
    records["era5_land"] = {
        "status": "CDS_TOKEN_TERMS_AND_AOI_REQUIRED",
        "raw_files_present": any((raw / "era5_land").rglob("*")) if (raw / "era5_land").exists() else False,
        "reason": (
            "CDS API requires an account token, manual acceptance of dataset terms, "
            "and a defined basin AOI/date/variable request."
        ),
    }

    public_sources = (
        "ana_station_catalogues",
        "ana_hydrographic_units",
        "senamhi_station_catalogue",
        "piscop_v3",
        "pisco_arnovic_v1_1",
    )
    acquired_public = [
        source for source in public_sources
        if str(records[source].get("status", "")).startswith("ACQUIRED")
    ]
    partial_public = [
        source for source in public_sources
        if str(records[source].get("status", "")).startswith(
            ("PARTIAL", "INVALID", "HOLD_OR_FAILED")
        )
    ]
    return {
        "dataset_id": "P02_PUBLIC_HYDROMET_ACQUISITION_STATUS",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "repository_branch": "feature/coes-meter-export-ingestion-gate",
        "source_results": records,
        "public_source_acquisition_count": len(acquired_public),
        "public_source_partial_or_failed_count": len(partial_public),
        "public_sources_acquired": acquired_public,
        "public_sources_partial_or_failed": partial_public,
        "model_training_authorized": False,
        "gold_authorized": False,
        "decision": (
            "PUBLIC_SOURCES_ACQUIRED"
            if acquired_public and not partial_public
            else (
                "PUBLIC_SOURCES_PARTIALLY_ACQUIRED"
                if acquired_public
                else (
                    "PUBLIC_SOURCE_ACQUISITION_ATTEMPTED_WITH_ERRORS"
                    if partial_public
                    else "NO_PUBLIC_SOURCE_ACQUISITION_VALIDATED"
                )
            )
        ),
        "important_distinction": (
            "PISCO-ARNOVIC is model-simulated discharge, PISCOp is gridded precipitation, "
            "ANA station catalogues are station inventories, and ANA polygons are basin geometry. "
            "None of these should be labelled as observed gauge discharge or SENAMHI station observations."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/manifests/external/hydromet_acquisition_summary.json"),
    )
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    output = args.output if args.output.is_absolute() else root / args.output
    summary = build_summary(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
