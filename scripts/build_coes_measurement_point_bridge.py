#!/usr/bin/env python3
"""Build exact COES point-catalogue candidates against central/unit equipment IDs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_measurement_point_bridge import (  # noqa: E402
    build_measurement_point_bridge,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--point-catalog",
        default="data/raw/coes/measurement_points/coes_measurement_points.json",
    )
    parser.add_argument(
        "--central-bridge",
        default=(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_central_static_bridge.csv"
        ),
    )
    parser.add_argument(
        "--unit-bridge",
        default=(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_unit_static_bridge.csv"
        ),
    )
    parser.add_argument(
        "--fiche-metadata",
        default="data/interim/coes/technical_sheets/coes_hydro_ficha_metadata.csv",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_measurement_point_bridge_2018_2026",
    )
    parser.add_argument("--force", action="store_true", help="Rebuild outputs even when input/output fingerprints match.")
    args = parser.parse_args()
    result = build_measurement_point_bridge(
        ROOT / args.point_catalog,
        ROOT / args.central_bridge,
        ROOT / args.unit_bridge,
        ROOT / args.fiche_metadata,
        ROOT / args.output_dir,
        force=args.force,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
