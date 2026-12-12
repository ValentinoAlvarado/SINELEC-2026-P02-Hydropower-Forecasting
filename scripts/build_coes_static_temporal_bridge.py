#!/usr/bin/env python3
"""Join COES technical-sheet CSV dimensions to temporal series and daily target candidates."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hydropower_forecasting.data.coes_static_temporal_panel import build_static_temporal_candidate_panel  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity-review", default="data/processed/coes_identity_review_2018_2026/P02_COES_identity_review_candidates.csv")
    parser.add_argument("--central-dimension", default="data/interim/coes/technical_sheet_exports/central_dimension.csv")
    parser.add_argument("--unit-dimension", default="data/interim/coes/technical_sheet_exports/unit_dimension.csv")
    parser.add_argument("--central-mapping", default="configs/coes_series_static_bridge.yaml")
    parser.add_argument("--unit-mapping", default="configs/coes_series_unit_static_bridge.yaml")
    parser.add_argument("--daily-target", default="data/processed/coes_interval_silver_2018_2026/coes_daily_energy_candidates.csv")
    parser.add_argument("--unit-identity-bridge", default="data/processed/coes_series_static_bridge_2018_2026/P02_COES_series_unit_static_bridge.csv")
    parser.add_argument("--output-dir", default="data/processed/coes_static_temporal_bridge_2018_2026")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    target = ROOT / args.daily_target
    result = build_static_temporal_candidate_panel(
        ROOT / args.identity_review,
        ROOT / args.central_dimension,
        ROOT / args.unit_dimension,
        ROOT / args.central_mapping,
        ROOT / args.unit_mapping,
        ROOT / args.output_dir,
        daily_target_path=target if target.is_file() else None,
        unit_identity_bridge_path=ROOT / args.unit_identity_bridge,
        force=args.force,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
