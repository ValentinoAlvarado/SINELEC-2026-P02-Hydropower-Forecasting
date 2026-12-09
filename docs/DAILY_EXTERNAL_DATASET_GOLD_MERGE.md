# P02 — External time-varying datasets and daily Gold candidate merge

## Architecture decision

External predictors are not part of the COES static technical-sheet dimension. Each product keeps its own RAW/Bronze/Silver lineage and immutable dataset identity. Notebook 02 assembles the time-varying Silver records with the canonical daily target at an explicit forecast origin. The result is a **candidate Gold feature panel**, not an authorization to train.

The merge is origin-indexed. A feature is eligible for a forecast row only when it was genuinely observable or published by that row's `forecast_origin`. A daily value downloaded today is not automatically a historically available feature.

## Identity model

Every standardized external record preserves:

- `dataset_id`: immutable product identity; includes product version and, where applicable, vintage (e.g. IMERG Early/Late/Final).
- `source_id`: provider/product-family namespace.
- `source_record_id`: unique source-native record key, not a generated row number.
- `spatial_id` and `spatial_id_type`: approved spatial support used by the panel join. For grids this is the basin AOI ID after spatial aggregation.
- `source_spatial_id_type` and `source_spatial_ids`: native provider spatial-key type and a JSON array of all native station/grid/reach IDs contributing to the standardized record.
- `entity_key`: the target column used for joining that dataset (normally `basin_id` for hydrometeorology; `canonical_plant_id` only for plant-specific data).
- `entity_id`: identifier in that target key's namespace.
- `crosswalk_id`, `crosswalk_version`, `crosswalk_evidence_ref`, `entity_mapping_method`: evidence for the spatial/entity mapping.
- `variable`, `value`, `unit`: unambiguous measurement value and unit.

The target panel remains plant-level and can contain several plants with the same `basin_id`. The builder maps each source by the source record's declared `entity_key` and retains the original plant row using an internal row key. A basin covariate is therefore replicated to the relevant plant rows without aggregating or collapsing the plants.

A station/grid/reach identifier is never silently replaced with a plant identifier. Multiple stations or grid cells cannot be reduced to one basin value by this merge. If spatial aggregation is needed, it must be performed upstream using a documented basin polygon/AOI, method, weights, missing-cell policy, and contributor list. The daily panel builder rejects multiple spatial IDs per entity unless the input has already been explicitly aggregated to one spatial support.

## Temporal contracts

### Observations, analyses, reanalysis and modelled hydrology

Rows require `observed_at` and `available_at`. The builder performs an as-of join and permits a value only when both timestamps are no later than `forecast_origin`. The registry's `product_class` preserves the scientific distinction between gauge observations, gridded precipitation/temperature estimates, satellite estimates, hydrological model simulations and reanalysis. These are not interchangeable measurements.

For products without a defensible historical publication/availability timestamp, retrospective values remain diagnostic only; they must not be backdated by setting `available_at = observed_at`.

### Forecasts

SEAS5 rows require `forecast_issue_at`, `available_at`, `ensemble_member` and `valid_time`. For each target row the builder selects the latest forecast issue that was actually issued and available by the origin, then averages only the members from that selected issue. It preserves issue time, availability, member count and spatial/crosswalk provenance. It does not combine different issues or vintages.

Forecast origin must precede target date in `America/Lima`. Daily `valid_time` in the standardized forecast file is interpreted as a UTC calendar date; a source adapter must normalize daily conventions before writing Silver.

## Registry of external products

The machine-readable registry is `configs/daily_external_sources.yaml`. It records immutable IDs, product classes, spatial keys, target entity-link keys, variables, temporal schema and acquisition status.

| Product | dataset_id | Class / schema | Native spatial key | Target join key |
|---|---|---|---|---|
| ANA SNIRH | `ana_snirh_station_observations` | Gauge observations / observation | `station_id` | `basin_id` |
| SENAMHI stations | `senamhi_station_observations` | Station observations / observation | `station_id` | `basin_id` |
| PISCOp v3.0 daily | `senamhi_piscop_v3_daily_precipitation` | Gridded precipitation analysis / observation schema | `grid_cell_id` | `basin_id` |
| PISCOt v1.2 | `piscot_v1_2_daily_temperature` | Gridded temperature analysis / observation schema | `grid_cell_id` | `basin_id` |
| PISCO-ARNOVIC v1.1 | `pisco_arnovic_v1_1_simulated_streamflow` | Hydrological model simulation / observation schema | `river_reach_id` | `basin_id` |
| ERA5-Land | `era5_land_reanalysis` | Reanalysis / observation schema | `grid_cell_id` | `basin_id` |
| SM2RAIN-ASCAT v2.1.2 | `sm2rain_ascat_v2_1_2` | Satellite precipitation estimate / observation schema | `grid_cell_id` | `basin_id` |
| GSMaP v8 | `gsmap_v8` | Satellite precipitation estimate / observation schema | `grid_cell_id` | `basin_id` |
| GPM IMERG V07 Early | `gpm_imerg_v07_early` | Satellite estimate / observation schema | `grid_cell_id` | `basin_id` |
| GPM IMERG V07 Late | `gpm_imerg_v07_late` | Satellite estimate / observation schema | `grid_cell_id` | `basin_id` |
| GPM IMERG V07 Final | `gpm_imerg_v07_final` | Retrospective satellite estimate / observation schema | `grid_cell_id` | `basin_id` |
| ECMWF SEAS5 | `ecmwf_seas5_forecast` | Seasonal ensemble forecast / forecast | `grid_cell_id` | `basin_id` |
| COES daily target | `coes_official_daily_generation` | Official target / target | `measurement_point_id` | `canonical_plant_id` |

A catalogue entry is not proof that data have been acquired. Status fields remain explicit. In particular, PISCOp licensing/acquisition, ERA5-Land access/AOI, ANA/SENAMHI time-series exports, and SEAS5 historical operational vintages remain gates. The registry does not fabricate data or trigger downloads.

## Standardized Silver input contracts

Observation CSVs contain at least:

```text
dataset_id,source_id,source_record_id,entity_key,entity_id,
spatial_id,spatial_id_type,source_spatial_id_type,source_spatial_ids,
crosswalk_id,crosswalk_version,crosswalk_evidence_ref,
entity_mapping_method,variable,value,unit,
observed_at,available_at
```

Forecast CSVs use the same identity/provenance fields and replace the event timestamp with:

```text
forecast_issue_at,available_at,ensemble_member,valid_time
```

The `dataset_id` and `source_id` must match the registry. `source_spatial_id_type` must match the native key declared by the registry; `spatial_id_type` must be one of that product's approved panel spatial types (for gridded products, normally `basin_aoi_id`). `source_spatial_ids` retains the contributing native IDs. `entity_key` and variable names are checked against the registry. Every row needs crosswalk evidence. A single `entity_id × available_at` may not have duplicate records for one dataset/variable; any aggregation is performed and documented upstream.

## Current implementation

- `configs/daily_external_sources.yaml`: product registry and acquisition/readiness gates.
- `src/hydropower_forecasting/data/daily_external_panel.py`: row-contract validation, registry validation, causal as-of joins, forecast vintage selection, entity-key-specific merging and hash manifests.
- `scripts/build_daily_external_candidate_panel.py`: command-line interface.
- Notebook 02: shows the registry; accepts standardized Silver observation/forecast file paths; checks dataset IDs and target entity columns; reuses output only when target, every source file, registry and output hashes match.
- Notebook 03: reuses a completed AutoGluon run only if Gold/config hashes and horizon model artifacts are unchanged.

The current COES daily candidate contains `source_series_id` and `generation_energy_mwh_candidate`, not a verified `canonical_plant_id` and `generation_energy_mwh`. It cannot be silently substituted as the canonical target. The external panel remains skipped/blocked until an official target and crosswalked external series exist.

## Gold promotion gates

1. Acquire source-native records and preserve immutable originals/checksums.
2. Confirm product/version/vintage, licence, variable definitions, units, spatial reference, period and coverage.
3. Version station/grid/reach-to-basin crosswalks with documentary or hydrographic evidence.
4. For gridded sources, precompute and document basin AOI aggregation; preserve cell contributor IDs, weights, and missing-cell treatment.
5. Establish historical `available_at` for observations/reanalysis/simulations, or retain those products as retrospective diagnostics.
6. For forecasts, retain issue time, operational availability, lead, member, valid time and product vintage.
7. Keep gauge observations separate from satellite estimates, modelled hydrology and reanalysis; compare overlapping precipitation products through ablation rather than stacking indiscriminately.
8. Verify COES meter/measurement-point identity, target quantity, engineering unit, measurement boundary, interval semantics and target availability.
9. Only then promote the origin-indexed candidate panel into the Gold contract and authorize chronological training.

No source in the registry is promoted just because it has a stable ID. Gold and training remain HOLD until all target, spatial, temporal, rights and quality gates pass.
