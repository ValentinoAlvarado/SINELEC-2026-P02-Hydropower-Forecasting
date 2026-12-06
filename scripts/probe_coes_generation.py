"""Probe COES generation meters and resolve measurement-point metadata.

This script compares GET/POST responses, reads the COES measurement-point
catalogue, and joins point identifiers without guessing plant identities.
It does not infer dates, units, or convert interval power into energy.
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
API_ROOT = "https://appserver.coes.org.pe/waMediciones/api"
YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
DATE = f"{YEAR}-01-01"
INVALID = (None, "", "0001-01-01T00:00:00")


def request_json(path: str, params: dict[str, str] | None = None,
                 method: str = "GET") -> tuple[bytes, str]:
    query = f"?{urlencode(params)}" if params else ""
    url = f"{API_ROOT}/{path}{query}"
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
            print(f"{method} {path} HTTP:", response.status)
            return response.read(), response.headers.get("Content-Type", "")
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"COES {method} {path} failed: {exc}") from exc


def parse_records(payload: bytes, label: str) -> list[dict]:
    try:
        value = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{label}: invalid JSON: {exc}") from exc
    if isinstance(value, dict):
        value = value.get("data", value.get("Data", []))
    if not isinstance(value, list):
        raise RuntimeError(f"{label}: expected list, got {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def field(row: dict, *names: str):
    """Return the first matching field, ignoring case."""
    index = {str(key).casefold(): value for key, value in row.items()}
    for name in names:
        value = index.get(name.casefold())
        if value not in INVALID:
            return value
    return None


def save_raw(stem: str, payload: bytes) -> dict:
    path = OUTPUT_DIR / f"{stem}.json"
    path.write_bytes(payload)
    return {
        "raw_file": str(path.relative_to(ROOT)),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest().upper(),
    }


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}

    for method in ("GET", "POST"):
        try:
            payload, content_type = request_json(
                "MedidoresGeneracion",
                {"fechaInicio": DATE},
                method,
            )
            records = parse_records(payload, f"{method} MedidoresGeneracion")
            saved = save_raw(
                f"coes_medidores_{method.lower()}_{YEAR}", payload
            )
            point_codes = [
                field(row, "Ptomedicodi", "PTOMEDICODI")
                for row in records
            ]
            point_codes = [str(code) for code in point_codes if code is not None]
            types = Counter(
                str(field(row, "Tipoinfocodidesc", "tipoinfocodidesc")).strip()
                for row in records
                if field(row, "Tipoinfocodidesc", "tipoinfocodidesc") is not None
            )
            results[method] = {
                "record_count": len(records),
                "content_type": content_type,
                "fields": sorted({key for row in records for key in row}),
                "records_with_point_code": len(point_codes),
                "unique_point_codes": sorted(set(point_codes)),
                "records_with_date": sum(
                    field(row, "Medifecha", "DatePeriodo", "FechaFila") is not None
                    for row in records
                ),
                "records_with_h1": sum(
                    field(row, "H1", "h1") is not None for row in records
                ),
                "records_with_h96": sum(
                    field(row, "H96", "h96") is not None for row in records
                ),
                "measurement_types": dict(types),
                **saved,
            }
            print(f"\n{method}: {len(records)} records")
            print("Unique measurement point codes:", len(set(point_codes)))
            print("Records with usable date:", results[method]["records_with_date"])
            print("Measurement types:", dict(types))
        except RuntimeError as exc:
            errors[method] = str(exc)
            print(f"\n{method} ERROR:", exc)

    catalogue_info = {}
    catalogue_by_code: dict[str, dict] = {}
    try:
        payload, content_type = request_json("Mediciones")
        catalogue = parse_records(payload, "GET Mediciones catalogue")
        catalogue_info = {
            "record_count": len(catalogue),
            "content_type": content_type,
            **save_raw("coes_measurement_points_catalogue", payload),
        }
        for row in catalogue:
            code = field(row, "Ptomedicodi", "PTOMEDICODI")
            if code is not None:
                catalogue_by_code[str(code)] = row

        get_codes = set(results.get("GET", {}).get("unique_point_codes", []))
        matched = sorted(get_codes.intersection(catalogue_by_code))
        resolved = []
        for code in matched:
            row = catalogue_by_code[code]
            resolved.append({
                "ptomedicodi": code,
                "ptomedielenomb": field(row, "Ptomedielenomb"),
                "ptomedidesc": field(row, "Ptomedidesc"),
                "equicodi": field(row, "Equicodi"),
                "lastdate": field(row, "Lastdate"),
            })
        catalogue_info.update({
            "unique_point_codes": len(catalogue_by_code),
            "matched_get_point_codes": len(matched),
            "matched_points": resolved,
        })
        print("\nCATALOGUE records:", len(catalogue))
        print("Matched GET point codes:", len(matched))
        for point in resolved[:20]:
            print(json.dumps(point, ensure_ascii=False))
    except RuntimeError as exc:
        errors["catalogue"] = str(exc)
        print("\nCATALOGUE ERROR:", exc)

    get_result = results.get("GET", {})
    post_result = results.get("POST", {})
    report = {
        "source": "COES",
        "api_root": API_ROOT,
        "requested_year": YEAR,
        "requested_fecha_inicio": DATE,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "results": results,
        "catalogue": catalogue_info,
        "errors": errors,
        "interpretation": {
            "get_point_codes_available": get_result.get("records_with_point_code", 0) > 0,
            "catalogue_join_available": catalogue_info.get("matched_get_point_codes", 0) > 0,
            "post_central_and_date_available": (
                post_result.get("records_with_date", 0) > 0
                and any("Central" in name for name in post_result.get("fields", []))
            ),
        },
        "status": "HOLD",
        "unit_status": "UNVERIFIED",
        "temporal_granularity_status": "UNVERIFIED",
        "license_status": "REVIEW_REQUIRED",
        "limitations": [
            "The GET DTO documents 96 quarter-hour intervals but does not expose an observation date in its documented schema.",
            "A measurement-point catalogue join identifies points, not necessarily generating plants.",
            "The POST response must be checked for non-null date and plant fields in actual records.",
            "No interval values are converted to MWh and no daily series is constructed.",
            "Training remains blocked until plant identity, timestamps, units, coverage, and licensing are evidenced.",
        ],
    }
    audit_path = OUTPUT_DIR / f"coes_medidores_{YEAR}_catalogue_audit.json"
    audit_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print("\n========== FINAL AUDIT ==========")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("Audit file:", audit_path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
