# Project, repository and data inventory — 2026-12-08

## Scope and method

This inventory describes the remote GitHub branch `feature/coes-meter-export-ingestion-gate` at HEAD `a6f87a38bc37bac37f82859a9d8056eaaae8d0d6`. It is not a claim that the local workstation filesystem was inspected. The Git tree, branch metadata, tracked configuration, source code, manifests and the GitHub Actions run associated with this commit were inspected through GitHub.

Repository: https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting
Default branch: `main`
Working branch: `feature/coes-meter-export-ingestion-gate`
HEAD at inspection: `a6f87a38bc37bac37f82859a9d8056eaaae8d0d6`
HEAD commit: `fix: validate markdown cells in COES audit notebook`
Repository permissions observed: pull/push/admin.
Branch protection observed: disabled.

## Repository inventory

The recursive Git tree at the inspected HEAD contains 304 tracked blobs, including:
- 60 files under `docs/`
- 41 files under `src/`
- 65 files under `scripts/`
- 60 files under `tests/`
- 4 principal notebooks under `notebooks/`

The repository already includes COES wide-export, SICOES, daily-panel, source-inventory, crosswalk, covariate, AutoGluon and evaluation components. This work should extend those components rather than create parallel pipelines.

## CI baseline

GitHub Actions workflow `quality`, run #783, associated with the inspected HEAD and a push event, completed with conclusion `success`. This is the remote CI result observed for this exact HEAD. It does not establish local data availability or scientific target validity.

## Data availability and provenance

### Tracked data tree

The tracked `data/raw/` tree contains only:
- `data/raw/.gitkeep`
- `data/raw/README.md`

The README explicitly instructs users to place original COES/ANA/SENAMHI files locally and notes that local source files are ignored by Git. Consequently, the five COES wide CSV partitions are not present in the remote Git tree at this HEAD.

### COES wide exports

The repository configuration `configs/coes_interval_silver_2018_2026.yaml` expects:
- `data/raw/coes/energy_daily/2018-2019.csv`
- `data/raw/coes/energy_daily/2020-2021.csv`
- `data/raw/coes/energy_daily/2022-2023.csv`
- `data/raw/coes/energy_daily/2024-2025.csv`
- `data/raw/coes/energy_daily/2026.csv`

The source manifest records five local partitions as user-confirmed, but this remote runtime cannot inspect their bytes. Only the 2018–2019 partition has a historical fingerprint documented in `docs/evidence/COES_2018_2019_WIDE_EXPORT_AUDIT_2026-12-08.md`: 89,918,425 bytes, SHA-256 `f17b30bc90097cb685e292a7f55026a5a03e73a49761891701397917be06af11`, 70,080 rows and 173 measurement columns. That report explicitly limits its scope to that partition and says the full five-file audit has not been run.

The Silver output directory is not represented by tracked data files in the Git tree. It must be regenerated from the five local inputs.

### COES daily-energy candidate

The file `data/manifests/external/phase3_dataset_readiness_2026-12-08.json` records:
- no source-authenticated canonical daily-energy target;
- no approved plant cohort or plant-meter crosswalk;
- unresolved quantity/unit/boundary, full-day coverage and target availability.

The document `docs/evidence/COES_DAILY_ENERGY_PORTAL_RECONNAISSANCE_2026-12-07.md` records a read-only inspection of the COES Medidores de Generación portal. The visible table included a candidate `Total Energía Activa (MWh)` field and 96 intraday columns, but no original CSV bytes, checksum, reproducible export, formal measurement-boundary evidence or publication timestamp were preserved. This is reconnaissance, not a Bronze acquisition.

### SICOES

The readiness manifest records a source-native SICOES acquisition artifact and source-native interval/daily staging. It also records unresolved interval statistic/unit, interval boundary, meter-to-plant identity and availability. SICOES remains a separate source contract from the wide Portal COES export.

### Other sources

The readiness manifest records:
- ANA SNIRH: endpoint timeout/status artifact; no station catalogue or time series.
- SENAMHI station observations: authorized registration/export and station selection required.
- OSINERGMIN hydro inventory: acquired historical-vintage artifact, with semantic, scale, rights and identity holds.
- MINEM installed capacity: acquired artifact, with capacity unit and validity-period holds.
- PISCO v3: public record identified; file acquisition and spatial/temporal availability audits pending.
- ERA5-Land: credentials/terms/AOI blocked; retrospective reanalysis, not a future forecast.
- GSMaP and IMERG: registration/credentials and product-vintage/terms gates pending.
- SEAS5: hindcast vintage, issue-time and availability checks pending.

These statuses are the source-registry snapshot, not a claim of current external service availability.

## Existing implementation to preserve

Relevant existing assets include:
- COES interval Silver: `src/hydropower_forecasting/data/coes_interval_silver.py`, `scripts/build_coes_interval_silver.py`
- Series screening/audit: `src/hydropower_forecasting/data/coes_series_screening.py`, `src/hydropower_forecasting/data/coes_series_audit.py`
- SICOES staging: `src/hydropower_forecasting/data/coes_sicoes_silver.py`, `scripts/build_sicoes_hydro_daily_profiles.py`
- Daily panel: `src/hydropower_forecasting/data/daily_panel.py`, `scripts/build_daily_mwh_panel.py`
- Target governance: `configs/autogluon_target_registry.yaml`, `configs/experiment_daily_mwh_autogluon.yaml`
- Quality workflow: `.github/workflows/quality.yml`

The daily panel configuration is disabled for canonical Gold and labels the legacy interval-power route as validation-only. The target registry explicitly keeps the daily energy target on HOLD.

## Reproduction commands (local workstation)

Run from the repository root after confirming all five inputs exist and their hashes match the acquisition manifest:

```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
python scripts/build_coes_interval_silver.py --config configs/coes_interval_silver_2018_2026.yaml
python scripts/analyze_coes_series_readiness.py
python scripts/build_coes_series_audit.py
```

Do not treat command availability as proof of execution. These commands have not been run in this remote GitHub inspection environment.

## Blocking inputs for the next reproducible local run

1. The five original wide CSV partitions, accessible in the working checkout.
2. Original acquisition/export metadata for each partition: exact COES page/API, filters, parameter code and label, unit, statistic, timestamp convention, retrieval time and checksum.
3. The original daily-energy portal CSV export with the `Total Energía Activa (MWh)` field, plus filters and retrieval metadata.
4. COES evidence defining point identity, physical measurement boundary, daily aggregation and target publication/availability.
5. Approved plant-to-meter and station-to-basin-to-plant crosswalks.

## Decision

The repository is structurally mature enough to continue implementation and testing, but the remote checkout is data-light by design. The present evidence supports continuing source contracts, data validators, forensic tooling and synthetic-only unit tests. It does not support canonical Gold, empirical training, performance claims or a final model.

Gold: `HOLD`.
Training: `HOLD`.
Global project status at this snapshot: `BLOCKED_BY_DATA_EVIDENCE`.
