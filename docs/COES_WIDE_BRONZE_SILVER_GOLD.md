# COES wide exports — Bronze, Silver and Gold contract

## Source separation

The five files in `data/raw/coes/energy_daily/` are a COES Portal wide CSV source
with a timestamp column (`fechahora`) and one column per source series. The
SICOES HTML listing/parser route (`download_sicoes_hydro_monthly.py`,
`parse_coes_sicoes_meter_html.py`) is a separate contract; the waMediciones
JSON route is a third contract. Their rows, identifiers and measurement
semantics must not be equated or merged without a documented crosswalk.

## Bronze

Run `python scripts/audit_coes_wide_exports.py`. The original CSV bytes are
read-only. The manifest records SHA-256, bytes, encoding, delimiter, decimal
separator, dimensions, timestamp range/cadence, duplicates, blanks, non-numeric,
zero, negative and positive counts. Duplicate header labels remain separate by
source-file and positional column index. A label is not a company, plant, unit
or meter identifier.

## Silver

Run `python scripts/build_coes_wide_silver.py`. Bronze partitions remain
virtual and immutable; Silver materializes a logical per-column catalog and
daily QC profiles. Date bucketing uses a configurable 15-minute diagnostic
shift because the exports appear to label interval endpoints; this is a
provisional bucket convention, not confirmation of the official COES day
boundary or timezone. Explicit zeros and missing values remain separate.
Consecutive-zero runs only count days with 96 rows, 96 valid numeric values
and 96 explicit zeros. Inactivity results are diagnostic; they never remove
series or prove operational retirement.

The wide source has not been demonstrated to encode interval-average MW.
Consequently Silver does not calculate MWh/day, even when 96 values exist.
No cross-file identity merge is performed. Exact textual header matches are
candidate links only.

## Static attributes

Use `templates/coes_static_unit_dimension_template.csv` for sourced,
versioned attributes. Only rows marked VERIFIED with source, unit, reference
date, availability, validity and confidence can be promoted. Static metadata
must be joined as-of the forecast origin in a future feature build.

## Gold

Gold target is `generation_energy_mwh` in MWh/day from an official daily COES
energy export (or another formally approved energy meter). The required target
contract is in `templates/coes_official_daily_energy_template.csv`. The builder
fails closed and emits a header-only dataset with HOLD when official daily
energy, exact unit identity, units, boundary or publication availability is
missing. It never sums or substitutes the wide 15-minute values.

No ANA, MINEM, SENAMHI, PISCO or ERA5-Land predictors are created until the
actual source series, metadata, license, units, event time and available-at
time are acquired and crosswalked.

## AutoGluon Tabular

`configs/autogluon_daily_tabular.yaml` defines independent D+1/D+3/D+7
experiments with a maximum 1200 seconds per fit, chronological splits,
persistence baseline and MAE/RMSE/WAPE. Training remains BLOCKED for an empty
or unverified Gold table. Feature and target availability must be <= forecast
origin. Test rows are never used as fit or tuning data.
