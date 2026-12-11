# P02 — AutoGluon daily model matrix and execution contract

**Target:** `generation_energy_mwh` (MWh/day)  
**Frequency:** `1D`, `America/Lima`  
**Main horizons:** D+1, D+3, D+7; optional D+14  
**AutoGluon:** `autogluon.timeseries==1.6.3`

## 1. Model profiles

| Profile | AutoGluon model | Past covariates | Known future | Static features | Role |
|---|---|---|---|---|---|
| `configs/experiment_daily_mwh_autogluon.yaml` | Chronos-2 | Yes | Yes | Time-expanded verified static metadata only | Pretrained reference model; zero-shot by default |
| `configs/experiment_daily_mwh_autogluon_tft.yaml` | TemporalFusionTransformer | Yes | Yes | Native `TimeSeriesDataFrame.static_features` | Multivariate deep-learning challenger with plant metadata |

Both profiles consume the same target panel and scientific gates. They are separate fitted predictors; do not pool their outputs before scoring. Their configurations may differ in architecture-specific parameters, but the evaluation origin, target, cohort and horizon window must match.

The AutoGluon model zoo distinguishes these capabilities. Chronos-2 supports past and known covariates but not native static features; TemporalFusionTransformer supports past, known and static features. References:
- https://auto.gluon.ai/1.6/tutorials/timeseries/forecasting-model-zoo.html
- https://auto.gluon.ai/stable/api/autogluon.timeseries.TimeSeriesDataFrame.html
- https://auto.gluon.ai/stable/api/autogluon.timeseries.TimeSeriesPredictor.html

## 2. Feature roles and data structures

### Past-only

The daily model profile selects observed ANA streamflow, SENAMHI daily precipitation and daily mean air temperature. Their values may enter only when both `event_time <= forecast_origin` and `available_at <= forecast_origin`.

Reservoir level/storage/release/spill, river stage, humidity, outages, available capacity and actual dispatch remain candidates, not automatically selected columns. A variable becomes a past covariate only after source semantics, unit, entity/basin linkage, cadence, coverage and availability pass.

PISCOp precipitation and ERA5-Land reanalysis are retained in the retrospective sensitivity class until operational release vintage and historical availability are established. PISCO-ARNOVIC is a modelled naturalized-flow product, not observed regulated inflow; its negative values and basin/plant linkage remain HOLD. None of these are silently promoted into the operational feature matrix.

### Known future

Calendar harmonics, month, weekday and weekend are deterministic and generated for every future target timestamp. NWP precipitation/temperature, forecast streamflow, planned dispatch/outage/release are disabled until each forecast vintage records `issue_time`, `available_at`, `valid_time`, `source_ref`, and satisfies the origin-time contract.

### Static / versioned

TFT's initial native static features are:
- required: `regulation_regime`, `effective_capacity_mw`, `gross_head_m`;
- optional: `installed_capacity_mw`, `useful_reservoir_capacity_m3`, `turbine_type`, `basin_area_km2`, `technology`.

Required static attributes must be verified, sourced, finite/valid and constant within each `item_id`. Optional attributes are admitted only when complete and constant; otherwise their omission is written to the run manifest. There is no automatic imputation. Metadata needs `metadata_available_at <= forecast_origin` and validity spanning the target date. Current December 2026 ficha snapshots cannot be backfilled into historical origins 2018–2026 without historical version evidence.

Chronos-2 cannot receive this table as a native static feature input. Its profile uses the existing controlled adapter to expose approved static values as time-expanded known covariates. This is not labelled native static support.

## 3. Temporal evaluation

- Each `TimeSeriesPredictor` contains one target and one `prediction_length`.
- D+1, D+3 and D+7 execute sequentially and share the same 7-day terminal holdout/origin.
- D+14 is optional and is executed only if all entities support a common 14-day holdout and the causal training history remains eligible.
- The final D+H metric scores exactly lead H, not the mean of all intermediate forecast days.
- Historical labels are admitted into training only when `target_available_at <= forecast_origin`.
- The holdout target is used only for external scoring; it never reaches `fit`, tuning or model selection.
- No random split, target interpolation or missing-target imputation is allowed.

## 4. Reusable code and execution order

All processing and auditing remain in reusable modules and CLIs. Notebooks orchestrate commands and display their JSON/CSV outputs; do not implement joins, parsing, imputation, feature engineering or model fitting logic in notebook cells.

| Order | CLI / module | Purpose | Notebook |
|---|---|---|---|
| 1 | Existing acquisition and Bronze/Silver scripts | Retrieve/reuse source evidence and normalize with manifests | 01 |
| 2 | Existing COES technical sheet / identity / hydromet scripts | Assess static attributes and maintain explicit crosswalk gates | 01 and 02 |
| 3 | `scripts/audit_multisource_readiness.py` | Summarize acquisition, normalization, crosswalk and target gates | 02 and 03 |
| 4 | `scripts/audit_autogluon_runtime.py --config <profile.yaml>` | Verify Python, AutoGluon, PyTorch, CUDA, free RAM and free VRAM | 03 |
| 5 | `scripts/audit_autogluon_daily_panel.py --config <profile.yaml>` | Run panel QC and write quality/missingness/calendar-gap reports without modifying rows | 03 |
| 6 | `scripts/train_autogluon_timeseries.py --config <profile.yaml> --all-horizons` | Fit each predeclared horizon sequentially, only after scientific gates pass | 03 |

Training defaults to OFF in Notebook 03. Set `RUN_AUTOGLOUON_TIME_SERIES=True` only after all data, runtime and scientific gates are approved. Set `FORCE_RETRAIN=True` only to bypass a matching completed-run cache. Otherwise the trainer reuses a completed run only when the data and config hashes, model, horizon and model directory all match.

## 5. Runtime guardrails

The runtime audit and trainer check a minimum of 2.5 GiB available system RAM and 1.5 GiB free GPU VRAM by default. These are conservative startup guards, not claims that a given architecture will always fit or finish within its time limit. The model profiles are configured to train sequentially, with bounded per-fit time limits and no AutoGluon ensemble of multiple heavyweight models. A low-memory or CUDA failure must stop before `fit`; do not retry with all CPU cores or launch both architectures concurrently.

## 6. Current authorization

The profiles and CLIs are executable, but profile configuration is not training authorization. The target registry, official measurement boundary, source-series-to-unit/plant identity, target publication availability, and hydrological station/basin crosswalk must pass their evidence gates. At the current recorded project state, canonical daily Gold and official training remain HOLD. A blocked run is an intended governance outcome, not a model failure and not a reason to relax the contract.
