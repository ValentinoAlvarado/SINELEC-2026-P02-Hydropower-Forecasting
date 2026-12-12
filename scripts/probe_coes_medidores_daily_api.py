"""Probe the documented COES daily generation-meter POST operation.

This is a contract probe, not a bulk downloader and never authorizes training.
The GET operation is documented separately as an annual meter listing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from collections import Counter
from typing import Any

import requests

API_URL = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
USER_AGENT = "Mozilla/5.0 (compatible; SINELEC-P02-research/1.0)"
INTERVAL_FIELDS = tuple(f"H{i}" for i in range(1, 97))
DATE_FIELDS = ("Medifecha", "DatePeriodo", "FechaFila", "IniPeriodo", "Hophorini")
IDENTITY_FIELDS = ("Ptomedicodi", "Ptomedielenomb", "Emprcodi", "Emprnomb", "Central", "Equicodi", "Equinomb", "Fenergcodi", "Fenergnomb", "Tgenercodi", "Tgenernomb", "Tipoinfocodi", "Tipoinfocodidesc", "TptoMediCodi")
SENTINEL_DATES = {"0001-01-01", "0001-01-01T00:00:00"}


def _valid_value(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _date_value(value: Any) -> str | None:
    if not _valid_value(value):
        return None
    text = str(value).strip()
    if text.startswith("0001-01-01"):
        return None
    return text[:10]


def inspect_payload(payload: Any, requested_date: date) -> dict[str, Any]:
    """Profile every returned row; do not infer date validity from one DTO field."""
    if not isinstance(payload, list):
        raise ValueError(f"Expected JSON array, received {type(payload).__name__}")
    rows = [row for row in payload if isinstance(row, dict)]
    keys = sorted({key for row in rows for key in row})
    date_fields = [key for key in DATE_FIELDS if key in keys]
    date_samples = {
        key: sorted({str(row.get(key))[:40] for row in rows if _valid_value(row.get(key))})[:8]
        for key in date_fields
    }
    dated_rows = [
        row for row in rows
        if any(_date_value(row.get(field)) is not None for field in date_fields)
    ]
    matching_rows = [
        row for row in rows
        if any(_date_value(row.get(field)) == requested_date.isoformat() for field in date_fields)
    ]
    interval_rows = [row for row in rows if all(field in row for field in INTERVAL_FIELDS)]
    complete_interval_rows = [
        row for row in interval_rows
        if all(_valid_value(row.get(field)) for field in INTERVAL_FIELDS)
    ]
    active_rows = [
        row for row in rows
        if "POTENCIA ACTIVA" in str(row.get("Tipoinfocodidesc", "")).strip().upper()
    ]
    reactive_rows = [
        row for row in rows
        if "POTENCIA REACT" in str(row.get("Tipoinfocodidesc", "")).strip().upper()
    ]
    def frequencies(field: str) -> dict[str, int]:
        counts = Counter(str(row.get(field)) for row in rows)
        return dict(counts.most_common(30))
    def valid_counts(field: str) -> dict[str, int]:
        return {
            "present_non_null": sum(_valid_value(row.get(field)) for row in rows),
            "null_or_blank": sum(not _valid_value(row.get(field)) for row in rows),
            "zero_or_default": sum(row.get(field) in (0, "0", False) for row in rows),
        }
    identity_profile = {
        field: valid_counts(field)
        for field in IDENTITY_FIELDS if field in keys
    }
    date_profile = {}
    for field in date_fields:
        values = [row.get(field) for row in rows]
        date_profile[field] = {
            "valid_non_sentinel": sum(_date_value(value) is not None for value in values),
            "null_or_blank": sum(not _valid_value(value) for value in values),
            "sentinel": sum(_valid_value(value) and str(value).startswith("0001-01-01") for value in values),
        }
    return {
        "requested_date": requested_date.isoformat(),
        "row_count": len(rows),
        "response_dates": sorted({
            _date_value(row.get(field))
            for row in rows for field in date_fields
            if _date_value(row.get(field)) is not None
        }),
        "rows_with_any_valid_date": len(dated_rows),
        "matching_date_rows": len(matching_rows),
        "date_field_profile": date_profile,
        "rows_with_96_interval_fields": len(interval_rows),
        "rows_with_96_non_null_interval_values": len(complete_interval_rows),
        "has_96_interval_schema": bool(interval_rows),
        "interval_value_completeness": (
            len(complete_interval_rows) / len(rows) if rows else 0.0
        ),
        "measurement_type_frequencies": frequencies("Tipoinfocodidesc") if "Tipoinfocodidesc" in keys else {},
        "measurement_code_frequencies": frequencies("TptoMediCodi") if "TptoMediCodi" in keys else {},
        "active_power_rows_by_label": len(active_rows),
        "reactive_power_rows_by_label": len(reactive_rows),
        "identity_profile": identity_profile,
        "top_level_keys": keys[:150],
        "date_field_names": date_fields,
        "date_field_samples": date_samples,
        "sample_rows": rows[:2],
        "sample_identity_fields": [
            {key: row.get(key) for key in IDENTITY_FIELDS if key in row}
            for row in rows[:5]
        ],
    }

def request_date(session: requests.Session, requested_date: date, timeout: int) -> tuple[bytes, Any]:
    response = session.post(
        API_URL,
        params={"fechaInicio": requested_date.isoformat()},
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        timeout=timeout,
    )
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "")
    if "json" not in content_type.casefold():
        raise RuntimeError(
            f"Expected JSON for documented POST operation; got {content_type!r}, "
            f"{len(response.content)} bytes"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("COES POST returned invalid JSON") from exc
    return response.content, payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-a", type=date.fromisoformat, default=date(2026, 11, 1))
    parser.add_argument("--date-b", type=date.fromisoformat, default=date(2026, 11, 2))
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/medidores_api_probe"))
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--pause-seconds", type=float, default=0.5)
    args = parser.parse_args()
    if args.date_a == args.date_b:
        parser.error("--date-a and --date-b must differ")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    results = []
    try:
        for index, requested_date in enumerate((args.date_a, args.date_b), start=1):
            raw, payload = request_date(session, requested_date, args.timeout)
            stem = f"medidores_generacion_post_{requested_date:%Y%m%d}"
            raw_path = args.output_dir / f"{stem}.json"
            raw_path.write_bytes(raw)
            results.append({
                **inspect_payload(payload, requested_date),
                "http_status": 200,
                "content_type": "application/json",
                "raw_file": raw_path.name,
                "raw_bytes": len(raw),
                "raw_sha256": hashlib.sha256(raw).hexdigest(),
            })
            if index == 1 and args.pause_seconds:
                time.sleep(args.pause_seconds)
    finally:
        session.close()

    distinct_response_hashes = len({item["raw_sha256"] for item in results}) == 2
    both_dates_match = all(item["matching_date_rows"] > 0 for item in results)
    both_have_intervals = all(item["has_96_interval_schema"] for item in results)
    result = {
        "source": "COES waMediciones documented POST api/MedidoresGeneracion",
        "endpoint": API_URL,
        "method": "POST",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "results": results,
        "responses_differ": distinct_response_hashes,
        "both_requested_dates_present": both_dates_match,
        "both_have_96_interval_schema": both_have_intervals,
        "probe_status": (
            "DATE_FILTER_AND_SCHEMA_CONFIRMED"
            if distinct_response_hashes and both_dates_match and both_have_intervals
            else "CONTRACT_NOT_CONFIRMED"
        ),
        "training_authorized": False,
        "note": "Two-date probe only. Verify meter identity, units, interval statistic, boundary, coverage and terms before modeling.",
    }
    manifest = args.output_dir / "daily_api_probe_manifest.json"
    manifest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["probe_status"] == "DATE_FILTER_AND_SCHEMA_CONFIRMED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
