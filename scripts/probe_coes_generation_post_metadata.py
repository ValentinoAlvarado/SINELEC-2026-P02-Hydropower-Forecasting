"""Probe the documented COES POST endpoint for generation-meter metadata.

The GET endpoint currently preserved in the repository returns only point codes,
measurement labels and H1-H96. COES documents a POST variant with richer fields
such as Central, Equinomb, Emprnomb, Tgenernomb and Medifecha. This script
preserves the raw response and emits candidate metadata without asserting that
a point is a hydropower plant or that the values have a known engineering unit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
METADATA_FIELDS = (
    "Ptomedicodi", "Medifecha", "Tipoinfocodi", "Tipoinfocodidesc",
    "Central", "Equicodi", "Equinomb", "Emprcodi", "Emprabrev", "Emprnomb",
    "Fenergcodi", "Fenergnomb", "Tgenercodi", "Tgenernomb",
    "TptoMediCodi", "Ptomedielenomb", "FechaFila", "DatePeriodo",
)
INTERVAL_FIELDS = tuple(f"H{i}" for i in range(1, 97))


def _case_value(row: dict, field: str):
    return next((value for key, value in row.items()
                 if str(key).casefold() == field.casefold()), None)


def parse_rows(payload: bytes) -> list[dict]:
    value = json.loads(payload.decode("utf-8-sig"))
    if isinstance(value, dict):
        keys = {str(key).casefold(): key for key in value}
        for wrapper in ("data", "value", "d"):
            if wrapper in keys:
                value = value[keys[wrapper]]
                break
    if not isinstance(value, list):
        raise ValueError(f"Expected JSON array, received {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def build_audit(rows: list[dict], requested_date: str, payload: bytes) -> dict:
    fields = sorted({str(key) for row in rows for key in row})
    folded = {field.casefold() for field in fields}
    present_metadata = [field for field in METADATA_FIELDS if field.casefold() in folded]
    present_intervals = [field for field in INTERVAL_FIELDS if field.casefold() in folded]
    point_codes = sorted({
        str(_case_value(row, "Ptomedicodi")).strip()
        for row in rows if _case_value(row, "Ptomedicodi") is not None
    })
    metadata_by_point: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        code = _case_value(row, "Ptomedicodi")
        if code is None:
            continue
        item = {
            field: _case_value(row, field)
            for field in METADATA_FIELDS
            if _case_value(row, field) is not None
        }
        metadata_by_point[str(code).strip()].add(
            json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        )
    candidates = []
    for code in point_codes:
        records = [json.loads(item) for item in sorted(metadata_by_point[code])]
        candidates.append({
            "ptomedicodi": code,
            "metadata_variants": records,
            "mapping_status": (
                "CANDIDATE_REQUIRES_PRIMARY_CROSS_VALIDATION"
                if any(record.get("Central") or record.get("Equinomb") for record in records)
                else "UNRESOLVED_NO_CENTRAL_OR_EQUIPMENT_LABEL"
            ),
        })
    return {
        "source": "COES Medidores de Generación POST API",
        "endpoint": f"{API_ROOT}?{urlencode({'fechaInicio': requested_date})}",
        "http_method": "POST",
        "requested_date": requested_date,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "http_status": 200,
        "record_count": len(rows),
        "raw_bytes": len(payload),
        "raw_sha256": hashlib.sha256(payload).hexdigest(),
        "field_names": fields,
        "metadata_fields_present": present_metadata,
        "metadata_fields_missing": [
            field for field in METADATA_FIELDS if field.casefold() not in folded
        ],
        "interval_fields_present": present_intervals,
        "distinct_ptomedicodi_count": len(point_codes),
        "point_metadata_candidates": candidates,
        "unit_status": "NOT ESTABLISHED BY THIS PROBE",
        "temporal_status": (
            "DATE FIELDS RECORDED IF RETURNED; SEMANTICS REQUIRE DOCUMENTATION"
        ),
        "plant_identity_status": (
            "CANDIDATE ONLY; verify Central/Equinomb against COES primary records"
        ),
        "training_ready": False,
    }


def fetch_date(date_value: str, output_dir: Path, timeout: int = 300) -> dict:
    parsed = datetime.strptime(date_value, "%Y-%m-%d").date()
    url = f"{API_ROOT}?{urlencode({'fechaInicio': date_value})}"
    request = Request(
        url,
        data=b"",
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "SINELEC-P02-COES-post-metadata-probe/1.0",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        payload = response.read()
        status = response.status
    if status != 200:
        raise RuntimeError(f"COES returned HTTP {status} for {date_value}")
    rows = parse_rows(payload)
    raw_name = f"coes_medidores_generacion_post_{parsed.year}.json"
    audit_name = f"coes_medidores_generacion_post_{parsed.year}_audit.json"
    (output_dir / raw_name).write_bytes(payload)
    audit = build_audit(rows, date_value, payload)
    audit["raw_file"] = raw_name
    (output_dir / audit_name).write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dates", default="2024-01-01,2025-01-01")
    parser.add_argument("--output-dir", default="outputs/coes_generation_probe")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    dates = [item.strip() for item in args.dates.split(",") if item.strip()]
    if not dates or len(set(dates)) != len(dates):
        parser.error("Provide one or more unique ISO dates")
    for value in dates:
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError as exc:
            parser.error(str(exc))
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    failures = []
    for date_value in dates:
        try:
            audit = fetch_date(date_value, output_dir, args.timeout)
            results.append(audit)
            print(json.dumps({
                "date": date_value,
                "records": audit["record_count"],
                "point_codes": audit["distinct_ptomedicodi_count"],
                "central_fields": audit["metadata_fields_present"],
                "status": "OK",
            }, ensure_ascii=False))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError,
                json.JSONDecodeError, RuntimeError) as exc:
            failures.append({"date": date_value, "error": f"{type(exc).__name__}: {exc}"})
            print(json.dumps(failures[-1], ensure_ascii=False))
    summary = {
        "source": "COES Medidores de Generación POST API",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "results": results,
        "failures": failures,
        "training_ready": False,
        "note": (
            "Metadata candidates are not verified plant mappings. Do not infer "
            "engineering units or train until temporal semantics, units and plant "
            "identity are independently validated."
        ),
    }
    (output_dir / "post_metadata_probe_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
