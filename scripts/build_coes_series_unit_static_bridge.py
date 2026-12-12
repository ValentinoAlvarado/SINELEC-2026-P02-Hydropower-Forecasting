#!/usr/bin/env python3
"""Build the COES temporal-series to generating-unit static candidate bridge."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_series_unit_static_bridge import (  # noqa: E402
    build_series_unit_static_bridge,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--identity-review",
        default="data/processed/coes_identity_review_2018_2026/P02_COES_identity_review_candidates.csv",
    )
    parser.add_argument(
        "--central-bridge",
        default="data/processed/coes_series_static_bridge_2018_2026/P02_COES_series_central_static_bridge.csv",
    )
    parser.add_argument(
        "--unit-catalog",
        default="data/interim/coes/technical_sheets/coes_hydro_unit_catalog.csv",
    )
    parser.add_argument(
        "--unit-static",
        default="data/interim/coes/technical_sheets/coes_hydro_unit_static_candidates_wide.csv",
    )
    parser.add_argument(
        "--fiche-metadata",
        default="data/interim/coes/technical_sheets/coes_hydro_ficha_metadata.csv",
    )
    parser.add_argument(
        "--central-equipment",
        default="data/interim/coes/technical_sheets/coes_hydro_equipment_long.csv",
    )
    parser.add_argument(
        "--mapping",
        default="configs/coes_series_unit_static_bridge.yaml",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_series_static_bridge_2018_2026",
    )
    args = parser.parse_args()

    report = build_series_unit_static_bridge(
        ROOT / args.identity_review,
        ROOT / args.central_bridge,
        ROOT / args.unit_catalog,
        ROOT / args.unit_static,
        ROOT / args.fiche_metadata,
        ROOT / args.central_equipment,
        ROOT / args.mapping,
        ROOT / args.output_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
