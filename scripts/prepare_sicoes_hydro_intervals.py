"""Acquire/reuse COES monthly pages and build source-native daily profile candidates."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for import_root in (ROOT, ROOT / "src"):
    value = str(import_root)
    if value not in sys.path:
        sys.path.insert(0, value)

from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource
from hydropower_forecasting.sources.coes_sicoes_html import parse_sicoes_meter_html
from hydropower_forecasting.sources.coes_sicoes_downloader import sha256_file
from hydropower_forecasting.data.coes_sicoes_profiles import build_daily_profiles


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


def _write_csv_immutable(frame: Any, destination: Path, *, force: bool) -> dict[str, Any]:
    """Write a derived CSV atomically; an identical existing output is reused."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        frame.to_csv(temporary, index=False)
        new_hash = sha256_file(temporary)
        if destination.is_file():
            existing_hash = sha256_file(destination)
            if existing_hash == new_hash:
                temporary.unlink(missing_ok=True)
                return {
                    "path": str(destination),
                    "sha256": existing_hash,
                    "bytes": destination.stat().st_size,
                    "execution_status": "REUSED_IDENTICAL_DERIVED_OUTPUT",
                }
            if not force:
                raise FileExistsError(
                    f"Refusing to replace a different derived SICOES CSV: {destination}. "
                    "Use --force-derived-output only after preserving the previous build."
                )
        temporary.replace(destination)
        return {
            "path": str(destination),
            "sha256": sha256_file(destination),
            "bytes": destination.stat().st_size,
            "execution_status": "BUILT_OR_FORCED",
        }
    finally:
        temporary.unlink(missing_ok=True)


def _profile_output_path(staging_path: Path) -> Path:
    if staging_path.name == "sicoes_meter_intervals_raw.csv":
        return staging_path.with_name("sicoes_hydro_daily_profiles.csv")
    return staging_path.with_name(f"{staging_path.stem}_daily_profiles.csv")


def build_profiles_from_history(
    *,
    start: date,
    end: date,
    companies: str,
    output_dir: Path,
    staging_file: Path,
    generation_type: str = "1",
    central: str = "1",
    parameter: str = "1",
    pause_seconds: float = 1.0,
    timeout: int = 120,
    max_pages: int = 500,
    cookie: str | None = None,
    force_derived_output: bool = False,
) -> dict[str, Any]:
    import pandas as pd

    source = COESSICOESSource(
        output_dir,
        companies=companies,
        generation_type=generation_type,
        central=central,
        parameter=parameter,
        pause_seconds=pause_seconds,
        timeout=timeout,
        cookie=cookie,
        max_pages=max_pages,
    )
    acquisition = source.acquire_history(AcquisitionWindow(start, end))
    frames = []
    for month in acquisition["months"]:
        if not month.get("pages"):
            raise RuntimeError(
                f"No SICOES pages were preserved for {month.get('requested_start')} "
                f"through {month.get('requested_end')}."
            )
        for page in month["pages"]:
            if month.get("empty_terminating_page") == page["page"]:
                continue
            raw_path = output_dir / page["raw_file"]
            if not raw_path.is_file():
                raise FileNotFoundError(raw_path)
            actual_sha = sha256_file(raw_path)
            if actual_sha != page["sha256"]:
                raise ValueError(
                    f"Preserved SICOES HTML page failed SHA-256 before parsing: {raw_path}"
                )
            parsed = parse_sicoes_meter_html(raw_path)
            parsed.insert(0, "source_page_number", page["page"])
            parsed.insert(1, "source_file", raw_path.name)
            parsed.insert(2, "source_sha256", actual_sha)
            frames.append(parsed)

    if not frames:
        audit = {
            "status": "NO_SOURCE_MEASUREMENT_ROWS",
            "requested_start": start.isoformat(),
            "requested_end": end.isoformat(),
            "monthly_windows": acquisition["months"],
            "window_count": acquisition["months_requested"],
            "records": 0,
            "daily_profile_rows": 0,
            "training_authorized": False,
        }
        audit_path = staging_file.with_suffix(".audit.json")
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return audit

    staging = pd.concat(frames, ignore_index=True)
    staging_output = _write_csv_immutable(
        staging, staging_file, force=force_derived_output
    )
    profiles, profile_report = build_daily_profiles(staging)
    profile_path = _profile_output_path(staging_file)
    profile_output = _write_csv_immutable(
        profiles, profile_path, force=force_derived_output
    )
    profile_manifest = profile_path.with_suffix(".manifest.json")
    profile_report.update({
        "output_file": str(profile_path),
        "output_sha256": profile_output["sha256"],
        "output_bytes": profile_output["bytes"],
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "execution_status": profile_output["execution_status"],
        "source_months_reused": acquisition["months_reused"],
        "source_months_resumed": acquisition["months_resumed"],
        "source_months_newly_acquired": acquisition["months_newly_acquired"],
    })
    profile_manifest.write_text(
        json.dumps(profile_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    uncertified_windows = [
        item for item in acquisition["months"]
        if item["status"] in {"STOPPED_ON_REPEATED_PAGE", "INCOMPLETE_PAGE_LIMIT"}
    ]
    audit = {
        "status": "RAW_INTERVAL_AND_DAILY_PROFILE_STAGING_CREATED",
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "filters": {
            "companies": companies,
            "generation_type": generation_type,
            "central": central,
            "parameter": parameter,
        },
        "monthly_windows": acquisition["months"],
        "window_count": acquisition["months_requested"],
        "months_reused": acquisition["months_reused"],
        "months_resumed": acquisition["months_resumed"],
        "months_newly_acquired": acquisition["months_newly_acquired"],
        "uncertified_months": len(uncertified_windows),
        "records": int(len(staging)),
        "daily_profile_rows": int(len(profiles)),
        "staging_file": staging_output,
        "daily_profiles_file": profile_output,
        "daily_profiles_manifest": str(profile_manifest),
        "acquisition_status": acquisition["acquisition_status"],
        "training_authorized": False,
        "scientific_status": (
            "SOURCE-NATIVE DAILY PROFILES ONLY; measurement statistic, units, "
            "plant identity, boundary, publication availability and licensing remain unverified"
        ),
    }
    audit_path = staging_file.with_suffix(".audit.json")
    audit_path.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--companies", required=True, help="Numeric COES company IDs observed in SICOES.")
    parser.add_argument("--generation-type", default="1")
    parser.add_argument("--central", default="1")
    parser.add_argument("--parameter", default="1")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/raw/coes/sicoes_meter_list",
    )
    parser.add_argument(
        "--staging-file",
        type=Path,
        default=ROOT / "data/interim/coes/sicoes_meter_intervals_raw.csv",
    )
    parser.add_argument("--pause-seconds", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--cookie-env", default="COES_COOKIE")
    parser.add_argument(
        "--force-derived-output",
        action="store_true",
        help="Replace existing derived CSVs when their contents differ; preserved source HTML is never overwritten.",
    )
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from.")
    if args.max_pages < 1:
        parser.error("--max-pages must be positive.")

    output_dir = args.output_dir.expanduser().resolve()
    staging_file = args.staging_file.expanduser().resolve()
    try:
        audit = build_profiles_from_history(
            start=args.date_from,
            end=args.date_to,
            companies=args.companies,
            output_dir=output_dir,
            staging_file=staging_file,
            generation_type=args.generation_type,
            central=args.central,
            parameter=args.parameter,
            pause_seconds=args.pause_seconds,
            timeout=args.timeout,
            max_pages=args.max_pages,
            cookie=os.getenv(args.cookie_env),
            force_derived_output=args.force_derived_output,
        )
    except Exception as exc:
        print(json.dumps({
            "status": "BLOCKED_OR_FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "raw_modified": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2

    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit.get("status") == "NO_SOURCE_MEASUREMENT_ROWS":
        return 2
    return 2 if audit.get("uncertified_months", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
