"""Acquire monthly SICOES windows and build dated source-native daily profiles."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_sicoes_hydro_daily_profiles import build_daily_profiles
from download_sicoes_hydro_monthly import SICOESMeterListDownloader
from parse_coes_sicoes_meter_html import parse_sicoes_meter_html


def month_windows(start: date, end: date):
    """Yield non-overlapping calendar-month windows clipped to the requested range."""
    cursor = start
    while cursor <= end:
        if cursor.month == 12:
            next_month = date(cursor.year + 1, 1, 1)
        else:
            next_month = date(cursor.year, cursor.month + 1, 1)
        window_end = min(end, next_month - timedelta(days=1))
        yield cursor, window_end
        cursor = window_end + timedelta(days=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--companies", required=True, help="Numeric COES company IDs observed in SICOES")
    parser.add_argument("--generation-type", default="1")
    parser.add_argument("--central", default="1")
    parser.add_argument("--parameter", default="1")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/raw/coes/sicoes_meter_list")
    parser.add_argument("--staging-file", type=Path, default=ROOT / "data/interim/coes/sicoes_meter_intervals_raw.csv")
    parser.add_argument("--pause-seconds", type=float, default=1.0)
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--cookie-env", default="COES_COOKIE")
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from")

    import pandas as pd

    downloader = SICOESMeterListDownloader(
        args.output_dir,
        companies=args.companies,
        generation_type=args.generation_type,
        central=args.central,
        parameter=args.parameter,
        pause_seconds=args.pause_seconds,
        max_pages=args.max_pages,
        cookie=os.getenv(args.cookie_env),
    )
    window_summaries = []
    frames = []
    for window_start, window_end in month_windows(args.date_from, args.date_to):
        summary = downloader.run(window_start, window_end)
        window_summaries.append(summary)
        if not summary["pages"]:
            raise RuntimeError(
                f"No SICOES pages returned for {window_start} through {window_end}."
            )
        for page in summary["pages"]:
            if summary.get("empty_terminating_page") == page["page"]:
                continue
            raw_path = args.output_dir / page["raw_file"]
            parsed = parse_sicoes_meter_html(raw_path)
            parsed.insert(0, "source_page_number", page["page"])
            parsed.insert(1, "source_file", raw_path.name)
            parsed.insert(2, "source_sha256", hashlib.sha256(raw_path.read_bytes()).hexdigest())
            frames.append(parsed)

    if not frames:
        audit = {
            "status": "NO_SOURCE_MEASUREMENT_ROWS",
            "requested_start": args.date_from.isoformat(),
            "requested_end": args.date_to.isoformat(),
            "monthly_windows": window_summaries,
            "window_count": len(window_summaries),
            "records": 0,
            "daily_profile_rows": 0,
            "training_authorized": False,
        }
        audit_path = args.staging_file.with_suffix(".audit.json")
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return 2

    staging = pd.concat(frames, ignore_index=True)
    staging_path = args.staging_file
    staging_path.parent.mkdir(parents=True, exist_ok=True)
    staging.to_csv(staging_path, index=False)

    profiles, profile_report = build_daily_profiles(staging)
    profile_path = staging_path.with_name("sicoes_hydro_daily_profiles.csv")
    profiles.to_csv(profile_path, index=False)
    profile_manifest = profile_path.with_suffix(".manifest.json")
    profile_report.update({
        "output_file": str(profile_path),
        "output_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "requested_start": args.date_from.isoformat(),
        "requested_end": args.date_to.isoformat(),
    })
    profile_manifest.write_text(
        json.dumps(profile_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    incomplete_windows = [
        item for item in window_summaries
        if item["status"] == "INCOMPLETE_PAGE_LIMIT"
    ]
    audit = {
        "status": "RAW_INTERVAL_AND_DAILY_PROFILE_STAGING_CREATED",
        "requested_start": args.date_from.isoformat(),
        "requested_end": args.date_to.isoformat(),
        "filters": {
            "companies": args.companies,
            "generation_type": args.generation_type,
            "central": args.central,
            "parameter": args.parameter,
        },
        "monthly_windows": window_summaries,
        "window_count": len(window_summaries),
        "incomplete_page_limit_windows": len(incomplete_windows),
        "records": int(len(staging)),
        "daily_profile_rows": int(len(profiles)),
        "staging_file": str(staging_path),
        "staging_sha256": hashlib.sha256(staging_path.read_bytes()).hexdigest(),
        "daily_profiles_file": str(profile_path),
        "daily_profiles_manifest": str(profile_manifest),
        "training_authorized": False,
        "scientific_status": (
            "SOURCE-NATIVE DAILY PROFILES ONLY; measurement statistic, units, "
            "plant identity, boundary, publication availability and licensing remain unverified"
        ),
    }
    audit_path = staging_path.with_suffix(".audit.json")
    audit_path.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(audit, ensure_ascii=False, indent=2))

    # Empty aggregate-only terminal pages are retained as evidence; repeated
    # pages and page-limit exhaustion remain uncertified stop conditions.
    uncertified_windows = [
        item for item in window_summaries
        if item["status"] in {"STOPPED_ON_REPEATED_PAGE", "INCOMPLETE_PAGE_LIMIT"}
    ]
    return 2 if uncertified_windows else 0


if __name__ == "__main__":
    raise SystemExit(main())
