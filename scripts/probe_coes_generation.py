"""Probe the official COES generation-meter API without fabricating observations.

Downloads the raw response and audits whether it contains usable plant,
date, measurement-type and interval metadata. It does not convert MW to MWh.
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


def fetch() -> bytes:
    url = f"{BASE_URL}?{urlencode({'fechaInicio': DATE})}"
    request = Request(
        url,
        data=b"",
        headers={
            "Accept": "application/json",
            "User-Agent": "SINELEC-P02-research/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=120) as response:
            print("HTTP:", response.status)
            print("Content-Type:", response.headers.get("Content-Type"))
            return response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"COES request failed: {exc}") from exc


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    payload = fetch()
    digest = hashlib.sha256(payload).hexdigest().upper()

    raw_path = OUTPUT_DIR / f"coes_medidores_post_{YEAR}.json"
    raw_path.write_bytes(payload)

    try:
        records = json.loads(payload)
    except json.JSONDecodeError as exc:
        print("HOLD: response is not valid JSON:", exc)
        return 2

    if isinstance(records, dict):
        records = records.get("data", records.get("Data", []))

    if not isinstance(records, list):
        print("HOLD: unexpected response structure:", type(records).__name__)
        return 2

    print("\n========== RESPONSE ==========")
    print("Records:", len(records))
    print("Raw file:", raw_path)
    print("SHA256:", digest)

    if not records:
        print("HOLD: COES returned no records.")
        return 2

    fields = sorted(
        {key for row in records if isinstance(row, dict) for key in row}
    )
    print("\n========== AVAILABLE FIELDS ==========")
    print(", ".join(fields))

    required = ["Central", "Medifecha", "Tipoinfocodidesc", "H1", "H96"]

    print("\n========== FIELD COMPLETENESS ==========")
    for field in required:
        present = sum(
            1
            for row in records
            if isinstance(row, dict)
            and row.get(field) not in (None, "", "0001-01-01T00:00:00")
        )
        print(f"{field}: {present}/{len(records)}")

    print("\n========== MEASUREMENT TYPES ==========")
    types = Counter(
        str(row.get("Tipoinfocodidesc"))
        for row in records
        if isinstance(row, dict)
    )
    for name, count in types.most_common():
        print(f"{name}: {count}")

    print("\n========== SAMPLE RECORDS ==========")
    for row in records[:3]:
        if isinstance(row, dict):
            sample = {
                key: row.get(key)
                for key in (
                    "Central",
                    "Equinomb",
                    "Emprnomb",
                    "Medifecha",
                    "Tipoinfocodidesc",
                    "Indicador",
                    "H1",
                    "H2",
                    "H96",
                )
            }
            print(json.dumps(sample, ensure_ascii=False, indent=2))

    valid_plant = sum(
        1 for row in records if isinstance(row, dict) and row.get("Central")
    )
    valid_date = sum(
        1
        for row in records
        if isinstance(row, dict)
        and row.get("Medifecha")
        and not str(row["Medifecha"]).startswith("0001-01-01")
    )

    report = {
        "source": "COES",
        "endpoint": BASE_URL,
        "method": "POST",
        "requested_year": YEAR,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "record_count": len(records),
        "records_with_central": valid_plant,
        "records_with_valid_medifecha": valid_date,
        "sha256": digest,
        "raw_file": str(raw_path.relative_to(ROOT)),
        "status": (
            "CANDIDATE" if valid_plant > 0 and valid_date > 0 else "HOLD"
        ),
        "unit_status": "UNVERIFIED",
        "license_status": "REVIEW_REQUIRED",
    }

    report_path = OUTPUT_DIR / f"coes_medidores_post_{YEAR}_audit.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n========== AUDIT ==========")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("Audit file:", report_path)

    return 0 if report["status"] == "CANDIDATE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
