#!/usr/bin/env python3
"""Build exact company/central/unit candidate links from local SICOES profiles."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_sicoes_unit_point_bridge import (  # noqa: E402
    build_sicoes_unit_point_candidates,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--unit-bridge",
        default=(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_unit_static_bridge.csv"
        ),
    )
    parser.add_argument(
        "--sicoes-profiles",
        default=(
            "data/interim/coes/sicoes_probe/recovered_from_html/"
            "coes_sicoes_daily_source_profiles_recovered.csv"
        ),
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_sicoes_unit_point_candidates_2018_2026",
    )
    args = parser.parse_args()
    report = build_sicoes_unit_point_candidates(
        ROOT / args.unit_bridge,
        ROOT / args.sicoes_profiles,
        ROOT / args.output_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
