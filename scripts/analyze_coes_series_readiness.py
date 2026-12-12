"""Run the COES Bronze/Silver lineage audit and Silver series screening."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_catalog_reconciliation import (  # noqa: E402
    reconcile_bronze_silver_catalogs,
)
from hydropower_forecasting.data.coes_series_screening import (  # noqa: E402
    build_series_screening,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bronze-dir",
        default="data/interim/coes_wide/bronze_2018_2026",
        help="Directory containing bronze_series_catalog.csv and bronze_manifest.json.",
    )
    parser.add_argument(
        "--silver-dir",
        default="data/processed/coes_interval_silver_2018_2026",
        help="Directory containing Silver catalog, daily quality, zero runs and manifest.",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_series_screening_2018_2026",
    )
    args = parser.parse_args()

    output = (ROOT / args.output_dir).resolve()
    lineage = reconcile_bronze_silver_catalogs(
        ROOT / args.bronze_dir,
        ROOT / args.silver_dir,
        output,
    )
    screening = build_series_screening(
        ROOT / args.silver_dir,
        output,
    )
    print(json.dumps({
        "catalog_reconciliation": lineage,
        "series_screening": screening,
        "output_dir": str(output),
    }, ensure_ascii=False, indent=2, default=str))
    # HOLD is a scientific/provenance result, not a script execution failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
