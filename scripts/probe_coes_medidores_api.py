"""Probe the documented COES annual MedidoresGeneracion API without transforming data.

The COES WebApi documents GET api/MedidoresGeneracion?fechaInicio={fechaInicio}
as retrieving meters for a given year. This probe records the exact raw response
for one date per year so the historical availability can be established before
the production ingestion path is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import date
from pathlib import Path

import requests

API_URL = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
HELP_URL = "https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio"


def summarize(payload: object) -> dict:
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        # Some WebApi deployments wrap collections in a named property.
        records = next(
            (value for value in payload.values() if isinstance(value, list)),
            None,
        )
        if records is None:
            records = [payload]
    else:
        records = []
    first = records[0] if records and isinstance(records[0], dict) else {}
    return {
        "record_count": len(records),
        "first_record_keys": sorted(first.keys()),
        "first_record_sample": first,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year-from", type=int, default=2000)
    parser.add_argument("--year-to", type=int, default=date.today().year)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/medidores_api_probe"))
    parser.add_argument("--pause-seconds", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.year_to < args.year_from:
        parser.error("--year-to must be >= --year-from")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; SINELEC-P02 historical data audit)",
        "Accept": "application/json, text/json, */*",
        "Referer": "https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion",
    })
    results = []
    try:
        for year in range(args.year_from, args.year_to + 1):
            requested_date = f"{year}-01-01"
            item = {
                "year": year,
                "requested_fechaInicio": requested_date,
                "url": API_URL,
                "documentation_url": HELP_URL,
            }
            try:
                response = session.get(
                    API_URL,
                    params={"fechaInicio": requested_date},
                    timeout=args.timeout,
                )
                item.update({
                    "http_status": response.status_code,
                    "content_type": response.headers.get("Content-Type"),
                    "response_bytes": len(response.content),
                })
                response.raise_for_status()
                payload = response.json()
                raw_path = args.output_dir / f"medidores_generacion_{year}.json"
                raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
                raw_path.write_bytes(raw_bytes)
                item.update(summarize(payload))
                item.update({
                    "raw_file": str(raw_path),
                    "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "status": "RESPONSE_RECEIVED",
                })
            except Exception as exc:  # preserve per-year failure; continue probing
                item.update({"status": "REQUEST_OR_PARSE_FAILED", "error": repr(exc)})
            results.append(item)
            print(json.dumps(item, ensure_ascii=False))
            time.sleep(args.pause_seconds)
    finally:
        session.close()

    manifest = {
        "source": "COES WebApi Servicio Mediciones",
        "endpoint": API_URL,
        "documentation_url": HELP_URL,
        "purpose": "historical availability probe; not a validated training dataset",
        "year_from": args.year_from,
        "year_to": args.year_to,
        "years_probed": len(results),
        "results": results,
        "training_authorized": False,
    }
    manifest_path = args.output_dir / "historical_availability_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Manifest: {manifest_path}")
    return 0 if any(item["status"] == "RESPONSE_RECEIVED" for item in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
