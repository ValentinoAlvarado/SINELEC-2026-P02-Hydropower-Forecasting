"""Probe the documented COES waMediciones MedidoresGeneracion API by year.

This is a raw-source acquisition probe. It preserves the API response unchanged and
does not infer measurement units, plant identity, interval boundaries, or hydro scope.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import requests

API_URL = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
API_DOC_URL = "https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio"
DEFAULT_OUTPUT = Path("data/raw/coes/wa_mediciones_medidores_generacion")
USER_AGENT = "Mozilla/5.0 (compatible; SINELEC-P02-data-acquisition/1.0)"


def fetch_year(year: int, *, session: requests.Session, timeout: int = 180) -> requests.Response:
    """Call the documented POST endpoint using the first day of the requested year."""
    if not 2000 <= year <= 2100:
        raise ValueError("year must be between 2000 and 2100")
    return session.post(
        API_URL,
        params={"fechaInicio": f"{year}-01-01"},
        headers={"Accept": "application/json"},
        timeout=timeout,
    )


def parse_json_collection(content: bytes) -> list[dict]:
    """Validate only the outer JSON collection shape; preserve original bytes separately."""
    try:
        payload = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"COES response is not valid JSON: {exc}") from exc
    if not isinstance(payload, list):
        raise ValueError(f"Expected a JSON array, received {type(payload).__name__}")
    if any(not isinstance(row, dict) for row in payload):
        raise ValueError("Expected every collection item to be a JSON object")
    return payload


def acquire_year(year: int, output_dir: Path, *, session: requests.Session, timeout: int = 180) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    response = fetch_year(year, session=session, timeout=timeout)
    if not 200 <= response.status_code < 300:
        body = response.content[:1000].decode("utf-8", errors="replace")
        raise RuntimeError(
            f"COES waMediciones HTTP {response.status_code}; "
            f"Content-Type={response.headers.get('Content-Type', '')!r}; "
            f"bytes={len(response.content)}; body={body!r}"
        )
    rows = parse_json_collection(response.content)
    digest = hashlib.sha256(response.content).hexdigest().upper()
    raw_path = output_dir / f"medidores_generacion_{year}.json"
    manifest_path = output_dir / f"medidores_generacion_{year}.manifest.json"
    if raw_path.exists():
        if hashlib.sha256(raw_path.read_bytes()).hexdigest().upper() != digest:
            raise FileExistsError(f"Refusing to overwrite different raw source: {raw_path}")
    else:
        raw_path.write_bytes(response.content)

    fields = sorted({key for row in rows for key in row})
    hydro_label_rows = sum(
        "hidro" in str(row.get("Fenergnomb", "")).casefold()
        or "hidro" in str(row.get("Tgenernomb", "")).casefold()
        for row in rows
    )
    manifest = {
        "source": "COES waMediciones WebApi / MedidoresGeneracion",
        "documentation_url": API_DOC_URL,
        "endpoint": API_URL,
        "method": "POST",
        "query": {"fechaInicio": f"{year}-01-01"},
        "requested_year": year,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "http_status": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
        "response_bytes": len(response.content),
        "sha256": digest,
        "record_count": len(rows),
        "field_names": fields,
        "rows_with_hydroelectric_label": hydro_label_rows,
        "raw_file": raw_path.name,
        "transformations": [],
        "measurement_semantics": "HOLD: units, statistic, interval/date mapping and measurement boundary unverified",
        "training_authorized": False,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, required=True)
    parser.add_argument("--end-year", type=int, required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.end_year < args.start_year:
        parser.error("--end-year must be >= --start-year")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    failures = 0
    try:
        for year in range(args.start_year, args.end_year + 1):
            try:
                result = acquire_year(year, args.output_dir, session=session, timeout=args.timeout)
                print(json.dumps(result, ensure_ascii=False))
            except Exception as exc:
                failures += 1
                print(f"{year}: FAILED — {exc}")
    finally:
        session.close()
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
