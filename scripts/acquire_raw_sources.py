"""RAW-only acquisition orchestrator for P02.

No parsing, unit conversion, Bronze/Silver/Gold construction or model fitting.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RAW = ROOT / "data" / "raw"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def acquire_sicoes(start: date, end: date, pause: float, timeout: int, max_pages: int) -> dict[str, Any]:
    from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource
    from hydropower_forecasting.sources.base import AcquisitionWindow

    companies = os.environ.get("COES_COMPANY_IDS", "").strip()
    if not companies:
        raise RuntimeError(
            "Define COES_COMPANY_IDS con los IDs seleccionados en el portal oficial. "
            "No se asume que una lista histórica cubra todos los medidores."
        )
    source = COESSICOESSource(
        RAW / "coes" / "sicoes_meter_list",
        companies=companies,
        generation_type="1",
        central="1",
        parameter="1",
        pause_seconds=pause,
        timeout=timeout,
        cookie=os.environ.get("COES_COOKIE"),
        max_pages=max_pages,
    )
    return source.acquire_history(AcquisitionWindow(start=start, end=end))


def acquire_portal(start_year: int, start_month: int, end_year: int, end_month: int,
                   pause: float) -> dict[str, Any]:
    # Import the proven portal client directly; do not parse its downloaded CSV.
    from scripts.download_coes_hydro_portal import download_range
    return download_range(
        start_year, start_month, end_year, end_month,
        raw_dir=RAW / "coes" / "medidores_generacion_portal",
        pause_seconds=pause,
        cookie=os.environ.get("COES_COOKIE") or os.environ.get("COES_PORTAL_COOKIE"),
    )


def inventory_raw() -> list[dict[str, Any]]:
    entries = []
    for path in sorted(p for p in RAW.rglob("*") if p.is_file()):
        entries.append({
            "path": path.relative_to(ROOT).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["coes-sicoes", "coes-portal", "all"], default="all")
    parser.add_argument("--date-from", type=date.fromisoformat, default=date(2018, 1, 1))
    parser.add_argument("--date-to", type=date.fromisoformat, default=date(2026, 12, 1))
    parser.add_argument("--portal-start", default="2018-01", help="YYYY-MM")
    parser.add_argument("--portal-end", default="2026-11", help="YYYY-MM")
    parser.add_argument("--pause-seconds", type=float, default=2.5)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be >= --date-from")

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    if args.source in {"coes-sicoes", "all"}:
        try:
            results["coes_sicoes"] = acquire_sicoes(
                args.date_from, args.date_to, args.pause_seconds, args.timeout, args.max_pages
            )
        except Exception as exc:
            errors["coes_sicoes"] = f"{type(exc).__name__}: {exc}"

    if args.source in {"coes-portal", "all"}:
        try:
            sy, sm = map(int, args.portal_start.split("-"))
            ey, em = map(int, args.portal_end.split("-"))
            results["coes_portal"] = acquire_portal(sy, sm, ey, em, args.pause_seconds)
        except Exception as exc:
            errors["coes_portal"] = f"{type(exc).__name__}: {exc}"

    manifest = {
        "schema_version": "1.0",
        "run_id": run_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "scope": "RAW_ACQUISITION_ONLY",
        "transformations_performed": [],
        "bronze_created": False,
        "silver_created": False,
        "gold_created": False,
        "training_performed": False,
        "results": results,
        "errors": errors,
        "raw_inventory": inventory_raw(),
    }
    run_dir = RAW / "_acquisition_runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest_path = run_dir / "acquisition_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    summary = {
        "run_id": run_id,
        "scope": "RAW_ONLY",
        "success_sources": list(results),
        "failed_sources": errors,
        "raw_files": len(manifest["raw_inventory"]),
        "manifest": manifest_path.relative_to(ROOT).as_posix(),
        "training_authorized": False,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
