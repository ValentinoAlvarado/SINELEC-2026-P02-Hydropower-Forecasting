# Modeling variable specification — P02

**Version:** 0.1.0  
**Snapshot:** 2026-12-08  
**Timezone:** `America/Lima`  
**Forecast horizons:** D+1, D+3, D+7, D+14  
**Forecast origin:** must be fixed as an operational timestamp before building examples; no future observation may be used merely because it is present in a retrospective file.

## Governance

This specification distinguishes physical meaning from operational availability. A variable is not approved because it appears in literature or in a configuration. It must have a source, unit, spatial crosswalk, event/valid time, availability time, coverage and an origin-compatible vintage.

Evidence states:
- `PRIMARY_VERIFIED`: primary source documentation/data contract directly verifies the material claim.
- `SECONDARY_SUPPORTED`: credible secondary documentation supports the claim, but primary verification remains outstanding.
- `NOTEBOOKLM_SUMMARY_ONLY`: claim is only present in the NotebookLM synthesis.
- `INFERRED`: analytical inference, not a source-verified fact.
- `UNVERIFIED`: required evidence has not been obtained.
- `REJECTED`: invalid for the stated role under the current information contract.

## Variable decisions

### Target

| Feature | Role | Unit / grain | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| `generation_energy_mwh` / `gen_mwh` | target | MWh per plant-boundary operating day | COES daily energy export preferred; verified interval-average MW is conditional fallback | `target_available_at` must be sourced from publication/version metadata; retrieval time and interval end are not substitutes | `UNVERIFIED` for canonical target; portal field reconnaissance only | HOLD. Do not train or build Gold. |

### Known past covariates

| Feature | Role | Unit / grain | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| `gen_mwh_lag_1/2/3/7/14/28` | known_past | MWh/day per plant | approved target history | label's `available_at <= forecast_origin`; use only released versions | `UNVERIFIED` until target approved | Candidate only; construct causally after Gate A. |
| `H_up`, `H_dn`, `storage_vol` | known_past | m, m, m³; daily or native resolution | COES/ANA/generator reservoir records | event time and publication/available time both <= origin | `UNVERIFIED` | Exclude until station/reservoir identity, unit, quality, latency and plant linkage verified. |
| `Q_out_lag`, `Q_upstream` | known_past | m³/s; native/daily statistic must be specified | ANA, COES, generator | event time and available time <= origin | `UNVERIFIED` | Exclude until observed-vs-modelled status, station identity, statistic and hydraulic linkage verified. |

### Known future deterministic covariates

| Feature | Role | Unit / grain | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| day-of-week, month, day-of-year, weekend | known_future_deterministic | categorical/index per target date | calendar | deterministic and known at origin | `PRIMARY_VERIFIED` by definition | Include after target and origin semantics are fixed. |
| Fourier sine/cosine calendar terms | known_future_deterministic | dimensionless per target date | deterministic transformation | fixed periods/phase before evaluation | `INFERRED` design choice | Candidate; fit no parameters on TEST. |
| wet/dry season indicator | known_future_deterministic | categorical per target date | predeclared hydrological-season definition | season boundary fixed before evaluation | `UNVERIFIED` | Exclude until basin-specific season definition is sourced and frozen. |

### Known future forecast covariates

| Feature | Role | Unit / grain | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| NWP precipitation/temperature ensemble | known_future_forecast | mm, °C per valid day/grid or basin | archived TIGGE/ECMWF-EPS, GEFS or SENAMHI NWP | require `issue_time`, `available_at`, `valid_time`, member and lead; issue and availability <= origin | `UNVERIFIED` | Exclude from first operational model unless historical forecast vintages cover backtest origins. |
| Forecast streamflow | known_future_forecast | m³/s per valid day/station | ANA/SENAMHI or hydrological forecast provider | same vintage contract as NWP | `UNVERIFIED` | Exclude until forecast product and vintage archive are verified. |
| Planned dispatch/outage/release | known_future_forecast | MW, flag, m³/s per valid day | COES/generator schedules | issued and available <= origin; retain schedule version | `UNVERIFIED` | Exclude until schedules and issue-time history are available. |

### Past-only exogenous covariates

| Feature | Role | Unit / grain | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| observed precipitation | past_only_exogenous | mm per station/grid/day | SENAMHI station, GSMaP-NRT, IMERG Early; PISCO only after latency audit | `event_time <= origin` and `available_at <= origin`; preserve product version/revisions | `UNVERIFIED` for operational availability | Candidate only; station/basin linkage, product version, latency, coverage and license required. |
| air temperature | past_only_exogenous | °C per station/grid/day | SENAMHI; ERA5-Land for retrospective sensitivity | event and availability <= origin | `UNVERIFIED` for operational station stream | Candidate only; ERA5-Land is reanalysis and must not be treated as future NWP. |
| evaporation, PET, humidity, radiation, wind | past_only_exogenous | native physical units | SENAMHI/ERA5-Land/other documented products | event and availability <= origin | `UNVERIFIED` | Defer until source, units, product vintage, latency and spatial crosswalk are proven. |
| ENSO / Niño-3.4 | past_only_exogenous | index, monthly | authoritative climate index provider | use only values published by origin; retain release vintage | `UNVERIFIED` | Candidate only; publication calendar and revision policy required. |

### Static or versioned plant attributes

| Feature | Role | Unit | Source | Availability contract | Evidence | Decision |
|---|---|---|---|---|---|---|
| installed/effective capacity | static | MW | MINEM/COES/OSINERGMIN/generator technical sheet | metadata available_at <= origin; validity interval covers target date | `UNVERIFIED` | Do not use until scale/unit, entity identity, vintage and rights verified. |
| turbine type/count, design flow, gross/net head, commissioning year | static | categorical, count, m³/s, m, year | official technical sheets/generator | source and validity dates required | `UNVERIFIED` | Candidate; do not infer from plant name. |
| coordinates, basin area, dam/reservoir dimensions and capacities | static | degrees, km², m, m³ | ANA/OSINERGMIN/MINEM/generator/institutional geodata | spatial provenance, datum, vintage and plant/basin crosswalk required | `UNVERIFIED` | Candidate; proximity alone is not a hydraulic crosswalk. |
| regulation regime | static | categorical | technical/operational primary evidence | `metadata_available_at <= origin` and validity covers target date | `UNVERIFIED` | Exclude until documented; preserve mixed/unresolved cases. |

### Excluded or diagnostic-only variables

| Feature | Role | Reason |
|---|---|---|
| `active_power_mw_15min` | excluded from daily-energy target | MW is not MWh; integration only after interval-average statistic, unit, 96-slot coverage, timestamps and boundary are proven. |
| `dispatch_mean_mw` | excluded | CDispatch proxy is not plant-metered generation and remains a separate engineering experiment. |
| future observed/reanalysis precipitation, temperature, runoff | excluded | Retrospective observations are not forecast vintages available at origin. |
| same-day target-derived operations published after origin | excluded | Post-origin information leakage. |
| installed capacity as target | excluded | Capacity is not generated energy. |

## Minimum viable first model

Subject to Gate A, begin with target history and deterministic calendar features. Add hydrology and meteorology only when source availability and plant/basin crosswalks pass their own gates. A model with fewer verified predictors is preferable to a richer model with retrospective leakage.

## Current status

The current source registry and daily experiment configuration keep target unit, point crosswalk, measurement boundary, target availability, ANA/SENAMHI station crosswalk and training authorization unverified/false. This document freezes candidate roles and decisions; it does not promote any source to Gold.
