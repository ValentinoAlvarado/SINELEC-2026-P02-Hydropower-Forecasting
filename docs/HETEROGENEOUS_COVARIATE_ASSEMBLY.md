# P02 heterogeneous covariate assembly contract

## Purpose

Assemble physically different predictor families without flattening their semantics or leaking future information. A forecasting table has one target per fitted AutoGluon predictor; this contract concerns exogenous inputs only.

## Variable families and table grains

| Family | P02 examples | Canonical grain | AutoGluon role | Admission rule |
|---|---|---|---|---|
| Target history | daily generation energy (MWh) | entity × target timestamp | target | one approved target per predictor |
| Hydrology observations | ANA streamflow (m³/s), river stage (m), SENAMHI precipitation (mm), temperature (°C), humidity (%) | entity/station × event time × available time | past covariates | event and availability at or before origin; explicit age limit |
| Reservoir/operations observations | reservoir level (m), storage (m³), release/spill (m³/s), forced outage, available capacity (MW) | plant × event time × available time | past covariates | actual state only, available by origin |
| Retrospective gridded products | PISCO precipitation/temperature; ERA5-Land runoff/soil water | basin/AOI × valid time × product vintage | past/sensitivity only | never treated as forecast vintage |
| Forecast vintages | NWP weather, forecast flow, planned dispatch, outage or release schedule | entity/AOI × issue time × valid time | known future covariates | issue/availability ≤ origin; valid time exactly matches horizon timestamp |
| Static plant dimension | effective/installed capacity, gross head, turbine technology, regulation regime, reservoir capacity | one verified row per entity or explicit epoch | native static features where supported; otherwise validated expansion | evidence, publication vintage, validity and invariance |
| Deterministic calendar | weekday/year/month cycles and weekend | entity × target timestamp | known covariates | generated for every historical and future timestamp |

These families have different physical dimensions and temporal meaning. They must not be summed or interpreted as interchangeable targets.

## AutoGluon deployment

- Chronos-2: past plus known covariates. Do not pass native static_features; expand verified static attributes into known columns only under vintage and validity checks.
- TemporalFusionTransformer: one-row-per-item native TimeSeriesDataFrame.static_features is available in the P02 profile. Keep this table separate from the temporal frame.
- Tabular dispatch proxy: remains independent with target dispatch_mean_mw (MW), never presented as plant generation energy.
- One predictor uses one target and one prediction_length; separate horizons or targets require separate runs.

## Point-in-time rules

Past observations: `event_time <= forecast_origin AND available_at <= forecast_origin`.

Forecast vintages: `issue_time <= forecast_origin AND available_at <= forecast_origin AND valid_time == target_timestamp`.

Static metadata: `metadata_available_at <= forecast_origin` and `metadata_valid_from <= target_date <= metadata_valid_to`.

The latest eligible vintage is selected separately for every entity and valid timestamp. A future observation or retrospective reanalysis download is not a known-future covariate.

## Static-variable policy

The static dimension has one row per entity. If it includes metadata_available_at, metadata_valid_from and metadata_valid_to, the assembler checks publication time against each forecast_origin and validates that the target timestamp lies inside the effective interval. A duplicated entity is not resolved by keeping the last row. If capacity, head, turbine configuration, regulation regime or reservoir descriptors change, create a documented validity epoch/entity version.

Required static fields and evidence remain governed by the existing P02 plant cohort and static metadata contracts. Optional columns are not imputed or inferred from names. Categorical encodings must be fitted inside the chronological training fold.

## Model feature matrix and audit

`src/hydropower_forecasting/data/covariate_assembly.py` provides:

- `join_static_dimension`: validated many-to-one static-dimension join;
- `attach_past_observation_table`: entity-wise backward as-of selection with event/availability cutoffs and maximum age;
- `attach_future_forecast_vintage`: exact-valid-time latest eligible forecast selection;
- `build_feature_matrix`: explicit family composition and feature-role/coverage report.

Each source family must be configured explicitly. The assembler does not infer whether a variable is past, known or static from its name. Nulls are retained; no imputation, row deletion or fabricated values occur. Provenance/time diagnostics are reported separately from model feature columns. Static columns repeated over the panel are not AutoGluon native static_features: the existing TFT adapter must still build the separate one-row-per-item table.

## Recommended ablation

- A — autoregressive/calendar baseline.
- B — A + ANA streamflow + SENAMHI precipitation and temperature.
- C — B + reservoir and operational observations.
- D — C + archived eligible forecast vintages (NWP/forecast flow/planned operation), only where genuine vintages exist.
- E — TFT static-feature ablation: same rows, origins, target and covariate availability as the matching non-static model, adding only verified static dimensions.

Hold fixed entity cohort, forecast origins, target labels, horizons and scoring timestamps. Report predictive metrics and sample attrition from source availability. Report marginal contribution per source family; do not compare models evaluated on different easier subsets without controlling that difference.

## Current scientific boundary

This software capability does not change scientific authorization. P02's official daily MWh target, meter-to-plant identity, measurement boundary, label availability and hydrological station/basin crosswalk gates remain required. It does not activate training, download external observations or invent static values. Synthetic fixtures validate code behavior only, not SEIN forecasting performance.