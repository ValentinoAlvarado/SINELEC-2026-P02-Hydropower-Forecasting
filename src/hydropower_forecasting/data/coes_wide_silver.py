"""Silver diagnostics for wide COES source partitions; does not derive energy."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from hydropower_forecasting.data.coes_wide_exports import _column_id, _number, _timestamp, sha256_file


def build_wide_silver(
    files: list[str | Path],
    output_dir: str | Path,
    *,
    timestamp_column: str = "fechahora",
    diagnostic_shift_minutes: int = 15,
    thresholds_days: tuple[int, ...] = (1, 7, 30, 90),
) -> dict:
    """Create per-source-column daily coverage/zero profiles and inactivity summaries.

    The source CSVs remain the Bronze partitions. Header labels are not reconciled
    across files, even when text matches exactly.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    profile_rows: list[dict] = []
    series_rows: list[dict] = []
    for source in [Path(p).resolve() for p in files]:
        with source.open("r", encoding="utf-8-sig", newline="") as stream:
            sample = stream.read(8192)
            import csv as _csv
            try:
                delimiter = _csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except _csv.Error:
                delimiter = ","
            stream.seek(0)
            reader = csv.reader(stream, delimiter=delimiter)
            header = [str(x).strip() for x in next(reader)]
            if not header or header[0].casefold() != timestamp_column.casefold():
                raise ValueError(f"{source.name}: first column is not {timestamp_column!r}")
            accum: dict[tuple[str, int], list[int]] = {}
            row_count = 0
            first = None
            last = None
            for line_no, row in enumerate(reader, start=2):
                if not row:
                    continue
                if len(row) != len(header):
                    raise ValueError(f"{source.name}:{line_no}: width mismatch")
                stamp = _timestamp(row[0])
                bucket = (stamp - timedelta(minutes=diagnostic_shift_minutes)).date().isoformat()
                first = first or stamp
                last = stamp
                row_count += 1
                for position in range(1, len(header)):
                    key = (bucket, position)
                    counters = accum.get(key)
                    if counters is None:
                        counters = [0, 0, 0, 0, 0]  # rows, valid, zero, negative, positive
                        accum[key] = counters
                    counters[0] += 1
                    number = _number(row[position], ".")
                    if number is None or not np.isfinite(number):
                        continue
                    counters[1] += 1
                    if number == 0:
                        counters[2] += 1
                    elif number < 0:
                        counters[3] += 1
                    else:
                        counters[4] += 1
        per_series: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for (day, position), counts in accum.items():
            series_id = _column_id(source, position + 1, header[position])
            per_series[series_id].append((day, position))
            rows, valid, zero, negative, positive = counts
            profile_rows.append({
                "diagnostic_date": day,
                "source_file": source.name,
                "source_column_position": position + 1,
                "source_series_id": series_id,
                "source_series_label": header[position],
                "interval_count": rows,
                "valid_numeric_count": valid,
                "missing_or_invalid_count": rows - valid,
                "zero_count": zero,
                "negative_count": negative,
                "positive_count": positive,
                "coverage_ratio": valid / 96.0,
                "complete_96_interval_day": rows == 96 and valid == 96,
                "complete_zero_day": rows == 96 and valid == 96 and zero == 96,
                "has_positive_interval": positive > 0,
                "daily_energy_derived": False,
            })
    profiles = pd.DataFrame(profile_rows)
    if not profiles.empty:
        for series_id, group in profiles.groupby("source_series_id", sort=False):
            ordered = group.sort_values("diagnostic_date")
            zero_days = ordered["complete_zero_day"].fillna(False).to_numpy(dtype=bool)
            run = 0
            longest = 0
            counts = {int(x): 0 for x in thresholds_days}
            previous_day = None
            for day, flag in zip(ordered["diagnostic_date"], zero_days, strict=True):
                current_day = pd.Timestamp(day).normalize()
                if previous_day is not None and current_day - previous_day != pd.Timedelta(days=1):
                    # A missing calendar date breaks a consecutive-zero run.
                    run = 0
                run = run + 1 if flag else 0
                longest = max(longest, run)
                for threshold in thresholds_days:
                    if run == threshold:
                        counts[int(threshold)] += 1
                previous_day = current_day
            valid_days = int(ordered["complete_96_interval_day"].sum())
            zero_complete = int(ordered["complete_zero_day"].sum())
            expected_span = (
                pd.Timestamp(ordered["diagnostic_date"].max())
                - pd.Timestamp(ordered["diagnostic_date"].min())
            ).days + 1
            series_rows.append({
                "source_series_id": series_id,
                "source_file": ordered.iloc[0]["source_file"],
                "source_column_position": int(ordered.iloc[0]["source_column_position"]),
                "source_series_label": ordered.iloc[0]["source_series_label"],
                "diagnostic_first_date": ordered["diagnostic_date"].min(),
                "diagnostic_last_date": ordered["diagnostic_date"].max(),
                "daily_profile_rows": len(ordered),
                "expected_calendar_days": expected_span,
                "days_without_any_source_row": max(0, expected_span - len(ordered)),
                "complete_days": valid_days,
                "incomplete_or_missing_value_days": int(len(ordered) - valid_days),
                "complete_zero_days": zero_complete,
                "days_with_positive_intervals": int(ordered["has_positive_interval"].sum()),
                "zero_day_ratio_of_complete_days": zero_complete / valid_days if valid_days else None,
                "longest_consecutive_complete_zero_days": longest,
                "zero_run_counts_at_threshold": json.dumps(counts, sort_keys=True),
                "inactivity_classification": "DIAGNOSTIC_ONLY_NOT_OPERATIONAL_STATUS",
                "excluded_automatically": False,
            })
    catalog = pd.DataFrame(series_rows)
    profile_path = output / "silver_daily_qc_profiles.csv"
    catalog_path = output / "silver_inactivity_summary.csv"
    profiles.to_csv(profile_path, index=False)
    catalog.to_csv(catalog_path, index=False)
    manifest = {
        "dataset_id": "COES_WIDE_EXPORTS_SILVER_DIAGNOSTICS",
        "source_files": [
            {"file": Path(p).name, "sha256": sha256_file(Path(p).resolve())}
            for p in files
        ],
        "profile_rows": len(profiles),
        "series_rows": len(catalog),
        "thresholds_days": list(thresholds_days),
        "diagnostic_shift_minutes": diagnostic_shift_minutes,
        "date_shift_semantics": "PROVISIONAL_INTERVAL_END_BUCKET_ONLY",
        "cross_file_identity_resolution": "NOT_PERFORMED",
        "unit_and_statistic": "UNVERIFIED",
        "official_daily_energy_target": "NOT_PRESENT_IN_WIDE_15MIN_SOURCE",
        "daily_energy_derived": False,
        "source_partitions_materialized_again": False,
        "training_authorized": False,
    }
    manifest["outputs"] = [
        {"path": profile_path.name, "bytes": profile_path.stat().st_size, "sha256": sha256_file(profile_path)},
        {"path": catalog_path.name, "bytes": catalog_path.stat().st_size, "sha256": sha256_file(catalog_path)},
    ]
    manifest_path = output / "silver_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest
