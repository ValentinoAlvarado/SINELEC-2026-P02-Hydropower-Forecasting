# SICOES daily target availability audit

## Purpose

Measure whether the portal-reported daily active-energy total is present for
each source series and date. This audit operates on the already-built daily
source-native profile CSV. It does not reacquire SICOES, rebuild intervals,
impute totals, or declare any target metrologically valid.

## Input

Default input:

    data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv

The expected schema contains:
- measurement_date, measurement_point, company, central, unit;
- reported_total_energy_active_mwh;
- source_slot_01 through source_slot_96.

The script also accepts total_energy_active_mwh as the total-column alias.

## Run

From repository root:

    python scripts/audit_sicoes_daily_target_availability.py

Explicit paths:

    python scripts/audit_sicoes_daily_target_availability.py --input data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv --output-dir outputs/sicoes_daily_target_availability_audit

## Outputs

- sicoes_daily_target_availability_report.json: aggregate counts, coverage decisions and limitations.
- sicoes_daily_target_row_audit.csv: each source profile with total status, interval completeness and conservative technology screening.
- sicoes_daily_target_series_availability.csv: exact-key availability by point/company/central/unit, including date span, profile-date gaps, reported-total coverage and all-days-missing flags.
- sicoes_daily_target_exceptions.csv: missing, zero, negative, incomplete and duplicate-key cases.

## Interpretation rules

| Result | Interpretation |
|---|---|
| POSITIVE | Source-reported positive total; candidate value only |
| ZERO | Retained; operational meaning still needs confirmation |
| NEGATIVE | Retained; investigate sign and technology |
| MISSING | Missing target; do not impute from interval slots |
| BESS_STORAGE_CANDIDATE | Literal BESS name screen; not an authoritative registry |
| NON_BESS_TECHNOLOGY_UNVERIFIED | Not enough evidence to certify hydroelectric technology |
| Profile-date gap | No row for that exact series/date inside its observed span; distinct from a row with missing total |

The series key is the exact tuple: measurement_point, company, central, unit.
No fuzzy matching or inferred point-to-unit association is performed.

A source series with 30 of 30 observed profile days and 30 missing daily totals
is evidence of systematic target-field unavailability in this export. It is
not evidence of zero generation. Likewise, positive interval values with a
missing daily total remain missing targets.

## Controls

- No target reconstruction from the 96 slots.
- No unit conversion or numerical integration.
- No deletion of BESS, zero, negative, or missing records from source outputs.
- No promotion to Gold.
- daily_mwh_target, gold_authorized, and training_authorized remain false.
- Positive reported totals remain candidates until physical unit, time boundary, meter boundary and point identity are documented.
