"""Build the COES series-to-central-static candidate bridge."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_series_static_bridge import (  # noqa: E402
    build_series_static_bridge,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--identity-review",
        default="data/processed/coes_identity_review_2018_2026/P02_COES_identity_review_candidates.csv",
    )
    parser.add_argument(
        "--central-static",
        default="data/interim/coes/technical_sheets/coes_hydro_central_ficha_wide.csv",
    )
    parser.add_argument(
        "--fiche-metadata",
        default="data/interim/coes/technical_sheets/coes_hydro_ficha_metadata.csv",
    )
    parser.add_argument(
        "--equipment",
        default="data/interim/coes/technical_sheets/coes_hydro_equipment_long.csv",
    )
    parser.add_argument(
        "--mapping",
        default="configs/coes_series_static_bridge.yaml",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_series_static_bridge_2018_2026",
    )
    args = parser.parse_args()

    report = build_series_static_bridge(
        ROOT / args.identity_review,
        ROOT / args.central_static,
        ROOT / args.fiche_metadata,
        ROOT / args.equipment,
        ROOT / args.mapping,
        ROOT / args.output_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
