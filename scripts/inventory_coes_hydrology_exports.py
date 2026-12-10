"""Inventory COES SICOES historical hydrology Excel-to-CSV exports.

This command is deliberately an inspection/inventory step: it verifies source
and conversion hashes, enumerates sheets and rows, identifies candidate header
and date columns, and writes machine-readable reports. It does NOT normalize,
aggregate, infer units, or promote data to Silver/Gold.
"""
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
DEFAULT_CONVERSION_MANIFEST = ROOT / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
DEFAULT_OUTPUT_DIR = ROOT / "data/interim/coes/hydrology_raw_inventory"
EXPECTED_STEMS = {
    "2018-2021_Caudal": "caudal",
    "2022-2026_Caudal": "caudal",
    "2019-2020_Volumen": "volumen",
    "2021-2023_Volumen": "volumen",
    "2024-2026_Volumen": "volumen",
}
DATE_HEADER_TOKENS = ("fecha", "date", "dia", "day", "timestamp", "time", "periodo", "period")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _as_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _resolve_manifest_path(value: str | Path, root: Path, fallback: Path) -> Path:
    candidate = Path(value).expanduser() if value else fallback
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        return candidate.resolve()
    # Converter manifest paths can be absolute Windows paths. If this report is
    # inspected on another machine, fall back to the canonical relative path.
    portable = fallback if fallback.is_absolute() else root / fallback
    return portable.resolve()


def _read_csv_sample(path: Path, sample_limit: int = 25) -> tuple[int, int, list[list[str]]]:
    row_count = 0
    max_columns = 0
    sample: list[list[str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        for row in reader:
            row_count += 1
            max_columns = max(max_columns, len(row))
            if len(sample) < sample_limit:
                sample.append([_as_text(value) for value in row])
    return row_count, max_columns, sample


def _header_candidate(sample: list[list[str]]) -> dict[str, Any] | None:
    """Select a plausible header row for reporting only; never enforce it."""
    best: tuple[float, int, list[str]] | None = None
    for index, row in enumerate(sample[:20]):
        nonempty = [cell for cell in row if cell]
        if len(nonempty) < 2:
            continue
        folded = [cell.casefold() for cell in nonempty]
        unique_ratio = len(set(folded)) / len(folded)
        text_ratio = sum(bool(re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", cell)) for cell in nonempty) / len(nonempty)
        numeric_only_ratio = sum(bool(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", cell)) for cell in nonempty) / len(nonempty)
        score = 0.45 * unique_ratio + 0.45 * text_ratio - 0.35 * numeric_only_ratio
        if len(nonempty) >= 3:
            score += 0.1
        if best is None or score > best[0]:
            best = (score, index, row)
    if best is None:
        return None
    score, index, row = best
    labels = [cell.strip() for cell in row]
    date_columns = [
        position for position, label in enumerate(labels)
        if label and any(token in label.casefold() for token in DATE_HEADER_TOKENS)
    ]
    return {
        "sample_row_index_zero_based": index,
        "candidate_column_labels": labels,
        "candidate_date_column_indexes_zero_based": date_columns,
        "heuristic_score": round(score, 4),
        "warning": "Header detection is heuristic only; confirm against the original COES report before parsing.",
    }


def inventory(conversion_manifest_path: Path, output_dir: Path, root: Path = ROOT) -> dict[str, Any]:
    if not conversion_manifest_path.is_file():
        report = {
            "schema_version": "1.0",
            "dataset_id": "COES_SICOES_HISTORICAL_HYDROLOGY_RAW_EXPORTS",
            "created_at_utc": datetime.now(UTC).isoformat(),
            "status": "CONVERSION_MANIFEST_NOT_FOUND",
            "conversion_manifest": str(conversion_manifest_path),
            "files": [],
            "sheets": [],
            "missing_expected_files": sorted(EXPECTED_STEMS),
            "training_authorized": False,
        }
        _write_reports(report, output_dir)
        return report

    manifest = json.loads(conversion_manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError("Conversion manifest must contain a top-level 'files' array.")

    found_stems: set[str] = set()
    source_records: list[dict[str, Any]] = []
    sheet_records: list[dict[str, Any]] = []
    hash_errors: list[dict[str, str]] = []
    missing_csvs: list[str] = []
    missing_originals: list[str] = []
    category_counts = {"caudal": 0, "volumen": 0}


    for source_record in manifest["files"]:
        source_name = str(source_record.get("source_filename") or "")
        stem = Path(source_name).stem
        category = EXPECTED_STEMS.get(stem)
        found_stems not in file: