# Exploratory model training on COES daily-energy candidates

## Role

This benchmark creates the first fitted machine-learning model over the
2018–2026 COES candidate daily-energy panel. It is deliberately separated from
the canonical P02 Gold and scientific training path.

It predicts `generation_energy_mwh_candidate` at the exact
`source_series_id` grain. It does not identify plant or generating unit,
aggregate parent/child meters, establish target publication availability, or
use hydrological covariates.

## Prerequisites

First build and validate the five-partition interval Silver panel. Then build
daily candidate values using the existing corroborated-candidate semantics
manifest:

    python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
    python scripts/build_coes_interval_silver.py --config configs/coes_interval_silver_2018_2026.yaml
    python scripts/build_coes_daily_energy_candidates.py --semantics-manifest configs/coes_interval_semantics.corroborated.yaml

Before rebuilding Silver, inspect whether `data/processed/coes_interval_silver_2018_2026/silver_manifest.json` already exists. If it exists, validate/reuse it; do not overwrite a valid expensive build. Only run the Bronze/Silver build commands when the required outputs are absent or their input hashes/configuration are stale. The daily candidate builder must produce a valid SHA-256 manifest with
`semantics_status: CORROBORATED_CANDIDATE` or `VERIFIED`.

## Train

From the repository root:

    python scripts/train_coes_daily_candidate_exploratory.py

Default horizons are D+1, D+3 and D+7. Optional D+14:

    python scripts/train_coes_daily_candidate_exploratory.py --horizons 1 3 7 14

The script:
- requires at least 365 valid candidate days per source series;
- constructs direct horizon examples from the previous 1/7/14/28 daily values and rolling means;
- uses only observations completed before the forecast-origin midnight;
- uses deterministic calendar features and source_series_id one-hot encoding;
- uses a chronological 80/20 split by forecast-origin date; all training labels must fall strictly before the model-fit cutoff and all test forecast origins begin at or after that cutoff;
- trains one ExtraTrees model per horizon;
- compares against persistence (lag 1) and seasonal-naive (lag 7);
- writes model files, holdout predictions and a SHA-256-linked run manifest under `outputs/exploratory_candidate_models/`.

No target or covariate imputation is performed. Rows without all required lags and a valid target are excluded from supervised examples and counted in the input-level diagnostics.

## Interpretation

Reported errors are in **candidate units**, not verified MWh. This is a retrospective engineering benchmark, not an operational as-of-origin backtest, because historical target publication availability is not established.

The output explicitly records:

- `official_training_authorized: false`
- `gold_authorized: false`
- `operational_as_of_origin_validity: NOT_ESTABLISHED_TARGET_AVAILABLE_AT_MISSING`
- no hydrological covariates used.

The benchmark is useful to verify the data/model stack, establish persistence baselines, quantify forecasting signal and identify weak series. It must not be presented as the final hydrology-conditioned P02 model or as a verified plant-generation forecast.
