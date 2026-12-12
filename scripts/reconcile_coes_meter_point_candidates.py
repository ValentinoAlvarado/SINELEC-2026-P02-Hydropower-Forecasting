"""Reconcile the COES unit-catalogue point candidate with SICOES point candidates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_meter_point_reconciliation import (  # noqa: E402
    reconcile_point_candidates,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalogue-candidates",
        default=(
            "data/processed/coes_measurement_point_bridge_2018_2026/"
            "P02_COES_series_unit_point_candidate_bridge.csv"
        ),
    )
    parser.add_argument("--sicoes-candidates", type=Path, required=True)
    parser.add_argument("--point-catalogue", type=Path, default=Path("data/raw/coes/medidores_generacion/measurement_points.json"))
    parser.add_argument(
        "--output-dir",
        default="outputs/coes_generation_identity_pipeline/point_id_reconciliation",
    )
    args = parser.parse_args()
    report = reconcile_point_candidates(
        ROOT / args.catalogue_candidates,
        args.sicoes_candidates if args.sicoes_candidates.is_absolute() else ROOT / args.sicoes_candidates,
        ROOT / args.output_dir,
        args.point_catalogue if args.point_catalogue.is_absolute() else ROOT / args.point_catalogue,
    )
    print(json.dumps({
        "status": report["status"],
        "source_series_rows": report["source_series_rows"],
        "status_counts": report["status_counts"],
        "point_identity_corroborated_candidates": report["point_identity_corroborated_candidates"],
        "direct_point_catalogue_status_counts": report["direct_point_catalogue_status_counts"],
        "sicoes_point_values_found_in_current_catalogue": report["sicoes_point_values_found_in_current_catalogue"],
        "sicoes_point_values_with_matching_unit_equicodi": report["sicoes_point_values_with_matching_unit_equicodi"],
        "sicoes_point_values_with_equicodi_mismatch": report["sicoes_point_values_with_equicodi_mismatch"],
        "matched_point_ids_reused_across_series": report["matched_point_ids_reused_across_series"],
        "output": report["output"],
        "manifest_path": report["manifest_path"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
