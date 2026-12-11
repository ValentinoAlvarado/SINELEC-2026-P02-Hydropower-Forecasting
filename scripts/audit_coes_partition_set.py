"""Run the COES five-partition Bronze/Silver audit and identity-lineage review.

The script reuses the existing SHA-256 Bronze/Silver workflow cache. It never
downloads or modifies RAW observations and never authorizes Gold or training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_catalog_reconciliation import (  # noqa: E402
    reconcile_bronze_silver_catalogs,
)
from hydropower_forecasting.data.coes_interval_workflow import (  # noqa: E402
    run_coes_interval_workflow,
)
from hydropower_forecasting.data.coes_partition_audit import (  # noqa: E402
    audit_partition_contract,
    audit_raw_fingerprint_alignment,
    generate_identity_crosswalk_template,
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _raw_inventory(root: Path, inputs: list[str]) -> dict[str, Any]:
    records = []
    for value in inputs:
        path = (root / value).resolve()
        exists = path.is_file()
        records.append({
            "file": value,
            "exists": exists,
            "bytes": path.stat().st_size if exists else None,
            "sha256": _sha256_file(path) if exists else None,
        })
    missing = [Path(item["file"]).name for item in records if not item["exists"]]
    return {"records": records, "missing": missing, "raw_ready": not missing}


def _load_yaml(path: Path) -> dict:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected YAML mapping: {path}")
    return value


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _blocked_report(
    report_path: Path,
    *,
    status: str,
    bronze_inputs: list[str],
    silver_inputs: list[str],
    missing_inputs: list[str] | None = None,
    reason: str | None = None,
    workflow: dict | None = None,
) -> dict:
    report = {
        "dataset_id": "P02_COES_FIVE_PARTITION_END_TO_END_AUDIT",
        "status": status,
        "expected_inputs": bronze_inputs,
        "silver_inputs": silver_inputs,
        "missing_inputs": missing_inputs or [],
        "reason": reason,
        "workflow": workflow or {},
        "promotion": {
            "physical_meter_identity_verified": False,
            "meter_to_unit_to_plant_crosswalk_verified": False,
            "measurement_boundary_verified": False,
            "quantity_unit_verified": False,
            "interval_statistic_verified": False,
            "historical_available_at_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
    }
    _write_report(report_path, report)
    return report


def _preserve_or_create_crosswalk_template(
    silver_catalog_path: Path,
    template_path: Path,
) -> dict:
    if template_path.is_file():
        template = pd.read_csv(template_path, low_memory=False, keep_default_na=False)
        if "status" not in template.columns:
            all_rows_hold = False
        else:
            all_rows_hold = bool(
                template["status"].astype(str).str.upper().eq("HOLD").all()
            )
        return {
            "path": str(template_path),
            "rows": int(len(template)),
            "status": "EXISTING_REVIEW_PRESERVED_NOT_OVERWRITTEN",
            "sha256": hashlib.sha256(template_path.read_bytes()).hexdigest(),
            "all_rows_hold": all_rows_hold,
            "gold_authorized": False,
            "training_authorized": False,
        }
    return generate_identity_crosswalk_template(silver_catalog_path, template_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--bronze-config",
        default="configs/coes_wide_exports_2018_2026.yaml",
    )
    parser.add_argument(
        "--silver-config",
        default="configs/coes_interval_silver_2018_2026.yaml",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs/coes_partition_set_audit_2018_2026",
    )
    parser.add_argument(
        "--crosswalk-template",
        default="data/interim/coes_meter_identity_crosswalk_2018_2026_unreviewed.csv",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Audit existing Bronze/Silver manifests only; do not run or rebuild either table.",
    )
    parser.add_argument("--force-bronze", action="store_true")
    parser.add_argument("--force-silver", action="store_true")
    args = parser.parse_args(argv)

    root = args.root.expanduser().resolve()
    output_dir = root / args.output_dir
    report_path = output_dir / "partition_set_audit.json"
    bronze_config_path = root / args.bronze_config
    silver_config_path = root / args.silver_config
    bronze_config = _load_yaml(bronze_config_path)
    silver_config = _load_yaml(silver_config_path)
    bronze_inputs = [str(item) for item in bronze_config.get("inputs", [])]
    silver_inputs = [str(item) for item in silver_config.get("inputs", [])]

    if not bronze_inputs or bronze_inputs != silver_inputs:
        report = _blocked_report(
            report_path,
            status="BLOCKED_CONFIG_INPUTS_DIVERGE",
            bronze_inputs=bronze_inputs,
            silver_inputs=silver_inputs,
            reason="Bronze and Silver must audit the exact same ordered RAW partition list.",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    if args.skip_build and (args.force_bronze or args.force_silver):
        parser.error("--skip-build cannot be combined with --force-bronze or --force-silver.")

    if args.skip_build:
        inventory = _raw_inventory(root, bronze_inputs)
        workflow = {
            "status": "SKIPPED_BUILD_EXISTING_BRONZE_SILVER",
            "raw_ready": inventory["raw_ready"],
            "missing_partitions": inventory["missing"],
            "raw_inventory": inventory["records"],
            "parameters": {
                "run_bronze": False,
                "run_silver": False,
                "force_bronze": False,
                "force_silver": False,
            },
            "raw_inputs_modified": False,
            "workflow_manifest_written": False,
        }
    else:
        workflow = run_coes_interval_workflow(
            root,
            bronze_config_path=bronze_config_path,
            silver_config_path=silver_config_path,
            python_executable=sys.executable,
            run_bronze=True,
            run_silver=True,
            force_bronze=args.force_bronze,
            force_silver=args.force_silver,
        )
    if not workflow.get("raw_ready", False):
        report = _blocked_report(
            report_path,
            status="BLOCKED_RAW_PARTITIONS_MISSING",
            bronze_inputs=bronze_inputs,
            silver_inputs=silver_inputs,
            missing_inputs=list(workflow.get("missing_partitions", [])),
            reason=(
                "All five local source CSVs are required. Restore original bytes at the "
                "declared paths; this audit never downloads, fabricates, or replaces RAW."
            ),
            workflow=workflow,
        )
        print(json.dumps({
            "status": report["status"],
            "report": str(report_path.relative_to(root)),
            "missing_inputs": report["missing_inputs"],
            "gold_authorized": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2

    bronze_output = root / bronze_config["output_dir"]
    silver_output = root / silver_config["output_dir"]
    bronze_manifest_path = bronze_output / "bronze_manifest.json"
    bronze_catalog_path = bronze_output / "bronze_series_catalog.csv"
    silver_manifest_path = silver_output / "silver_manifest.json"
    silver_catalog_path = silver_output / "silver_coes_series_catalog.csv"
    required_outputs = [
        bronze_manifest_path,
        bronze_catalog_path,
        silver_manifest_path,
        silver_catalog_path,
    ]
    missing_outputs = [
        str(path.relative_to(root)) for path in required_outputs if not path.is_file()
    ]
    if missing_outputs:
        report = _blocked_report(
            report_path,
            status="HOLD_BRONZE_SILVER_MANIFESTS_NOT_AVAILABLE",
            bronze_inputs=bronze_inputs,
            silver_inputs=silver_inputs,
            missing_inputs=missing_outputs,
            reason=(
                "The RAW inventory is present, but existing Bronze/Silver manifests or "
                "catalogues are missing. Run without --skip-build to build/reuse them."
            ),
            workflow=workflow,
        )
        print(json.dumps({
            "status": report["status"],
            "report": str(report_path.relative_to(root)),
            "missing_outputs": missing_outputs,
            "gold_authorized": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2

    bronze_report = json.loads(bronze_manifest_path.read_text(encoding="utf-8"))
    silver_report = json.loads(silver_manifest_path.read_text(encoding="utf-8"))
    bronze_catalog = pd.read_csv(
        bronze_catalog_path, low_memory=False, keep_default_na=False
    )
    partition_report = audit_partition_contract(
        bronze_report,
        bronze_catalog,
        expected_partitions=list(bronze_config.get("expected_partitions", [])),
        expected_total_rows=int(bronze_config["expected_rows_if_contiguous"]),
        expected_first_timestamp=str(bronze_config["expected_first_timestamp"]),
        expected_last_timestamp=str(bronze_config["expected_last_timestamp"]),
        interval_minutes=int(bronze_config.get("expected_interval_minutes", 15)),
    )
    lineage_report = reconcile_bronze_silver_catalogs(
        bronze_output,
        silver_output,
        output_dir / "bronze_silver_lineage",
    )
    crosswalk_template = _preserve_or_create_crosswalk_template(
        silver_catalog_path,
        root / args.crosswalk_template,
    )

    raw_fingerprint_audit = audit_raw_fingerprint_alignment(
        workflow.get("raw_inventory", []),
        bronze_report,
        silver_report,
    )
    raw_fingerprints_match = (
        raw_fingerprint_audit["status"] == "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH"
    )

    silver_integrity_pass = (
        int(silver_report.get("duplicate_timestamp_count", -1)) == 0
        and int(silver_report.get("cadence_error_count", -1)) == 0
        and bool(silver_report.get("input_files"))
        and {
            str(item.get("file")): item.get("sha256")
            for item in silver_report.get("input_files", [])
        } == {
            str(item.get("source_file")): item.get("sha256")
            for item in bronze_report.get("files", [])
        }
    )
    status = (
        "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW"
        if partition_report["status"] == "PASS_PARTITION_COVERAGE"
        and lineage_report["status"] == "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY"
        and silver_integrity_pass
        and raw_fingerprints_match
        else "HOLD_BRONZE_SILVER_RECONCILIATION_REQUIRED"
    )
    report = {
        "dataset_id": "P02_COES_FIVE_PARTITION_END_TO_END_AUDIT",
        "status": status,
        "workflow": workflow,
        "inputs": {
            "bronze_config": str(bronze_config_path.relative_to(root)),
            "silver_config": str(silver_config_path.relative_to(root)),
            "raw_partitions": bronze_inputs,
        },
        "bronze": {
            "status": bronze_report.get("bronze_integrity"),
            "manifest": str(bronze_manifest_path.relative_to(root)),
            "catalog": str(bronze_catalog_path.relative_to(root)),
            "partition_contract": partition_report,
            "current_raw_fingerprint_alignment": raw_fingerprint_audit,
        },
        "silver": {
            "status": "PASS" if silver_integrity_pass else "HOLD",
            "manifest": str(silver_manifest_path.relative_to(root)),
            "report": silver_report,
        },
        "bronze_silver_lineage": lineage_report,
        "identity_review": {
            **crosswalk_template,
            "identity_validation_status": "HOLD_REQUIRES_OFFICIAL_COES_EVIDENCE",
        },
        "promotion": {
            "physical_meter_identity_verified": False,
            "meter_to_unit_to_plant_crosswalk_verified": False,
            "measurement_boundary_verified": False,
            "quantity_unit_verified": False,
            "interval_statistic_verified": False,
            "historical_available_at_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
        "decision": (
            "A technical PASS validates partition coverage, exact Bronze/Silver "
            "column lineage, and current RAW SHA-256/byte agreement across both manifests. "
            "It does not establish physical point, unit, plant, quantity, "
            "measurement boundary, or historical publication availability."
        ),
    }
    _write_report(report_path, report)
    print(json.dumps({
        "status": status,
        "report": str(report_path.relative_to(root)),
        "workflow_status": workflow.get("status"),
        "bronze_partitions": partition_report["status"],
        "bronze_silver_lineage": lineage_report["status"],
        "silver_integrity": "PASS" if silver_integrity_pass else "HOLD",
        "raw_fingerprint_alignment": raw_fingerprint_audit["status"],
        "candidate_series": crosswalk_template["rows"],
        "identity_crosswalk": crosswalk_template["status"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if status == "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW" else 2


if __name__ == "__main__":
    raise SystemExit(main())
