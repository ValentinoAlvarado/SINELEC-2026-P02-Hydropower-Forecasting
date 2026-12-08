"""Build one auditable, wide 15-minute Silver table from COES CSV partitions.

RAW bytes remain untouched. Values are parsed to numeric candidates, but zeros and
negatives are preserved; missing data is never imputed and MWh is never derived.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from hydropower_forecasting.data.coes_wide_exports import (
    _dialect_and_header,
    _timestamp,
    sha256_file,
)


DAILY_COUNTERS = (
    "interval_rows_present",
    "duplicate_interval_timestamps",
    "nonstandard_cadence_intervals",
    "valid_numeric_intervals",
    "missing_intervals",
    "non_numeric_intervals",
    "non_finite_intervals",
    "zero_intervals",
    "positive_intervals",
    "negative_intervals",
    "zero_run_flagged_intervals",
    "zero_run_threshold_events",
    "intervals_before_first_positive_candidate",
)
COUNTER_INDEX = {name: index for index, name in enumerate(DAILY_COUNTERS)}


def _normalise_label(value: str) -> str:
    return " ".join(str(value).strip().casefold().split())


def _series_id(normalised_label: str, duplicate_occurrence: int) -> str:
    identity = f"{normalised_label}\0{duplicate_occurrence}".encode("utf-8")
    return "s_" + hashlib.sha256(identity).hexdigest()[:16]


def _iso(value: pd.Timestamp) -> str:
    return value.isoformat(sep=" ")


def _candidate_operating_date(
    timestamp: str | None, diagnostic_shift_minutes: int
) -> str | None:
    if timestamp is None:
        return None
    interval_start = pd.Timestamp(timestamp) - pd.Timedelta(
        minutes=diagnostic_shift_minutes
    )
    return interval_start.date().isoformat()


def _parse_source_number(value: str, decimal_separator: str) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if decimal_separator == ",":
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    return float(raw)


def _scan_file_date_bounds(
    path: Path,
    delimiter: str,
    timestamp_column: str,
    shift_minutes: int,
) -> tuple[date, date, int]:
    first_day: date | None = None
    last_day: date | None = None
    row_count = 0
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        header = [str(value).strip().lstrip("\\ufeff") for value in (next(reader, None) or [])]
        if not header or header[0].casefold() != timestamp_column.strip().casefold():
            raise ValueError(
                f"{path.name}: missing timestamp column {timestamp_column!r}; "
                f"found {header[:1]!r}"
            )
        for line_number, row in enumerate(reader, start=2):
            if not row or all(not str(cell).strip() for cell in row):
                continue
            if len(row) != len(header):
                raise ValueError(
                    f"{path.name}:{line_number}: {len(row)} fields; expected {len(header)}"
                )
            stamp = _timestamp(row[0])
            day = (stamp - pd.Timedelta(minutes=shift_minutes)).date()
            first_day = day if first_day is None else min(first_day, day)
            last_day = day if last_day is None else max(last_day, day)
            row_count += 1
    if first_day is None or last_day is None:
        raise ValueError(f"{path.name}: no timestamped observations")
    return first_day, last_day, row_count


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
    """Append all partition rows into one wide table and produce compact QC audits."""
    paths = [Path(item).expanduser().resolve() for item in files]
    if not paths:
        raise ValueError("At least one COES wide CSV input is required.")
    if interval_minutes <= 0 or diagnostic_shift_minutes < 0:
        raise ValueError("Interval must be > 0 and diagnostic shift must be >= 0.")
    if zero_run_review_intervals < 1:
        raise ValueError("zero_run_review_intervals must be >= 1.")
    if not 0 <= daily_zero_ratio_review_threshold <= 1:
        raise ValueError("daily_zero_ratio_review_threshold must be between 0 and 1.")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    file_specs: list[dict[str, Any]] = []
    series_meta: dict[str, dict[str, Any]] = {}
    all_series_ids: set[str] = set()

    # Build candidate identities while preserving every physical source column.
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

        first_day, last_day, source_rows = _scan_file_date_bounds(
            source, delimiter, timestamp_column, diagnostic_shift_minutes
        )
        file_specs.append({
            "path": source,
            "delimiter": delimiter,
            "header": header,
            "columns": column_specs,
            "sha256": sha256_file(source),
            "bytes": source.stat().st_size,
            "first_operating_date": first_day,
            "last_operating_date": last_day,
            "timestamp_rows_scanned": source_rows,
        })

    series_ids = sorted(all_series_ids)
    if not series_ids:
        raise ValueError("No measurement columns were found in the COES exports.")
    series_index = {series_id: position for position, series_id in enumerate(series_ids)}

    # A compact numeric matrix avoids hundreds of thousands of Python dictionaries.
    global_first_day = min(spec["first_operating_date"] for spec in file_specs)
    global_last_day = max(spec["last_operating_date"] for spec in file_specs)
    total_days = (global_last_day - global_first_day).days + 1
    daily_counts = np.zeros(
        (len(series_ids), total_days, len(DAILY_COUNTERS)), dtype=np.int32
    )
    series_day_bounds: dict[str, tuple[date, date]] = {}
    for spec in file_specs:
        for column in spec["columns"]:
            series_id = column["source_series_id"]
            current = series_day_bounds.get(series_id)
            if current is None:
                series_day_bounds[series_id] = (
                    spec["first_operating_date"], spec["last_operating_date"]
                )
            else:
                series_day_bounds[series_id] = (
                    min(current[0], spec["first_operating_date"]),
                    max(current[1], spec["last_operating_date"]),
                )

    zero_state: dict[str, dict[str, Any]] = {}
    series_previous_timestamp: dict[str, pd.Timestamp] = {}
    global_previous_timestamp: pd.Timestamp | None = None
    timestamp_row_count = 0
    duplicate_timestamp_count = 0
    cadence_error_count = 0
    issue_record_count = 0
    quality_counts: Counter[str] = Counter()

    panel_path = output / "silver_coes_15min_panel.csv.gz"
    issues_path = output / "silver_coes_cell_issues.csv.gz"
    zero_runs_path = output / "silver_coes_zero_runs_ge_threshold.csv"
    daily_path = output / "silver_coes_daily_quality.csv"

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
            gzip.open(issues_path, "wt", encoding="utf-8", newline="") as issue_stream, \
            zero_runs_path.open("w", encoding="utf-8", newline="") as zero_stream:
        panel_writer = csv.writer(panel_stream)
        issue_writer = csv.writer(issue_stream)
        zero_writer = csv.writer(zero_stream)
        panel_writer.writerow([
            "interval_end_timestamp_source",
            "interval_start_timestamp_candidate",
            "operating_date_candidate",
            "source_file",
            "timestamp_sequence_flag",
            *series_ids,
        ])
        issue_writer.writerow([
            "interval_end_timestamp_source",
            "operating_date_candidate",
            "source_file",
            "source_series_id",
            "source_series_label_candidate",
            "source_column_position",
            "source_value_raw",
            "quality_flag",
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
                    day_index = (interval_start.date() - global_first_day).days
                    panel_values = [""] * len(series_ids)

                    for spec in file_spec["columns"]:
                        series_id = spec["source_series_id"]
                        series_pos = series_index[series_id]
                        counts = daily_counts[series_pos, day_index, :]
                        raw_value = str(row[spec["column_position"] - 1]).strip()
                        try:
                            number = _parse_source_number(raw_value, decimal_separator)
                            parse_failed = False
                        except ValueError:
                            number = None
                            parse_failed = True

                        previous_series_timestamp = series_previous_timestamp.get(series_id)
                        if previous_series_timestamp is not None:
                            series_delta = stamp - previous_series_timestamp
                            if series_delta == pd.Timedelta(0):
                                counts[COUNTER_INDEX["duplicate_interval_timestamps"]] += 1
                            elif series_delta != pd.Timedelta(minutes=interval_minutes):
                                counts[COUNTER_INDEX["nonstandard_cadence_intervals"]] += 1
                        series_previous_timestamp[series_id] = stamp

                        meta = series_meta[series_id]
                        had_positive_before_interval = meta["first_positive_timestamp"] is not None
                        if raw_value == "":
                            quality = "MISSING"
                            meta["missing_count"] += 1
                        elif parse_failed:
                            quality = "NON_NUMERIC"
                            meta["non_numeric_count"] += 1
                        elif number is None:
                            quality = "MISSING"
                            meta["missing_count"] += 1
                        elif not math.isfinite(number):
                            quality = "NON_FINITE"
                            meta["non_finite_count"] += 1
                        else:
                            quality = (
                                "EXACT_ZERO" if number == 0
                                else "NEGATIVE_REVIEW" if number < 0
                                else "POSITIVE"
                            )
                            panel_values[series_pos] = format(float(number), ".15g")
                            meta["numeric_count"] += 1
                            if meta["first_numeric_timestamp"] is None:
                                meta["first_numeric_timestamp"] = _iso(stamp)
                            meta["last_numeric_timestamp"] = _iso(stamp)
                            meta["minimum_numeric_candidate"] = (
                                number if meta["minimum_numeric_candidate"] is None
                                else min(meta["minimum_numeric_candidate"], number)
                            )
                            meta["maximum_numeric_candidate"] = (
                                number if meta["maximum_numeric_candidate"] is None
                                else max(meta["maximum_numeric_candidate"], number)
                            )
                            if quality == "EXACT_ZERO":
                                meta["zero_count"] += 1
                            elif quality == "NEGATIVE_REVIEW":
                                meta["negative_count"] += 1
                            else:
                                meta["positive_count"] += 1
                                if meta["first_positive_timestamp"] is None:
                                    meta["first_positive_timestamp"] = _iso(stamp)

                        quality_counts[quality] += 1
                        if not had_positive_before_interval and quality != "POSITIVE":
                            counts[COUNTER_INDEX["intervals_before_first_positive_candidate"]] += 1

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
                        elif state:
                            emit_zero_run(zero_writer, series_id, state)
                            zero_state.pop(series_id, None)

                        counts[COUNTER_INDEX["interval_rows_present"]] += 1
                        if quality == "MISSING":
                            counts[COUNTER_INDEX["missing_intervals"]] += 1
                        elif quality == "NON_NUMERIC":
                            counts[COUNTER_INDEX["non_numeric_intervals"]] += 1
                        elif quality == "NON_FINITE":
                            counts[COUNTER_INDEX["non_finite_intervals"]] += 1
                        else:
                            counts[COUNTER_INDEX["valid_numeric_intervals"]] += 1
                            if quality == "EXACT_ZERO":
                                counts[COUNTER_INDEX["zero_intervals"]] += 1
                                if run_flag:
                                    counts[COUNTER_INDEX["zero_run_flagged_intervals"]] += 1
                                if run_length == zero_run_review_intervals:
                                    counts[COUNTER_INDEX["zero_run_threshold_events"]] += 1
                            elif quality == "POSITIVE":
                                counts[COUNTER_INDEX["positive_intervals"]] += 1
                            else:
                                counts[COUNTER_INDEX["negative_intervals"]] += 1

                        if quality in {
                            "MISSING", "NON_NUMERIC", "NON_FINITE", "NEGATIVE_REVIEW"
                        }:
                            issue_writer.writerow([
                                row[0],
                                operating_date,
                                source.name,
                                series_id,
                                spec["source_series_label"],
                                spec["column_position"],
                                raw_value,
                                quality,
                            ])
                            issue_record_count += 1

                    panel_writer.writerow([
                        row[0],
                        _iso(interval_start),
                        operating_date,
                        source.name,
                        timestamp_flag,
                        *panel_values,
                    ])

        for series_id, state in zero_state.items():
            emit_zero_run(zero_writer, series_id, state)

    daily_fieldnames = [
        "source_series_id",
        "source_series_label_candidate",
        "operating_date_candidate",
        *DAILY_COUNTERS,
        "valid_interval_coverage_ratio",
        "exact_zero_ratio_of_valid_intervals",
        "complete_96_unique_regular_valid_intervals",
        "complete_zero_day",
        "zero_share_review_flag",
        "zero_run_review_flag",
        "first_positive_timestamp_candidate",
        "first_positive_date_candidate",
        "pre_first_positive_candidate",
        "operating_start_status",
        "daily_energy_mwh",
        "daily_energy_status",
    ]
    with daily_path.open("w", encoding="utf-8", newline="") as stream:
        daily_writer = csv.DictWriter(stream, fieldnames=daily_fieldnames)
        daily_writer.writeheader()
        for series_id in series_ids:
            series_pos = series_index[series_id]
            first_day, last_day = series_day_bounds[series_id]
            meta = series_meta[series_id]
            first_positive = meta["first_positive_timestamp"]
            first_positive_date = (
                _candidate_operating_date(first_positive, diagnostic_shift_minutes)
            )
            current_day = first_day
            while current_day <= last_day:
                day_index = (current_day - global_first_day).days
                counter_values = daily_counts[series_pos, day_index, :]
                counts = {
                    name: int(counter_values[index])
                    for index, name in enumerate(DAILY_COUNTERS)
                }
                valid = counts["valid_numeric_intervals"]
                zeros = counts["zero_intervals"]
                ratio = zeros / valid if valid else ""
                complete = (
                    counts["interval_rows_present"] == 96
                    and counts["duplicate_interval_timestamps"] == 0
                    and counts["nonstandard_cadence_intervals"] == 0
                    and valid == 96
                )
                day_text = current_day.isoformat()
                daily_writer.writerow({
                    "source_series_id": series_id,
                    "source_series_label_candidate": meta["source_series_label_candidate"],
                    "operating_date_candidate": day_text,
                    **counts,
                    "valid_interval_coverage_ratio": valid / 96.0,
                    "exact_zero_ratio_of_valid_intervals": ratio,
                    "complete_96_unique_regular_valid_intervals": complete,
                    "complete_zero_day": complete and zeros == 96,
                    "zero_share_review_flag": (
                        complete and ratio != ""
                        and ratio >= daily_zero_ratio_review_threshold
                    ),
                    "zero_run_review_flag": counts["zero_run_threshold_events"] > 0,
                    "first_positive_timestamp_candidate": first_positive or "",
                    "first_positive_date_candidate": first_positive_date or "",
                    "pre_first_positive_candidate": (
                        first_positive_date is not None
                        and counts["intervals_before_first_positive_candidate"] > 0
                        and day_text <= first_positive_date
                    ),
                    "operating_start_status": "PROXY_ONLY_NOT_OFFICIAL",
                    "daily_energy_mwh": "",
                    "daily_energy_status": "NOT_DERIVED_UNIT_AND_STATISTIC_UNVERIFIED",
                })
                current_day = date.fromordinal(current_day.toordinal() + 1)

    catalog_rows = []
    for series_id, meta in sorted(series_meta.items()):
        first_positive = meta["first_positive_timestamp"]
        first_positive_date = (
            _candidate_operating_date(first_positive, diagnostic_shift_minutes)
        )
        catalog_rows.append({
            **meta,
            "source_column_mappings": json.dumps(
                meta["source_column_mappings"], ensure_ascii=False, sort_keys=True
            ),
            "first_positive_date_candidate": first_positive_date,
            "candidate_operating_start_date": first_positive_date,
            "official_operation_start_date": None,
            "official_operation_start_status": "NOT_AVAILABLE",
            "operating_start_status": "PROXY_ONLY_NOT_OFFICIAL",
            "entity_id": None,
            "plant_id": None,
            "unit_id": None,
            "crosswalk_status": "UNMAPPED",
            "unit_status": "UNVERIFIED",
            "interval_statistic_status": "UNVERIFIED",
            "measurement_boundary_status": "UNVERIFIED",
            "training_authorized": False,
        })
    catalog_path = output / "silver_coes_series_catalog.csv"
    pd.DataFrame(catalog_rows).to_csv(catalog_path, index=False)

    with zero_runs_path.open("r", encoding="utf-8", newline="") as stream:
        zero_runs_count = max(0, sum(1 for _ in csv.reader(stream)) - 1)

    output_files = [panel_path, issues_path, daily_path, catalog_path, zero_runs_path]
    manifest = {
        "dataset_id": "COES_PORTAL_WIDE_SILVER_15MIN",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "input_files": [
            {
                "file": spec["path"].name,
                "bytes": spec["bytes"],
                "sha256": spec["sha256"],
                "source_series_columns": len(spec["columns"]),
                "source_timestamp_rows": spec["timestamp_rows_scanned"],
            }
            for spec in file_specs
        ],
        "input_file_count": len(file_specs),
        "timestamp_rows": timestamp_row_count,
        "candidate_series_count": len(series_meta),
        "panel_columns": len(series_ids) + 5,
        "daily_profile_rows": sum(
            (bounds[1] - bounds[0]).days + 1
            for bounds in series_day_bounds.values()
        ),
        "cell_quality_counts": dict(sorted(quality_counts.items())),
        "cell_issue_records": issue_record_count,
        "duplicate_timestamp_count": duplicate_timestamp_count,
        "cadence_error_count": cadence_error_count,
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
            "cell_issues": issues_path.name,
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
