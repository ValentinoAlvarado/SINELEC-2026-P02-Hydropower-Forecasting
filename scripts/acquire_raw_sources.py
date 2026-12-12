"""Automated RAW-only acquisition orchestrator for P02.

This runner coordinates existing provider clients. It never transforms measurements,
creates analytical layers or trains models. Original responses stay under data/raw/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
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


def acquire_coes_sicoes(start: date, end: date, pause: float,
                        timeout: int, max_pages: int) -> dict[str, Any]:
    from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource
    from hydropower_forecasting.sources.base import AcquisitionWindow
    from scripts.download_coes_hydro_portal import EMPRESAS

    # Reuse the portal's captured Empresa=TODOS selector by default.
    # The list's completeness as a meter universe remains unverified.
    companies = os.environ.get("COES_COMPANY_IDS", "").strip() or EMPRESAS
    adapter = COESSICOESSource(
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
    return adapter.acquire_history(AcquisitionWindow(start=start, end=end))


def acquire_coes_portal(start: str, end: str, pause: float) -> dict[str, Any]:
    # This client saves provider CSV bytes unchanged after validating the response
    # shape/date range. It does not build a table or reinterpret the columns.
    sy, sm = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    from scripts.download_coes_hydro_portal import download_range
    return download_range(
        sy, sm, ey, em,
        raw_dir=RAW / "coes" / "medidores_generacion_portal",
        pause_seconds=pause,
        cookie=os.environ.get("COES_COOKIE") or os.environ.get("COES_PORTAL_COOKIE"),
    )


def acquire_minem_osinergmin() -> dict[str, Any]:
    # Existing official downloader preserves provider files and source manifests.
    command = [
        sys.executable,
        str(ROOT / "scripts" / "ingest_official_sources.py"),
        "--source", "all",
    ]
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    summary_path = ROOT / "data" / "manifests" / "external" / "multisource_ingestion_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    if result.returncode != 0:
        raise RuntimeError(f"MINEM/OSINERGMIN source acquisition returned {result.returncode}: {summary}")
    return summary


def inventory_raw() -> list[dict[str, Any]]:
    inventory = []
    for path in sorted(p for p in RAW.rglob("*") if p.is_file()):
        inventory.append({
            "path": path.relative_to(ROOT).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return inventory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=["all", "coes-sicoes", "coes-portal", "minem-osinergmin"],
        default="all",
    )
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

    selected = (
        ["coes-sicoes", "coes-portal", "minem-osinergmin"]
        if args.source == "all" else [args.source]
    )
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for source in selected:
        try:
            if source == "coes-sicoes":
                results[source] = acquire_coes_sicoes(
                    args.date_from, args.date_to, args.pause_seconds,
                    args.timeout, args.max_pages,
                )
            elif source == "coes-portal":
                results[source] = acquire_coes_portal(
                    args.portal_start, args.portal_end, args.pause_seconds,
                )
            else:
                results[source] = acquire_minem_osinergmin()
        except Exception as exc:
            errors[source] = f"{type(exc).__name__}: {exc}"

    status_interpretation = {
        "coes-sicoes": (
            "SOURCE_HTML_CAPTURED; pagination terminators are evidence only, "
            "not certification of complete meter coverage"
        ),
        "coes-portal": (
            "SOURCE_CSV_CAPTURED; current downloader validates interval fechahora "
            "exports, not the separate daily-energy target"
        ),
        "minem-osinergmin": (
            "SOURCE_FILES_CAPTURED_IF_PROVIDER_MANIFESTS_PASS; contextual metadata only"
        ),
    }
    manifest = {
        "schema_version": "1.1",
        "run_id": run_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "scope": "RAW_ACQUISITION_ONLY",
        "transformations_performed": [],
        "bronze_created": False,
        "silver_created": False,
        "gold_created": False,
        "training_performed": False,
        "source_status_interpretation": {
            key: status_interpretation[key] for key in selected
        },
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
    print(json.dumps({
        "run_id": run_id,
        "scope": "RAW_ONLY",
        "success_sources": list(results),
        "failed_sources": errors,
        "raw_file_count": len(manifest["raw_inventory"]),
        "manifest": manifest_path.relative_to(ROOT).as_posix(),
        "bronze_created": False,
        "silver_created": False,
        "gold_created": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
