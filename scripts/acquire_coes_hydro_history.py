"""Acquire/reuse COES SICOES generation-meter monthly HTML windows.

Existing complete monthly pages are reused after SHA-256 checks. A month that
previously hit --max-pages can continue from its next page by raising the limit.
No target energy or plant identity is constructed by this acquisition step.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", type=date.fromisoformat, default=date(2018, 1, 1))
    parser.add_argument("--date-to", type=date.fromisoformat, default=date(2026, 11, 30))
    parser.add_argument("--companies", default=os.getenv("COES_COMPANIES", ""))
    parser.add_argument(
        "--output-dir", type=Path, default=Path("data/raw/coes/sicoes_meter_list")
    )
    parser.add_argument("--pause-seconds", type=float, default=0.25)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from.")
    if not args.companies.strip():
        parser.error(
            "Provide --companies or COES_COMPANIES with explicit numeric COES company IDs."
        )
    if args.max_pages < 1:
        parser.error("--max-pages must be positive.")

    source = COESSICOESSource(
        args.output_dir,
        companies=args.companies,
        pause_seconds=args.pause_seconds,
        timeout=args.timeout,
        cookie=os.getenv("COES_COOKIE"),
        max_pages=args.max_pages,
    )
    manifest = source.acquire_history(
        AcquisitionWindow(args.date_from, args.date_to)
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / "historical_acquisition_manifest.json"
    target.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "months_requested": manifest["months_requested"],
        "months_reused": manifest["months_reused"],
        "months_resumed": manifest["months_resumed"],
        "months_newly_acquired": manifest["months_newly_acquired"],
        "acquisition_status": manifest["acquisition_status"],
        "manifest": str(target),
        "pagination_completeness_certified": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if manifest["acquisition_status"] in {
        "ALL_MONTHS_EMPTY_TERMINATED",
        "ALL_MONTHS_SHORT_PAGE_HEURISTIC",
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
