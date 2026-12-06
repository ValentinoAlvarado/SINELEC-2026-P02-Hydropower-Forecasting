"""Compare COES generation-meter GET and POST endpoints.

The GET endpoint is documented as returning 96 quarter-hour intervals.
The POST endpoint exposes a richer DTO but may return incomplete metadata.
This probe preserves both raw responses and never converts values to energy.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "data" / "raw" / "coes"
BASE_URL = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
DATE = f"{YEAR}-01-01"
INVALID_DATES = (None, "", "0001-01-01T00:00:00")


def fetch(method: str) -> bytes:
    url = f"{BASE_URL}?{urlencode({'fechaInicio': DATE})}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "SINELEC-P02-research/1.0",
        },
        method=method,
        data=b"" if method == "POST" else None,
    )
    try:
        with urlopen(request, timeout=120) as response:
            print(f"{method} HTTP:", response.status)
            print(f"{method} Content-Type:", response.headers.get("Content-Type"))
            return response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"COES {method} request failed: {exc}") from exc


def parse_records(payload: bytes, method: str) -> list[dict]:
    try:
        records = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{method} response is not valid JSON: {exc}") from exc

    if isinstance(records, dict):
        records = records.get("data", records.get("Data", []))
    if not isinstance(records, list):
        raise RuntimeError(
            f"{method} returned {type(records).__name__}, expected a list"
        )
    return [row for row in records if isinstance(row, dict) and "$ref" not in row]


def nonempty_count(records: list[dict], field: str) -> int:
    return sum(row.get(field) not in INVALID_DATES for row in records)


def audit_response(method: str) -> dict:
    payload = fetch(method)
    records = parse_records(payload, method)
    digest = hashlib.sha256(payload).hexdigest().upper()
    stem = f"coes_medidores_{method.lower()}_{YEAR}"
    raw_path = OUTPUT_DIR / f"{stem}.json"
    raw_path.write_bytes(payload)

    print(f"\n========== {method} RESPONSE ==========")
    print("Records:", len(records))
    print("Raw file:", raw_path.relative_to(ROOT))
    print("SHA256:", digest)

    fields = sorted({key for row in records for key in row})
    print("Fields:", ", ".join(fields))

    candidates = (
        "Central",
        "Medifecha",
        "PTOMEDICODI",
        "Tipoinfocodidesc",
        "H1",
        "H96",
    )
    completeness = {
        field: nonempty_count(records, field) for field in candidates
    }
    for field, count in completeness.items():
        print(f"{field}: {count}/{len(records)}")

    if records:
        print("Sample:")
        print(
            json.dumps(
                {key: records[0].get(key) for key in candidates},
                ensure_ascii=False,
                indent=2,
            )
        )

    types = Counter(
        str(row.get("Tipoinfocodidesc", "")).strip()
        for row in records
        if row.get("Tipoinfocodidesc") not in INVALID_DATES
    )
    if types:
        print("Measurement types:", dict(types))

    return {
        "method": method,
        "record_count": len(records),
        "fields": fields,
        "completeness": completeness,
        "measurement_types": dict(types),
        "sha256": digest,
        "raw_file": str(raw_path.relative_to(ROOT)),
    }


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    errors = {}

    for method in ("GET", "POST"):
        try:
            results[method] = audit_response(method)
        except RuntimeError as exc:
            errors[method] = str(exc)
            print(f"\n{method} ERROR:", exc)

    get_data = results.get("GET", {})
    post_data = results.get("POST", {})
    get_counts = get_data.get("completeness", {})
    post_counts = post_data.get("completeness", {})

    has_plant_and_date = (
        post_counts.get("Central", 0) > 0
        and post_counts.get("Medifecha", 0) > 0
    )
    has_get_point_codes = get_counts.get("PTOMEDICODI", 0) > 0

    report = {
        "source": "COES",
        "endpoint": BASE_URL,
        "requested_year": YEAR,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "results": results,
        "errors": errors,
        "get_has_measurement_point_code": has_get_point_codes,
        "post_has_plant_and_valid_date": has_plant_and_date,
        "status": "CANDIDATE" if has_plant_and_date else "HOLD",
        "unit_status": "UNVERIFIED",
        "license_status": "REVIEW_REQUIRED",
        "limitations": [
            "H1-H96 are quarter-hour intervals; their physical unit is not established by this probe.",
            "PTOMEDICODI is retained as a measurement-point identifier, not interpreted as a plant name.",
            "No MW-to-MWh conversion or daily aggregation is performed.",
        ],
    }

    report_path = OUTPUT_DIR / f"coes_medidores_{YEAR}_comparison_audit.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n========== COMPARISON AUDIT ==========")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("Audit file:", report_path)
    return 0 if report["status"] == "CANDIDATE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
