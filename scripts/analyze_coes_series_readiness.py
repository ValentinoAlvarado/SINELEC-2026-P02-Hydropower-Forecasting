"""Screen COES Silver candidate series by history, completeness and quality."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_series_screening import build_series_screening  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--silver-dir",
        default="data/processed/coes_interval_silver_2018_2026",
        help="Directory containing the three Silver QA tables and silver_manifest.json.",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_series_screening_2018_2026",
    )
    args = parser.parse_args()
    report = build_series_screening(
        ROOT / args.silver_dir,
        ROOT / args.output_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
