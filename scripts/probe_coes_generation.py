"""Probe COES generation meters and inspect measurement-point metadata.

Compares GET/POST generation-meter responses with the COES measurement-point
catalogue. It preserves raw payloads and reports schemas and join diagnostics.
It never infers timestamps, units, plant identities, or converts power to energy.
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
    request = Request(
        f"{API_ROOT}/{path}{query}",
        headers={"Accept": "application/json",
                 "User-Agent": "SINELEC-P02-research/1.0"},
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
    index = {str(key).casefold(): value for key, value in row.items()}
    for name in names:
        value = index.get(name.casefold())
        if value not in INVALID:
            return value
    return None


def normalize_code(value) -> str | None:
    if value in INVALID:
        return None
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text or None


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
                "MedidoresGeneracion", {"fechaInicio": DATE}, method
            )
            records = parse_records(payload, f"{method} MedidoresGeneracion")
            saved = save_raw(f"coes_medidores_{method.lower()}_{YEAR}", payload)
            codes = {
                code for row in records
                if (code := normalize_code(field(row, "Ptomedicodi"))) is not None
            }
            types = Counter(
                str(value).strip()
                for row in records
                if (value := field(row, "Tipoinfocodidesc")) is not None
            )
            selected_fields = (
                "Ptomedicodi", "TptoMediCodi", "tipoinfocodidesc",
                "tptomedinomb", "Medifecha", "DatePeriodo", "FechaFila",
                "Central", "Equinomb", "Emprnomb", "h1", "h96",
            )
            sample = [
                {name: field(row, name) for name in selected_fields}
                for row in records[:3]
            ]
            results[method] = {
                "record_count": len(records),
                "content_type": content_type,
                "fields": sorted({key for row in records for key in row}),
                "records_with_point_code": sum(
                    normalize_code(field(row, "Ptomedicodi")) is not None
                    for row in records
                ),
                "unique_point_codes": sorted(codes),
                "records_with_date": sum(
                    field(row, "Medifecha", "DatePeriodo", "FechaFila") is not None
                    for row in records
                ),
                "records_with_h1": sum(field(row, "H1", "h1") is not None for row in records),
                "records_with_h96": sum(field(row, "H96", "h96") is not None for row in records),
                "measurement_types": dict(types),
                "sample_records": sample,
                **saved,
            }
            print(f"\n{method}: {len(records)} records")
            print("Unique point codes:", len(codes))
            print("Records with usable date:", results[method]["records_with_date"])
            print("Measurement types:", dict(types))
            print("First three records:")
            print(json.dumps(sample, ensure_ascii=False, indent=2))
        except RuntimeError as exc:
            errors[method] = str(exc)
            print(f"\n{method} ERROR:", exc)

    catalogue_info: dict = {}
    catalogue_by_code: dict[str, dict] = {}
    try:
        payload, content_type = request_json("Mediciones")
        catalogue = parse_records(payload, "GET Mediciones catalogue")
        saved = save_raw("coes_measurement_points_catalogue", payload)
        catalogue_fields = sorted({key for row in catalogue for key in row})
        for row in catalogue:
            code = normalize_code(field(row, "Ptomedicodi"))
            if code is not None:
                catalogue_by_code[code] = row

        get_codes = set(results.get("GET", {}).get("unique_point_codes", []))
        catalogue_codes = set(catalogue_by_code)
        matched = sorted(get_codes & catalogue_codes)
        only_generation = sorted(get_codes - catalogue_codes)
        only_catalogue = sorted(catalogue_codes - get_codes)
        matched_points = []
        for code in matched:
            row = catalogue_by_code[code]
            matched_points.append({
                "ptomedicodi": code,
                "record": row,
            })

        catalogue_info = {
            "record_count": len(catalogue),
            "content_type": content_type,
            "fields": catalogue_fields,
            "unique_point_codes": len(catalogue_codes),
            "matched_get_point_codes": len(matched),
            "matched_points": matched_points,
            "generation_codes_without_catalogue_match_sample": only_generation[:30],
            "catalogue_codes_without_generation_match_sample": only_catalogue[:30],
            "sample_records": catalogue[:5],
            **saved,
        }
        print("\nCATALOGUE records:", len(catalogue))
        print("Catalogue fields:", ", ".join(catalogue_fields))
        print("Catalogue first five records:")
        print(json.dumps(catalogue[:5], ensure_ascii=False, indent=2))
        print("GET/catalogue code overlap:", len(matched))
        print("GET-only code sample:", only_generation[:30])
        print("Catalogue-only code sample:", only_catalogue[:30])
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
            "post_has_any_plant_and_date": (
                post_result.get("records_with_date", 0) > 0
                and any("central" == name.casefold() for name in post_result.get("fields", []))
            ),
        },
        "status": "HOLD",
        "unit_status": "UNVERIFIED",
        "temporal_granularity_status": "UNVERIFIED",
        "license_status": "REVIEW_REQUIRED",
        "limitations": [
            "The response contains 96 interval values but the observation date is not yet established.",
            "A measurement-point code is not itself a generating-plant identity.",
            "Catalogue joins must be supported by matching identifiers and verified semantics.",
            "No interval values are converted to MWh and no daily series is constructed.",
            "Training remains blocked until plant identity, timestamps, units, coverage, and licensing are evidenced.",
        ],
    }
    audit_path = OUTPUT_DIR / f"coes_medidores_{YEAR}_catalogue_audit.json"
    audit_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n========== FINAL AUDIT ==========")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("Audit file:", audit_path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
