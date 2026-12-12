# COES wide exports — RAW, Bronze, Silver and Gold contract

## Selected source

The selected historical input is the five-part COES Portal wide export in
data/raw/coes/energy_daily/:

- 2018-2019.csv
- 2020-2021.csv
- 2022-2023.csv
- 2024-2025.csv
- 2026.csv

The files are timestamp-indexed wide CSVs with one column per source series and
fechahora as the timestamp column. The acquisition filter is documented as
hydroelectric generation and active power (MW), but unit/statistic, timestamp
semantics, timezone and measurement boundary still require evidence at the
export level.

The separate path
data/raw/coes/energy_official_daily/coes_generation_energy_daily.csv
was only a proposed input path in an earlier Gold configuration. It was not
preserved as an acquired RAW file and is not the same schema as these five
partitions. It has been removed from the active Gold configuration. A previous
portal reconnaissance documented a visible "Total Energía Activa (MWh)" field,
but did not preserve the CSV export; it is evidence of an inspected interface,
not an acquired dataset. Keep that distinction explicit.

SICOES HTML/H1–H96, CDispatch and waMediciones JSON are separate source
contracts. Do not equate their rows, identifiers or measurement semantics with
the selected COES Portal CSVs.

## RAW

The five original CSV bytes remain unchanged and excluded from Git. The notebook
records file size and SHA-256 before transformation. Do not rename or overwrite
the originals. Store retrieval filters, URL, retrieval timestamp, source version
and export metadata with the acquisition evidence.

## Bronze

Run:

python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml

The manifest records file hashes, dimensions, timestamp bounds/cadence,
duplicate timestamps, missing/non-numeric cells, zero/negative/positive counts,
and partition continuity. Duplicate header labels remain separate by source
file and physical column position. A successful structural audit is not proof
of physical-unit semantics or plant identity.

## Silver — unified interval panel

Run:

python scripts/build_coes_interval_silver.py --config configs/coes_interval_silver_2018_2026.yaml

The builder streams the five files into one compressed wide table. There is one
row per source timestamp and one deterministic candidate column per series.
The candidate key is based on normalized exact header text plus duplicate
occurrence, so identical headers across partitions can be aligned for inspection.
This is not an approved point/company/plant/unit crosswalk. The series catalog
preserves each file and original column position so the candidate alignment
remains auditable.

Outputs under data/processed/coes_interval_silver_2018_2026/:

- silver_coes_15min_panel.csv.gz: the unified table.
- silver_coes_series_catalog.csv: candidate series identity and source-column mappings.
- silver_coes_daily_quality.csv: daily completeness and zero-quality diagnostics.
- silver_coes_zero_runs_ge_threshold.csv: explicit zero runs at/above the review threshold.
- silver_coes_cell_issues.csv.gz: missing, non-numeric, non-finite and negative cells.
- silver_manifest.json: input/output hashes, row/series counts, configuration and limitations.

### Zero and missing policy

The current configurable review thresholds are:
- 4 consecutive exact-zero intervals (60 minutes);
- at least 25% zero intervals on a complete 96-interval day (24 slots).

These are review flags, not physical invalidity limits. Explicit zeros are
preserved. They are not changed to missing and are not removed. Missing cells
remain missing. Negative values are retained and flagged. A prolonged zero
sequence may reflect actual no-generation operation, maintenance, dispatch
restrictions, hydraulic conditions, pre-commissioning time or a measurement
problem; data values alone cannot distinguish these causes.

A first positive value is exported as a candidate start of observed generation.
It is not an official commercial-operation/commissioning date and must not be
used as a final operating window without documentary validation.

The daily quality table uses a provisional fechahora - 15 minutes bucket to
assign the interval to a candidate operating date. The timestamp-end convention
and America/Lima timezone are not promoted to VERIFIED by this operation.

## Gold

Gold is configured disabled and returns HOLD. The separate official daily-energy
CSV was not acquired, and the interval unit/statistic/boundary and series identity
are not yet verified. The template
templates/coes_official_daily_energy_template.csv
is a schema contract, not evidence that source observations exist.

No energy target is derived by this builder. If authoritative evidence confirms
that every value is interval-average active power in MW over an exact 15-minute
interval, then the conditional daily integration is:

\[
E_D = 0.25\sum_{i=1}^{96} P_{D,i} \quad [\mathrm{MWh/day}]
\]

It additionally requires 96 unique regular valid intervals, a verified
measurement boundary, exact series-to-unit/plant identity and a verified daily
calendar. A partial day remains NaN; no interpolation, zero filling or
partial-sum proration is allowed. Parent/plant totals and unit-level series must
not be double-counted.

## External covariates and modelling

ANA, SENAMHI, PISCO and ERA5 sources are not joined until the selected plant
cohort, basin/area of influence, station-to-basin/plant crosswalk, units,
event-time and publication availability are verified. Preserve each source's
own identity, vintage and license. No external covariate is admitted by
geographic proximity or textual name match alone.

Gold/training remain HOLD until target semantics, source rights, identity,
operating windows, missingness and causal feature availability have passed
their evidence gates.
