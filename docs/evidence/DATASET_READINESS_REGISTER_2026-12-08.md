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


## Addendum — COES wide 15-minute file and acquisition route corrections (2026-12-08)

### COES wide portal export supplied for audit

A separate file `2018-2019.csv` was supplied for structural inspection. It is **not** the same source contract as the SICOES H1-H96 JSON/HTML extraction above and must not be described as absent. Its SHA-256 is `f17b30bc90097cb685e292a7f55026a5a03e73a49761891701397917be06af11` (89,918,425 bytes). It contains 70,080 rows and 173 measurement columns. The timestamp series spans 2018-01-01 00:15 through 2020-01-01 00:00, has exactly 15-minute cadence, zero duplicate timestamps and zero cadence gaps. Shifting each timestamp back by 15 minutes yields 730 calendar days, each with 96 rows. There are 1,759,008 missing measurement cells, no non-numeric non-empty cells and 1,743,444 zero values. 126 of 173 series have 730/730 complete days; 47 have incomplete coverage.

The repository export client `scripts/download_coes_hydro_portal.py` configures generation type `1` (hydroelectric) and parameter `1` (Potencia Activa, MW). This is strong provenance evidence **only if this file was created from that client/selection**. The CSV itself does not encode its parameter choice, physical unit, averaging statistic, timezone or metering boundary. Those must be attached to the source export evidence before the series are labelled MW.

If each 15-minute value is confirmed as interval-average active power in MW, daily energy is:
`generation_energy_mwh = 0.25 * sum(96 interval values)`.
For a plant, sum only its non-overlapping generating-unit measurements. Do not sum all 173 columns: headers can contain plant-level and unit-level candidates (for example a plant-style `CH_CARHUAC` label alongside `G1_CH_CARHUAC` and `G2_CH_CARHUAC`). Resolve exact source identities and parent/child duplication first. Missing intervals remain missing; do not replace them with zero. The file is a candidate source input; the official daily COES Gold target contract remains unchanged until the crosswalk and boundary are verified.

The file was supplied in the conversation and is **not yet committed or copied into the project**. Copy it locally to:
`data/raw/coes/energy_daily/2018-2019.csv`
This path is ignored by Git. Then run:
```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2019.yaml
python scripts/build_coes_wide_silver.py --config configs/coes_wide_silver_2018_2019.yaml
```
These steps generate structural Bronze and diagnostic Silver outputs only; they intentionally do not integrate power to MWh.

### Acquisition routes — ANA, SENAMHI, PISCOp

- **ANA/SNIRH:** the existing Mantaro ArcGIS service describes 37 hydrometric stations, but its automated endpoint timed out in the latest workflow. The SNIRH Visor por Cuencas exposes a `Datos Exportar` interface. Export the station catalogue for the approved basin, preserving station codes, names, coordinates, basin/river, units/variables, metadata and export date. The catalogue is not a time series. Request historical flow/level records and station metadata via ANDREA/ONRH or `snirh@ana.gob.pe`; require station ID, variable, unit (e.g. m³/s for discharge), frequency, period, QC, timestamps and explicit reuse terms. Never link a station to a plant by nearest distance alone.
- **SENAMHI station observations:** register through `https://www.senamhi.gob.pe/?p=registro` with the requested identity/contact fields and confirm the account through email. Then use the data-download portal, log in, select each required station on the map, choose the date range, and download the daily meteorological file (precipitation, Tmax, Tmin as provided by the station). Save the untouched download plus a manifest. Review station metadata, missingness, quality-control flags, publication timing and licence/terms. Do not treat this meteorological export as ANA river-flow observations.
- **PISCOp v3:** the public Figshare v2 record currently displays a GPL 3.0+ licence and a national daily gridded rainfall product for 1981–2025 at 0.1°; the prior workflow had a false-negative licence allowlist that accepted only CC BY/CC0. The allowlist now includes the record's GPL-3.0 URL, and the 1.5-GB workflow is manual-dispatch only to prevent accidental downloads on every code push. Run it explicitly after verifying the article/version file-level licence metadata. PISCOp is gridded precipitation, not a station series; after acquisition, choose a hydrological basin/AOI, extract or area-average the relevant grid cells, audit missingness and grid/time coordinates, and separately establish historical `available_at` before causal backtesting.

**Current gate:** PISCOp acquisition has not yet been run; ANA/SENAMHI station series have not yet been acquired. The workflow and configuration changes improve the acquisition route but do not mean the data are already local or Gold-ready.


## Correction — COES full historical wide-export scope

The COES wide export candidate is **not limited to `2018-2019.csv`**. The user's local project screenshot confirms these five partitions already exist in `data/raw/coes/energy_daily/`:

- `2018-2019.csv`
- `2020-2021.csv`
- `2022-2023.csv`
- `2024-2025.csv`
- `2026.csv`

The user reports the combined time span as **2018-01-01 00:15 through 2026-11-01 00:00**. If every quarter-hour timestamp is present, the expected total is 309,696 rows. This is an expected count derived from the endpoints; it is not a substitute for running the audit on all five files.

The prior numerical metrics in `COES_2018_2019_WIDE_EXPORT_AUDIT_2026-12-08.md` refer only to the first partition. The other four partitions and aggregate boundaries have not been inspected by this runtime. The local screenshot confirms their presence, not their byte-level integrity or coverage.

Run the full-history configurations, not the single-partition configurations:

```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
python scripts/build_coes_wide_silver.py --config configs/coes_wide_silver_2018_2026.yaml
```

Gold and training remain HOLD pending unit/statistic provenance, timestamp semantics, exact point-to-unit-to-plant identity, parent/child duplicate prevention, and measurement boundary verification.
