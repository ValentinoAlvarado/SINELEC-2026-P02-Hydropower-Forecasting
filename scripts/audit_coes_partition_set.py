"""Run the complete COES five-partition Bronze/Silver lineage audit."""
from __future__ import annotations

import argparse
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
from hydropower_forecasting.data.coes_interval_silver import (  # noqa: E402
    build_coes_interval_silver,
)
from hydropower_forecasting.data.coes_partition_audit import (  # noqa: E402
    audit_partition_contract,
    generate_identity_crosswalk_template,
)
from hydropower_forecasting.data.coes_wide_exports import (  # noqa: E402
    audit_coes_wide_exports,
    write_bronze_outputs,
)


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--bronze-config", default="configs/coes_wide_exports_2018_2026.yaml")
    parser.add_argument("--silver-config", default="configs/coes_interval_silver_2018_2026.yaml")
    parser.add_argument("--output-dir", default="outputs/coes_partition_set_audit_2018_2026")
    parser.add_argument(
        "--crosswalk-template",
        default="data/interim/coes_meter_identity_crosswalk_2018_2026_unreviewed.csv",
    )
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
        report = {
            "status": "BLOCKED_CONFIG_INPUTS_DIVERGE",
            "bronze_inputs": bronze_inputs,
            "silver_inputs": silver_inputs,
            "gold_authorized": False,
            "training_authorized": False,
        }
        _write_report(report_path, report)
        print(json.dumps(report, indent=2))
        return 2

    files = [root / item for item in bronze_inputs]
    missing = [str(path.relative_to(root)) for path in files if not path.is_file()]
    if missing:
        report = {
            "dataset_id": "P02_COES_FIVE_PARTITION_SOURCE_AUDIT",
            "status": "BLOCKED_RAW_PARTITIONS_MISSING",
            "expected_inputs": bronze_inputs,
            "missing_inputs": missing,
            "message": (
                "The five source CSV bytes are local/ignored assets. Restore them at "
                "their declared paths; this audit never downloads, fabricates, or "
                "replaces RAW data."
            ),
            "gold_authorized": False,
            "training_authorized": False,
        }
        _write_report(report_path, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    output_dir.mkdir(parents=True, exist_ok=True)
    bronze_output = root / bronze_config["output_dir"]
    silver_output = root / silver_config["output_dir"]
    bronze_report, bronze_catalog = audit_coes_wide_exports(
        files,
        timestamp_column=str(bronze_config.get("timestamp_column", "fechahora")),
        expected_interval_minutes=int(bronze_config.get("expected_interval_minutes", 15)),
        expected_intervals_per_day=int(bronze_config.get("expected_intervals_per_day", 96)),
        decimal_separator=str(bronze_config.get("decimal_separator", ".")),
    )
    bronze_manifest_path, bronze_catalog_path = write_bronze_outputs(
        bronze_report, bronze_catalog, bronze_output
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

    silver_report = build_coes_interval_silver(
        files,
        silver_output,
        timestamp_column=str(silver_config.get("timestamp_column", "fechahora")),
        interval_minutes=int(silver_config.get("interval_minutes", 15)),
        diagnostic_shift_minutes=int(silver_config.get("diagnostic_shift_minutes", 15)),
        zero_run_review_intervals=int(silver_config.get("zero_run_review_intervals", 4)),
        daily_zero_ratio_review_threshold=float(
            silver_config.get("daily_zero_ratio_review_threshold", 0.25)
        ),
        decimal_separator=str(silver_config.get("decimal_separator", ".")),
    )
    lineage_report = reconcile_bronze_silver_catalogs(
        bronze_output,
        silver_output,
        output_dir / "bronze_silver_lineage",
    )
    template_path = root / args.crosswalk_template
    if template_path.exists():
        template = pd.read_csv(template_path, low_memory=False, keep_default_na=False)
        crosswalk_template = {
            "path": str(template_path),
            "rows": int(len(template)),
            "status": "EXISTING_TEMPLATE_PRESERVED_NOT_OVERWRITTEN",
            "sha256": __import__("hashlib").sha256(template_path.read_bytes()).hexdigest(),
            "all_rows_hold": bool(template.get("status", pd.Series(dtype=str)).astype(str).eq("HOLD").all()),
            "gold_authorized": False,
            "training_authorized": False,
        }
    else:
        crosswalk_template = generate_identity_crosswalk_template(
            silver_output / "silver_coes_series_catalog.csv",
            template_path,
        )

    status = (
        "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW"
        if partition_report["status"] == "PASS_PARTITION_COVERAGE"
        and lineage_report["status"] == "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY"
        and silver_report["duplicate_timestamp_count"] == 0
        and silver_report["cadence_error_count"] == 0
        else "HOLD_BRONZE_SILVER_RECONCILIATION_REQUIRED"
    )
    report = {
        "dataset_id": "P02_COES_FIVE_PARTITION_END_TO_END_AUDIT",
        "status": status,
        "inputs": {
            "bronze_config": str(bronze_config_path.relative_to(root)),
            "silver_config": str(silver_config_path.relative_to(root)),
            "raw_partitions": bronze_inputs,
        },
        "bronze": {
            "status": bronze_report["bronze_integrity"],
            "manifest": str(bronze_manifest_path.relative_to(root)),
            "catalog": str(bronze_catalog_path.relative_to(root)),
            "partition_contract": partition_report,
        },
        "silver": {
            "status": "PASS" if (
                silver_report["duplicate_timestamp_count"] == 0
                and silver_report["cadence_error_count"] == 0
            ) else "HOLD",
            "manifest": str((silver_output / "silver_manifest.json").relative_to(root)),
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
            "A technical PASS means the five source partitions reconcile into Silver "
            "with exact file/column lineage. It is not a physical identity or metrology "
            "approval. Every generated identity row remains HOLD until exact COES IDs "
            "and documentary evidence are reviewed."
        ),
    }
    _write_report(report_path, report)
    print(json.dumps({
        "status": status,
        "report": str(report_path.relative_to(root)),
        "bronze": partition_report["status"],
        "bronze_silver_lineage": lineage_report["status"],
        "candidate_series": crosswalk_template["rows"],
        "identity_crosswalk": crosswalk_template["path"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if status == "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW" else 2


if __name__ == "__main__":
    raise SystemExit(main())
