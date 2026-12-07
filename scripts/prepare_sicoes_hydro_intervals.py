"""Acquire and parse COES SICOES hydro meter pages into a raw interval staging table.

This is an acquisition/normalization step only. It does not certify meter
identity, interval statistic, units, measurement boundary, or availability.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from download_sicoes_hydro_monthly import SICOESMeterListDownloader
from parse_coes_sicoes_meter_html import parse_sicoes_meter_html\nfrom build_sicoes_hydro_daily_profiles import build_daily_profiles


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date-from", required=True, type=date.fromisoformat)
    p.add_argument("--date-to", required=True, type=date.fromisoformat)
    p.add_argument("--companies", required=True, help="COES company IDs observed in SICOES request")
    p.add_argument("--output-dir", type=Path, default=ROOT / "data/raw/coes/sicoes_meter_list")
    p.add_argument("--staging-file", type=Path, default=ROOT / "data/interim/coes/sicoes_meter_intervals_raw.csv")
    p.add_argument("--pause-seconds", type=float, default=1.0)
    p.add_argument("--max-pages", type=int, default=500)
    p.add_argument("--cookie-env", default="COES_COOKIE")
    args = p.parse_args()
    if args.date_to < args.date_from:
        p.error("--date-to must be on or after --date-from")
    downloader = SICOESMeterListDownloader(
        args.output_dir, companies=args.companies,
        pause_seconds=args.pause_seconds, max_pages=args.max_pages,
        cookie=__import__("os").getenv(args.cookie_env),
    )
    summary = downloader.run(args.date_from, args.date_to)
    if not summary["pages"]:
        raise RuntimeError("COES acquisition returned no HTML pages")
    import pandas as pd
    frames = []
    for page in summary["pages"]:
        path = args.output_dir / page["raw_file"]
        frame = parse_sicoes_meter_html(path)
        frame.insert(0, "source_page_number", page["page"])
        frame.insert(1, "source_file", path.name)
        frame.insert(2, "source_sha256", hashlib.sha256(path.read_bytes()).hexdigest())
        frames.append(frame)
    staging = pd.concat(frames, ignore_index=True)
    args.staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging.to_csv(args.staging_file, index=False)
    profiles, profile_report = build_daily_profiles(staging)\n    profile_path = args.staging_file.with_name("sicoes_hydro_daily_profiles.csv")\n    profiles.to_csv(profile_path, index=False)\n    profile_manifest = profile_path.with_suffix(".manifest.json")\n    profile_report["output_file"] = str(profile_path)\n    profile_report["output_sha256"] = hashlib.sha256(profile_path.read_bytes()).hexdigest()\n    profile_manifest.write_text(json.dumps(profile_report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")\n    audit = {
        "status": "RAW_INTERVAL_STAGING_CREATED",
        "acquisition_status": summary["status"],
        "pages_received": summary["pages_received"],
        "records": len(staging),
        "interval_records_per_source_row": 96,
        "staging_file": str(args.staging_file),\n        "daily_profiles_file": str(profile_path),\n        "daily_profiles_rows": len(profiles),\n        "daily_profiles_manifest": str(profile_manifest),
        "staging_sha256": hashlib.sha256(args.staging_file.read_bytes()).hexdigest(),
        "training_authorized": False,
        "scientific_status": "HOLD: verify point identity, statistic, units, boundary, availability and licensing",
    }
    audit_path = args.staging_file.with_suffix(".audit.json")
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    # A repeated response is a normal pagination stop; it does not certify completeness.
    return 0 if summary["status"] in {
        "COMPLETE_BY_SHORT_PAGE_HEURISTIC", "STOPPED_ON_REPEATED_PAGE"
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
