# COES generation-meter API — payload-level audit

**Audit date:** 2026-12-07  
**Scope:** preserved GET and POST responses for api/MedidoresGeneracion?fechaInicio=YYYY-01-01, 2024 and 2025.  
**Decision:** the endpoint is reachable and returns structured 96-slot profiles, but the preserved payloads are not yet a date-resolved generation time series and cannot support the daily MWh target.

## 1. Historical acquisition and retention

The original GET/POST response files and associated diagnostics were committed under outputs/coes_generation_probe/ and later removed from the current tree as generated/raw data during commit ba9e4b57dcd9d73c374844d02a099633682a8824. The files remain recoverable from the parent commit 7fb407a9aa8925b47a0492360cd8d74c4b1830a6.

Their counts, source hashes and identity conclusion are retained in docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md. The current branch intentionally does not re-add the multi-megabyte payloads to Git.

| Method/year | HTTP | Records | Distinct point IDs | Raw SHA-256 |
|---|---:|---:|---:|---|
| GET 2024 | 200 | 954 | 426 | 6207b8fc76154a05abac7b3229cad8b2fdca2d381fc8818980cc2d064d8b0c87 |
| GET 2025 | 200 | 973 | 432 | f65d44d1f3b0ca0824ded15abc70f779578564eee9df57c39d6ae1fa2ffe5207 |
| POST 2024 | 200 | 954 | 426 | 1d222df8f6e969c4bde9babadc13474e52d3850ee8864b5ca1f52874e2f9ec46 |
| POST 2025 | 200 | 973 | 432 | 42d8f17e7841ba99462bc49ebef92f88d0f67654d788d0afafa94f6f00032c48 |

The point-catalogue snapshot used in the exact-key crosswalk contained 177 records and 177 unique point identifiers. None of the 432 distinct meter point IDs matched exactly. Do not interpret this as absence of those points from COES; the snapshot did not establish their identity relation.

## 2. What the API actually returned

### GET

The GET snapshots contain Ptomedicodi, TptoMediCodi, tptomedinomb, tipoinfocodidesc and H1…H96. The documented H slots are quarter-hour positions: H1 ends at 00:15 and H96 at 00:00. Measurement descriptions include POTENCIA ACTIVA GEN and POTENCIA REACT GEN. The GET response does not supply the date-resolved identity/period fields needed to construct a dated panel. The GET API help also does not declare the engineering unit or statistic of the H values.

### POST — schema advertises fields, payload does not populate them

The POST help schema advertises Medifecha, Central, Equinomb, Emprnomb, Emprcodi, Equicodi, Fenergnomb, Tgenernomb, FechaFila and DatePeriodo.

However, the actual preserved POST payloads do not populate these identity/time fields:
- 2024: all 954 rows have null Central, Equinomb, Emprnomb, Fenergnomb, Tgenernomb and Medifecha; Emprcodi and Equicodi are zero in every row.
- 2025: same result for all 973 rows.
- FechaFila and DatePeriodo are populated as sentinel 0001-01-01T00:00:00 in every row, not as operational dates.
- Meditotal is null in every row; PotenciaActiva is zero in every row.
- The useful populated fields remain the point code, measurement-type description/code and 96 interval values.

A field being present in the published DTO schema is not proof that the endpoint populates it.

## 3. Consequence for the study

This is a successful API acquisition but an unsuccessful target-data acquisition.

The returned H1–H96 arrays must currently be treated as undated source-native quarter-hour profiles, not as a continuous 2024/2025 time series. The year in the request parameter does not establish the date of the values when the response contains no valid per-record date. Do not assign each record to a day, infer one date per row, or merge it to daily plant output.

Likewise:
- POTENCIA ACTIVA GEN identifies a source measurement category, not the engineering unit.
- MEDIDA ELECTRICA is not a plant identity.
- Ptomedicodi is a point identifier, not a plant name.
- H1–H96 cadence does not establish whether values are interval-average MW, instantaneous MW, energy per interval, or another statistic.
- No daily MWh integration is allowed from this payload.

## 4. Required next acquisition actions

1. Use the SICOES UI export as an independent path. Preserve CSV and exact UI filters for a short selected date range.
2. Resolve the point dictionary with an exact-key join and publish matched/unmatched counts.
3. Probe the date-resolved export route and capture the actual request/response.
4. Compare with regulatory definitions without treating them as proof of API field semantics.
5. Keep the data gate closed until a date-resolved series, exact plant/unit crosswalk, engineering units, measurement statistic and boundary are evidenced.

## 5. Official API documentation

- GET contract: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
- POST contract: https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio
- Point catalogue: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones
- Generation-meter portal: https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion

**Reproducibility:** the compact evidence note contains the original hashes, acquisition counts, catalogue counts, exact-match result and historical Git recovery point. The raw snapshots are not in the current Git tree and have not been regenerated or substituted.
