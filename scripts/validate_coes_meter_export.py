"""Validate and fingerprint official COES SICOES generation-meter CSV exports.

Blank Medifecha values are retained as undated source rows. The requested
window start is recorded only as a PROVISIONAL acquisition anchor; it is never
written into the source CSV or represented as an observed timestamp.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_date(value: str) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def validate_export(csv_path: Path, *, date_from: date, date_to: date,
                    company: str, generation_type: str, parameter: str,
                    source_url: str) -> dict:
    if not csv_path.is_file():
        raise FileNotFoundError(csv_path)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("CSV has no header")
        original_headers = [str(x).strip() for x in reader.fieldnames]
        normalized = {x.casefold(): x for x in original_headers}
        date_col = normalized.get("medifecha") or normalized.get("fecha")
        point_col = normalized.get("ptomedicodi")
        missing = [name for name, col in (("Medifecha/Fecha", date_col),
                   ("Ptomedicodi", point_col)) if col is None]
        slot_cols = [normalized.get(f"h{i}") for i in range(1, 97)]
        missing_slots = [f"H{i}" for i, col in enumerate(slot_cols, 1) if col is None]
        if missing or missing_slots:
            raise ValueError("Missing required columns: " + ", ".join(missing + missing_slots))

        rows = 0
        blank_dates, malformed_dates, out_of_range, blank_points = 0, 0, 0, 0
        duplicate_keys = Counter()
        coverage = Counter()
        slot_non_null = Counter()
        undated_rows = []
        identity_fields = ("central", "equinomb", "emprnomb", "emprcodi",
                           "equicodi", "tipoinfocodi", "tptomedicodi",
                           "tipoptomedicodi", "lectcodi", "lectocodi")
        identity_counts = Counter()
        point_ids = set()
        for row_number, row in enumerate(reader, start=2):
            rows += 1
            raw_date = (row.get(date_col) or "").strip()
            day = parse_date(raw_date)
            point = (row.get(point_col) or "").strip()
            if not raw_date:
                blank_dates += 1
                undated_rows.append({
                    "source_csv_row": row_number,
                    "ptomedicodi": point or None,
                    "provisional_date": date_from.isoformat(),
                    "provisional_date_role": "QUERY_WINDOW_START_NOT_OBSERVED",
                })
            elif day is None:
                malformed_dates += 1
            else:
                coverage[day.isoformat()] += 1
                if not date_from <= day <= date_to:
                    out_of_range += 1
            if not point:
                blank_points += 1
            else:
                point_ids.add(point)
            if day is not None and point:
                duplicate_keys[(point, day.isoformat())] += 1
            for field in identity_fields:
                col = normalized.get(field)
                if col and (row.get(col) or "").strip():
                    identity_counts[field] += 1
            for i, col in enumerate(slot_cols, 1):
                if (row.get(col) or "").strip():
                    slot_non_null[f"H{i}"] += 1

    duplicate_groups = sum(n > 1 for n in duplicate_keys.values())
    identity_rate = {
        field: round(identity_counts[field] / rows, 6) if rows else 0.0
        for field in identity_fields if field in normalized
    }
    structural_pass = (
        rows > 0 and malformed_dates == 0 and out_of_range == 0
        and blank_points == 0 and duplicate_groups == 0
    )
    date_status = "COMPLETE" if blank_dates == 0 else "PARTIAL_UNRESOLVED"
    structural_status = (
        "PASS" if structural_pass and blank_dates == 0
        else "PASS_WITH_UNDATED_ROWS" if structural_pass
        else "FAIL"
    )
    return {
        "source": "COES SICOES generation-meter CSV export",
        "source_url": source_url,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_file": csv_path.name,
        "source_bytes": csv_path.stat().st_size,
        "source_sha256": sha256_file(csv_path),
        "query": {
            "date_from_inclusive": date_from.isoformat(),
            "date_to_inclusive": date_to.isoformat(),
            "company_filter": company,
            "generation_type_filter": generation_type,
            "parameter_filter": parameter,
            "format": "CSV",
        },
        "schema": {
            "columns": original_headers,
            "schema_sha256": hashlib.sha256("\n".join(original_headers).encode()).hexdigest(),
            "native_slots_expected": 96,
        },
        "observations": {
            "rows": rows,
            "distinct_point_ids": len(point_ids),
            "point_ids": sorted(point_ids),
            "first_date": min(coverage) if coverage else None,
            "last_date": max(coverage) if coverage else None,
            "distinct_dates": len(coverage),
            "blank_dates": blank_dates,
            "malformed_dates": malformed_dates,
            "date_resolution_status": date_status,
            "provisional_date_assignment_count": len(undated_rows),
            "undated_row_anchors": undated_rows,
            "out_of_query_range_rows": out_of_range,
            "blank_point_ids": blank_points,
            "duplicate_point_date_groups": duplicate_groups,
            "non_null_slot_counts": dict(sorted(slot_non_null.items())),
            "identity_field_non_null_rates": identity_rate,
        },
        "decision": {
            "structural_validation": structural_status,
            "date_resolution": date_status,
            "provisional_dates_are_observations": False,
            "plant_crosswalk": "HOLD_UNVERIFIED",
            "measurement_unit_and_statistic": "HOLD_UNVERIFIED",
            "measurement_boundary": "HOLD_UNVERIFIED",
            "daily_mwh_aggregation": "NOT_AUTHORIZED",
            "model_training": "NOT_AUTHORIZED",
        },
        "limitations": [
            "The original CSV is not modified.",
            "Blank source dates are retained; query-window start is recorded separately as a provisional anchor only.",
            "Provisional anchors must not be treated as observed dates or used for target construction.",
            "A structural pass is not proof of unit, interval statistic, measurement boundary, plant identity, or licence.",
            "Point IDs are not promoted to plant identities without an official crosswalk.",
            "No missing values are imputed and no daily MWh values are calculated.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--company", required=True)
    parser.add_argument("--generation-type", required=True)
    parser.add_argument("--parameter", required=True)
    parser.add_argument("--source-url", default="https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from")
    report = validate_export(
        args.csv, date_from=args.date_from, date_to=args.date_to,
        company=args.company, generation_type=args.generation_type,
        parameter=args.parameter, source_url=args.source_url,
    )
    output = args.output or args.csv.with_suffix(".manifest.json")
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["decision"], ensure_ascii=False))
    print(f"Manifest: {output}")
    return 0 if report["decision"]["structural_validation"].startswith("PASS") else 2


if __name__ == "__main__":
    raise SystemExit(main())
