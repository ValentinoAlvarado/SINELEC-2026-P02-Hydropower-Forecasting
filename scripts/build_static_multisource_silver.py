"""Build privacy-conscious Silver static tables from acquired MINEM/OSINERGMIN sources."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hydropower_forecasting.data.static_multisource_silver import (
    StaticSilverError,
    build_static_multisource_silver,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", default="data/raw/external")
    parser.add_argument(
        "--summary",
        default="data/manifests/external/multisource_ingestion_summary.json",
    )
    parser.add_argument("--output-dir", default="data/interim/external/silver")
    args = parser.parse_args()
    try:
        report = build_static_multisource_silver(
            raw_dir=Path(args.raw_dir),
            acquisition_summary=Path(args.summary),
            output_dir=Path(args.output_dir),
        )
    except (OSError, KeyError, ValueError, StaticSilverError) as exc:
        print(json.dumps({
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
