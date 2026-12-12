# SICOES daily target missingness-pattern audit

## Purpose

Describe the temporal distribution of missing source-reported daily totals using
the row-level output of the daily target availability audit. This is a
descriptive audit only. It does not determine why values are missing, rebuild
the total from 96 intervals, validate metrology, or authorize Gold/training.

## Input

Default input:

    outputs/sicoes_daily_target_availability_audit/sicoes_daily_target_row_audit.csv

Run from repository root:

    python scripts/audit_sicoes_daily_target_missingness.py

Explicit paths:

    python scripts/audit_sicoes_daily_target_missingness.py --input outputs/sicoes_daily_target_availability_audit/sicoes_daily_target_row_audit.csv --output-dir outputs/sicoes_daily_target_missingness_audit

## Outputs

- sicoes_daily_target_missingness_report.json: aggregate temporal-missingness counts and limitations.
- sicoes_daily_target_missingness_by_series.csv: persistent/intermittent class, missing rate, run counts, longest run and exact missing dates.
- sicoes_daily_target_missingness_by_date.csv: total profiles, missing profiles, missing rate and distinct affected series for each date.
- sicoes_daily_target_missingness_runs.csv: contiguous calendar-date runs of missing totals for each exact source series.

## Interpretation

- ALL_OBSERVED_DATES_MISSING means every observed date for that exact source series has a missing reported total.
- INTERMITTENT_MISSING means at least one observed date has a reported total and at least one observed date is missing it.
- A missing run is a contiguous sequence of calendar dates with a missing total.
- These are descriptive categories, not root-cause diagnoses.

The series key remains the exact tuple: measurement_point, company, central, unit.
No fuzzy matching or inferred point-to-unit association is performed.

## Controls

- No total reconstruction from interval values.
- No unit conversion or numerical integration.
- No removal or imputation of missing or zero records.
- No promotion to Gold.
- daily_mwh_target, gold_authorized, and training_authorized remain false.
- Physical unit, metering boundary, and source point identity remain unverified.
