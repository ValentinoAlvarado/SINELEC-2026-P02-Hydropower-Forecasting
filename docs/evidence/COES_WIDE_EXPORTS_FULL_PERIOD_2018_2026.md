# COES wide portal exports — full period 2018–2026

**Scope date:** 2026-12-08  
**Local project folder confirmed by user screenshot:** `data/raw/coes/energy_daily/`  
**Reported full dataset range:** 2018-01-01 00:15 through 2026-11-01 00:00 (America/Lima candidate)  
**Partitions:** five CSV files listed below.

## Correction to the earlier 2018–2019 audit

The previously published numerical audit (70,080 rows, 173 measurement columns, 126 fully complete series, etc.) applies **only to `2018-2019.csv`**. It is not the aggregate count for the whole COES history.

The user's project screenshot shows all five partition files already in the repository's local raw-data folder:

1. `2018-2019.csv`
2. `2020-2021.csv`
3. `2022-2023.csv`
4. `2024-2025.csv`
5. `2026.csv`

The reported overall timestamps are 2018-01-01 00:15 and 2026-11-01 00:00. Their exact end-to-end difference is 309,695 quarter-hour steps, so **309,696 timestamp rows are expected if the full series is perfectly continuous and both endpoints are included**. This is a mathematical expectation, not yet a measured aggregate row count. Run the five-file audit to verify the real count, each partition boundary, overlaps and gaps.

The five files are already at the intended local path according to the screenshot. **Do not copy `2018-2019.csv` again and do not download the historical files again.**

## Run the full-period Bronze and Silver audits

From the repository root in the active `.venv` PowerShell terminal:

```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
python scripts/build_coes_wide_silver.py --config configs/coes_wide_silver_2018_2026.yaml
```

The Bronze audit reads all five partitions, preserving each file as a separate source partition. It reports per-file row counts, timestamp ranges, cadence errors, duplicate timestamps, duplicate labels, data-cell missingness, partition overlaps/gaps and SHA-256. Its output is:

- `data/interim/coes_wide/bronze_2018_2026/bronze_manifest.json`
- `data/interim/coes_wide/bronze_2018_2026/bronze_series_catalog.csv`

Silver builds diagnostic daily profiles with the provisional rule `diagnostic_date = date(fechahora - 15 minutes)`. It does not integrate the power values and does not merge same-named columns between files. Its output is:

- `data/processed/coes_wide/silver_2018_2026/silver_daily_qc_profiles.csv`
- `data/processed/coes_wide/silver_2018_2026/silver_inactivity_summary.csv`
- `data/processed/coes_wide/silver_2018_2026/silver_manifest.json`

## Checks required before promoting the complete source to Bronze PASS

Review `bronze_manifest.json` and confirm:

- first file starts at 2018-01-01 00:15;
- final file ends at 2026-11-01 00:00;
- every partition has 15-minute cadence and no duplicate timestamps;
- the last timestamp of each partition is followed by the next partition's first timestamp at exactly +15 minutes;
- no partition has overlap or gap;
- total timestamp count is 309,696 if the reported range and complete cadence are correct;
- numeric parse errors are zero, and missing measurement cells are quantified rather than imputed;
- headers and series counts are inspected per file; duplicate headers are not silently collapsed.

A successful structural audit proves only the time grid and file integrity. It does not prove that every column is an active-power MW average, nor that each column is a separate generating unit.

## Conditional MWh/day calculation

The COES repository exporter uses the filter codes `tiposGeneracion=1` (hydroelectric) and `parametros=1` (Potencia Activa, MW). This is source-code evidence about the request builder, but the CSVs do not embed the request selection. Confirm that **all five files were downloaded using that same filter** and preserve the corresponding download manifest/request evidence.

If each of the 96 values in a day is the interval-average active power in MW over its 15-minute interval, then:

[
E_D=\sum_{k=1}^{96}P_{D,k}\times0.25
=0.25\sum_{k=1}^{96}P_{D,k}\quad [\mathrm{MWh/day}]
]

For a plant:

[
E_{c,D}=0.25\sum_{g\in G(c)}\sum_{k=1}^{96}P_{g,D,k}
]

This is not yet authorized for Gold. Before calculating it, verify:
1. `Potencia Activa (MW)` is the exact parameter used for all five files.
2. The value is interval-average MW, not instantaneous MW or another statistic.
3. `fechahora` is the interval-ending timestamp and its timezone is America/Lima.
4. Each label maps to an exact COES measurement point, company, unit and plant.
5. Parent/plant aggregates and unit-level measurements are not summed together.
6. All 96 intervals are present for each entity-day; incomplete days remain missing, never zero-filled.
7. The metering boundary represents the intended generation quantity and does not double-count auxiliaries, transformers or dispatch/plant summaries.

## Important repository detail

The full-history config files are:
- `configs/coes_wide_exports_2018_2026.yaml`
- `configs/coes_wide_silver_2018_2026.yaml`

The similarly named `*_2018_2019.yaml` files remain only for isolated partition diagnostics. **Use the 2018–2026 configurations for the study's historical COES series.**

## Current state

- Five source partitions exist locally, as shown in the user screenshot.
- The 2018–2019 partition was separately inspected in this conversation.
- The other four partitions and the combined five-file history have not been read in this runtime.
- Full-period Bronze/Silver reports have not yet been generated from the local project files.
- Gold and model training remain HOLD until units, statistic, interval convention, identity and measurement boundaries are verified.

The next action is to execute the two commands above from the user's project directory, then inspect the generated `bronze_manifest.json` and `bronze_series_catalog.csv`.
