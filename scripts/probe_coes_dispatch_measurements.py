"""Probe timestamped COES dispatch measurements for a bounded date window.

The endpoint documents 48 half-hour intervals per record and a maximum
seven-day query window. This is a diagnostic only: it does not assume that
dispatch measurements equal metered generation or plant-level energy.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "data" / "raw" / "coes"
API_ROOT = "https://appserver.coes.org.pe/waMediciones/api"
YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
LECTCODI = int(sys.argv[2]) if len(sys.argv) > 2 else 6
START = date(YEAR, 1, 1)
END = START + timedelta(days=6)


def fetch() -> tuple[bytes, str]:
    params = {
        "lectcodi": str(LECTCODI),
        "fechaIni": START.isoformat(),
        "fechaFin": END.isoformat(),
    }
    url = f"{API_ROOT}/Mediciones?{urlencode(params)}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "SINELEC-P02-research/1.0",
        },
    )
    try:
        with urlopen(request, timeout=120) as response:
            print("GET Mediciones HTTP:", response.status)
            return response.read(), response.headers.get("Content-Type", "")
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"COES historical measurements request failed: {exc}") from exc


def records_from(payload: bytes) -> list[dict]:
    value = json.loads(payload)
    if isinstance(value, dict):
        value = value.get("data", value.get("Data", []))
    if not isinstance(value, list):
        raise RuntimeError(f"Expected JSON list, received {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def get_field(row: dict, name: str):
    wanted = name.casefold()
    for key, value in row.items():
        if str(key).casefold() == wanted:
            return value
    return None


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if (END - START).days > 6:
        raise ValueError("COES API allows no more than seven calendar days per request.")

    payload, content_type = fetch()
    rows = records_from(payload)
    raw_path = OUTPUT_DIR / (
        f"coes_dispatch_measurements_lect{LECTCODI}_{START}_{END}.json"
    )
    raw_path.write_bytes(payload)

    timestamps = [
        str(value) for row in rows
        if (value := get_field(row, "Medifecha")) not in (None, "")
    ]
    point_codes = {
        str(value).strip() for row in rows
        if (value := get_field(row, "Ptomedicodi")) not in (None, "")
    }
    companies = Counter(
        str(value).strip() for row in rows
        if (value := get_field(row, "Emprnomb")) not in (None, "")
    )
    equipment = Counter(
        str(value).strip() for row in rows
        if (value := get_field(row, "NombreEquipo")) not in (None, "")
    )
    fields = sorted({key for row in rows for key in row})
    sample = rows[:5]

    interval_counts = {
        "H1_to_H48_present": sum(
            all(get_field(row, f"H{i}") is not None for i in range(1, 49))
            for row in rows
        ),
        "H1_to_H48_non_null_values": sum(
            get_field(row, f"H{i}") is not None
            for row in rows for i in range(1, 49)
        ),
    }
    report = {
        "source": "COES",
        "endpoint": f"{API_ROOT}/Mediciones",
        "query": {
            "lectcodi": LECTCODI,
            "lectcodi_semantics": {
                3: "programación semanal",
                4: "programación diaria",
                5: "reprogramación diaria",
                6: "ejecutado",
                7: "ajuste diario",
                12: "extranet-ejecutado",
                100: "reserva asignada programada",
                101: "despacho ejecutado diario sin reserva",
            }.get(LECTCODI, "unverified code"),
            "fechaIni": START.isoformat(),
            "fechaFin": END.isoformat(),
        },
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "http_content_type": content_type,
        "record_count": len(rows),
        "records_with_timestamp": len(timestamps),
        "timestamp_min": min(timestamps) if timestamps else None,
        "timestamp_max": max(timestamps) if timestamps else None,
        "unique_point_codes": len(point_codes),
        "point_code_sample": sorted(point_codes)[:50],
        "companies": dict(companies.most_common(30)),
        "equipment_names": dict(equipment.most_common(30)),
        "interval_counts": interval_counts,
        "fields": fields,
        "sample_records": sample,
        "raw_file": str(raw_path.relative_to(ROOT)),
        "raw_bytes": len(payload),
        "raw_sha256": hashlib.sha256(payload).hexdigest().upper(),
        "status": "HOLD",
        "unit_status": "UNVERIFIED",
        "plant_identity_status": "UNVERIFIED",
        "limitations": [
            "This endpoint is documented as CDispatch dispatch measurements, not the generation-meter export.",
            "The documented intervals are 48 half-hour values, not the 96 quarter-hour values from MedidoresGeneracion.",
            "Dispatch observations must not be relabeled as metered generation without source-level validation.",
            "No interval values are converted to energy and no training dataset is generated.",
        ],
    }
    audit_path = OUTPUT_DIR / (
        f"coes_dispatch_measurements_lect{LECTCODI}_{START}_{END}_audit.json"
    )
    audit_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n========== DISPATCH MEASUREMENT AUDIT ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("Audit file:", audit_path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
