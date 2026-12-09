# P02 — Daily external datasets and Gold merge contract

## Decision

External covariates are time-varying records. Do not append their columns to the COES static technical-sheet dimension. Keep each source in its own RAW/Bronze/Silver lineage, then assemble a daily candidate feature panel at the forecast origin. The target and covariates meet only through an evidence-backed canonical entity key and date/valid time.

## Stable identifiers

Every external row preserves four distinct identities:

- `dataset_id`: immutable product/dataset identity, including version and vintage where applicable.
- `source_id`: provider/product family namespace used for feature prefixes.
- `source_record_id`: unique source-native observation/forecast record (not a generated row number).
- `spatial_id`: source-native station, grid-cell, river-reach, or measurement-point identifier.

A separate `entity_id` is the canonical plant or basin key supplied by an approved, evidence-backed crosswalk. It must never be inferred from nearest distance or fuzzy name matching. Preserve the original spatial ID and crosswalk version/evidence in Silver.

## Temporal schemas

Observation covariates require `observed_at` and `available_at`. A value can be used only if both are no later than `forecast_origin`. Download time is not a substitute for historical publication/availability time.

Forecast covariates (SEAS5) require `forecast_issue_at`, `available_at`, `ensemble_member`, and `valid_time`. Select only forecast runs issued and available by the origin, with valid time matching the target date. Preserve the ensemble dimension and issue vintage.

The daily target contract is `canonical_plant_id × target_date`, target `generation_energy_mwh` in MWh/day, with explicit `forecast_origin`. The current H1-H96-derived value remains a candidate and cannot be silently substituted for the canonical target.

## Dataset identity registry

See `configs/daily_external_sources.yaml`. It gives each product a stable `dataset_id`, a source namespace, record-key recipe, spatial key and temporal schema.

| Product | dataset_id | Native spatial ID | Kind |
|---|---|---|---|
| ANA SNIRH station observations | `ana_snirh_station_observations` | `station_id` | observation |
| SENAMHI station observations | `senamhi_station_observations` | `station_id` | observation |
| PISCOp v3 daily precipitation | `senamhi_piscop_v3_daily_precipitation` | `grid_cell_id` | observation |
| PISCOt v1.2 | `piscot_v1_2_daily_temperature` | `grid_cell_id` | observation |
| PISCO-ARNOVIC v1.1 | `pisco_arnovic_v1_1_simulated_streamflow` | `river_reach_id` | modelled observation |
| ERA5-Land | `era5_land_reanalysis` | `grid_cell_id` | reanalysis |
| SM2RAIN-ASCAT v2.1.2 | `sm2rain_ascat_v2_1_2` | `grid_cell_id` | observation |
| GSMaP v8 | `gsmap_v8` | `grid_cell_id` | observation |
| IMERG V07 | `imerg_v07` | `grid_cell_id` | observation; Early/Late/Final require distinct vintage IDs |
| SEAS5 | `ecmwf_seas5_forecast` | `grid_cell_id` | forecast |

## Current implementation

`src/hydropower_forecasting/data/daily_external_panel.py` validates source identifiers, source-native record IDs, units, spatial IDs, event/availability times, and forecast vintage fields. The CLI is `scripts/build_daily_external_candidate_panel.py`.

The builder refuses the current COES daily candidate as a canonical target because it has `source_series_id` and `generation_energy_mwh_candidate`, not a verified `canonical_plant_id` and `generation_energy_mwh`. It also requires explicit `forecast_origin`. This is intentional: current series-to-unit links and meter boundaries are still candidates.

## Promotion gates

1. Acquire and checksum source-native data; catalogue entries alone are not data.
2. Confirm product version, licence, units, temporal semantics, coverage and spatial reference.
3. Preserve provider IDs and a versioned station/grid/reach-to-basin/plant crosswalk.
4. Establish historical `available_at` or forecast issue/availability timestamps.
5. Aggregate gridded sources to approved basin AOIs using a documented method; do not pick nearest grid cell as a plant link.
6. Keep ANA/SENAMHI gauge observations distinct from PISCO-ARNOVIC simulated streamflow and ERA5-Land reanalysis.
7. Compare overlapping precipitation products by ablation; do not stack all products by default.
8. Gold remains HOLD and training remains disabled until the canonical COES target and all entity/causal/rights gates pass.
