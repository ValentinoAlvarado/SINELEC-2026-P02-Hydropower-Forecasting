"""Inventory COES SICOES historical hydrology Excel-to-CSV exports."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
DEFAULT_OUTPUT = ROOT / "data/interim/coes/hydrology_raw_inventory"
EXPECTED_STEMS = {
    "2018-2021_Caudal": "caudal",
    "2022-2026_Caudal": "caudal",
    "2018-2020_Volumen": "volumen",
    "2021-2023_Volumen": "volumen",
    "2024-2026_Volumen": "volumen",
}
DATE_TOKENS = ("fecha", "date", "dia", "day", "timestamp", "time", "periodo", "period")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve_local_path(value: str, root: Path, fallback: Path) -> Path:
    candidate = Path(value).expanduser() if value else fallback
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        return candidate.resolve()
    portable = fallback if fallback.is_absolute() else root / fallback
    return portable.resolve()


def inspect_csv(path: Path) -> dict[str, Any]:
    count, max_columns = 0, 0
    sample: list[list[str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.reader(stream):
            count += 1
            max_columns = max(max_columns, len(row))
            if len(sample) < 25:
                sample.append([str(v).strip() if v is not None else "" for v in row])

    best: tuple[float, int, list[str]] | None = None
    for index, row in enumerate(sample[:20]):
        values = [v for v in row if v]
        if len(values) < 2:
            continue
        unique = len({v.casefold() for v in values}) / len(values)
        text_ratio = sum(bool(re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", v)) for v in values) / len(values)
        numeric = sum(bool(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", v)) for v in values) / len(values)
        score = 0.45 * unique + 0.45 * text_ratio - 0.35 * numeric + (0.1 if len(values) >= 3 else 0)
        if best is None or score > best[0]:
            best = (score, index, row)

    header = None
    if best:
        score, row_index, labels = best
        date_indexes = [
            i for i, label in enumerate(labels)
            if label and any(token in label.casefold() for token in DATE_TOKENS)
        ]
        header = {
            "sample_row_index_zero_based": row_index,
            "candidate_column_labels": labels,
            "candidate_date_column_indexes_zero_based": date_indexes,
            "heuristic_score": round(score, 4),
            "warning": "Heuristic only; confirm header against the original COES report.",
        }
    return {
        "rows_including_headers": count,
        "data_rows_candidate": max(0, count - 1) if header else count,
        "column_count_max": max_columns,
        "header_candidate": header,
        "sample_rows": sample[:5],
    }


def write_reports(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "coes_hydrology_raw_inventory.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    fields = [
        "source_filename", "source_category", "sheet_name", "csv_filename",
        "csv_exists", "csv_sha256_ok", "numeric_cells_filename",
        "numeric_cells_exists", "numeric_cells_sha256_ok", "rows_including_headers",
        "data_rows_candidate", "column_count_max", "header_candidate_row",
        "candidate_column_labels",
    ]
    with (output_dir / "coes_hydrology_sheet_inventory.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for item in report.get("sheets", []):
            header = item.get("header_candidate") or {}
            writer.writerow({
                "source_filename": item.get("source_filename"),
                "source_category": item.get("source_category"),
                "sheet_name": item.get("sheet_name"),
                "csv_filename": item.get("csv_filename"),
                "csv_exists": item.get("csv_exists"),
                "csv_sha256_ok": item.get("csv_sha256_ok"),
                "numeric_cells_filename": item.get("numeric_cells_filename"),
                "numeric_cells_exists": item.get("numeric_cells_exists"),
                "numeric_cells_sha256_ok": item.get("numeric_cells_sha256_ok"),
                "rows_including_headers": item.get("rows_including_headers"),
                "data_rows_candidate": item.get("data_rows_candidate"),
                "column_count_max": item.get("column_count_max"),
                "header_candidate_row": header.get("sample_row_index_zero_based"),
                "candidate_column_labels": " | ".join(header.get("candidate_column_labels", [])),
            })


def inventory(manifest_path: Path, output_dir: Path, root: Path = ROOT) -> dict[str, Any]:
    if not manifest_path.is_file():
        report = {
            "schema_version": "1.0",
            "dataset_id": "COES_SICOES_HISTORICAL_HYDROLOGY_RAW_EXPORTS",
            "created_at_utc": datetime.now(UTC).isoformat(),
            "status": "CONVERSION_MANIFEST_NOT_FOUND",
            "source_file_count": 0,
            "sheet_count": 0,
            "files": [],
            "sheets": [],
            "missing_expected_files": sorted(EXPECTED_STEMS),
            "missing_original_files": [],
            "missing_csv_files": [],
            "hash_errors": [],
            "training_authorized": False,
            "gold_authorized": False,
        }
        write_reports(report, output_dir)
        return report

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError("Conversion manifest must contain a top-level files array.")

    found: set[str] = set()
    file_reports: list[dict[str, Any]] = []
    sheet_reports: list[dict[str, Any]] = []
    missing_originals: list[str] = []
    missing_csvs: list[str] = []
    hash_errors: list[dict[str, str]] = []
    rows_by_category = {"caudal": 0, "volumen": 0}

    for source in manifest["files"]:
        filename = str(source.get("source_filename") or "")
        stem = Path(filename).stem
        category = EXPECTED_STEMS.get(stem)
        found.add(stem)
        original = resolve_local_path(
            str(source.get("preserved_original_path") or ""),
            root, Path("data/raw/coes/hydrology/xlsx") / filename,
        )
        original_exists = original.is_file()
        original_hash = sha256_file(original) if original_exists else None
        original_ok = bool(original_exists and original_hash == source.get("source_sha256"))
        if not original_exists:
            missing_originals.append(filename)
        elif not original_ok:
            hash_errors.append({"file": filename, "kind": "xlsx_sha256_mismatch"})

        source_data_rows = 0
        source_sheets = source.get("sheets") or []
        for sheet in source_sheets:
            csv_filename = Path(str(sheet.get("csv_path") or "")).name
            csv_path = resolve_local_path(
                str(sheet.get("csv_path") or ""),
                root, Path("data/raw/coes/hydrology/csv") / csv_filename,
            )
            exists = csv_path.is_file()
            actual_hash = sha256_file(csv_path) if exists else None
            csv_ok = bool(exists and actual_hash == sheet.get("csv_sha256"))
            if not exists:
                missing_csvs.append(csv_filename or f"{filename}:{sheet.get('sheet_name')}")
            elif not csv_ok:
                hash_errors.append({"file": csv_filename, "kind": "csv_sha256_mismatch"})

            numeric_cells_text = str(sheet.get("numeric_cells_path") or "").strip()
            numeric_cells_sha = str(sheet.get("numeric_cells_sha256") or "").lower()
            numeric_cells_name = Path(numeric_cells_text).name if numeric_cells_text else ""
            numeric_cells_path = resolve_local_path(
                numeric_cells_text,
                root,
                Path("data/raw/coes/hydrology/csv") / numeric_cells_name,
            )
            numeric_cells_exists = bool(numeric_cells_text and numeric_cells_path.is_file())
            numeric_cells_actual_sha = (
                sha256_file(numeric_cells_path) if numeric_cells_exists else None
            )
            numeric_cells_ok = bool(
                numeric_cells_exists
                and len(numeric_cells_sha) == 64
                and numeric_cells_actual_sha == numeric_cells_sha
            )
            if not numeric_cells_exists:
                hash_errors.append({
                    "file": numeric_cells_name or csv_filename,
                    "kind": "numeric_cell_type_sidecar_missing",
                })
            elif not numeric_cells_ok:
                hash_errors.append({
                    "file": numeric_cells_name,
                    "kind": "numeric_cell_type_sidecar_sha256_mismatch",
                })

            detail = inspect_csv(csv_path) if exists else {
                "rows_including_headers": 0, "data_rows_candidate": 0,
                "column_count_max": 0, "header_candidate": None, "sample_rows": [],
            }
            if category:
                rows_by_category[category] += detail["data_rows_candidate"]
            source_data_rows += detail["data_rows_candidate"]
            sheet_reports.append({
                "source_filename": filename,
                "source_category": category or "UNCLASSIFIED",
                "sheet_name": sheet.get("sheet_name"),
                "csv_filename": csv_filename,
                "csv_exists": exists,
                "csv_bytes": csv_path.stat().st_size if exists else None,
                "csv_sha256_expected": sheet.get("csv_sha256"),
                "csv_sha256_actual": actual_hash,
                "csv_sha256_ok": csv_ok,
                "numeric_cells_filename": numeric_cells_name or None,
                "numeric_cells_exists": numeric_cells_exists,
                "numeric_cells_sha256_expected": numeric_cells_sha or None,
                "numeric_cells_sha256_actual": numeric_cells_actual_sha,
                "numeric_cells_sha256_ok": numeric_cells_ok,
                **detail,
            })
        file_reports.append({
            "source_filename": filename,
            "source_category": category or "UNCLASSIFIED",
            "xlsx_exists": original_exists,
            "xlsx_bytes": original.stat().st_size if original_exists else None,
            "xlsx_sha256_expected": source.get("source_sha256"),
            "xlsx_sha256_actual": original_hash,
            "xlsx_sha256_ok": original_ok,
            "sheet_count": len(source_sheets),
            "data_rows_candidate": source_data_rows,
        })

    missing_expected = sorted(set(EXPECTED_STEMS) - found)
    status = "INVENTORY_COMPLETED"
    if missing_expected or missing_originals or missing_csvs or hash_errors:
        status = "INVENTORY_COMPLETED_WITH_INTEGRITY_HOLDS"
    if not sheet_reports:
        status = "NO_CSV_SHEETS_FOUND"

    report = {
        "schema_version": "1.0",
        "dataset_id": "COES_SICOES_HISTORICAL_HYDROLOGY_RAW_EXPORTS",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "source_system": "COES SICOES - Consulta Histórico Hidrología",
        "status": status,
        "conversion_manifest": str(manifest_path),
        "source_file_count": len(file_reports),
        "sheet_count": len(sheet_reports),
        "xlsx_originals_verified": sum(bool(x["xlsx_sha256_ok"]) for x in file_reports),
        "csv_sheets_verified": sum(bool(x["csv_sha256_ok"]) for x in sheet_reports),
        "numeric_cell_sidecars_verified": sum(bool(x.get("numeric_cells_sha256_ok")) for x in sheet_reports),
        "caudal_candidate_data_rows": rows_by_category["caudal"],
        "volumen_candidate_data_rows": rows_by_category["volumen"],
        "missing_expected_files": missing_expected,
        "missing_original_files": missing_originals,
        "missing_csv_files": missing_csvs,
        "hash_errors": hash_errors,
        "files": file_reports,
        "sheets": sheet_reports,
        "interpretation_status": "RAW_INVENTORIED_SCHEMA_AND_MEASUREMENT_SEMANTICS_NOT_YET_VALIDATED",
        "gold_authorized": False,
        "training_authorized": False,
        "notes": [
            "Candidate row counts subtract one heuristically identified header row; inspect each sheet sample.",
            "Caudal and volumen remain separate datasets and measurement points must not be aggregated.",
            "No unit semantics, point identity, measurement type, or historical availability is inferred.",
        ],
    }
    write_reports(report, output_dir)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--project-root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.project_root.resolve()
    manifest_path = args.manifest if args.manifest.is_absolute() else root / args.manifest
    output_dir = args.output_dir if args.output_dir.is_absolute() else root / args.output_dir
    report = inventory(manifest_path, output_dir, root)
    summary_keys = (
        "status", "source_file_count", "sheet_count", "xlsx_originals_verified",
        "csv_sheets_verified", "caudal_candidate_data_rows", "volumen_candidate_data_rows",
        "missing_expected_files", "missing_original_files", "missing_csv_files", "hash_errors",
    )
    summary = {key: report.get(key) for key in summary_keys}
    summary["report"] = str(output_dir / "coes_hydrology_raw_inventory.json")
    summary["training_authorized"] = False
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["status"] in {"INVENTORY_COMPLETED", "CONVERSION_MANIFEST_NOT_FOUND"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
