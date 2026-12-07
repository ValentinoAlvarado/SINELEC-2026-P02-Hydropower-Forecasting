"""Orchestrate the P02 historical source acquisition window (2018..latest full month).

This runner coordinates existing source-specific downloaders. It never promotes a
source to training data. Each source is isolated so one failure does not suppress
the remaining acquisitions. ANA/SENAMHI exports requiring interactive/authenticated
access are recorded as manual HOLD tasks, not bypassed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_command(source: str, command: list[str], *, env: dict[str, str] | None = None) -> dict:
    started = datetime.now(UTC)
    completed = subprocess.run(
        command, cwd=ROOT, env=env, text=True, capture_output=True, check=False
    )
    return {
        "source": source,
        "command": command,
        "started_at_utc": started.isoformat(),
        "completed_at_utc": datetime.now(UTC).isoformat(),
        "return_code": completed.returncode,
        "status": "PASS" if completed.returncode == 0 else "HOLD",
        "stdout": completed.stdout[-12000:],
        "stderr": completed.stderr[-12000:],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, default=2018)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--end-month", type=int, default=11,
                        help="Latest complete month; default 11 for a December 2026 run.")
    parser.add_argument("--include-dispatch", action="store_true",
                        help="Also download executed-dispatch API, separately from generation meters.")
    parser.add_argument("--include-context", action="store_true",
                        help="Download OSINERGMIN and MINEM contextual inventories.")
    parser.add_argument("--portal-pause", type=float, default=2.5)
    parser.add_argument("--output", type=Path,
                        default=Path("data/manifests/extraction_2018_latest/extraction_run.json"))
    args = parser.parse_args()

    if args.start_year < 2000 or args.end_year < args.start_year:
        parser.error("Invalid year range.")
    if not 1 <= args.end_month <= 12:
        parser.error("--end-month must be between 1 and 12.")

    py = sys.executable
    results = []

    # Portal monthly export: source query is hydro-filtered, but its company-ID
    # list is inherited from Gridvia and is NOT a verified complete census.
    results.append(run_command("coes_hydro_portal", [
        py, "scripts/download_coes_hydro_portal.py",
        "--start-year", str(args.start_year), "--start-month", "1",
        "--end-year", str(args.end_year), "--end-month", str(args.end_month),
        "--pause", str(args.portal_pause),
    ]))

    # Annual JSON meter API. Raw response bytes and per-year manifests are kept
    # by the source downloader. It is a distinct endpoint from the Portal export.
    results.append(run_command("coes_generation_meters_wa", [
        py, "scripts/download_coes_wa_mediciones.py",
        "--start-year", str(args.start_year), "--end-year", str(args.end_year),
    ]))

    if args.include_dispatch:
        for year in range(args.start_year, args.end_year + 1):
            results.append(run_command(f"coes_executed_dispatch_{year}", [
                py, "scripts/download_coes_dispatch_year.py", str(year), "6",
            ]))

    if args.include_context:
        results.append(run_command("osinergmin_mined_context", [
            py, "scripts/ingest_official_sources.py", "--source", "all",
        ]))

    # These sources expose station-specific/interactive exports. Do not automate
    # login, bypass controls, or invent station/date selections.
    results.extend([
        {
            "source": "senamhi_historical_station_series",
            "status": "MANUAL_HOLD",
            "reason": "Select approved stations/variables and export through authorized SENAMHI access; attach station metadata and terms.",
        },
        {
            "source": "ana_snirh_historical_hydrology",
            "status": "MANUAL_HOLD",
            "reason": "Select basin/station/variable in SNIRH and export official series with station metadata, units, datum and period.",
        },
        {
            "source": "coes_historical_hydrology",
            "status": "MANUAL_OR_ENDPOINT_DISCOVERY_HOLD",
            "reason": "Portal exposes company, basin, installation, parameter, point, information type, resolution and date filters; no verified export API contract is configured yet.",
        },
    ])

    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "requested_period": {
            "start": f"{args.start_year}-01-01",
            "end_month": f"{args.end_year}-{args.end_month:02d}",
            "end_month_policy": "latest full month; user may override",
        },
        "training_authorized": False,
        "overall_status": "PASS" if all(
            item.get("status") == "PASS" for item in results
            if item.get("status") != "MANUAL_HOLD"
        ) and not any(item.get("status", "").endswith("HOLD") for item in results)
        else "HOLD",
        "results": results,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "overall_status": report["overall_status"],
        "output": str(args.output),
        "sources": [
            {"source": item["source"], "status": item["status"]}
            for item in results
        ],
    }, ensure_ascii=False, indent=2))
    return 0 if report["overall_status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
