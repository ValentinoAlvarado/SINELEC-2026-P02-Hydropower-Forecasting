"""Download and audit a full year of COES executed dispatch measurements.

The API is queried in inclusive windows of at most seven calendar days.
Original JSON chunks are preserved with SHA-256 manifests. This script does
not construct interval timestamps, convert MW to MWh, or claim that dispatch
values are metered generation.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "data" / "raw" / "coes" / "dispatch_year"
API_ROOT = "https://appserver.coes.org.pe/waMediciones/api/Mediciones"
YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
LECTCODI = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PAUSE_SECONDS = 0.25


def get_field(row: dict, name: str):
    wanted = name.casefold()
    for key, value in row.items():
        if str(key).casefold() == wanted:
            return value
    return None


def fetch_window(start: date, end: date) -> tuple[bytes, str]:
    params = {
        "lectcodi": str(LECTCODI),
        "fechaIni": start.isoformat(),
        "fechaFin": end.isoformat(),
    }
    request = Request(
        f"{API_ROOT}?{urlencode(params)}",
        headers={"Accept": "application/json", "User-Agent": "SINELEC-P02-research/1.0"},
    )
    try:
        with urlopen(request, timeout=180) as response:
            if response.status != 200:
                raise RuntimeError(f"Unexpected HTTP status {response.status}")
            return response.read(), response.headers.get("Content-Type", "")
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"COES request {start}..{end} failed: {exc}") from exc


def parse_records(payload: bytes) -> list[dict]:
    value = json.loads(payload)
    if isinstance(value, dict):
        value = value.get("data", value.get("Data", []))
    if not isinstance(value, list):
        raise TypeError(f"Expected JSON list, received {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cursor = date(YEAR, 1, 1)
    year_end = date(YEAR, 12, 31)
    chunk_manifest = []
    records_total = 0
    by_measurement_type = Counter()
    by_equipment = Counter()
    by_company = Counter()
    by_point = defaultdict(Counter)
    daily_point_coverage = Counter()
    timestamp_values = set()
    missing_dates = 0
    hydro_name_candidates = set()
    raw_bytes_total = 0

    while cursor <= year_end:
        chunk_end = min(cursor + timedelta(days=6), year_end)
        payload, content_type = fetch_window(cursor, chunk_end)
        rows = parse_records(payload)
        raw_name = f"coes_dispatch_lect{LECTCODI}_{cursor}_{chunk_end}.json"
        raw_path = OUTPUT_DIR / raw_name
        digest = hashlib.sha256(payload).hexdigest().upper()
        if raw_path.exists():
            existing_digest = hashlib.sha256(raw_path.read_bytes()).hexdigest().upper()
            if existing_digest != digest:
                raise FileExistsError(
                    f"Refusing to overwrite different raw dispatch chunk: {raw_path}; "
                    f"existing_sha256={existing_digest}; incoming_sha256={digest}"
                )
        else:
            with raw_path.open("xb") as stream:
                stream.write(payload)
        raw_bytes_total += len(payload)
        records_total += len(rows)

        for row in rows:
            point = str(get_field(row, "Ptomedicodi") or "").strip()
            equipment = str(get_field(row, "NombreEquipo") or "").strip()
            company = str(get_field(row, "NombreEmpresa") or "").strip()
            measure = str(get_field(row, "Tipoinfoabrev") or "").strip()
            observed_date = str(get_field(row, "Medifecha") or "").strip()[:10]

            if measure:
                by_measurement_type[measure] += 1
            if equipment:
                by_equipment[equipment] += 1
            if company:
                by_company[company] += 1
            if observed_date:
                timestamp_values.add(observed_date)
                daily_point_coverage[(observed_date, point, measure)] += 1
            else:
                missing_dates += 1
            if point:
                by_point[point][measure] += 1
            if equipment.upper().startswith(("C.H.", "P.C.H.")):
                hydro_name_candidates.add((point, equipment, company))

        chunk_manifest.append({
            "date_start": cursor.isoformat(),
            "date_end": chunk_end.isoformat(),
            "record_count": len(rows),
            "content_type": content_type,
            "raw_file": str(raw_path.relative_to(ROOT)),
            "bytes": len(payload),
            "sha256": digest,
        })
        print(
            f"{cursor}..{chunk_end}: HTTP 200 | {len(rows)} records | "
            f"{len(payload):,} bytes | SHA256 {digest}"
        )
        cursor = chunk_end + timedelta(days=1)
        time.sleep(PAUSE_SECONDS)

    mw_points = sorted(
        point for point, counts in by_point.items() if counts.get("MW", 0) > 0
    )
    report = {
        "source": "COES",
        "endpoint": API_ROOT,
        "year": YEAR,
        "lectcodi": LECTCODI,
        "lectcodi_semantics": "ejecutado" if LECTCODI == 6 else "unverified",
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "window_policy": "inclusive windows of at most seven calendar days",
        "chunk_count": len(chunk_manifest),
        "chunks": chunk_manifest,
        "record_count": records_total,
        "raw_bytes_total": raw_bytes_total,
        "unique_observation_dates": len(timestamp_values),
        "observation_date_min": min(timestamp_values) if timestamp_values else None,
        "observation_date_max": max(timestamp_values) if timestamp_values else None,
        "records_missing_date": missing_dates,
        "measurement_type_record_counts": dict(by_measurement_type),
        "unique_point_codes": len(by_point),
        "unique_points_with_MW": len(mw_points),
        "point_code_MW_record_counts": {
            point: by_point[point]["MW"] for point in mw_points
        },
        "company_record_counts": dict(by_company.most_common()),
        "equipment_record_counts": dict(by_equipment.most_common()),
        "hydro_name_candidates": [
            {"ptomedicodi": point, "equipment": equipment, "company": company}
            for point, equipment, company in sorted(hydro_name_candidates)
        ],
        "daily_point_coverage_rows": len(daily_point_coverage),
        "raw_integrity": "SHA-256 recorded for every downloaded chunk",
        "status": "HOLD",
        "unit_status": "MW label observed; formal unit definition still requires source documentation",
        "plant_identity_status": "candidate names only; engineering identity not yet approved",
        "temporal_status": "daily record dates observed; exact H1-H48 interval convention not yet verified",
        "limitations": [
            "Executed dispatch data is not automatically equivalent to metered generation.",
            "MW interval values are power, not energy; no MWh conversion is performed.",
            "No interval timestamps are synthesized from H1-H48.",
            "Hydroelectric candidates are identified by name prefix only and require verification.",
            "No model training or canonical training dataset is produced.",
        ],
    }
    audit_path = OUTPUT_DIR / f"coes_dispatch_lect{LECTCODI}_{YEAR}_annual_audit.json"
    audit_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n========== ANNUAL COES DISPATCH AUDIT ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("Audit file:", audit_path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
