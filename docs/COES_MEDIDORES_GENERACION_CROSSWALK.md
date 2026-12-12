# COES MedidoresGeneracion ↔ CDispatch crosswalk protocol

**Status: NOT EXECUTED — requires a date-resolved official meter export.**  
**Scope:** COES 2025 generation-meter records versus CDispatch `api/Mediciones` profiles for candidate point codes 151, 152 and 153.

## What the official schema establishes

The COES WebApi help exposes a separate `GET api/MedidoresGeneracion?fechaInicio={fechaInicio}` resource described as generation meters for a given year. Its response is documented as `Demanda96DTO`, with 96 quarter-hour slots (H1 ending 00:15, H2 ending 00:30, etc.). The documented record also contains identity and metadata fields including:

- `Medifecha`, `Ptomedicodi`, `Ptomedielenomb`
- `Central`, `Equicodi`, `Equipadre`, `Equinomb`
- `Emprcodi`, `Emprnomb`, `Emprabrev`
- `Tipoinfocodi`, `Tipoptomedicodi`, `TptoMediCodi`
- `Lectcodi`, `Lectocodi`, `Origlectcodi`
- `Meditotal`, `Total`, `TotalPeriodo`, `TotalPeriodoAnterior`
- `PotenciaActiva`, `PotenciaReactiva`
- `OrigenMedidorH1` … `OrigenMedidorH32` (as listed in the help response schema)

The API help lists the H-slot fields as decimal numbers but does not state their units or define all total/power fields. Field names alone are not sufficient to infer units, interval statistics, or settlement meaning. The UI exposes date range, company, generation type and parameter filters, and CSV/Excel export options.

A separate regulatory source (OSINERGMIN Resolution 178-2015-OS/CD, PR-10 VTER text, section 6.2.1) says generators submit active and reactive **energy production** of generating units at 15-minute intervals at generator terminals. This establishes the regulatory reporting context; it does not prove that every field returned by this API is a raw meter reading, identify the unit of each JSON field, or establish a crosswalk to CDispatch.

## Non-negotiable join policy

Do not join by central name alone. Preserve all source keys and perform staged reconciliation:

1. Exact `Ptomedicodi` + date, if both datasets contain the same point code and date.
2. Verify the point catalogue mapping to `Equicodi`/equipment and the plant, company and measurement boundary.
3. Compare `Equicodi`, `Emprcodi`, `Central`, `Equinomb`, `Ptomedielenomb`, `Tipoinfocodi`, `Tipoptomedicodi`, `TptoMediCodi`, `Lectcodi`, `Lectocodi` and `Origlectcodi` as independent dimensions.
4. If point codes differ, require a documented COES crosswalk or a primary source that explicitly maps the two codes. Do not use fuzzy string matching as proof.
5. Treat missing identity, conflicting company/equipment, or ambiguous measurement type as HOLD.

The CDispatch RAW fields `CodigoEquipo` and meter API `Equicodi` are not presumed equivalent. They may be compared as candidate identifiers only after a dated catalogue or COES source establishes the relationship.

## Temporal and unit reconciliation

- Preserve the meter API's native 96-slot order and the CDispatch native 48-slot order.
- Confirm timezone, date convention and whether each slot denotes interval ending or beginning before alignment.
- Do not average adjacent quarter-hour values to create a half-hour value unless the field is confirmed as interval-average power.
- If the 15-minute quantity is energy, aggregation into 30-minute energy requires summing two adjacent intervals. Conversion to average MW additionally requires a verified energy unit and exact interval duration.
- Do not compare `Meditotal`, `Total`, `TotalPeriodo`, `PotenciaActiva` or `PotenciaReactiva` until their definitions and units are documented.
- Keep active and reactive quantities separate.
- Preserve `OrigenMedidorH*` flags and all meter status/quality fields; do not discard provenance when filtering.
- Do not treat a numeric zero as an outage or physical zero without corroboration.

## Required extraction and deliverables

Obtain the official 2025 date-resolved meter export from the COES API or SICOES UI. Preserve the unmodified response/export, retrieval timestamp, request parameters, endpoint, HTTP metadata, and applicable reuse terms in the source register. The previously observed 973-record probe is not sufficient because its date/key coverage and crosswalk were not established.

The reconciliation run must produce:

1. `medidores_generation_raw_manifest.json` — source URL, retrieval time, query date, payload hash, byte count, record count and schema fingerprint.
2. `medidores_generation_identity.csv` — distinct point/equipment/company/type/reading keys.
3. `medidores_generation_coverage.csv` — coverage by date, point and measurement type.
4. `medidores_generation_charcani_crosswalk.csv` — exact-key match status and explicit mismatch reasons for 151/152/153.
5. `medidores_generation_semantics_report.md` — unit, quantity, interval and measurement-boundary evidence, with unresolved fields marked HOLD.

## Acceptance criteria

A point can advance only if all are true:

- 2025 records have a valid date and complete native slot schema.
- The point identity is confirmed by an official dated catalogue/crosswalk.
- Company, equipment, plant and measurement type agree across sources.
- The measurement quantity, unit and measurement boundary are documented.
- Interval convention and temporal alignment are documented.
- Any transformation from 15-minute to 30-minute values is dimensionally valid and independently tested.
- Source terms permit the intended research use.
- Quality and availability checks pass without silently imputing zeros or missing values.

Until these conditions pass, 151/152/153 remain `HOLD / UNVERIFIED`, `configs/plants.yaml` remains unchanged, and empirical model training remains blocked.

## Official references

1. COES WebApi service overview: https://appserver.coes.org.pe/waMediciones/Help
2. COES `GET api/MedidoresGeneracion?fechaInicio={fechaInicio}` schema: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
3. COES SICOES generation-meter UI (date range, company, generation type, parameter and CSV/Excel export): https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion
4. COES `GET api/Mediciones` point catalogue: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones
5. OSINERGMIN Resolution 178-2015-OS/CD, PR-10 VTER, section 6.2.1: https://www.osinergmin.gob.pe/Resoluciones/pdf/2015/OSINERGMIN%20No.178-2015-OS-CD.pdf

**Reproducibility note:** The public API help and regulatory document were reviewed. The endpoint data itself was not successfully retrieved in this review environment, and no local 2025 meter export was available for examination. This document is a protocol, not a claim that the crosswalk has been run.

## Exact point-catalogue candidate bridge (2026-12-10)

The repository implements `scripts/build_coes_measurement_point_bridge.py`. It compares the COES point catalogue's `Ptomedicodi` and `Equicodi` against the central and unit equipment IDs already present in the COES ficha/static bridges, using exact integer equality only. It emits separate central and unit outputs and a series-to-unit-point candidate table:

- `P02_COES_central_point_catalog_candidates.csv`
- `P02_COES_unit_point_catalog_candidates.csv`
- `P02_COES_series_unit_point_candidate_bridge.csv`

The unit-point candidate is not replaced with a parent central point when absent. Multiple catalogue points for one Equicodi are held as ambiguous. The builder now reuses results only when all four data inputs, both builder source files, and all four derived outputs match their SHA-256/byte fingerprints; use `--force` to rebuild deliberately. Notebook 02 runs the builder after the static series-to-ficha bridge and presents the candidates for review.

An exact Equicodi match is evidence of a code association in the point catalogue, not a proof of meter channel, active-power/energy semantics, meter boundary, availability, or valid time. All bridge outputs retain `measurement_boundary_verified=false`, `gold_authorized=false`, and `training_authorized=false`.


## Identifier semantics correction (2026-12-10)

The public COES WebApi schema explicitly describes `Ptomedicodi` as the measurement-point code and `Equicodi` as the equipment code. The `GET api/Equipo` schema independently describes `EQUICODI` as the COES equipment code. Therefore the identity crosswalk keeps two distinct fields: `equipment_unit_id` (the equipment code / `Equicodi`) and `coes_unit_element_id` (the unit element identifier from the ficha/static hierarchy). The exact point bridge now preserves the actual catalogue `Equicodi` as `unit_equicodi_candidate`; the identity validator compares that field only with `equipment_unit_id`, and compares `candidate_unit_element_id` only with `coes_unit_element_id`. Numeric coincidence is not used to collapse these namespaces.

Official schema references:
- COES `GET api/Mediciones`: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones
- COES `GET api/Equipo`: https://appserver.coes.org.pe/waEquipamiento/Help/Api/GET-api-Equipo


## Equicodi lineage from ListaEquipo to the point catalogue (2026-12-10)

The series/unit bridge exposes `candidate_equicodi` only after it validates the unit row against the parent central RAW `ListaEquipo` record, including `Equicodi`, `Equipadre`, parent central, unit ficha 32, RAW hash and metadata. The point-catalogue bridge now consumes that explicit `candidate_equicodi` as its lookup key; it no longer uses `candidate_unit_element_id` as a proxy for the equipment code. It preserves three columns: `candidate_unit_element_id` (ficha element), `candidate_equicodi_from_unit_bridge` (COES equipment catalogue), and `unit_equicodi_candidate` (actual `Equicodi` returned on the matching `Ptomedicodi` row). The identity validator compares the first only with `coes_unit_element_id`, and both Equicodi fields only with `equipment_unit_id`.
