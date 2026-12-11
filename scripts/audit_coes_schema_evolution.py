#!/usr/bin/env python3
"""Run the versioned COES schema-evolution review."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import yaml

from hydropower_forecasting.data.coes_schema_evolution import audit_coes_schema_evolution


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--bronze-config", default="configs/coes_wide_exports_2018_2026.yaml")
    parser.add_argument("--silver-config", default="configs/coes_interval_silver_2018_2026.yaml")
    parser.add_argument("--output-dir", default="outputs/coes_schema_evolution_2018_2026")
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    bronze_config = yaml.safe_load((root / args.bronze_config).read_text(encoding="utf-8"))
    silver_config = yaml.safe_load((root / args.silver_config).read_text(encoding="utf-8"))
    bronze_catalog = root / bronze_config["output_dir"] / "bronze_series_catalog.csv"
    silver_catalog = root / silver_config["output_dir"] / "silver_coes_series_catalog.csv"
    partition_order = [Path(item).name for item in bronze_config["inputs"]]
    output_dir = root / args.output_dir
    raw_files = [root / item for item in bronze_config["inputs"]]
    report = audit_coes_schema_evolution(
        bronze_catalog, silver_catalog, partition_order, output_dir,
        raw_files=raw_files,
    )
    print(json.dumps({
        "status": report["status"],
        "report": str((output_dir / "schema_evolution_audit.json").relative_to(root)),
        "partitions": len(partition_order),
        "partition_inventory_pass": report["partition_inventory_pass"],
        "missing_partition_files": report["missing_partition_files"],
        "unexpected_partition_files": report["unexpected_partition_files"],
        "bronze_measurement_columns": report["bronze_measurement_columns"],
        "silver_candidate_series": report["silver_candidate_series"],
        "candidate_series_presence_rows": report["candidate_series_presence_rows"],
        "candidate_presence_reconciliation_pass": report["candidate_presence_reconciliation_pass"],
        "candidate_series_missing_from_presence_audit": report["candidate_series_missing_from_presence_audit"],
        "candidate_partition_presence_pattern_counts": report["candidate_partition_presence_pattern_counts"],
        "exact_bronze_silver_source_columns": report["exact_bronze_silver_source_columns"],
        "schema_transition_events": report["schema_transition_events"],
        "duplicate_header_groups": report["duplicate_header_groups"],
        "duplicate_header_value_comparison_status": report["duplicate_header_value_comparison_status"],
        "duplicate_header_pairs_identical_raw_values": report["duplicate_header_pairs_identical_raw_values"],
        "duplicate_header_pairs_with_different_values": report["duplicate_header_pairs_with_different_values"],
        "mojibake_suspect_columns": report["mojibake_suspect_columns"],
        "automatic_header_repairs_applied": 0,
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] in {
        "PASS_SCHEMA_STABLE",
        "REVIEW_REQUIRED_SCHEMA_DRIFT_DUPLICATES_OR_ENCODING",
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
