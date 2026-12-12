# COES target metrological contract — P02

**Contract version:** 0.2.0  
**Status:** `CANDIDATE_RECONCILIATION_COMPLETE_GOLD_HOLD`  
**Decision date:** 2026-12-09  
**Canonical target:** `generation_energy_mwh` / `gen_mwh`  
**Unit:** MWh per operating day  
**Timezone candidate:** `America/Lima`  
**Operating-day assignment candidate:** timestamp de fin de intervalo menos 15 minutos, fecha calendario local.

## 1. Intended measurand and grain

The intended measurand is active electrical energy produced by an identified hydroelectric generating unit or plant boundary during one complete operating day. The grain cannot be selected by convenience. Plant-level energy may be assembled from unit-level targets only after proving that all component meters are non-overlapping and share compatible temporal and boundary definitions.

The canonical target is not active power in MW, dispatch, schedule, available capacity, installed capacity, or an unverified sum of parent/child meters.

## 2. Evidence now available

### 2.1 COES portal parameter and interval-to-energy reconciliation

The COES Medidores de Generación portal reconnaissance of 2026-12-07 recorded a main table with Fecha, Punto Medición, Empresa, Central, Unidad, `Total Energía Activa (MWh)`, and 96 intraday values. The parameter selector was `Potencia Activa (MW)`.

For 118 rows whose central label matched the hydroelectric `C.H.` pattern:
- all 118 rows had 96/96 numeric intraday values;
- 20 rows showed zero total energy and remain measurements, not inferred outages;
- the discrete integral `0.25 h × sum(96 interval values)` was compared with the displayed `Total Energía Activa (MWh)`;
- median absolute difference: 0.00025 MWh;
- maximum absolute difference: 0.0035 MWh;
- only three rows exceeded 0.002 MWh absolute difference.

The results are recorded in `docs/evidence/COES_DAILY_ENERGY_PORTAL_RECONNAISSANCE_2026-12-07.md`. This close reconciliation is strong empirical corroboration that the selected parameter's displayed interval values behave as interval-average active power in MW and reproduce the displayed daily MWh total within observed rounding. It supports a **candidate derivation**, not a point-specific metrological certificate: the reconnaissance did not preserve the original portal CSV bytes, per-row Ptomedicodi, the exact filter screenshot/export record, or a publication-vintage record.

The project acquisition adapter and configuration explicitly select hydroelectric generation and portal parameter ID 1 = `Potencia Activa (MW)`:
- `scripts/download_coes_hydro_portal.py` (`GENERATION_TYPE_HYDRO="1"`, `ACTIVE_POWER_PARAMETER="1"`);
- `configs/coes_sicoes_meter_list.yaml`;
- `scripts/extract_coes_hydro_active_power.py`.

The five local wide CSV partitions were already present and processed by Notebook 01, but the original portal filters/export manifests were not preserved alongside each partition. The resulting semantics status is therefore `CORROBORATED_CANDIDATE`, not `VERIFIED`.

### 2.2 Five-partition wide COES RAW → Bronze → Silver audit

The local execution recorded in Notebook 01 reported:

| Control | Result |
|---|---:|
| RAW partitions | 5 |
| Timestamp rows | 309,696 |
| Candidate series | 230 |
| Bronze measurement columns mapped into Silver | 893/893 exact position + header |
| Partition manifest matches | 5/5 |
| Duplicate timestamps | 0 |
| Cadence errors | 0 |
| Daily series/date QC rows | 578,143 |
| Days with MWh candidate in the prior run | 521,109 |
| Days held | 57,034 |

The five RAW files were fingerprinted locally. Bronze/Silver lineage validation confirms the 893 mappings between raw column positions/headers and deterministic Silver candidate IDs, but those IDs are still derived source-series keys, not Ptomedicodi values.

Series-quality screening reported 230/230 candidate series with at least one complete day; 135 series have missing/invalid cells or incomplete days; two series contain negative observations; and 228 have zero-run review flags. Zero values are retained. Negative values remain on review and are not integrated into the daily energy candidate. No interpolation, zero-fill, partial-day prorating or imputation is allowed.

### 2.3 COES technical-sheet association

The local CSV workbook pipeline ingested 154 technical-sheet CSVs: 77 central sheets and 77 unit sheets, producing a population of 77 central entities and 175 generating-unit entities.

Notebook 02 then joined temporal series to ficha evidence using explicit configured rules, COES element IDs, unit aliases and parent relationships. Its local execution reported:
- 21 of 230 series associated with 21 distinct COES unit ficha IDs;
- six distinct central ficha IDs;
- 208 series held without a unique documentary rule;
- one BESS candidate kept separate from hydro generation.

The underlying exact unit bridge requires an exact configured series suffix→unit alias, COES central scope, `ListaEquipo` `Equicodi`/`Equipadre`, ficha 32, metadata identity, and RAW source SHA-256 consistency. Notebook 02 then joins the resulting COES unit element ID to the CSV unit dimension. This is stronger than a text/name-only association and is suitable for a unit-ficha **candidate panel**. It does not supply the measurement point `Ptomedicodi` or establish the meter boundary.

## 3. Candidate daily integration rule

For the current candidate selection `Potencia Activa (MW)`, portal reconciliation supports the engineering dimensional calculation:

`E_D [MWh] = 0.25 h × Σ(k=1..96) P_avg,D,k [MW]`.

The machine-readable evidence contract is `configs/coes_interval_semantics.corroborated.yaml`. It is explicitly `CORROBORATED_CANDIDATE` and carries:
- parameter ID 1 and parameter label `Potencia Activa (MW)`;
- interval-average-power candidate classification, unit MW, 96 slots and 15 minutes;
- the 118-row total-energy reconciliation;
- the COES slot-label and local timestamp-assignment references;
- the PR-20 regulatory metering reference;
- explicit unresolved point-specific boundary and historical availability status.

Without that manifest, `scripts/build_coes_daily_energy_candidates.py` emits HOLD rows with null MWh. With the corroborated manifest, it may emit candidate MWh values, but it always sets `gold_authorized=false` and `training_authorized=false`. A stronger `VERIFIED` contract may be used only after exact source and boundary evidence has been independently approved.

Eligibility for a daily candidate requires 96 numeric, unique and regular interval observations. Negative intervals remain HOLD; missing intervals keep the day null. Zeros remain recorded and are not interpreted as outages from the numeric value alone.

## 4. Unit-grain candidate panel

`scripts/build_coes_unit_target_candidates.py` joins daily MWh candidates to `P02_COES_series_static_candidate_crosswalk.csv` by exact `source_series_id`. It admits only rows with the configured exact unit-ficha candidate status and hydro technology. It validates the upstream daily candidate manifest, static-temporal output hash and semantics-manifest hash.

The output `data/processed/coes_unit_target_candidates_2018_2026/coes_unit_daily_energy_candidates.csv` is:
- one row per candidate COES unit-ficha association and date;
- identified by source `candidate_unit_element_id` and `candidate_central_element_id`, not an invented canonical ID;
- not aggregated if more than one source series maps to a single candidate unit (the builder fails closed);
- explicit that `Ptomedicodi`, measurement boundary and historical `available_at` remain unresolved;
- always non-Gold and non-training.

This output does not aggregate a central's units or merge parent/child series. It is the highest defensible current grain for the 21 exact ficha associations.

## 5. Metering boundary and official regulatory definitions

Osinergmin Resolución N.° 173-2024-OS/CD, PR-20, Annex 1, section 6.10.1 (pp. 174–176) identifies distinct measurement locations for generating installations:
- generator terminals;
- auxiliary services (SSAA);
- the SEIN connection point.

It also includes active energy delivered/received as registered quantities and allows configurable 15-minute integration intervals. This establishes the regulatory context for interval energy/power measurement and explains why point identity cannot be skipped. It does not assign each candidate Ptomedicodi to a particular physical location.

A unit ficha ID, `Equicodi`, and `Ptomedicodi` are different identifiers and must remain separate. A plant may have several points with different physical boundaries; a plant aggregate is not valid until those points are reconciled and non-overlap is established.

Primary source: https://cdn.www.gob.pe/uploads/document/file/7092541/6098155-resolucion-173-2024-os-cd.pdf

## 6. Availability and revisions

The interval end, the date shown in a row, local download/retrieval time, Notebook execution time and first analyst observation are not valid substitutes for historical `available_at`.

For each forecast-origin row, target publication/availability and source revision/vintage must be documented. The five-partition target candidate currently has `available_at` unestablished. Until a historical publication policy and vintages are recovered, it cannot support an operational as-of-origin evaluation claim.

## 7. Current gate assessment

| Requirement | Current evidence | Status |
|---|---|---|
| Parameter selection | Project portal adapter/config use ID 1, Potencia Activa (MW); filter evidence not retained per raw partition | CORROBORATED_CANDIDATE |
| Power-to-energy integration | 118 portal rows reconcile to visible daily MWh within observed rounding | CORROBORATED_CANDIDATE |
| Five-partition file/column lineage | 5/5 partition manifests; 893/893 exact Bronze→Silver mappings | PASS_STRUCTURAL |
| Interval completeness and cadence | 309,696 timestamps, no duplicate timestamps/cadence errors; daily QC preserves partial/missing/negative cases | PASS_STRUCTURAL_WITH_ROW_HOLDS |
| Series→unit ficha association | 21 exact candidate links / 21 units / 6 centrals | CANDIDATE_ASSOCIATION |
| Remaining hydro series | 208 without unique documentary rule | HOLD |
| BESS series | 1 excluded from hydro cohort | EXCLUDED_SEPARATE |
| Ptomedicodi per wide series | Not retained in the five wide CSV column schema | HOLD |
| Physical boundary per point | PR-20 defines distinct valid boundaries; point-specific map absent | HOLD |
| Historical `available_at` and revisions | Not established | HOLD |
| Parent/child and duplicate-point non-overlap | Unit candidate builder rejects duplicate series-to-unit assignments; physical point non-overlap still open | HOLD |
| Gold official target | No point-specific identity/boundary/availability-authorized target input | HOLD |
| AutoGluon training | Requires Gold READY and approved cohort | HOLD |

**Decision:** the interval-to-MWh conversion and 21 unit-ficha associations are now supported as traceable candidates. Canonical Gold and training remain `HOLD`.

## 8. Exact remaining evidence to authorize Gold

1. A dated exact crosswalk for each included `source_series_id` → `Ptomedicodi` → `Equicodi` → unit/central, with evidence and effective dates.
2. A point-specific boundary classification (generator terminals, SSAA, SEIN connection, or other documented point) and a decision on which measurand the P02 target represents.
3. A source-preserved export/request record for each of the five RAW partitions proving the parameter and company/technology filters used at acquisition.
4. Historical target publication/availability timestamps and revision/vintage policy.
5. Complete mapping/decision for the 208 unresolved series, plus explicit BESS exclusion.
6. A check for one physical generating unit represented by multiple measurement points/series; no aggregation or netting until the physical boundaries are resolved.
7. The direct official daily-energy source may be used as an independent reconciliation dataset if its original CSV, definition, point IDs and availability can be preserved. It is not required to falsify or replace the interval candidate formula; it is valuable for independent validation.

Until these gates pass, do not train the scientific probabilistic daily-energy model or claim plant-level operational target validity.
