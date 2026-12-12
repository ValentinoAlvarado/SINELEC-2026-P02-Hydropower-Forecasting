# Institutional station observations → basin-level Silver

Use scripts/import_institutional_export.py to register an authorized ANA/SENAMHI station export and scripts/normalize_institutional_export.py to produce immutable, provenance-preserving station Silver.

Before a station record can be linked to a basin, create a row in data/interim/institutional_crosswalk/institutional_crosswalk.csv using templates/institutional_crosswalk_template.csv. A station edge must have:

- source_system and exact source_entity_id matching the normalized source station;
- relationship=ana_station_to_basin or senamhi_station_to_basin;
- status=VALIDATED;
- crosswalk_id and crosswalk_version;
- basin_id, hydrographic evidence reference, reviewer and review timestamp;
- an allowed hydrographic/documentary method;
- explicit valid_from and valid_to.

Nearest-distance-only and name-only links are not accepted. A crosswalk edge is selected using the observation event date in the station's declared source timezone. Overlapping validity intervals for one station fail closed. Observations without a validated edge or outside its validity interval are written to a separate unresolved CSV and are not joined to a basin.

Build standardized station records:

    python scripts/build_institutional_station_panel_silver.py --normalized-silver <NORMALIZED.csv> --crosswalk data/interim/institutional_crosswalk/institutional_crosswalk.csv

The output is basin-keyed (entity_key=basin_id) while preserving the native station identifier in spatial_id/source_spatial_ids. This edge does not claim that the station is a plant sensor. The resulting Silver remains a candidate: missing historical available_at, missing measurements, source rights, product-specific panel_eligible, freshness, and forecast-origin compatibility must be checked independently.

PISCOp and ERA5-Land have the separate gridded-to-basin route in scripts/build_gridded_hydromet_silver.py. Supply an official WGS84 basin AOI and an explicit variable/temporal mode. Their manifests deliberately keep available_at unestablished, so retrospective basin series do not automatically become causal backtest features.


## Gridded PISCOp / ERA5-Land basin Silver

The GeoJSON AOI passed to scripts/build_gridded_hydromet_silver.py must provide, for every feature, entity_id, basin_id, aoi_id (or basin_id), crosswalk_status=VALIDATED, crosswalk_id, crosswalk_version, crosswalk_evidence_ref, and entity_mapping_method. Here, entity_id is the canonical join value that must match the target panel's basin_id column; basin_id preserves the source-native hydrographic identifier; aoi_id identifies the polygon used for spatial aggregation. These three identifiers are retained separately. Candidate or held AOI crosswalks are rejected; only the explicitly validated mapping is accepted. The builder preserves:

- the registry dataset_id and source_id;
- one deterministic source_record_id per basin, variable, source valid time and RAW checksum;
- basin_aoi_id as the aggregated spatial identifier;
- native grid-cell centre IDs in source_spatial_ids;
- the AOI crosswalk ID/version/evidence and geodesic aggregation method.

The output still has available_at empty and training_authorized=false. Do not add it to the daily causal observation inputs until the historical release/availability vintage and maximum event age are supported by source documentation. This Silver is suitable for spatial aggregation and retrospective profiling only until that gate is cleared.
