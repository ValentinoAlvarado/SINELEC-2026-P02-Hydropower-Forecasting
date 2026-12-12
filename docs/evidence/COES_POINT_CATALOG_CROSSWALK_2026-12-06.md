# COES point-catalog crosswalk — recovered historical evidence

**Snapshot time:** 2026-12-06 18:04:25 UTC  
**Source:** COES WebApi point catalogue, GET /api/Mediciones  
**Disposition:** compact provenance evidence; original payloads and generated datasets remain excluded from the current Git tree.

## Recovered result

The original crosswalk run is recoverable from repository history. Its manifest and outputs were present before commit ba9e4b57dcd9d73c374844d02a099633682a8824 removed generated COES probe and inventory dumps. The immediately preceding commit was 7fb407a9aa8925b47a0492360cd8d74c4b1830a6.

| Measure | Observed result |
|---|---:|
| Point-catalog records | 177 |
| Unique point IDs in catalogue | 177 |
| Meter point IDs across 2024/2025 POST payloads | 432 |
| Exact Ptomedicodi catalogue matches | 0 |
| Unmatched meter point IDs | 432 |
| Crosswalk output rows | 432 |
| Plant identity verified | No |
| Units verified | No |
| Training authorized | No |

Every generated crosswalk row was marked NO_EXACT_POINT_CATALOG_MATCH. This is a failed identity reconciliation, not evidence that the points do not exist. The catalogue snapshot did not establish the mapping required for P02.

## SHA-256 of original downloaded payloads

The following SHA-256 values are copied from the original acquisition manifests and crosswalk manifest, not recomputed from this compact summary:

| Original artifact | Records / rows | SHA-256 |
|---|---:|---|
| COES point catalogue, coes_measurement_points.json | 177 | c294403263e12620ff0f04b0f43fbca02f6bb13f5ff195447e700f040083f072 |
| coes_medidores_generacion_2024.json (GET) | 954 | 6207b8fc76154a05abac7b3229cad8b2fdca2d381fc8818980cc2d064d8b0c87 |
| coes_medidores_generacion_2025.json (GET) | 973 | f65d44d1f3b0ca0824ded15abc70f779578564eee9df57c39d6ae1fa2ffe5207 |
| coes_medidores_generacion_post_2024.json (POST) | 954 | 1d222df8f6e969c4bde9babadc13474e52d3850ee8864b5ca1f52874e2f9ec46 |
| coes_medidores_generacion_post_2025.json (POST) | 973 | 42d8f17e7841ba99462bc49ebef92f88d0f67654d788d0afafa94f6f00032c48 |

The crosswalk CSV was historically committed as outputs/multisource_inventory/crosswalk/coes_point_catalog_crosswalk.csv; its Git blob SHA in the historical tree is 1fcc04c44aafa4ab0288f9d623783d80e1110e3e. The original crosswalk manifest and summary blobs are also recoverable from the parent tree.

## Historical manifest fields

- retrieved_at_utc: 2026-12-06T18:04:25.296258+00:00
- source_url: https://appserver.coes.org.pe/waMediciones/api/Mediciones
- http_status: 200
- catalog_records: 177
- catalog_unique_point_ids: 177
- meter_unique_point_ids: 432
- exact_catalog_matches: 0
- unmatched_meter_point_ids: 432
- crosswalk_rows: 432
- plant_identity_verified: false
- units_verified: false
- training_authorized: false

The historical meter files referenced by the manifest are the 2024 and 2025 POST snapshots. A point catalogue match, even if later obtained, would establish only a point-to-catalogue relation; company, generating unit, central, boundary, temporal semantics, engineering units and research-use permission still require their own evidence.

## Reproducibility and retention policy

- Original large JSON payloads and generated crosswalk datasets are intentionally not reintroduced into the current Git tree.
- Their original file hashes, counts, source URL, retrieval timestamp, and Git recovery point are preserved here.
- To inspect an original object, retrieve its path from commit 7fb407a9aa8925b47a0492360cd8d74c4b1830a6; do not regenerate a replacement and represent it as the same historical snapshot.
- The current P02 identity and Gold gates remain HOLD until a date-resolved, exact and independently verified mapping is available.
