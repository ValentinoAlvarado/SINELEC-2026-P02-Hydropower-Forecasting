"""Profile locally downloaded COES dispatch JSON without promoting it to training data."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "coes" / "dispatch_year"
OUTPUT_DIR = ROOT / "data" / "interim" / "coes_dispatch_year"
INTERVAL_FIELDS = tuple(f"H{i}" for i in range(1, 49))
HYDRO_PREFIXES = ("C.H.", "P.C.H.")


def field(row: dict, name: str):
    target = name.casefold()
    return next((value for key, value in row.items() if str(key).casefold() == target), None)


def load_rows(path: Path) -> list[dict]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(value, dict):
        value = value.get("data", value.get("Data", []))
    if not isinstance(value, list):
        raise ValueError(f"{path}: expected a JSON array")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def numeric(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def profile(records: list[dict]) -> dict:
    catalogue = {}
    coverage = Counter()
    daily_counts = Counter()
    measurement_counts = Counter()
    quality = Counter()
    candidate_points = set()
    duplicate_keys = Counter()
    value_stats = defaultdict(lambda: {"count": 0, "nulls": 0, "min": None, "max": None})
    all_dates = set()

    for row in records:
        point = str(field(row, "Ptomedicodi") or "").strip()
        equipment = str(field(row, "NombreEquipo") or "").strip()
        company = str(field(row, "NombreEmpresa") or "").strip()
        measure = str(field(row, "Tipoinfoabrev") or "").strip()
        raw_date = str(field(row, "Medifecha") or "").strip()[:10]
        day = raw_date if raw_date else ""
        if day:
            try:
                date.fromisoformat(day)
                all_dates.add(day)
            except ValueError:
                quality["invalid_dates"] += 1
                day = ""
        else:
            quality["missing_dates"] += 1

        if not point:
            quality["missing_point_codes"] += 1
        key = (point, equipment, company)
        catalogue[key] = {
            "ptomedicodi": point,
            "equipment": equipment,
            "company": company,
            "has_hydro_name_prefix": str(equipment).upper().startswith(HYDRO_PREFIXES),
        }
        if catalogue[key]["has_hydro_name_prefix"] and measure == "MW":
            candidate_points.add(key)

        measurement_counts[measure or "(missing)"] += 1
        duplicate_keys[(day, point, measure)] += 1
        if day and point and measure:
            coverage[(day, point, measure)] += 1
            daily_counts[(day, measure)] += 1

        for interval in INTERVAL_FIELDS:
            value = numeric(field(row, interval))
            stats = value_stats[(measure or "(missing)", interval)]
            if value is None:
                stats["nulls"] += 1
                quality[f"{measure or 'missing'}_{interval}_nulls"] += 1
                continue
            stats["count"] += 1
            stats["min"] = value if stats["min"] is None else min(stats["min"], value)
            stats["max"] = value if stats["max"] is None else max(stats["max"], value)
            if measure == "MW" and value < 0:
                quality["negative_MW_interval_values"] += 1

    duplicate_groups = sum(count > 1 for count in duplicate_keys.values())
    quality["duplicate_day_point_measurement_groups"] = duplicate_groups
    quality["record_count"] = len(records)
    quality["unique_dates"] = len(all_dates)
    quality["unique_point_codes"] = len({key[0] for key in catalogue if key[0]})
    quality["unique_point_equipment_company_tuples"] = len(catalogue)
    quality["hydro_name_prefix_MW_candidates"] = len(candidate_points)

    return {
        "catalogue": sorted(catalogue.values(), key=lambda item: (item["ptomedicodi"], item["equipment"])),
        "coverage": [
            {"date": day, "ptomedicodi": point, "measurement_type": measure, "record_count": count}
            for (day, point, measure), count in sorted(coverage.items())
        ],
        "daily": [
            {"date": day, "measurement_type": measure, "record_count": count}
            for (day, measure), count in sorted(daily_counts.items())
        ],
        "candidates": [
            {**catalogue[key], "measurement_type": "MW", "identity_status": "UNVERIFIED"}
            for key in sorted(candidate_points)
        ],
        "measurement_counts": dict(measurement_counts),
        "quality": dict(quality),
        "value_stats": [
            {"measurement_type": measure, "interval": interval, **stats}
            for (measure, interval), stats in sorted(value_stats.items())
        ],
        "date_min": min(all_dates) if all_dates else None,
        "date_max": max(all_dates) if all_dates else None,
    }


def main() -> int:
    audit_files = sorted(RAW_DIR.glob("coes_dispatch_lect*_annual_audit.json"))
    if not audit_files:
        raise FileNotFoundError(f"No annual COES audit found in {RAW_DIR}")
    audit_path = audit_files[-1]
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    chunk_manifest = audit.get("chunks", [])
    if not chunk_manifest:
        raise ValueError("Annual audit has no chunk manifest")

    records = []
    verified_chunks = []
    for item in chunk_manifest:
        raw_path = ROOT / item["raw_file"]
        payload = raw_path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest().upper()
        if digest != item["sha256"].upper():
            raise ValueError(f"SHA-256 mismatch: {raw_path}")
        chunk_rows = load_rows(raw_path)
        if len(chunk_rows) != item["record_count"]:
            raise ValueError(f"Record count mismatch: {raw_path}")
        records.extend(chunk_rows)
        verified_chunks.append({**item, "sha256_verified": True})

    if len(records) != audit["record_count"]:
        raise ValueError("Annual record count does not match the audit manifest")

    result = profile(records)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(OUTPUT_DIR / "coes_point_catalogue_2025.csv", result["catalogue"], [
        "ptomedicodi", "equipment", "company", "has_hydro_name_prefix"
    ])
    write_csv(OUTPUT_DIR / "hydro_candidates_2025.csv", result["candidates"], [
        "ptomedicodi", "equipment", "company", "has_hydro_name_prefix",
        "measurement_type", "identity_status"
    ])
    write_csv(OUTPUT_DIR / "hydro_coverage_2025.csv", result["coverage"], [
        "date", "ptomedicodi", "measurement_type", "record_count"
    ])
    write_csv(OUTPUT_DIR / "daily_measurement_coverage_2025.csv", result["daily"], [
        "date", "measurement_type", "record_count"
    ])
    write_csv(OUTPUT_DIR / "interval_value_statistics_2025.csv", result["value_stats"], [
        "measurement_type", "interval", "count", "nulls", "min", "max"
    ])

    report = {
        "source": "COES",
        "year": audit["year"],
        "lectcodi": audit["lectcodi"],
        "input_audit": str(audit_path.relative_to(ROOT)),
        "retrieved_at_utc": audit.get("retrieved_at_utc"),
        "verified_chunk_count": len(verified_chunks),
        "verified_raw_bytes": sum(item["bytes"] for item in verified_chunks),
        "record_count": len(records),
        "date_min": result["date_min"],
        "date_max": result["date_max"],
        "measurement_type_record_counts": result["measurement_counts"],
        "quality_checks": result["quality"],
        "outputs": [
            "data/interim/coes_dispatch_year/coes_point_catalogue_2025.csv",
            "data/interim/coes_dispatch_year/hydro_candidates_2025.csv",
            "data/interim/coes_dispatch_year/hydro_coverage_2025.csv",
            "data/interim/coes_dispatch_year/daily_measurement_coverage_2025.csv",
            "data/interim/coes_dispatch_year/interval_value_statistics_2025.csv",
        ],
        "source_manifest": {
            "source_id": "COES_CDISPATCH_EXECUTED_2025",
            "institution": "Comité de Operación Económica del Sistema Interconectado Nacional (COES)",
            "source_url": audit["endpoint"],
            "retrieved_at_utc": audit.get("retrieved_at_utc"),
            "source_version": f"lectcodi={audit['lectcodi']}; year={audit['year']}",
            "license": "REVIEW_REQUIRED",
            "units": {"MW": "reported measurement label; formal definition pending", "MVar": "reported measurement label; formal definition pending"},
            "raw_files": verified_chunks,
        },
        "status": "HOLD",
        "training_ready": False,
        "limitations": [
            "Hydro candidates are name-prefix candidates, not verified plant identities.",
            "COES executed dispatch values are not assumed to be metered plant generation.",
            "H1-H48 timestamp convention and MW interval semantics remain unverified.",
            "No MW-to-MWh conversion or model training is performed.",
        ],
    }
    report_path = OUTPUT_DIR / "hydro_data_quality_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest_path = OUTPUT_DIR / "source_manifest.json"
    manifest_path.write_text(
        json.dumps(report["source_manifest"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nProfile outputs written to: {OUTPUT_DIR}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
