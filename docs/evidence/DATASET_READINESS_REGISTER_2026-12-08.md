# P02 — Dataset readiness register

**Cut-off:** 2026-12-08 (America/Lima)  
**Branch:** `feature/coes-meter-export-ingestion-gate`  
**Observed HEAD before this audit:** `625c4c8f1bc69c9ee4a045945750a9e170432a3a`  
**PR:** [#10](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/pull/10)

## Executive decision

The source registry contains **15 core entries**, plus the PISCOp v3 stream tracked separately in `configs/phase3_acquisition.yaml`. This is an inventory of candidate sources, not evidence that all datasets have been downloaded or are approved for modelling.

At this cut-off, temporary GitHub Actions artifacts contain source-native COES SICOES data, MINEM installed-capacity files, the MINEM company directory, and the OSINERGMIN hydro inventory. MINEM/OSINERGMIN Bronze checks and Silver outputs exist, but scientific and reuse gates remain on HOLD. The crosswalk audit has zero verified MINEM–OSINERGMIN links. ANA and PISCOp v3 produced status reports only, not dataset bytes. The canonical COES daily-energy target is still not verified.

**Gold remains HOLD; training is not authorized.** Do not force every candidate dataset into the model. Preserve and audit the complete source inventory, but promote only sources that pass semantics, units, identity, rights, temporal coverage and causal-availability gates.

## Source inventory

| Source / product | Acquisition | Bronze / Silver | Gold / training | Next action / hard blocker |
|---|---|---|---|---|
| COES official daily generation (`generation_energy_mwh`) | Partial implementation; no verified canonical RAW target | Not promoted | HOLD | Obtain official daily energy; verify parameter, unit, measurement boundary, plant identity, full-day coverage and `available_at` |
| COES SICOES meter list / 96-slot profiles (Nov 2026) | Acquired, artifact `16130634308` | 27 HTML pages, 489,600 intervals, 5,100 source-native daily profiles; zero page parse errors | HOLD | Statistic, units, interval boundary, meter-to-plant identity and availability remain unverified; never infer MW/MWh from slot labels |
| ANA SNIRH (Mantaro flow-station candidates) | Blocked; artifact `16134311257` is status only | No station catalogue or series | HOLD | HTTPS timeout; retry and obtain station metadata, declared units, series period and reuse terms |
| SENAMHI station observations | Not acquired; authorized/manual account required | No RAW | HOLD | Obtain authorized export with station ID, units, QC, publication/availability time and terms |
| OSINERGMIN hydro inventory (layer vintage 2014) | Acquired, artifact `16134445491` | GeoJSON checksum verified; Silver inventory built | HOLD | Historical vintage, anomalous `POT_INST` scale, other field semantics and reuse rights unresolved; not a current operating fleet |
| MINEM installed capacity | Acquired, artifact `16134221622` | CSV/XLSX checksum verified; Silver built | HOLD | 482 rows, 198 hydraulic; capacity unit and reference/validity period are undocumented |
| MINEM company directory | Acquired, artifact `16134350931` | CSV/XLSX checksum verified; redacted Silver built | HOLD | Not a generator register; missing/duplicate IDs and malformed CSV records; no plant/company links by name alone |
| MINEM generation concessions | Catalogued, not acquired | No RAW | HOLD | Acquire only as regulatory/geospatial evidence; concession is not operational status |
| PISCO precipitation / temperature / PET | Catalogued, not acquired | No RAW | HOLD | Select exact product/version/period, confirm license and define basin/AOI aggregation |
| PISCOt v1.2 | Catalogued, not acquired | No RAW | HOLD | Select exact resolution/repository and verify access and license |
| PISCO-ARNOVIC v1.1 streamflow | Catalogued, not acquired | No RAW | HOLD | Simulated streamflow, not gauge observations; verify release terms and preserve model-derived identity |
| PISCOp v3 daily precipitation | Blocked; artifact `16134270935` is status only | No RAW bytes | HOLD | Figshare file-level license absent/not allow-listed; obtain explicit license first |
| ERA5-Land | Blocked/not acquired | No RAW | HOLD | CDS credentials, terms and approved AOI required; reanalysis is not a forecast and must not leak future observations |
| SM2RAIN-ASCAT | Deferred; not downloaded | No RAW | HOLD | Wait for AOI-specific rationale and incremental-value evidence |
| GSMaP v8 | Blocked/not acquired | No RAW | HOLD | JAXA registration, terms and attribution |
| IMERG V07 | Blocked/not acquired | No RAW | HOLD | Earthdata authorization and Early/Late/Final vintage decision |
| SEAS5 | Pending decision | No RAW | HOLD | Confirm archived vintage and lead relevance; retain issue, availability, ensemble and valid-time fields |

## Acquired temporary artifact register

| Artifact ID | Contents | Workflow run | Expires (UTC) |
|---:|---|---:|---|
| `16130634308` | COES SICOES Nov-2026 source-native export and probe | `47979787062` | 2027-01-07 03:34:55 |
| `16133168407` | MINEM–OSINERGMIN crosswalk audit | `47983976262` | 2027-01-07 04:07:10 |
| `16134221622` | MINEM installed-capacity RAW + Silver | `47983976262` | 2027-01-07 04:07:07 |
| `16134270935` | PISCOp v3 status only | `47983737267` | 2027-01-07 04:05:02 |
| `16134311257` | ANA Mantaro candidate status only | `47984607015` | 2027-01-07 04:12:27 |
| `16134350931` | MINEM company-directory RAW + redacted Silver | `47983976262` | 2027-01-07 04:07:08 |
| `16134445491` | OSINERGMIN hydro inventory RAW + Silver | `47983976262` | 2027-01-07 04:07:06 |

The independently preserved package is `P02_dataset_evidence_bundle_2026-12-08.zip` (local preservation copy; not committed to Git). It includes the original artifact ZIPs, `artifact_index.json`, `SHA256SUMS.txt`, this readiness register and a machine-readable source register. Raw payloads remain outside Git.

## Quality findings

### COES SICOES

The extraction covers 2026-11-01 through 2026-11-30 and 134 company IDs. It returned 27 pages, ending with a recognized empty terminal page; 489,600 interval rows and 5,100 daily profiles across 170 measurement points were produced. Each profile has 96 source slots; 659 lack a reported daily total. The source labels begin at `00:15`. This structural completeness does **not** prove the slots represent power, energy, or the required daily measurement boundary.

### MINEM and OSINERGMIN

The quality report records 482 MINEM capacity rows (198 hydraulic), 8,840 company-directory rows and 125 OSINERGMIN features (112 interconnected, 13 isolated). OSINERGMIN describes its layer as a 2014 inventory, but decoded `PUEST_OPER` values extend through 2025; `POT_INST` reaches 98,316 with three values above 1,000. These contradictions require source-dictionary reconciliation. The layer license is also unresolved.

The company-directory counts require a documented counting rule before canonicalization: the combined report has 8,747 normalized unique names and 8 duplicate-ID rows, while an earlier summary records 8,750 names and four duplicated identifiers. These might reflect different normalization versions and duplicate-ID versus affected-row counting, but must not be silently merged.

The crosswalk artifact reports **zero exact normalized-name pairs and zero verified links**. No plant/company mapping is approved.

## Promotion policy

1. Preserve source-native RAW bytes, URL, retrieval time, license evidence, bytes and SHA-256. Keep large RAW payloads and contact fields out of Git.
2. Run source-specific Bronze structure and checksum checks for every acquired source.
3. Build Silver with explicit, reversible transformations; retain source-native fields and units alongside normalized fields.
4. Require documentary or hydrographic evidence for station-to-plant and company-to-plant links. Nearest distance or fuzzy name similarity alone is insufficient.
5. Build Gold only after the COES target contract is verified: `generation_energy_mwh`, MWh/day, `America/Lima`, interval `[D 00:00, D+1 00:00)`, full-day coverage and historical availability.
6. Treat PISCO, IMERG, GSMaP, SM2RAIN and ERA5-Land as overlapping alternatives; compare selected candidates by ablation after AOI definition rather than stacking all sources.
7. Keep ANA/SENAMHI observations separate from PISCO-ARNOVIC simulated flow. Keep ERA5-Land reanalysis separate from operational forecasts. Preserve SEAS5 forecast vintages to prevent leakage.

## Priority sequence

1. Back up the seven downloaded artifacts to durable research storage and verify every ZIP SHA-256; the companion bundle is the first preservation copy.
2. Resolve the canonical COES daily-energy target and SICOES meter semantics/identity. This is the critical path.
3. Establish a defensible plant cohort and evidence-backed crosswalk; obtain ANA/SENAMHI station metadata and series where access permits.
4. Define the basin/AOI before large gridded acquisitions; select a small number of precipitation candidates for comparative testing.
5. Acquire SEAS5 only if archived, causally available vintages support the intended forecast horizons.
6. Keep Gold and training disabled until all hard gates pass.

**Final status:** acquisition evidence improved, but no validated Gold dataset exists and no model training is authorized.
