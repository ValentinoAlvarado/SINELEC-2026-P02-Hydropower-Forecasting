"""Audit availability of the SICOES portal-reported daily active-energy total.

This is a source-native availability audit. It does not validate metrology,
measurement boundary, point-to-unit identity, or authorize Gold/training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SLOT_COLUMNS = [f"source_slot_{index:02d}" for index in range(1, 97)]
SERIES_KEYS = ["measurement_point", "company", "central", "unit"]
DATE_COLUMN = "measurement_date"
TARGET_COLUMN = "reported_total_energy_active_mwh"


def _parse_source_numeric(series: pd.Series) -> pd.Series:
    """Parse the current profile CSV convention; comma-only cells are decimal-comma."""
    values = series.astype("string").str.strip()
    has_comma = values.str.contains(",", na=False)
    has_period = values.str.contains(r"\.", na=False)
    thousands_style = has_comma & has_period
    decimal_comma_style = has_comma & ~has_period
    values.loc[thousands_style] = values.loc[thousands_style].str.replace(",", "", regex=False)
    values.loc[decimal_comma_style] = values.loc[decimal_comma_style].str.replace(",", ".", regex=False)
    values = values.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
    return pd.to_numeric(values, errors="coerce")


def _technology_class(row: pd.Series) -> str:
    identity = " ".join(str(row.get(column, "")) for column in ("central", "unit"))
    if "BESS" in identity.upper():
        return "BESS_STORAGE_CANDIDATE"
    return "NON_BESS_TECHNOLOGY_UNVERIFIED"


def audit_profiles(profiles: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """Return row audit, series availability, exceptions, and machine-readable report."""
    total_column = TARGET_COLUMN if TARGET_COLUMN in profiles.columns else "total_energy_active_mwh"
    required = [DATE_COLUMN, *SERIES_KEYS, total_column, *SLOT_COLUMNS]
    missing_columns = [column for column in required if column not in profiles.columns]
    if missing_columns:
        raise ValueError(f"Profile CSV is missing required columns: {missing_columns}")
    if profiles.empty:
        raise ValueError("Profile CSV contains no rows.")

    frame = profiles.copy()
    parsed_dates = pd.to_datetime(frame[DATE_COLUMN], errors="coerce", dayfirst=True)
    if parsed_dates.isna().any():
        bad_rows = parsed_dates[parsed_dates.isna()].index.tolist()[:10]
        raise ValueError(f"Invalid measurement_date values at dataframe rows: {bad_rows}")
    frame[DATE_COLUMN] = parsed_dates.dt.date

    for column in SERIES_KEYS:
        frame[column] = frame[column].fillna("").astype(str).str.strip()
    if frame["measurement_point"].eq("").any():
        raise ValueError("Blank measurement_point values are not admissible.")

    for column in SLOT_COLUMNS:
        frame[column] = _parse_source_numeric(frame[column])
    frame[TARGET_COLUMN] = _parse_source_numeric(frame[total_column])

    slot_count = frame[SLOT_COLUMNS].count(axis=1)
    interval_sum = frame[SLOT_COLUMNS].sum(axis=1, min_count=1)
    total = frame[TARGET_COLUMN]

    frame["interval_value_count"] = slot_count.astype(int)
    frame["interval_sum_source_native"] = interval_sum
    frame["reported_total_status"] = "UNCLASSIFIED"
    frame.loc[total.isna(), "reported_total_status"] = "MISSING"
    frame.loc[total.eq(0).fillna(False), "reported_total_status"] = "ZERO"
    frame.loc[total.lt(0).fillna(False), "reported_total_status"] = "NEGATIVE"
    frame.loc[total.gt(0).fillna(False), "reported_total_status"] = "POSITIVE"

    frame["technology_screening_class"] = frame.apply(_technology_class, axis=1)
    frame["profile_96_values"] = slot_count.eq(96)
    frame["zero_total_interval_nonzero"] = (
        total.eq(0).fillna(False)
        & interval_sum.notna()
        & interval_sum.abs().gt(1e-12)
    )
    frame["missing_total_with_interval_values"] = (
        total.isna() & slot_count.gt(0)
    )
    frame["missing_total_with_positive_interval_sum"] = (
        total.isna() & interval_sum.gt(0)
    )
    frame["negative_total_bess_candidate"] = (
        total.lt(0).fillna(False)
        & frame["technology_screening_class"].eq("BESS_STORAGE_CANDIDATE")
    )

    # Exact point/company/central/unit grouping only; no fuzzy identity matching.
    series_rows: list[dict] = []
    for key, group in frame.groupby(SERIES_KEYS, dropna=False, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        status = group["reported_total_status"]
        dates = pd.to_datetime(group[DATE_COLUMN])
        first_date = dates.min().date()
        last_date = dates.max().date()
        expected_calendar_days = (last_date - first_date).days + 1
        observed_profile_days = int(group[DATE_COLUMN].nunique())
        positive = int(status.eq("POSITIVE").sum())
        zero = int(status.eq("ZERO").sum())
        negative = int(status.eq("NEGATIVE").sum())
        missing = int(status.eq("MISSING").sum())
        observed_rows = int(len(group))
        nonmissing = positive + zero + negative
        series_rows.append({
            **dict(zip(SERIES_KEYS, key)),
            "technology_screening_class": group["technology_screening_class"].iloc[0],
            "date_start": first_date.isoformat(),
            "date_end": last_date.isoformat(),
            "expected_calendar_days_in_observed_span": expected_calendar_days,
            "observed_profile_days": observed_profile_days,
            "profile_date_gaps_in_observed_span": expected_calendar_days - observed_profile_days,
            "profile_rows": observed_rows,
            "positive_total_days": positive,
            "zero_total_days": zero,
            "negative_total_days": negative,
            "missing_total_days": missing,
            "reported_total_days": nonmissing,
            "reported_total_coverage_pct": round(100 * nonmissing / observed_rows, 4) if observed_rows else 0.0,
            "positive_total_coverage_pct": round(100 * positive / observed_rows, 4) if observed_rows else 0.0,
            "missing_total_with_interval_values": int(group["missing_total_with_interval_values"].sum()),
            "missing_total_with_positive_interval_sum": int(group["missing_total_with_positive_interval_sum"].sum()),
            "zero_total_interval_nonzero": int(group["zero_total_interval_nonzero"].sum()),
            "negative_total_bess_candidate": int(group["negative_total_bess_candidate"].sum()),
            "all_observed_days_missing_total": bool(observed_rows > 0 and missing == observed_rows),
            "all_rows_have_96_numeric_values": bool(group["profile_96_values"].all()),
            "target_semantics": "UNVERIFIED_SOURCE_REPORTED_TOTAL",
            "series_identity_status": "UNVERIFIED",
            "target_admission": "HOLD",
        })

    series = pd.DataFrame(series_rows).sort_values(
        ["technology_screening_class", "company", "central", "unit", "measurement_point"]
    ).reset_index(drop=True)

    duplicate_mask = frame.duplicated([DATE_COLUMN, *SERIES_KEYS], keep=False)
    frame["duplicate_series_date_key"] = duplicate_mask
    exceptions = frame.loc[
        frame["reported_total_status"].ne("POSITIVE")
        | frame["zero_total_interval_nonzero"]
        | ~frame["profile_96_values"]
        | frame["duplicate_series_date_key"]
    ].copy()
    exceptions[DATE_COLUMN] = exceptions[DATE_COLUMN].astype(str)

    min_date = min(frame[DATE_COLUMN]).isoformat()
    max_date = max(frame[DATE_COLUMN]).isoformat()
    status_counts = frame["reported_total_status"].value_counts().to_dict()
    technology_status_counts = (
        frame.groupby(["technology_screening_class", "reported_total_status"])
        .size().rename("rows").reset_index().to_dict("records")
    )
    report = {
        "audit_id": "SICOES_DAILY_TARGET_AVAILABILITY_AUDIT",
        "status": "COMPLETED_SOURCE_NATIVE_AVAILABILITY_ONLY",
        "input_rows": int(len(frame)),
        "measurement_points": int(frame["measurement_point"].nunique()),
        "series_keys": int(len(series)),
        "date_start": min_date,
        "date_end": max_date,
        "calendar_days_in_dataset_span": (date.fromisoformat(max_date) - date.fromisoformat(min_date)).days + 1,
        "daily_total_status_counts": {str(key): int(value) for key, value in status_counts.items()},
        "daily_total_status_pct": {
            str(key): round(100 * int(value) / len(frame), 4)
            for key, value in status_counts.items()
        },
        "profiles_with_96_numeric_interval_values": int(frame["profile_96_values"].sum()),
        "missing_total_with_interval_values": int(frame["missing_total_with_interval_values"].sum()),
        "missing_total_with_positive_interval_sum": int(frame["missing_total_with_positive_interval_sum"].sum()),
        "zero_total_interval_nonzero": int(frame["zero_total_interval_nonzero"].sum()),
        "negative_total_bess_candidate": int(frame["negative_total_bess_candidate"].sum()),
        "duplicate_series_date_rows": int(duplicate_mask.sum()),
        "technology_status_counts": technology_status_counts,
        "series_with_all_observed_days_missing_total": int(series["all_observed_days_missing_total"].sum()),
        "series_with_any_missing_total": int(series["missing_total_days"].gt(0).sum()),
        "series_with_zero_missing_totals": int(series["missing_total_days"].eq(0).sum()),
        "outputs": {
            "series_availability": "sicoes_daily_target_series_availability.csv",
            "row_audit": "sicoes_daily_target_row_audit.csv",
            "exceptions": "sicoes_daily_target_exceptions.csv",
        },
        "engineering_decision": {
            "positive_reported_totals": "CANDIDATE_VALUES_ONLY_PENDING_METROLOGY_AND_METER_BOUNDARY_VALIDATION",
            "zero_reported_totals": "RETAINED_PENDING_OPERATIONAL_VALIDATION",
            "missing_reported_totals": "MISSING_NOT_IMPUTED",
            "negative_bess_candidates": "SEPARATE_TECHNOLOGY_COHORT_PENDING_SIGN_CONVENTION",
            "non_bess_technology": "UNVERIFIED_DO_NOT_ASSUME_HYDRO_FROM_NAME_ALONE",
            "daily_mwh_target": "NOT_AUTHORIZED",
            "gold_authorized": False,
            "training_authorized": False,
        },
        "limitations": [
            "The source-reported daily-total column name is not independent proof of physical unit or metering boundary.",
            "Positive values are availability candidates, not an approved forecasting target.",
            "Zero totals are retained and are not automatically interpreted as downtime.",
            "Missing totals are not reconstructed from the 96 intervals.",
            "BESS identification is a literal name screen, not an authoritative technology registry.",
            "Non-BESS records are not automatically certified as hydroelectric units.",
            "Identity grouping uses exact source fields; no fuzzy matching is applied.",
            "Calendar gaps in a series are distinguished from rows whose total field is missing.",
        ],
        "numeric_parse_policy": {
            "comma_without_period": "decimal separator",
            "comma_and_period": "comma removed as thousands separator",
            "warning": "Confirm the source export locale before interpreting values metrologically.",
        },
    }
    return frame, series, exceptions, report


def run_audit(input_path: Path, output_dir: Path) -> dict:
    if not input_path.is_file():
        raise FileNotFoundError(f"SICOES daily profiles not found: {input_path}")
    profiles = pd.read_csv(input_path, dtype={"measurement_point": "string"})
    row_audit, series, exceptions, report = audit_profiles(profiles)

    output_dir.mkdir(parents=True, exist_ok=True)
    row_path = output_dir / "sicoes_daily_target_row_audit.csv"
    series_path = output_dir / "sicoes_daily_target_series_availability.csv"
    exceptions_path = output_dir / "sicoes_daily_target_exceptions.csv"
    report_path = output_dir / "sicoes_daily_target_availability_report.json"

    row_audit[DATE_COLUMN] = row_audit[DATE_COLUMN].astype(str)
    row_audit.to_csv(row_path, index=False)
    series.to_csv(series_path, index=False)
    exceptions.to_csv(exceptions_path, index=False)
    report["input_sha256"] = hashlib.sha256(input_path.read_bytes()).hexdigest()
    report["input_file"] = str(input_path)
    report["output_files"] = {
        "row_audit": str(row_path),
        "series_availability": str(series_path),
        "exceptions": str(exceptions_path),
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
        default=ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs/sicoes_daily_target_availability_audit",
    )
    args = parser.parse_args()
    source = args.input if args.input.is_absolute() else ROOT / args.input
    output = args.output_dir if args.output_dir.is_absolute() else ROOT / args.output_dir
    run_audit(source, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
