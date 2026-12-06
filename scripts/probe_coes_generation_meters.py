"""Probe and preserve annual COES generation-meter API responses.

The COES response uses case-sensitive JSON keys (e.g. Ptomedicodi, h1-h96).
Profiling is case-insensitive but raw responses are never transformed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
INTERVAL_FIELDS = tuple(f"h{i}" for i in range(1, 97))
POINT_FIELD = "ptomedicodi"
DESCRIPTION_FIELD = "tipoinfocodidesc"
POINT_NAME_FIELD = "tptomedinomb"

def _casefold_row(row: dict) -> dict[str, object]:
    """Return a lowercase-key view while preserving the original raw payload."""
    return {str(key).casefold(): value for key, value in row.items()}

def parse_rows(payload: bytes) -> list[dict]:
    value = json.loads(payload.decode("utf-8-sig"))
    if isinstance(value, dict):
        lowered = {str(k).casefold(): k for k in value}
        for key in ("data", "value", "d"):
            if key in lowered:
                value = value[lowered[key]]
                break
    if not isinstance(value, list):
        raise ValueError(f"Expected JSON array, received {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]

def profile_rows(rows: list[dict]) -> dict:
    field_counts, field_types = {}, {}
    points, point_names, descriptions = set(), {}, {}
    intervals, present_fields = {}, set()
    for row in rows:
        normalized = _casefold_row(row)
        for name, value in row.items():
            field_counts[name] = field_counts.get(name, 0) + 1
            field_types.setdefault(name, set()).add("null" if value is None else type(value).__name__)
            present_fields.add(str(name).casefold())
        point = normalized.get(POINT_FIELD)
        if point is not None and str(point).strip():
            points.add(str(point).strip())
        point_name = normalized.get(POINT_NAME_FIELD)
        if point is not None and point_name is not None:
            point_names[str(point).strip()] = str(point_name).strip()
        description = normalized.get(DESCRIPTION_FIELD)
        if description is not None:
            key = str(description).strip()
            descriptions[key] = descriptions.get(key, 0) + 1
        for name in INTERVAL_FIELDS:
            if normalized.get(name) is not None:
                intervals[name] = intervals.get(name, 0) + 1
    return {
        "record_count": len(rows),
        "field_names": sorted(field_counts),
        "field_record_counts": field_counts,
        "field_value_types": {k: sorted(v) for k, v in sorted(field_types.items())},
        "point_code_field_detected": POINT_FIELD in present_fields,
        "point_name_field_detected": POINT_NAME_FIELD in present_fields,
        "measurement_description_field_detected": DESCRIPTION_FIELD in present_fields,
        "distinct_ptomedicodi_values": len(points),
        "point_code_name_pairs": len(point_names),
        "measurement_descriptions": descriptions,
        "interval_fields_present": [f.upper() for f in INTERVAL_FIELDS if f in present_fields],
        "interval_non_null_record_counts": {k.upper(): v for k, v in intervals.items()},
    }

def fetch_year(year: int, output_dir: Path, retries: int = 3) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    url = f"{API_ROOT}?{urlencode({'fechaInicio': f'{year}-01-01'})}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "SINELEC-P02-research/1.0"})
    retrieved_at, last_error = datetime.now(UTC).isoformat(), None
    for attempt in range(1, retries + 1):
        try:
            with urlopen(request, timeout=300) as response:
                payload, status, content_type = response.read(), response.status, response.headers.get("Content-Type", "")
            rows = parse_rows(payload)
            raw_path = output_dir / f"coes_medidores_generacion_{year}.json"
            raw_path.write_bytes(payload)
            audit = {
                "source": "COES", "source_name": "Medidores de Generación",
                "endpoint": url, "year_parameter": year, "retrieved_at_utc": retrieved_at,
                "http_status": status, "content_type": content_type,
                "raw_file": raw_path.name, "raw_bytes": len(payload),
                "raw_sha256": hashlib.sha256(payload).hexdigest(),
                **profile_rows(rows),
                "documented_interval_semantics": "H1=00:15 through H96=00:00; 15-minute intervals, per COES API help",
                "unit_status": "NOT ESTABLISHED BY THE API RESPONSE DOCUMENTATION",
                "plant_identity_status": "NOT ESTABLISHED; point-code mapping requires primary evidence",
                "target_semantics_status": "NOT ESTABLISHED; do not aggregate to daily MWh",
                "status": "HOLD_FOR_SOURCE_AND_SCHEMA_REVIEW", "training_ready": False,
                "limitations": [
                    "Raw response bytes are preserved without transformation.",
                    "JSON field matching is case-insensitive; original field names remain recorded.",
                    "The published response schema does not establish the engineering unit.",
                    "A point-code/name pair is not independently verified as a hydropower plant.",
                    "No daily MWh aggregation, canonical observations or model training is performed.",
                    "Source licence/terms require review before redistribution."
                ]
            }
            (output_dir / f"coes_medidores_generacion_{year}_audit.json").write_text(
                json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            return audit
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(2 ** attempt)
    audit = {"source": "COES", "endpoint": url, "year_parameter": year,
             "retrieved_at_utc": retrieved_at, "status": "SOURCE_UNAVAILABLE_OR_INVALID_RESPONSE",
             "training_ready": False, "error": last_error}
    (output_dir / f"coes_medidores_generacion_{year}_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", default="2024,2025", help="Comma-separated years")
    parser.add_argument("--output-dir", default="outputs/coes_generation_probe")
    args = parser.parse_args()
    years = sorted({int(x.strip()) for x in args.years.split(",") if x.strip()})
    if not years or any(y < 2000 or y > datetime.now(UTC).year for y in years):
        parser.error("--years must contain valid years from 2000 through the current year")
    output = Path(args.output_dir).resolve()
    results = [fetch_year(year, output) for year in years]
    summary = {"source": "COES Medidores de Generación API",
               "created_at_utc": datetime.now(UTC).isoformat(), "years": years,
               "results": results, "training_ready": False,
               "note": "Acquisition is not training approval; review the source contract before transforming observations."}
    output.mkdir(parents=True, exist_ok=True)
    (output / "acquisition_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if all(x.get("http_status") == 200 for x in results) else 2

if __name__ == "__main__":
    raise SystemExit(main())
