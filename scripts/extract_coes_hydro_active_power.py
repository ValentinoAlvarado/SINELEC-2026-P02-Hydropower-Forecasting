"""Acquire only COES hydroelectric active-power meter series.

Uses the portal's own selection semantics:
- generation type: hydroelectric (1)
- company scope: ALL (the portal's current selected company-ID list)
- parameter: active power (MW) (1)
- period: monthly exports, preserving each original CSV and SHA-256 manifest.

No reactive power, dispatch, inventories, or contextual datasets are requested.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from download_coes_hydro_portal import (
    DEFAULT_RAW_DIR,
    download_range,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, default=2018)
    parser.add_argument("--start-month", type=int, default=1)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--end-month", type=int, default=11)
    parser.add_argument("--pause", type=float, default=2.5)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--cookie", default=None)
    args = parser.parse_args()

    if not 1 <= args.start_month <= 12 or not 1 <= args.end_month <= 12:
        parser.error("Months must be between 1 and 12.")
    if (args.end_year, args.end_month) < (args.start_year, args.start_month):
        parser.error("End period must not precede start period.")
    if args.pause < 0:
        parser.error("--pause cannot be negative.")

    manifest = download_range(
        args.start_year,
        args.start_month,
        args.end_year,
        args.end_month,
        raw_dir=args.raw_dir,
        pause_seconds=args.pause,
        cookie=args.cookie,
    )
    failed = manifest.get("failed_months", 0)
    print(json.dumps({
        "source": "COES hydroelectric active power",
        "generation_type": "HIDROELÉCTRICA",
        "company_scope": "TODOS (portal selection)",
        "parameter": "Potencia Activa (MW)",
        "period": {
            "start": f"{args.start_year:04d}-{args.start_month:02d}",
            "end": f"{args.end_year:04d}-{args.end_month:02d}",
        },
        "downloaded_months": manifest.get("downloaded_months", 0),
        "existing_validated_months": manifest.get("existing_months", 0),
        "failed_months": failed,
        "manifest": str(args.raw_dir / "download_manifest.json"),
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
