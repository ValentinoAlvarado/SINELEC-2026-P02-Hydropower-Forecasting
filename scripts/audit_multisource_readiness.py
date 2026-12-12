"""Audit current Bronze/Silver assets and evidence-gated multisource readiness."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

try:
    from hydropower_forecasting.data.manifest_inventory import discover_bronze_assets
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from hydropower_forecasting.data.manifest_inventory import discover_bronze_assets

try:
    from scripts.validate_institutional_crosswalk import validate_rows
except ModuleNotFoundError:
    from validate_institutional_crosswalk import validate_rows

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ALIASES = {
    "coes_generation_target": ("coes", "sicoes"),
    "ana_snirh": ("ana_snirh",),
    "senamhi_station_observations": ("senamhi_station_observation", "senamhi_daily_observation"),
    "osinergmin_hydro_plants_2014": ("osinergmin",),
    "minem_installed_capacity": ("minem_capacity",),
    "minem_company_directory": ("minem_company_directory",),
    "minem_generation_concessions": ("minem_concessions",),
    "pisco_precipitation_temperature_pet": ("senamhi_piscop_v3_daily_precipitation",),
    "pisco_arnovic_daily_streamflow_v1_1": ("pisco_arnovic_v1_1",),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _path_status(path: Path, expected_sha: str | None, expected_bytes: Any) -> tuple[bool, bool, bool]:
    exists = path.is_file()
    if not exists:
        return False, False, False
    sha_ok = bool(expected_sha) and _sha256(path) == expected_sha
    size_ok = expected_bytes is None or path.stat().st_size == expected_bytes
    return True, sha_ok, size_ok


def audit_readiness() -> dict[str, Any]:
    registry_path = ROOT / "configs" / "multisource_sources.yaml"
    registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))["sources"]
    raw_assets = discover_bronze_assets(ROOT)

    silver_assets: list[dict[str, Any]] = []
    silver_root = ROOT / "data" / "interim"
    if silver_root.exists():
        for sidecar_path in sorted(silver_root.rglob("*.manifest.json")):
            sidecar = _load_json(sidecar_path)
            if not sidecar or not sidecar.get("source_id"):
                continue
            output_record = sidecar.get("output")
            if isinstance(output_record, dict):
                relative_output = output_record.get("path")
                expected_output_sha = output_record.get("sha256")
            else:
                relative_output = output_record
                expected_output_sha = sidecar.get("output_sha256")
            output_path = Path(str(relative_output)) if relative_output else sidecar_path.with_name(
                sidecar_path.name.removesuffix(".manifest.json") + ".csv"
            )
            if not output_path.is_absolute():
                output_path = ROOT / output_path
            recipe_inputs = ((sidecar.get("recipe") or {}).get("inputs") or [])
            expected_raw_hashes = {
                str(item.get("raw_sha256") or "").lower()
                for item in recipe_inputs if isinstance(item, dict)
            }
            if sidecar.get("raw_sha256"):
                expected_raw_hashes.add(str(sidecar["raw_sha256"]).lower())
            raw_hash_exists = any(
                item["status"] == "ACQUIRED"
                and item["sha256"] in expected_raw_hashes
                and item["sha256_pass"]
                for item in raw_assets
            )
            exists = output_path.is_file()
            output_sha_ok = (
                not expected_output_sha
                or (exists and _sha256(output_path) == str(expected_output_sha).lower())
            )
            status = "NORMALIZED" if exists and output_sha_ok and raw_hash_exists else "HOLD"
            silver_assets.append({
                "asset_type": "SILVER",
                "source_id": sidecar["source_id"],
                "dataset_id": sidecar.get("dataset_id"),
                "sidecar": sidecar_path.resolve().relative_to(ROOT).as_posix(),
                "output": output_path.resolve().relative_to(ROOT).as_posix()
                    if output_path.is_relative_to(ROOT) else str(output_path),
                "output_present": exists,
                "output_sha256_pass": bool(output_sha_ok),
                "bronze_hash_verified": raw_hash_exists,
                "quality_status": sidecar.get("quality_status")
                    or sidecar.get("scientific_gate", "NOT_REPORTED"),
                "status": status,
            })

    crosswalk_path = ROOT / "data" / "interim" / "institutional_crosswalk" / "institutional_crosswalk.csv"
    crosswalk_rows: list[dict[str, str]] = []
    if crosswalk_path.is_file():
        with crosswalk_path.open("r", encoding="utf-8-sig", newline="") as stream:
            crosswalk_rows = list(csv.DictReader(stream))
    crosswalk_audit = validate_rows(crosswalk_rows)
    crosswalk_audit["file_present"] = crosswalk_path.is_file()
    validated_relationships = {
        str(row.get("relationship", "")).strip().lower()
        for row in crosswalk_rows
        if str(row.get("status", "")).strip().upper() == "VALIDATED"
    }
    coes_chain = {
        "coes_point_to_generator_unit",
        "generator_unit_to_plant",
    }.issubset(validated_relationships)
    crosswalk_audit["coes_meter_unit_plant_chain_validated"] = coes_chain

    target_approval_path = ROOT / "data" / "manifests" / "coes_daily_energy_approval.json"
    target_approval = _load_json(target_approval_path) if target_approval_path.is_file() else None
    required_target_checks = (
        "physical_identity_verified",
        "measurement_quantity_verified",
        "unit_verified",
        "boundary_verified",
        "daily_coverage_verified",
        "availability_verified",
        "rights_review_passed",
    )
    checks = (target_approval or {}).get("checks") or {}
    check_evidence_passed = all(
        isinstance(checks.get(name), dict)
        and checks[name].get("passed") is True
        and bool(checks[name].get("evidence_reference"))
        for name in required_target_checks
    )
    target_artifact = (target_approval or {}).get("target_artifact") or {}
    target_artifact_path = ROOT / str(target_artifact.get("path", ""))
    target_artifact_exists, target_artifact_sha_ok, _ = _path_status(
        target_artifact_path,
        target_artifact.get("sha256"),
        None,
    )
    target_metadata_ok = (
        target_approval
        and target_artifact.get("source") == "COES"
        and target_artifact.get("variable") == "generation_energy_mwh"
        and target_artifact.get("unit") == "MWh/day"
        and target_artifact.get("timezone") == "America/Lima"
        and target_artifact.get("temporal_support") == "[D 00:00, D+1 00:00)"
    )
    target_approved = bool(
        target_metadata_ok
        and target_artifact_exists
        and target_artifact_sha_ok
        and check_evidence_passed
        and target_approval.get("reviewer")
        and target_approval.get("reviewed_at")
    )

    aliases: dict[str, list[str]] = {}
    for key in registry:
        aliases[key] = SOURCE_ALIASES.get(key, (key.split("_")[0],))
    source_statuses = {}
    for key, source in registry.items():
        tokens = aliases[key]
        source_raw = [item for item in raw_assets if any(
            token == item["source_id"].casefold()
            or (key not in {"pisco_precipitation_temperature_pet",
                            "pisco_arnovic_daily_streamflow_v1_1",
                            "senamhi_station_observations"}
                and token in item["source_id"].casefold())
            for token in tokens
        )]
        source_silver = [item for item in silver_assets if any(
            token == str(item.get("source_id") or "").casefold()
            or token == str(item.get("dataset_id") or "").casefold()
            or token in str(item.get("source_id") or "").casefold()
            for token in tokens
        )]
        if source_raw and all(item["status"] == "ACQUIRED" for item in source_raw):
            acquisition_status = "ACQUIRED"
        elif source_raw:
            acquisition_status = "HOLD"
        else:
            acquisition_status = "HOLD"
        normalization_status = (
            "NORMALIZED" if source_silver and all(item["status"] == "NORMALIZED" for item in source_silver)
            else "HOLD"
        )
        source_statuses[key] = {
            "institution": source.get("institution", key),
            "acquisition_status": acquisition_status,
            "normalization_status": normalization_status,
            "bronze_assets": source_raw,
            "silver_assets": source_silver,
            "scientific_validation_status": "VALIDATED" if crosswalk_audit["crosswalk_status"] == "VALIDATED" else "HOLD",
            "configured_access": source.get("access_requirements") or source.get("access") or source.get("acquisition_method"),
            "configured_license_status": source.get("license_status") or source.get("license"),
        }

    gold_approved = (
        target_approved
        and crosswalk_audit["crosswalk_status"] == "VALIDATED"
        and coes_chain
    )
    status_items = [item["status"] for item in raw_assets + silver_assets]
    if crosswalk_audit["crosswalk_status"] == "VALIDATED":
        status_items.append("VALIDATED")
    else:
        status_items.append("HOLD")

    return {
        "report_version": "2.0.0",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source_statuses": source_statuses,
        "assets": {"bronze": raw_assets, "silver": silver_assets},
        "asset_status_counts": {
            name: status_items.count(name)
            for name in ("ACQUIRED", "NORMALIZED", "VALIDATED", "HOLD", "BLOCKED")
        },
        "crosswalk": crosswalk_audit,
        "target_gate": {
            "approval_manifest_present": target_approval is not None,
            "approval_manifest": (
                target_approval_path.resolve().relative_to(ROOT).as_posix()
                if target_approval is not None else None
            ),
            "required_checks": list(required_target_checks),
            "passed": target_approved,
            "artifact_present": bool(target_artifact_exists),
            "artifact_sha256_pass": bool(target_artifact_sha_ok),
            "per_check_evidence_passed": check_evidence_passed,
            "status": "VALIDATED" if target_approved else "HOLD",
        },
        "gold": {
            "daily_panel_present": any(
                path.is_file() for path in (
                    ROOT / "data" / "processed" / "gold" / "daily_generation_mwh.csv",
                    ROOT / "data" / "processed" / "gold" / "daily_generation_mwh.parquet",
                )
            ),
            "status": "VALIDATED" if gold_approved else "HOLD",
            "reason": "Gold requires the reviewed COES daily target approval, a fully validated crosswalk, and both COES point-to-unit and unit-to-plant links.",
        },
        "overall_status": "VALIDATED" if gold_approved else "HOLD",
        "training_authorized": bool(gold_approved),
        "forecasting_authorized": bool(gold_approved),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="outputs/multisource_readiness/phase2_readiness.json")
    args = parser.parse_args(argv)
    report = audit_readiness()
    destination = ROOT / args.output
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["overall_status"] == "HOLD" else 0


if __name__ == "__main__":
    raise SystemExit(main())
