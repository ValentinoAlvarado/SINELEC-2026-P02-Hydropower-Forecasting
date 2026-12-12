#!/usr/bin/env python3
"""Acquire/cache the current COES point catalogue and reconcile SICOES point IDs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_sicoes_point_reconciliation import (
    acquire_current_point_catalogue,
    audit_sicoes_point_catalogue,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--profiles",
        default="data/p02-coes-sicoes-meter-list/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv",
    )
    parser.add_argument(
        "--probe-report",
        default="data/p02-coes-sicoes-meter-list/interim/coes/sicoes_probe/coes_sicoes_probe_report.json",
    )
    parser.add_argument(
        "--silver-catalog",
        default="data/processed/coes_interval_silver_2018_2026/silver_coes_series_catalog.csv",
    )
    parser.add_argument(
        "--point-catalog-json",
        default="",
        help="Use a local API JSON snapshot instead of downloading/reusing the cache.",
    )
    parser.add_argument("--refresh-catalog", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=45)
    parser.add_argument("--output-dir", default="outputs/coes_sicoes_point_reconciliation_2026_11")
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()

    if args.point_catalog_json:
        catalogue_path = root / args.point_catalog_json
        acquisition = {
            "status": "USER_SUPPLIED_LOCAL_SNAPSHOT",
            "raw_path": str(catalogue_path),
        }
    else:
        catalogue_path, acquisition = acquire_current_point_catalogue(
            root / "data/raw/coes/measurement_point_catalogue",
            refresh=args.refresh_catalog,
            timeout_seconds=args.timeout_seconds,
        )

    report = audit_sicoes_point_catalogue(
        root / args.profiles,
        root / args.probe_report,
        catalogue_path,
        root / args.silver_catalog,
        root / args.output_dir,
    )
    report["point_catalogue_acquisition"] = acquisition
    report_path = root / args.output_dir / "sicoes_point_catalogue_reconciliation.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "status": report["status"],
        "report": str(report_path.relative_to(root)),
        "sicoes_daily_profile_rows": report["actual_daily_profile_rows"],
        "sicoes_measurement_points": report["actual_measurement_points"],
        "interval_rows": report["parsed_interval_rows"],
        "reported_daily_total_missing_rows": report["reported_daily_total_missing_rows"],
        "slot_total_comparable_rows": report["sicoes_daily_total_vs_slot_sum"]["comparable_rows"],
        "slot_total_abs_difference_median": report["sicoes_daily_total_vs_slot_sum"]["absolute_difference_median"],
        "slot_total_abs_difference_max": report["sicoes_daily_total_vs_slot_sum"]["absolute_difference_max"],
        "slot_total_slot_units_verified": report["sicoes_daily_total_vs_slot_sum"]["slot_unit_semantics_verified"],
        "current_catalogue_unique_ptomedicodi": report["current_point_catalogue_unique_ptomedicodi"],
        "points_with_unique_equicodi": report["sicoes_points_found_in_current_catalogue"],
        "points_not_found": report["sicoes_points_not_found_in_current_catalogue"],
        "ambiguous_ptomedicodi_equicodi_relations": report["sicoes_points_with_ambiguous_equicodi"],
        "exact_wide_label_alias_series": report["candidate_series_with_exact_composite_alias_match"],
        "wide_series_total": report["candidate_wide_series_total"],
        "historical_validity": report["historical_point_equipment_validity"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS_CURRENT_POINT_TO_EQUIPMENT_CATALOGUE_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
