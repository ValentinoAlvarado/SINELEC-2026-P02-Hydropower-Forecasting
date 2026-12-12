# Central-by-central hydrology acquisition plan

## Purpose

Build an auditable acquisition and validation backlog for every hydroelectric
central in the COES technical-sheet seed catalogue. The plan answers, central
by central, which target and hydrological covariates are required, which source
assets are already represented locally, which exact metadata candidates exist,
and which links still need engineering or documentary evidence.

The 77-entry seed catalogue is **not** an approved modelling cohort. The output
is an acquisition plan, not a Gold dataset, and it never authorizes training.

## Inputs

The builder reads the following local assets when available:

| Input | Use | What it does not prove |
|---|---|---|
| `configs/coes_hydro_technical_sheets.json` | Central IDs, labels and companies | Current complete fleet or study cohort |
| `data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv` | Populated, typed ficha values for reservoir names/volumes and explicit basin/river fields; empty schema fields and PDF references are not configuration evidence | Validated plant configuration or time series |
| `data/interim/coes/hydrology_daily/coes_hydrology_caudal_daily_long.csv.gz` | Daily COES caudal point candidates | Point-to-central identity or upstream role |
| `data/interim/coes/hydrology_daily/coes_hydrology_volumen_daily_long.csv.gz` | Daily COES volume point candidates | That a point measures reservoir storage for a given central |
| `data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv` + `.manifest.json` | Source-native COES SICOES generation-meter profiles; exact central label, point ID, company, unit and coverage metadata | Verified MWh/MW semantics, metering boundary, unit/plant identity or forecast-time availability |
| `data/interim/ana/ana_station_candidates*.csv` | ANA station inventory discovery | ANA historical observations |
| `data/interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_catalog.csv` | ANA Pfafstetter AOI candidates by exact basin name | Approved central catchment, outlet point or hydrological connectivity |
| `data/interim/senamhi/senamhi_station_candidates*.csv` | SENAMHI WFS station inventory discovery, recovering source station names, categories and service metadata from raw properties | SENAMHI historical observations or proven availability of a requested variable |
| `data/interim/institutional_crosswalk/institutional_crosswalk.csv` | Documentary/engineering identity links | Approval unless validator and provenance gates pass |

The builder loads all matching dated ANA/SENAMHI candidate CSV snapshots and
deduplicates only identical provider-native keys. ANA and SENAMHI remain separate
providers. A duplicate record exposed through ANA interoperability must retain
its original station/record identity and provider provenance.

## Run

From the repository root, after the preceding acquisition/extraction jobs have
produced their local files:

```powershell
python scripts/build_plant_hydrology_acquisition_plan.py
```

Optional input/output overrides (single PowerShell command):

```powershell
python scripts/build_plant_hydrology_acquisition_plan.py --technical-items data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv --coes-hydrology-dir data/interim/coes/hydrology_daily --sicoes-profiles data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv --sicoes-profiles-manifest data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.manifest.json --ana-dir data/interim/ana --senamhi-dir data/interim/senamhi --crosswalk data/interim/institutional_crosswalk/institutional_crosswalk.csv --output-dir data/interim/plant_hydrology_acquisition
```

A missing optional catalogue or daily series is recorded as an input note; the
builder does not invent a series or fail the entire central inventory solely
because a provider has not yet supplied its export. The COES seed catalogue is
required because it defines the inventory being planned.

## Automated refresh and build

The workflow `P02 Central-by-Central Acquisition Plan` runs on qualifying
pushes to the feature branch and can also be started manually from GitHub
Actions. It first restores the last available COES technical-sheet and SICOES
source artifacts (run IDs `48513673541` and `47979787062`, respectively),
then seeds the working `data/` directories. This permits reuse of previously
acquired RAW/INTERIM evidence when no COES session cookie is configured. It
then attempts to refresh COES central/unit technical fichas, ANA station
and Pfafstetter inventories, and the SENAMHI public WFS station catalogue.
When the repository secret `COES_COOKIE` is configured, it also refreshes the
November 2026 SICOES generation profile snapshot. Acquisition steps are
individually non-blocking so a failed external source is recorded as a HOLD
instead of preventing the remaining source inventories from being processed.

The final plan and source evidence are uploaded as a 30-day GitHub Actions
artifact named `p02-central-acquisition-plan-<run_id>`. Existing local COES
caudal/volume Excel exports are not silently imported by this workflow; place
their validated long outputs under `data/interim/coes/hydrology_daily/` before
running the builder to include those point candidates.

## Outputs

Created under `data/interim/plant_hydrology_acquisition/`:

- `central_acquisition_matrix.csv`: one row per COES seed central, with
  hydraulic profile signals, exact candidate counts, approval state and next
  engineering/acquisition action.
- `central_series_requirements.csv`: one row per central and required or
  conditional variable: generation target, streamflow, reservoir volume/level,
  precipitation and temperature.
- `source_candidates.csv`: point/station candidates with provider-native ID,
  variable, units, metadata match rationale, source period and crosswalk status.
- `central_technical_signals.csv`: the source-ficha labels/values that triggered
  hydraulic profile classification; these are review leads, not assertions.
- `central_hydrology_acquisition_plan.json`: counts, input notes, methods,
  limitations and output manifest.

The hydraulic profile is inferred only from populated, non-file ficha values.
An empty reservoir field, a generic template row, or a PDF link to a hydraulic
scheme does not prove that the plant has a reservoir. Basin/river candidates
are emitted only from explicit character fields named as basin or river data.
The word `reservorio` is not treated as a substring match for `río`. Where
ficha values do not identify the basin or river, the station/AOI part of the
plan remains on HOLD and needs a separate, documented hydrological crosswalk.

## COES SICOES generation-profile inventory

The SICOES acquisition artifact for 2026-11-01 through 2026-11-30 contains
5,100 daily source-profile rows for 170 measurement points and 80 source-native
central labels. All 5,100 rows report 96 of 96 slots populated; the portal's
daily total is blank in 659 rows. An exact normalized central-label comparison
against the 77-entry COES technical-sheet seed catalogue maps 76 seed centrals
to source labels and leaves one seed central (C.H. PIAS 1) without a profile in
this November snapshot. Four source labels remain unmatched:
`BESS-8DEAGOSTO`, `BESS-YARUCAYA`, `C.H. CHARCANI IV` and
`C.H. CHARCANI VI`, covering six measurement-point IDs. No company mismatch
was found among the 76 exact label matches. These counts describe candidate
label alignment only; they do not approve any point-to-unit-to-plant edge. Its manifest explicitly labels the interval-slot quantity as
`UNVERIFIED_SOURCE_NATIVE_VALUES`, the portal total as an MWh-labelled but
not independently verified value, and the plant identity as unverified.

The builder reads the profile CSV only when its manifest exists, the file SHA-256
matches `output_sha256`, the dataset ID and semantic gate match the expected
contract, and the manifest explicitly keeps training unauthorized. It groups
profiles by measurement point, company, central label and unit. It records
profile days, complete days, missing reported-total days, interval-count
ranges and source-file hashes. It never parses, sums, converts or emits the
96 slot values or the portal's reported total.

A SICOES point becomes a central-specific candidate only on exact normalized
central-label match to a unique COES seed-catalogue name. A profile central
label with no unique seed match remains an unmatched source candidate rather
than being discarded or assigned to a nearby plant. The normalizer keeps
`C.H.`, `M.C.H.` and `P.C.H.` identity classes distinct. A company conflict
is explicitly held. Unmatched or ambiguous labels remain in
`source_candidates.csv` with no central ID; they are not silently discarded
or assigned by fuzzy matching. Even an exact central label is not a verified
point-to-unit-to-plant relationship. An approved COES identity crosswalk and
independent confirmation of the target quantity, unit/statistic, meter
boundary, time convention and `available_at` are still required.

The historical artifact is available from the GitHub Actions run artifact
`p02-coes-sicoes-meter-list` (artifact ID `16130634308` in the 2026-12-08
acquisition run). Extract its `interim/coes/sicoes_probe/` directory into the
local project workspace to use the default paths. The artifact is a November
2026 profile snapshot, not a 2018–2026 target series.

## Linking and scientific-use rules

1. Exact central-name in a COES point name/resource/equipment field can create a
   candidate. A COES point with an exact company **and** exact basin match can
   also create a candidate. Company-only matches are discarded.
2. An ANA/SENAMHI station candidate requires exact basin or river metadata
   matching a central basin/river signal extracted from its technical ficha.
   The source station name is recovered from the WFS properties but is never
   used as basin evidence. Station category/type and service-status attributes
   are preserved as source metadata. If the ficha does not disclose the
   required basin/river, the builder does not return every regional station as
   a pseudo-match.
3. ANA Pfafstetter AOIs are proposed only when a central-ficha basin name
   exactly matches an ANA hydrographic-unit name after accent/label
   normalization. Duplicate basin names stay ambiguous and no polygon-to-plant
   link is inferred. A Pfafstetter code and hydrological connectivity must be
   confirmed before using the AOI for station selection or spatial aggregation.
4. No fuzzy matching, nearest-neighbour assignment or coordinate-only link is
   used. A candidate remains `CANDIDATE_NOT_LINKED` until the institutional
   crosswalk has `status=VALIDATED`, a crosswalk ID/version, evidence
   reference, reviewer and review date, and passes the shared validator.
5. A station-to-basin edge alone is not a station-to-central edge. A valid
   station-to-basin edge must be paired with a validated basin-to-plant edge,
   or a direct validated station-to-plant edge, to become linked.
6. COES caudal must be classified as the right physical point (intake, natural
   flow, turbine flow, discharge, etc.) and placed upstream/downstream relative
   to the plant before it is a hydrological predictor. COES volume must be
   verified as reservoir storage and its Hm3 semantics checked.
7. ANA/SNIRH/ONRH observations, SENAMHI station observations, COES SICOES
   measurements, PISCOp precipitation and ERA5-Land reanalysis remain distinct
   product classes. PISCO-ARNOVIC is modelled hydrology, not gauged discharge.
8. Each eventual model feature still requires event time, available-at time,
   units, quality control, coverage, rights/reuse terms and forecast-origin
   availability. A historical observation on or after the prediction origin
   cannot be silently used as a forecast covariate.

## Interpretation

The plan is designed to identify the next evidence needed for each central,
not to claim every central already has adequate data. Empty candidate counts
mean that the local inventory did not support a central-specific candidate
under these strict matching rules; they do not prove that no station or series
exists. A catalogue match is not an observation series, and a linked station is
not automatically eligible for training.
