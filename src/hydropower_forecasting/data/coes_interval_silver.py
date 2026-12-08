"""Build one auditable long-format 15-minute Silver table from COES wide exports.

The builder preserves source-native values, explicitly flags quality conditions and
never deletes zeros, imputes missing values, assigns plant identities, or derives MWh.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from hydropower_forecasting.data.coes_wide_exports import (
    _dialect_and_header,
    _timestamp,
    sha256_file,
)


QUALITY_FLAGS = {
    "MISSING",
    "NON_NUMERIC",
    "NON_FINITE",
    "NEGATIVE_REVIEW",
    "EXACT_ZERO",
    "POSITIVE",
}


def _normalise_label(value: str) -> str:
    return " ".join(str(value).strip().casefold().split())


def _series_id(normalised_label: str, duplicate_occurrence: int) -> str:
    identity = f"{normalised_label}\0{duplicate_occurrence}".encode("utf-8")
    return "s_" + hashlib.sha256(identity).hexdigest()[:16]


def _iso(value: pd.Timestamp) -> str:
    return value.isoformat(sep=" ")


def _parse_source_number(value: str, decimal_separator: str) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if decimal_separator == ",":
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    return float(raw)


def _new_daily_counts() -> dict[str, int]:
    return {
        "interval_rows_present": 0,
        "duplicate_interval_timestamps": 0,
        "nonstandard_cadence_intervals": 0,
        "valid_numeric_intervals": 0,
        "missing_intervals": 0,
        "non_numeric_intervals": 0,
        "non_finite_intervals": 0,
        "zero_intervals": 0,
        "positive_intervals": 0,
        "negative_intervals": 0,
        "zero_run_flagged_intervals": 0,
        "zero_run_threshold_events": 0,
    }


def build_coes_interval_silver(
    files: Iterable[str | Path],
    output_dir: str | Path,
    *,
    timestamp_column: str = "fechahora",
    interval_minutes: int = 15,
    diagnostic_shift_minutes: int = 15,
    zero_run_review_intervals: int = 4,
    daily_zero_ratio_review_threshold: float = 0.25,
    decimal_separator: str = ".",
) -> dict[str, Any]:
    """Stream five-or-fewer COES partitions into one gzip CSV plus quality audits.

    Exact normalized header matches (and duplicate-column occurrence) create only
    candidate series keys. They are not approved company/plant/unit identities.
    """
    paths = [Path(item).expanduser().resolve() for item in files]
    if not paths:
        raise ValueError("At least one COES wide CSV input is required.")
    if interval_minutes <= 0 or diagnostic_shift_minutes < 0:
        raise ValueError("Interval and diagnostic shift must be non-negative; interval > 0.")
    if zero_run_review_intervals < 1:
        raise ValueError("zero_run_review_intervals must be >= 1.")
    if not 0 <= daily_zero_ratio_review_threshold <= 1:
        raise ValueError("daily_zero_ratio_review_threshold must be between 0 and 1.")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    file_specs: list[dict[str, Any]] = []
    series_meta: dict[str, dict[str, Any]] = {}
    all_series_ids: set[str] = set()

    # Build a stable candidate catalogue without collapsing duplicate header columns.
    for source in paths:
        if not source.is_file():
            raise FileNotFoundError(source)
        delimiter, header = _dialect_and_header(source)
        if not header or header[0].casefold() != timestamp_column.casefold():
            raise ValueError(
                f"{source.name}: first column must be {timestamp_column!r}; found {header[:1]}"
            )
        occurrences: Counter[str] = Counter()
        column_specs = []
        for column_position, raw_label in enumerate(header[1:], start=2):
            label = raw_label.strip()
            normalised = _normalise_label(label) or f"__unnamed_column_{column_position}"
            occurrences[normalised] += 1
            occurrence = occurrences[normalised]
            series_id = _series_id(normalised, occurrence)
            all_series_ids.add(series_id)
            meta = series_meta.setdefault(series_id, {
                "source_series_id": series_id,
                "source_series_label_candidate": label,
                "normalised_header_candidate": normalised,
                "duplicate_label_occurrence": occurrence,
                "source_column_mappings": [],
                "identity_status": "UNVERIFIED_EXACT_HEADER_CANDIDATE",
                "first_numeric_timestamp": None,
                "first_positive_timestamp": None,
                "last_numeric_timestamp": None,
                "numeric_count": 0,
                "missing_count": 0,
                "non_numeric_count": 0,
                "non_finite_count": 0,
                "zero_count": 0,
                "positive_count": 0,
                "negative_count": 0,
                "minimum_numeric_candidate": None,
                "maximum_numeric_candidate": None,
            })
            meta["source_column_mappings"].append({
                "source_file": source.name,
                "source_column_position": column_position,
                "source_header": label,
            })
            column_specs.append({
                "column_position": column_position,
                "source_series_id": series_id,
                "source_series_label": label,
                "duplicate_label_occurrence": occurrence,
            })
        file_specs.append({
            "path": source,
            "delimiter": delimiter,
            "header": header,
            "columns": column_specs,
            "sha256": sha256_file(source),
            "bytes": source.stat().st_size,
        })

    series_ids = sorted(all_series_ids)
    daily_counts: dict[tuple[str, str], dict[str, int]] = defaultdict(_new_daily_counts)
    daily_first_timestamp: dict[tuple[str, str], str] = {}
    daily_last_timestamp: dict[tuple[str, str], str] = {}
    daily_min_timestamp: dict[str, str] = {}
    daily_max_timestamp: dict[str, str] = {}
    zero_state: dict[str, dict[str, Any]] = {}
    series_previous_timestamp: dict[str, pd.Timestamp] = {}
    global_previous_timestamp: pd.Timestamp | None = None
    timestamp_row_count = 0
    duplicate_timestamp_count = 0
    cadence_error_count = 0
    long_record_count = 0
    quality_counts: Counter[str] = Counter()

    panel_path = output / "silver_coes_15min_panel.csv.gz"
    zero_runs_path = output / "silver_coes_zero_runs_ge_threshold.csv"

    def emit_zero_run(writer: csv.writer, series_id: str, state: dict[str, Any]) -> None:
        if state["length"] < zero_run_review_intervals:
            return
        run_start = state["start"]
        run_last = state["last"]
        writer.writerow([
            series_id,
            series_meta[series_id]["source_series_label_candidate"],
            _iso(run_start),
            _iso(run_last + pd.Timedelta(minutes=interval_minutes)),
            state["length"],
            state["length"] * interval_minutes,
            zero_run_review_intervals,
            "REVIEW_CANDIDATE_NOT_AUTOMATIC_EXCLUSION",
        ])

    with gzip.open(panel_path, "wt", encoding="utf-8", newline="") as panel_stream, \
            zero_runs_path.open("w", encoding="utf-8", newline="") as zero_stream:
        panel_writer = csv.writer(panel_stream)
        zero_writer = csv.writer(zero_stream)
        panel_writer.writerow([
            "interval_end_timestamp_source",
            "interval_start_timestamp_candidate",
            "operating_date_candidate",
            "source_series_id",
            "source_series_label_candidate",
            "duplicate_label_occurrence",
            "source_file",
            "source_column_position",
            "source_value_raw",
            "value_numeric_candidate",
            "quality_flag",
            "zero_run_length_intervals",
            "zero_run_ge_review_threshold",
            "timestamp_sequence_flag",
            "timezone_status",
            "unit_status",
            "interval_statistic_status",
            "identity_status",
        ])
        zero_writer.writerow([
            "source_series_id",
            "source_series_label_candidate",
            "run_start_candidate",
            "run_end_exclusive_candidate",
            "zero_interval_count",
            "duration_minutes",
            "review_threshold_intervals",
            "decision",
        ])

        for file_spec in file_specs:
            source = file_spec["path"]
            current_ids = {item["source_series_id"] for item in file_spec["columns"]}
            # A column absent from this partition breaks its previous zero sequence.
            for series_id in list(zero_state):
                if series_id not in current_ids:
                    emit_zero_run(zero_writer, series_id, zero_state.pop(series_id))
            for series_id in list(series_previous_timestamp):
                if series_id not in current_ids:
                    series_previous_timestamp.pop(series_id, None)

            with source.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, delimiter=file_spec["delimiter"])
                next(reader, None)
                for line_number, row in enumerate(reader, start=2):
                    if not row or all(not str(cell).strip() for cell in row):
                        continue
                    if len(row) != len(file_spec["header"]):
                        raise ValueError(
                            f"{source.name}:{line_number}: {len(row)} fields; "
                            f"expected {len(file_spec['header'])}"
                        )
                    try:
                        stamp = _timestamp(row[0])
                    except ValueError as exc:
                        raise ValueError(f"{source.name}:{line_number}: {exc}") from exc

                    if global_previous_timestamp is None:
                        timestamp_flag = "FIRST_TIMESTAMP"
                    else:
                        delta = stamp - global_previous_timestamp
                        if delta == pd.Timedelta(0):
                            duplicate_timestamp_count += 1
                            timestamp_flag = "DUPLICATE_TIMESTAMP_RETAINED"
                        elif delta == pd.Timedelta(minutes=interval_minutes):
                            timestamp_flag = "EXPECTED_CADENCE"
                        else:
                            cadence_error_count += 1
                            timestamp_flag = "GAP_OR_NONSTANDARD_CADENCE"
                    global_previous_timestamp = stamp
                    timestamp_row_count += 1

                    interval_start = stamp - pd.Timedelta(minutes=diagnostic_shift_minutes)
                    operating_date = interval_start.date().isoformat()
                    interval_end_text = _iso(stamp)
                    interval_start_text = _iso(interval_start)

                    for spec in file_spec["columns"]:
                        series_id = spec["source_series_id"]
                        raw_value = str(row[spec["column_position"] - 1]).strip()
                        try:
                            number = _parse_source_number(raw_value, decimal_separator)
                            parse_failed = False
                        except ValueError:
                            number = None
                            parse_failed = True
                        key = (series_id, operating_date)
                        counts = daily_counts[key]
                        previous_series_timestamp = series_previous_timestamp.get(series_id)
                        if previous_series_timestamp is not None:
                            series_delta = stamp - previous_series_timestamp
                            if series_delta == pd.Timedelta(0):
                                counts["duplicate_interval_timestamps"] += 1
                            elif series_delta != pd.Timedelta(minutes=interval_minutes):
                                counts["nonstandard_cadence_intervals"] += 1
                        series_previous_timestamp[series_id] = stamp
                        if raw_value == "":
                            quality = "MISSING"
                            value_text = ""
                            series_meta[series_id]["missing_count"] += 1
                        elif parse_failed:
                            quality = "NON_NUMERIC"
                            value_text = ""
                            series_meta[series_id]["non_numeric_count"] += 1
                        elif number is None:
                            quality = "MISSING"
                            value_text = ""
                            series_meta[series_id]["missing_count"] += 1
                        elif not math.isfinite(number):
                            quality = "NON_FINITE" if raw_value else "MISSING"
                            value_text = ""
                            if quality == "NON_FINITE":
                                series_meta[series_id]["non_finite_count"] += 1
                            else:
                                series_meta[series_id]["missing_count"] += 1
                        else:
                            value_text = format(float(number), ".15g")
                            series_meta[series_id]["numeric_count"] += 1
                            meta = series_meta[series_id]
                            if meta["first_numeric_timestamp"] is None:
                                meta["first_numeric_timestamp"] = interval_end_text
                            meta["last_numeric_timestamp"] = interval_end_text
                            meta["minimum_numeric_candidate"] = (
                                number if meta["minimum_numeric_candidate"] is None
                                else min(meta["minimum_numeric_candidate"], number)
                            )
                            meta["maximum_numeric_candidate"] = (
                                number if meta["maximum_numeric_candidate"] is None
                                else max(meta["maximum_numeric_candidate"], number)
                            )
                            if number == 0:
                                quality = "EXACT_ZERO"
                                meta["zero_count"] += 1
                            elif number < 0:
                                quality = "NEGATIVE_REVIEW"
                                meta["negative_count"] += 1
                            else:
                                quality = "POSITIVE"
                                meta["positive_count"] += 1
                                if meta["first_positive_timestamp"] is None:
                                    meta["first_positive_timestamp"] = interval_end_text
                        if quality == "NON_NUMERIC":
                            series_meta[series_id]["non_numeric_count"] += 1
                        quality_counts[quality] += 1

                        state = zero_state.get(series_id)
                        run_length = 0
                        run_flag = False
                        if quality == "EXACT_ZERO":
                            if state and stamp - state["last"] == pd.Timedelta(minutes=interval_minutes):
                                state["length"] += 1
                                state["last"] = stamp
                            else:
                                if state:
                                    emit_zero_run(zero_writer, series_id, state)
                                state = {"start": stamp, "last": stamp, "length": 1}
                                zero_state[series_id] = state
                            run_length = state["length"]
                            run_flag = run_length >= zero_run_review_intervals
                        else:
                            if state:
                                emit_zero_run(zero_writer, series_id, state)
                                zero_state.pop(series_id, None)

                        counts["interval_rows_present"] += 1
                        daily_first_timestamp.setdefault(key, interval_end_text)
                        daily_last_timestamp[key] = interval_end_text
                        if quality == "MISSING":
                            counts["missing_intervals"] += 1
                        elif quality == "NON_NUMERIC":
                            counts["non_numeric_intervals"] += 1
                        elif quality == "NON_FINITE":
                            counts["non_finite_intervals"] += 1
                        else:
                            counts["valid_numeric_intervals"] += 1
                            if quality == "EXACT_ZERO":
                                counts["zero_intervals"] += 1
                                if run_flag:
                                    counts["zero_run_flagged_intervals"] += 1
                                if run_length == zero_run_review_intervals:
                                    counts["zero_run_threshold_events"] += 1
                            elif quality == "POSITIVE":
                                counts["positive_intervals"] += 1
                            elif quality == "NEGATIVE_REVIEW":
                                counts["negative_intervals"] += 1

                        meta = series_meta[series_id]
                        panel_writer.writerow([
                            row[0],
                            interval_start_text,
                            operating_date,
                            series_id,
                            spec["source_series_label"],
                            spec["duplicate_label_occurrence"],
                            source.name,
                            spec["column_position"],
                            raw_value,
                            value_text,
                            quality,
                            run_length,
                            run_flag,
                            timestamp_flag,
                            "CANDIDATE_NOT_VERIFIED",
                            "UNVERIFIED",
                            "UNVERIFIED",
                            meta["identity_status"],
                        ])
                        long_record_count += 1

        for series_id, state in zero_state.items():
            emit_zero_run(zero_writer, series_id, state)

    # Include missing calendar dates between each series' first and last source date.
    daily_rows = []
    for series_id, meta in series_meta.items():
        start = daily_min_timestamp.get(series_id)
        end = daily_max_timestamp.get(series_id)
        dates = sorted(day for sid, day in daily_counts if sid == series_id)
        if dates:
            date_range = pd.date_range(dates[0], dates[-1], freq="D")
            for day_stamp in date_range:
                day = day_stamp.date().isoformat()
                counts = daily_counts.get((series_id, day), _new_daily_counts())
                valid = counts["valid_numeric_intervals"]
                zeros = counts["zero_intervals"]
                ratio = zeros / valid if valid else None
                numeric_complete = (
                    counts["interval_rows_present"] == 96
                    and counts["duplicate_interval_timestamps"] == 0
                    and counts["nonstandard_cadence_intervals"] == 0
                    and valid == 96
                )
                first_positive = meta["first_positive_timestamp"]
                first_positive_date = (
                    pd.Timestamp(first_positive).date().isoformat() if first_positive else None
                )
                daily_rows.append({
                    "source_series_id": series_id,
                    "source_series_label_candidate": meta["source_series_label_candidate"],
                    "operating_date_candidate": day,
                    **counts,
                    "valid_interval_coverage_ratio": valid / 96.0,
                    "exact_zero_ratio_of_valid_intervals": ratio,
                    "complete_96_unique_regular_valid_intervals": numeric_complete,
                    "complete_zero_day": numeric_complete and zeros == 96,
                    "zero_share_review_flag": (
                        numeric_complete and ratio is not None
                        and ratio >= daily_zero_ratio_review_threshold
                    ),
                    "zero_run_review_flag": counts["zero_run_threshold_events"] > 0,
                    "first_positive_timestamp_candidate": first_positive,
                    "first_positive_date_candidate": first_positive_date,
                    "pre_first_positive_candidate": (
                        first_positive_date is not None and day < first_positive_date
                    ),
                    "operating_start_status": "PROXY_ONLY_NOT_OFFICIAL",
                    "daily_energy_mwh": None,
                    "daily_energy_status": "NOT_DERIVED_UNIT_AND_STATISTIC_UNVERIFIED",
                })
    daily_frame = pd.DataFrame(daily_rows)
    daily_path = output / "silver_coes_daily_quality.csv"
    daily_frame.to_csv(daily_path, index=False)

    catalog_rows = []
    for series_id, meta in sorted(series_meta.items()):
        first_positive = meta["first_positive_timestamp"]
        catalog_rows.append({
            **meta,
            "source_column_mappings": json.dumps(
                meta["source_column_mappings"], ensure_ascii=False, sort_keys=True
            ),
            "first_positive_date_candidate": (
                pd.Timestamp(first_positive).date().isoformat() if first_positive else None
            ),
            "operating_start_status": "PROXY_ONLY_NOT_OFFICIAL",
            "unit_status": "UNVERIFIED",
            "interval_statistic_status": "UNVERIFIED",
            "measurement_boundary_status": "UNVERIFIED",
            "training_authorized": False,
        })
    catalog_path = output / "silver_coes_series_catalog.csv"
    pd.DataFrame(catalog_rows).to_csv(catalog_path, index=False)

    zero_runs_count = 0
    with zero_runs_path.open("r", encoding="utf-8", newline="") as stream:
        zero_runs_count = max(0, sum(1 for _ in csv.reader(stream)) - 1)

    output_files = [panel_path, daily_path, catalog_path, zero_runs_path]
    manifest = {
        "dataset_id": "COES_PORTAL_WIDE_SILVER_15MIN",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "input_files": [
            {
                "path": str(spec["path"]),
                "file": spec["path"].name,
                "bytes": spec["bytes"],
                "sha256": spec["sha256"],
                "source_series_columns": len(spec["columns"]),
            }
            for spec in file_specs
        ],
        "input_file_count": len(file_specs),
        "timestamp_rows": timestamp_row_count,
        "long_records": long_record_count,
        "candidate_series_count": len(series_meta),
        "duplicate_timestamp_count": duplicate_timestamp_count,
        "cadence_error_count": cadence_error_count,
        "quality_flag_counts": dict(sorted(quality_counts.items())),
        "zero_run_review_threshold_intervals": zero_run_review_intervals,
        "zero_run_review_threshold_minutes": zero_run_review_intervals * interval_minutes,
        "daily_zero_ratio_review_threshold": daily_zero_ratio_review_threshold,
        "timestamp_semantics": "INTERVAL_END_CANDIDATE_NOT_VERIFIED",
        "interval_start_semantics": "TIMESTAMP_MINUS_INTERVAL_CANDIDATE",
        "timezone": "America/Lima_CANDIDATE_NOT_VERIFIED",
        "daily_date_assignment": f"date(timestamp - {diagnostic_shift_minutes} minutes)",
        "series_identity": "NORMALISED_EXACT_HEADER_PLUS_DUPLICATE_OCCURRENCE_CANDIDATE_ONLY",
        "unit": "UNVERIFIED",
        "interval_statistic": "UNVERIFIED",
        "measurement_boundary": "UNVERIFIED",
        "zero_handling": "PRESERVED_AND_FLAGGED_NOT_DELETED",
        "negative_handling": "PRESERVED_AND_FLAGGED_FOR_REVIEW",
        "missing_handling": "PRESERVED_AS_MISSING_NOT_ZERO",
        "first_positive_start": "PROXY_ONLY_NOT_OFFICIAL_OPERATION_START",
        "daily_energy_derived": False,
        "daily_energy_target": "NOT_DERIVED_PENDING_UNIT_AND_STATISTIC_VERIFICATION",
        "training_authorized": False,
        "outputs": [
            {
                "path": item.name,
                "bytes": item.stat().st_size,
                "sha256": sha256_file(item),
            }
            for item in output_files
        ],
        "output_paths": {
            "interval_panel": panel_path.name,
            "daily_quality": daily_path.name,
            "series_catalog": catalog_path.name,
            "zero_runs": zero_runs_path.name,
        },
        "zero_runs_at_or_above_threshold": zero_runs_count,
        "limitations": [
            "Exact header matches only create candidate series identities; plant/unit mapping is not approved.",
            "A first positive interval is not an official commissioning or commercial-operation date.",
            "Exact zero values may represent valid zero generation; no zero is deleted.",
            "The 4-interval and 25%-of-day thresholds are review flags, not physical invalidity criteria.",
            "MWh/day is not calculated until MW units, interval-average statistic, interval boundary and measurement identity are verified.",
        ],
    }
    manifest_path = output / "silver_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return manifest
