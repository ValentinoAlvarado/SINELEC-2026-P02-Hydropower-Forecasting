# COES measurement semantics — admission decision for 2025 CDispatch profiles

**Status: HOLD — not approved as measured net plant generation.**  
**Scope:** COES WebApi `api/Mediciones`, `lectcodi=6` (ejecutado), 2025 profiles for points 151, 152 and 153.  
**Decision date:** 2026-12-06.

## Executive decision

The 2025 files can be described defensibly as **48-slot daily records returned by the COES CDispatch historical-measurement endpoint for the executed selection (`lectcodi=6`)**. The API documentation describes the resource as historical “medición 48” from *Programación → Despacho → CDispatch* and identifies H1–H48 as half-hour intervals. The COES resource model describes the 48-slot object as “Demanda o Generación cada 30 minutos por día”.

That evidence establishes the endpoint context and slot cadence. It does **not** establish that a given point's MW field is (a) net generation at the plant boundary, (b) a revenue/settlement meter value, (c) an instantaneous sample, (d) an interval-average active power, or (e) a value aggregated from individual generating units. The API schema shown in the public help does not document the unit or aggregation method for H1–H48.

Therefore:
- Keep the observed numeric field as a source-native value with its source label and point identity; do not silently relabel it as validated plant net generation.
- Do not convert the half-hour values from MW to MWh.
- Do not infer outage, physical zero generation, or availability from zero slots.
- Keep points 151/152/153 in `UNVERIFIED`; do not populate an approved experimental cohort in `configs/plants.yaml`.
- Keep empirical training blocked for these profiles pending primary-source confirmation.

## Evidence matrix

| Question | Public evidence | What it establishes | What remains unresolved |
|---|---|---|---|
| Which service supplies the records? | COES WebApi help says `api/Mediciones?lectcodi=...` obtains historical “medición 48” through CDispatch, *Programación → Despacho*. | CDispatch endpoint lineage. | The operational definition and calculation lineage of each point's values. |
| What does `lectcodi=6` mean? | Endpoint parameter documentation labels 6 as `ejecutado`. | Selection is the executed option, not weekly/day-ahead/reprogrammed. | “Executed” does not, by itself, prove physical meter origin or net plant boundary. |
| What do H1–H48 mean? | Endpoint schema: H1 ends 00:30, H2 ends 01:00; resource model: “Demanda o Generación cada 30 minutos por día”. | 48 half-hour slots per daily record. | Whether each number is instantaneous, average, maximum, energy-derived average, or another statistic. |
| What is the unit? | Public `api/Mediciones` schema lists H1–H48 as decimal numbers, without a unit declaration in the endpoint resource description. | Numeric decimal fields. | MW/MVar semantics and unit confirmation must be attached to the exact export/data dictionary, not inferred from column naming or values. |
| Is this the generation-meter dataset? | COES documents a separate `api/MedidoresGeneracion` endpoint with a 96-slot resource (quarter-hour slots) and fields such as `Meditotal`, `Total`, `Central`, `Equicodi`, `Emprcodi`. | A distinct generation-meter resource/API exists, with a different interval structure and schema. | No verified crosswalk has been demonstrated between its records and these 48-slot CDispatch rows. Do not merge or substitute them. |
| Does regulation define metering? | The COES/OSINERGMIN VTER procedure requires generators to report active and reactive energy production of generating units in 15-minute intervals at generator terminals. | A regulatory metering/reporting context exists at 15-minute resolution and a specified measurement boundary. | It does not prove that the CDispatch 30-minute fields are those VTER meter records or explain their aggregation. |

## Point identity: observed metadata is not a complete crosswalk

The local 2025 RAW audit recorded the following metadata for point 152: `Ptomedicodi=152`, `NombreEquipo=C.H. CHARCANI IV`, `CodigoEquipo=1198`, `CodigoEmpresa=17`, `NombreEmpresa=EGASA`, `CodigoUbicacion=258`, `NombreUbicacion=CHARCANI IV`. This is useful source-row identity evidence, but the point was absent from the current 34-point API catalogue snapshot used in the audit. That discrepancy is unresolved.

The point catalogue endpoint documents `Ptomedicodi`, `Ptomedielenomb`, `Ptomedidesc`, `Equicodi` and `Lastdate`. The RAW CDispatch field `CodigoEquipo` and catalogue `Equicodi` should not be treated as equivalent merely because their values or names appear related. Require a dated API catalogue snapshot or COES confirmation that explicitly maps point code to equipment, unit/plant, company and measurement boundary.

For 151/152/153, the names in the RAW records support a provisional descriptive label (Charcani III/IV/V); they do not establish whether the point is a generator terminal, unit aggregate, station bus, auxiliary-inclusive value, or plant net export.

## Separate evidence about metering intervals

The COES `api/MedidoresGeneracion` help describes a `Demanda96DTO` with quarter-hour H1–H96 slots (H1 ending 00:15, H2 ending 00:30, etc.). Its response schema includes `Meditotal`, `Total`, `Central`, `Equicodi`, `Emprcodi`, `Fenergnomb` and related fields. This is materially different from the CDispatch 48-slot schema. The fact that a separate 15-minute meter service exists is a reason to investigate it, not permission to reinterpret CDispatch records as meter data.

The OSINERGMIN/COES VTER procedure text states that generators present active and reactive energy production of their generating units in 15-minute intervals at generator terminals. That regulatory description is not an endpoint-specific data dictionary for `api/Mediciones`.

## Required evidence to lift HOLD

A point can be admitted only when the following evidence is stored in the source register and linked to the exact data extraction:

1. **COES endpoint/export definition:** written confirmation or official data dictionary for CDispatch `api/Mediciones`, including the meaning and unit of H1–H48 for each measurement type.
2. **Measurement statistic:** explicit definition of whether each slot is instantaneous, interval mean, interval maximum, energy-derived average, dispatch estimate, SCADA-derived value, or another statistic.
3. **Measurement boundary and aggregation:** point-to-equipment/unit/central mapping; generator terminals versus station bus or point of interconnection; treatment of auxiliary consumption; aggregation across units.
4. **Identity reconciliation:** dated `api/Mediciones` point catalogue and a verified mapping of `Ptomedicodi`, `Equicodi`/equipment code, central, company and point description.
5. **Meter-data reconciliation:** if `api/MedidoresGeneracion` is proposed as the reference, obtain date-resolved records and demonstrate a key-based crosswalk and a documented time/unit conversion. No fuzzy name-only join.
6. **License and reuse terms:** capture the applicable COES terms/licence or written permission and access date.
7. **Quality protocol:** only after the above, define missingness, duplicate, zero, plausibility and temporal-alignment rules. No automatic zero replacement.

## Current admission matrix

| Candidate | Structural audit | Source identity | MW semantics / boundary | Admission |
|---|---|---|---|---|
| 151 — C.H. CHARCANI III | Completed | Provisional RAW label; catalogue reconciliation pending | Not documented for this endpoint | **HOLD / UNVERIFIED** |
| 152 — C.H. CHARCANI IV | Completed | RAW metadata available; absent from the 34-point catalogue snapshot | Not documented for this endpoint | **HOLD / UNVERIFIED** |
| 153 — C.H. CHARCANI V | Completed | Provisional RAW label; catalogue reconciliation pending | Not documented for this endpoint | **HOLD / UNVERIFIED** |

Structural coverage, zero-slot counts and comparative profiles are described in [COES_CHARCANI_AUDIT.md](COES_CHARCANI_AUDIT.md). They are descriptive audit results, not validation of the target's physical meaning.

## Primary references

1. COES, *Servicio Mediciones WebApi* — endpoint overview and CDispatch lineage: https://appserver.coes.org.pe/waMediciones/Help
2. COES, *GET api/Mediciones?lectcodi={lectcodi}&fechaIni={fechaIni}&fechaFin={fechaFin}* — parameter values (`lectcodi=6` = ejecutado), seven-day query limit, `Demanda48` fields and H1/H2 interval labels: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones_lectcodi_fechaIni_fechaFin
3. COES, *ResourceModel Demanda48_DTO* — “Demanda o Generación cada 30 minutos por día”: https://appserver.coes.org.pe/waMediciones/Help/ResourceModel?modelName=Demanda48_DTO
4. COES, *GET api/Mediciones* — measurement-point catalogue fields: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones
5. COES, *GET api/MedidoresGeneracion?fechaInicio={fechaInicio}* — separate 96-slot quarter-hour meter resource: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
6. OSINERGMIN, Resolución N.° 178-2015-OS/CD, PR-10 VTER provisions, numeral 6.2.1 — active/reactive energy production in 15-minute intervals at generator terminals: https://www.osinergmin.gob.pe/Resoluciones/pdf/2015/OSINERGMIN%20No.178-2015-OS-CD.pdf
7. OSINERGMIN, Informe N.° 479-2024-GRT, annex 2 — describes use of generating-unit meter power records sent at 15-minute intervals for effective-power verification: https://www.osinergmin.gob.pe/Resoluciones/pdf/2024/Informe-Tecnico-479-2024-GRT.pdf

**Reproducibility note:** This document records a public-document review plus the structural-audit facts already recorded in the project. It does not claim to have re-downloaded the private/local 2025 RAW dataset, accessed authenticated COES systems, or received a formal COES interpretation.
