"""Bronze audit for COES wide timestamp-indexed exports.

This source contract is intentionally separate from the SICOES HTML and waMediciones
contracts. It preserves duplicate header positions and never assigns physical unit IDs.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Iterable

import pandas as pd


class COESWideExportError(ValueError):
    """Raised when a wide COES export violates its declared structural contract."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dialect_and_header(path: Path) -> tuple[str, list[str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            sample = stream.read(32768)
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = ","
            stream.seek(0)
            header = next(csv.reader(stream, delimiter=delimiter))
    except (OSError, UnicodeError, StopIteration, csv.Error) as exc:
        raise COESWideExportError(f"{path.name}: cannot read UTF-8 CSV header: {exc}") from exc
    header = [str(value).strip() for value in header]
    if not header or not header[0]:
        raise COESWideExportError(f"{path.name}: empty header")
    return delimiter, header


def _number(value: str, decimal_separator: str = ".") -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    if decimal_separator == ",":
        value = value.replace(".", "").replace(",", ".")
    else:
        value = value.replace(",", "")
    try:
        number = float(value)
    except ValueError:
        return float("nan")
    return number


def _timestamp(value: str) -> pd.Timestamp:
    parsed = pd.to_datetime(value, dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        raise COESWideExportError(f"Invalid timestamp: {value!r}")
    return pd.Timestamp(parsed)


def _column_id(path: Path, position: int, label: str) -> str:
    raw = f"{path.name}\0{position}\0{label}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


def audit_coes_wide_exports(
    files: Iterable[str | Path],
    *,
    timestamp_column: str = "fechahora",
    expected_interval_minutes: int = 15,
    expected_intervals_per_day: int = 96,
    decimal_separator: str = ".",
) -> tuple[dict, pd.DataFrame]:
    """Stream all files independently and return a Bronze report and positional catalog."""
    paths = [Path(item).expanduser().resolve() for item in files]
    if not paths:
        raise COESWideExportError("At least one COES wide CSV is required.")
    reports: list[dict] = []
    catalog: list[dict] = []
    previous_last: pd.Timestamp | None = None
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)
        delimiter, header = _dialect_and_header(path)
        if header[0].casefold() != timestamp_column.casefold():
            raise COESWideExportError(
                f"{path.name}: first column is {header[0]!r}, expected {timestamp_column!r}"
            )
        positions = list(range(1, len(header)))
        duplicate_counts = Counter(header[1:])
        per_column = {
            position: Counter(missing=0, non_numeric=0, zero=0, negative=0, positive=0)
            for position in positions
        }
        first: pd.Timestamp | None = None
        last: pd.Timestamp | None = None
        previous: pd.Timestamp | None = None
        duplicate_timestamps = 0
        cadence_errors = 0
        row_count = 0
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter)
            next(reader, None)
            for line_number, row in enumerate(reader, start=2):
                if not row or all(not cell.strip() for cell in row):
                    continue
                if len(row) != len(header):
                    raise COESWideExportError(
                        f"{path.name}:{line_number}: {len(row)} fields; expected {len(header)}"
                    )
                stamp = _timestamp(row[0])
                if first is None:
                    first = stamp
                if previous is not None:
                    delta = (stamp - previous).total_seconds() / 60
                    if delta == 0:
                        duplicate_timestamps += 1
                    elif delta != expected_interval_minutes:
                        cadence_errors += 1
                if previous_last is not None and row_count == 0:
                    if stamp - previous_last != pd.Timedelta(minutes=expected_interval_minutes):
                        pass
                previous = stamp
                last = stamp
                row_count += 1
                for position in positions:
                    value = _number(row[position], decimal_separator)
                    counts = per_column[position]
                    if value is None:
                        counts["missing"] += 1
                    elif not math.isfinite(value):
                        counts["non_numeric"] += 1
                    elif value == 0:
                        counts["zero"] += 1
                    elif value < 0:
                        counts["negative"] += 1
                    else:
                        counts["positive"] += 1
        if row_count == 0 or first is None or last is None:
            raise COESWideExportError(f"{path.name}: no timestamped observations")
        file_gap_minutes = (
            None if previous_last is None
            else (first - previous_last).total_seconds() / 60
        )
        overlap = file_gap_minutes is not None and file_gap_minutes <= 0
        contiguous_with_previous = (
            True if file_gap_minutes is None
            else file_gap_minutes == expected_interval_minutes
        )
        previous_last = last
        duplicate_headers = [
            {"label": label, "count": count}
            for label, count in duplicate_counts.items() if count > 1
        ]
        for position in positions:
            label = header[position]
            counts = per_column[position]
            total = sum(counts.values())
            catalog.append({
                "source_file": path.name,
                "source_column_position": position + 1,
                "source_series_id": _column_id(path, position + 1, label),
                "source_series_label": label,
                "duplicate_label_in_file": duplicate_counts[label] > 1,
                "n_rows": row_count,
                "valid_numeric_count": row_count - counts["missing"] - counts["non_numeric"],
                "missing_count": counts["missing"],
                "non_numeric_count": counts["non_numeric"],
                "zero_count": counts["zero"],
                "negative_count": counts["negative"],
                "positive_count": counts["positive"],
                "missing_ratio": counts["missing"] / row_count,
            })
        reports.append({
            "source_file": path.name,
            "source_path": path.name,
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "encoding": "utf-8-sig",
            "delimiter": delimiter,
            "decimal_separator": decimal_separator,
            "rows": row_count,
            "columns": len(header),
            "measurement_columns": len(header) - 1,
            "timestamp_column": header[0],
            "first_timestamp": first.isoformat(),
            "last_timestamp": last.isoformat(),
            "duplicate_timestamp_count": duplicate_timestamps,
            "cadence_error_count": cadence_errors,
            "duplicate_headers": duplicate_headers,
            "overlaps_previous_file": overlap,
            "gap_from_previous_file_minutes": file_gap_minutes,
            "contiguous_with_previous_file": contiguous_with_previous,
            "measurement_missing_count": sum(x["missing"] for x in per_column.values()),
            "measurement_non_numeric_count": sum(x["non_numeric"] for x in per_column.values()),
            "measurement_zero_count": sum(x["zero"] for x in per_column.values()),
            "measurement_negative_count": sum(x["negative"] for x in per_column.values()),
            "measurement_positive_count": sum(x["positive"] for x in per_column.values()),
            "physical_semantics": "UNVERIFIED_SOURCE_NATIVE_15MIN_VALUES",
            "unit": "UNVERIFIED",
            "interval_statistic": "UNVERIFIED",
        })
    catalog_frame = pd.DataFrame(catalog)
    summary = {
        "dataset_id": "COES_WIDE_TIMESTAMP_EXPORTS_BRONZE",
        "source_contract": "COES_WIDE_TIMESTAMPED_CSV",
        "files": reports,
        "file_count": len(reports),
        "rows_total": int(sum(item["rows"] for item in reports)),
        "measurement_columns_total": int(sum(item["measurement_columns"] for item in reports)),
        "measurement_cells_total": int(sum(item["rows"] * item["measurement_columns"] for item in reports)),
        "expected_interval_minutes": expected_interval_minutes,
        "expected_intervals_per_day": expected_intervals_per_day,
        "period_contiguity_pass": all(item["contiguous_with_previous_file"] for item in reports),
        "series_catalog_rows": len(catalog_frame),
        "distinct_labels_union": int(catalog_frame["source_series_label"].nunique()),
        "labels_common_to_all_files": int(sum(
            (catalog_frame.groupby("source_series_label")["source_file"].nunique()
             == len(reports)).tolist()
        )),
        "bronze_integrity": (
            "PASS" if all(
                item["duplicate_timestamp_count"] == 0
                and item["cadence_error_count"] == 0
                and item["measurement_non_numeric_count"] == 0
                and item["contiguous_with_previous_file"]
                for item in reports
            ) else "HOLD"
        ),
        "identity_status": "UNRESOLVED_LABELS_ARE_NOT_UNIT_IDS",
        "target_status": "NO_OFFICIAL_DAILY_ENERGY_TARGET_IN_WIDE_EXPORTS",
        "gold_authorized": False,
        "training_authorized": False,
    }
    return summary, catalog_frame


def write_bronze_outputs(report: dict, catalog: pd.DataFrame, output_dir: str | Path) -> tuple[Path, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "bronze_manifest.json"
    catalog_path = output / "bronze_series_catalog.csv"
    catalog.to_csv(catalog_path, index=False)
    report["outputs"] = [{
        "path": catalog_path.name,
        "bytes": catalog_path.stat().st_size,
        "sha256": sha256_file(catalog_path),
    }]
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest_path, catalog_path
