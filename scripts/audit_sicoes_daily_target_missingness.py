"""Characterize the temporal pattern of missing source-reported SICOES daily totals.

This audit reads the row-level output of audit_sicoes_daily_target_availability.py.
It does not reconstruct totals, validate metrology, or authorize Gold/training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SERIES_KEYS = ["measurement_point", "company", "central", "unit"]
DATE_COLUMN = "measurement_date"
STATUS_COLUMN = "reported_total_status"


def _parse_dates(values: pd.Series) -> pd.Series:
    raw = values.astype("string").str.strip()
    try:
        return pd.to_datetime(raw, format="mixed", errors="coerce", dayfirst=True)
    except TypeError:
        return pd.to_datetime(raw, errors="coerce", dayfirst=True)


def _as_bool(values: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(values):
        return values.fillna(False)
    return values.astype("string").str.strip().str.lower().isin(
        {"true", "1", "yes", "y"}
    )


def _missing_runs(dates: list[date]) -> list[tuple[date, date, int]]:
    if not dates:
        return []
    ordered = sorted(set(dates))
    runs: list[tuple[date, date, int]] = []
    run_start = ordered[0]
    run_end = ordered[0]
    for current in ordered[1:]:
        if (current - run_end).days == 1:
            run_end = current
            continue
        runs.append((run_start, run_end, (run_end - run_start).days + 1))
        run_start = current
        run_end = current
    runs.append((run_start, run_end, (run_end - run_start).days + 1))
    return runs


def audit_missingness(row_audit: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    required = [DATE_COLUMN, *SERIES_KEYS, STATUS_COLUMN, "interval_value_count"]
    missing_columns = [column for column in required if column not in row_audit.columns]
    if missing_columns:
        raise ValueError(f"Row audit is missing required columns: {missing_columns}")
    if row_audit.empty:
        raise ValueError("Row audit contains no rows.")

    frame = row_audit.copy()
    frame["_parsed_date"] = _parse_dates(frame[DATE_COLUMN])
    for column in SERIES_KEYS:
        frame[column] = frame[column].fillna("").astype(str).str.strip()
    if frame["measurement_point"].eq("").any():
        raise ValueError("Blank measurement_point values are not admissible.")

    frame[STATUS_COLUMN] = frame[STATUS_COLUMN].astype("string").str.upper()
    frame["_is_missing"] = frame[STATUS_COLUMN].eq("MISSING").fillna(False)
    frame["_interval_count"] = pd.to_numeric(frame["interval_value_count"], errors="coerce")
    if "interval_sum_source_native" in frame.columns:
        frame["_interval_sum"] = pd.to_numeric(
            frame["interval_sum_source_native"], errors="coerce"
        )
    else:
        frame["_interval_sum"] = pd.NA
    if "duplicate_series_date_key" in frame.columns:
        frame["_duplicate_key"] = _as_bool(frame["duplicate_series_date_key"])
    else:
        frame["_duplicate_key"] = False

    valid = frame.loc[frame["_parsed_date"].notna()].copy()
    invalid_date_rows = int(frame["_parsed_date"].isna().sum())
    missing_all = frame.loc[frame["_is_missing"]].copy()
    missing_valid = valid.loc[valid["_is_missing"]].copy()

    # Daily context uses all valid profiles, not only rows with a missing total.
    date_rows: list[dict] = []
    for day, group in valid.groupby(valid["_parsed_date"].dt.date, sort=True):
        missing_group = group.loc[group["_is_missing"]]
        total_profiles = int(len(group))
        missing_profiles = int(len(missing_group))
        date_rows.append({
            "measurement_date": day.isoformat(),
            "profile_rows": total_profiles,
            "missing_total_rows": missing_profiles,
            "reported_total_rows": total_profiles - missing_profiles,
            "missing_total_rate_pct": round(100 * missing_profiles / total_profiles, 4)
            if total_profiles else 0.0,
            "distinct_series_with_missing_total": int(
                missing_group[ SERIES_KEYS ].drop_duplicates().shape[0]
            ),
            "profiles_with_96_numeric_intervals_and_missing_total": int(
                missing_group["_interval_count"].eq(96).sum()
            ),
        })
    by_date = pd.DataFrame(date_rows)

    series_rows: list[dict] = []
    run_rows: list[dict] = []
    for key, group in valid.groupby(SERIES_KEYS, dropna=False, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        group_dates = sorted(set(group["_parsed_date"].dt.date.tolist()))
        missing_group = group.loc[group["_is_missing"]]
        missing_dates = sorted(set(missing_group["_parsed_date"].dt.date.tolist()))
        runs = _missing_runs(missing_dates)
        observed_start = min(group_dates)
        observed_end = max(group_dates)
        calendar_span = (observed_end - observed_start).days + 1
        missing_unique_dates = len(missing_dates)
        observed_unique_dates = len(group_dates)
        classification = (
            "ALL_OBSERVED_DATES_MISSING"
            if observed_unique_dates > 0 and missing_unique_dates == observed_unique_dates
            else "INTERMITTENT_MISSING"
        )
        for run_index, (run_start, run_end, run_length) in enumerate(runs, start=1):
            run_rows.append({
                **dict(zip(SERIES_KEYS, key)),
                "missing_run_index": run_index,
                "run_start": run_start.isoformat(),
                "run_end": run_end.isoformat(),
                "run_length_days": run_length,
            })

        longest_run = max(runs, key=lambda item: item[2]) if runs else None
        series_rows.append({
            **dict(zip(SERIES_KEYS, key)),
            "missingness_class": classification,
            "observed_profile_rows": int(len(group)),
            "observed_unique_dates": observed_unique_dates,
            "date_start": observed_start.isoformat(),
            "date_end": observed_end.isoformat(),
            "calendar_days_in_span": calendar_span,
            "profile_date_gaps_in_span": calendar_span - observed_unique_dates,
            "missing_total_rows": int(len(missing_group)),
            "missing_total_unique_dates": missing_unique_dates,
            "reported_total_unique_dates": observed_unique_dates - missing_unique_dates,
            "missing_rate_pct": round(
                100 * missing_unique_dates / observed_unique_dates, 4
            ) if observed_unique_dates else 0.0,
            "missing_run_count": len(runs),
            "longest_missing_run_days": longest_run[2] if longest_run else 0,
            "longest_missing_run_start": longest_run[0].isoformat() if longest_run else "",
            "longest_missing_run_end": longest_run[1].isoformat() if longest_run else "",
            "missing_dates": ";".join(item.isoformat() for item in missing_dates),
            "missing_rows_with_96_numeric_intervals": int(
                missing_group["_interval_count"].eq(96).sum()
            ),
            "missing_rows_with_positive_interval_sum": int(
                missing_group["_interval_sum"].gt(0).sum()
            ),
            "duplicate_series_date_rows": int(group["_duplicate_key"].sum()),
        })

    by_series = pd.DataFrame(series_rows)
    if not by_series.empty:
        by_series = by_series.loc[
            by_series["missing_total_unique_dates"].gt(0)
        ].sort_values(
            ["missingness_class", "missing_rate_pct", "company", "central", "unit"],
            ascending=[True, False, True, True, True],
        ).reset_index(drop=True)
    runs = pd.DataFrame(run_rows)

    report = {
        "audit_id": "SICOES_DAILY_TARGET_MISSINGNESS_PATTERN_AUDIT",
        "status": "COMPLETED_TEMPORAL_MISSINGNESS_ONLY",
        "input_rows": int(len(frame)),
        "valid_date_rows": int(len(valid)),
        "invalid_or_unparseable_date_rows": invalid_date_rows,
        "date_start": min(valid["_parsed_date"]).date().isoformat() if not valid.empty else None,
        "date_end": max(valid["_parsed_date"]).date().isoformat() if not valid.empty else None,
        "calendar_days_in_dataset_span": (
            (max(valid["_parsed_date"]).date() - min(valid["_parsed_date"]).date()).days + 1
            if not valid.empty else 0
        ),
        "missing_total_rows_including_invalid_dates": int(len(missing_all)),
        "missing_total_rows_with_valid_dates": int(len(missing_valid)),
        "missing_rows_with_96_numeric_intervals": int(
            missing_valid["_interval_count"].eq(96).sum()
        ),
        "missing_rows_with_positive_interval_sum": int(
            missing_valid["_interval_sum"].gt(0).sum()
        ),
        "affected_series": int(len(by_series)),
        "series_all_observed_dates_missing": int(
            by_series["missingness_class"].eq("ALL_OBSERVED_DATES_MISSING").sum()
        ) if not by_series.empty else 0,
        "series_with_intermittent_missingness": int(
            by_series["missingness_class"].eq("INTERMITTENT_MISSING").sum()
        ) if not by_series.empty else 0,
        "missing_date_runs": int(len(runs)),
        "duplicate_series_date_rows_among_valid_profiles": int(
            valid["_duplicate_key"].sum()
        ),
        "daily_missing_rows_min": int(by_date["missing_total_rows"].min())
        if not by_date.empty else 0,
        "daily_missing_rows_max": int(by_date["missing_total_rows"].max())
        if not by_date.empty else 0,
        "daily_missing_rows_mean": round(float(by_date["missing_total_rows"].mean()), 4)
        if not by_date.empty else 0.0,
        "outputs": {
            "series": "sicoes_daily_target_missingness_by_series.csv",
            "dates": "sicoes_daily_target_missingness_by_date.csv",
            "runs": "sicoes_daily_target_missingness_runs.csv",
        },
        "engineering_decision": {
            "root_cause": "NOT_DETERMINED",
            "missing_totals": "REMAIN_MISSING_NOT_IMPUTED",
            "daily_mwh_target": "NOT_AUTHORIZED",
            "gold_authorized": False,
            "training_authorized": False,
        },
        "limitations": [
            "The audit describes observed missingness only; it does not identify the cause.",
            "Date patterns do not prove a meter configuration, reporting, or extraction defect.",
            "Series are grouped by exact source fields; no inferred identity joins are performed.",
            "Missing daily totals are not reconstructed from the 96 interval values.",
            "The source-reported target remains unvalidated for physical unit and metering boundary.",
        ],
    }
    return by_series, by_date, runs, report


def run_audit(input_path: Path, output_dir: Path) -> dict:
    if not input_path.is_file():
        raise FileNotFoundError(f"Row-level availability audit not found: {input_path}")
    row_audit = pd.read_csv(input_path, dtype={"measurement_point": "string"})
    by_series, by_date, runs, report = audit_missingness(row_audit)
    output_dir.mkdir(parents=True, exist_ok=True)
    series_path = output_dir / "sicoes_daily_target_missingness_by_series.csv"
    date_path = output_dir / "sicoes_daily_target_missingness_by_date.csv"
    runs_path = output_dir / "sicoes_daily_target_missingness_runs.csv"
    report_path = output_dir / "sicoes_daily_target_missingness_report.json"
    by_series.to_csv(series_path, index=False)
    by_date.to_csv(date_path, index=False)
    runs.to_csv(runs_path, index=False)
    report["input_sha256"] = hashlib.sha256(input_path.read_bytes()).hexdigest()
    report["input_file"] = str(input_path)
    report["output_files"] = {
        "series": str(series_path),
        "dates": str(date_path),
        "runs": str(runs_path),
        "report": str(report_path),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "outputs/sicoes_daily_target_availability_audit/sicoes_daily_target_row_audit.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs/sicoes_daily_target_missingness_audit",
    )
    args = parser.parse_args()
    input_path = args.input if args.input.is_absolute() else ROOT / args.input
    output_dir = args.output_dir if args.output_dir.is_absolute() else ROOT / args.output_dir
    run_audit(input_path, output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
