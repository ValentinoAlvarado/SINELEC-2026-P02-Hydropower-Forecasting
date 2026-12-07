# COES generation-meter API — payload-level audit

**Audit date:** 2026-12-07  
**Scope:** preserved GET and POST responses for `api/MedidoresGeneracion?fechaInicio=YYYY-01-01`, 2024 and 2025.  
**Decision:** the endpoint is reachable and returns structured 96-slot profiles, but the preserved payloads are not yet a date-resolved generation time series and cannot support the daily MWh target.

## 1. Work already executed (repository evidence)

This audit is based on the original response files already committed under `outputs/coes_generation_probe/`, not on an assumption that the API might exist.

| Method/year | HTTP | Records | Distinct point IDs | Raw SHA-256 |
|---|---:|---:|---:|---|
| GET 2024 | 200 | 954 | 426 | `6207b8fc76154a05abac7b3229cad8b2fdca2d381fc8818980cc2d064d8b0c87` |
| GET 2025 | 200 | 973 | 432 | recorded in `acquisition_summary.json` |
| POST 2024 | 200 | 954 | 426 | `1d222df8f6e969c4bde9babadc13474e52d3850ee8864b5ca1f52874e2f9ec46` |
| POST 2025 | 200 | 973 | 432 | recorded in `post_metadata_probe_summary.json` |

Existing scripts:
- `scripts/probe_coes_generation_meters.py`
- `scripts/probe_coes_generation_post_metadata.py`
- `scripts/probe_coes_generation_parameter_semantics.py`
- `scripts/probe_coes_measurement_catalog.py`
- `scripts/crosswalk_coes_medidores.py`

Existing preserved artifacts:
- `outputs/coes_generation_probe/coes_medidores_generacion_2024.json`
- `outputs/coes_generation_probe/coes_medidores_generacion_2025.json`
- `outputs/coes_generation_probe/coes_medidores_generacion_post_2024.json`
- `outputs/coes_generation_probe/coes_medidores_generacion_post_2025.json`
- Associated audit and summary JSON files.

## 2. What the API actually returned

### GET

The GET snapshots contain:
- `Ptomedicodi`
- `TptoMediCodi`
- `tptomedinomb`
- `tipoinfocodidesc`
- `H1` … `H96`

The documented H slots are quarter-hour positions: H1 ends at 00:15 and H96 at 00:00. In the preserved 2025 payload, measurement descriptions include `POTENCIA ACTIVA GEN` and `POTENCIA REACT GEN`. The GET response does not supply the date-resolved identity/period fields needed to construct a dated panel. The GET API help also does not declare the engineering unit or statistic of the H values.

### POST — schema advertises fields, payload does not populate them

The POST help schema advertises useful metadata fields, including `Medifecha`, `Central`, `Equinomb`, `Emprnomb`, `Emprcodi`, `Equicodi`, `Fenergnomb`, `Tgenernomb`, `FechaFila` and `DatePeriodo`.

However, the actual preserved POST payloads do **not** populate these identity/time fields:
- 2024: all 954 rows have null `Central`, `Equinomb`, `Emprnomb`, `Fenergnomb`, `Tgenernomb` and `Medifecha`; `Emprcodi` and `Equicodi` are zero in every row.
- 2025: same result for all 973 rows.
- `FechaFila` and `DatePeriodo` are populated as the sentinel `0001-01-01T00:00:00` in every row, not as operational dates.
- `Meditotal` is null in every row; `PotenciaActiva` is zero in every row.
- The useful populated fields remain the point code, measurement-type description/code and 96 interval values.

Therefore the POST variant does not solve the crosswalk or temporal problem in the payload actually returned. A field being present in the published DTO schema is not proof that the endpoint populates it.

## 3. Consequence for the study

This is a successful API acquisition but an unsuccessful target-data acquisition.

The returned H1–H96 arrays must currently be treated as **undated source-native quarter-hour profiles**, not as a continuous 2024/2025 time series. The year in the request parameter does not establish the date of the values when the response contains no valid per-record date. Do not assign each record to a day, infer one date per row, or merge it to daily plant output.

Likewise:
- `POTENCIA ACTIVA GEN` identifies a source measurement category, not the engineering unit.
- `MEDIDA ELECTRICA` is not a plant identity.
- `Ptomedicodi` is a point identifier, not a plant name.
- H1–H96 cadence does not establish whether values are interval-average MW, instantaneous MW, energy per interval, or another statistic.
- No daily MWh integration is allowed from this payload.

## 4. Next acquisition actions — specific, not speculative

1. **Use the SICOES UI export as an independent path.** Export a short, explicitly selected date range for one company/plant and the active-generation parameter. Preserve CSV and the UI filter values. Compare its row keys, date fields and values with the API profile.
2. **Resolve the point dictionary.** The existing `GET /api/Mediciones` catalogue contains point descriptions and equipment codes, but the existing audit reports only 34 points in the catalogue snapshot and the meter payload has hundreds of distinct point IDs. Run the exact-key join and publish matched/unmatched counts; do not assume the catalogue is complete.
3. **Probe the date-resolved export route.** Determine whether the portal's CSV is served by a separate endpoint that accepts date range/company/type/parameter and returns `Medifecha` or an equivalent date key. Capture the actual request and response, rather than inferring a route from HTML names.
4. **Compare with primary regulatory definitions.** The VTER/PR-10 15-minute generator-terminal reporting requirement is relevant context, but must not be used as proof that this API's values are that energy quantity or measurement boundary.
5. **Keep the data gate closed** until a date-resolved series, exact plant/unit crosswalk, engineering units, measurement statistic and boundary are evidenced.

## 5. Official API documentation

- GET contract: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
- POST contract: https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio
- Point catalogue: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones
- Generation-meter portal: https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion

**Reproducibility:** all numerical counts and payload-level null/zero findings above were computed from the committed raw JSON snapshots and the associated audit artifacts. No missing dates, units, or plant identities have been fabricated.
