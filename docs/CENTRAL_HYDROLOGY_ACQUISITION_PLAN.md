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
| \`configs/coes_hydro_technical_sheets.json\` | Central IDs, labels and companies | Current complete fleet or study cohort |
| \`data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv\` | Ficha signals for reservoir, river, basin and hydraulic equipment | Validated plant configuration or time series |
| \`data/interim/coes/hydrology_daily/coes_hydrology_caudal_daily_long.csv.gz\` | Daily COES caudal point candidates | Point-to-central identity or upstream role |
| \`data/interim/coes/hydrology_daily/coes_hydrology_volumen_daily_long.csv.gz\` | Daily COES volume point candidates | That a point measures reservoir storage for a given central |
| \`data/interim/ana/ana_station_candidates*.csv\` | ANA station inventory discovery | ANA historical observations |
| \`data/interim/senamhi/senamhi_station_candidates*.csv\` | SENAMHI WFS station inventory discovery | SENAMHI historical observations |
| \`data/interim/institutional_crosswalk/institutional_crosswalk.csv\` | Documentary/engineering identity links | Approval unless validator and provenance gates pass |

The builder loads all matching dated ANA/SENAMHI candidate CSV snapshots and
deduplicates only identical provider-native keys. ANA and SENAMHI remain separate
providers. A duplicate record exposed through ANA interoperability must retain
its original station/record identity and provider provenance.

## Run

From the repository root, after the preceding acquisition/extraction jobs have
produced their local files:

\`\`\`powershell
python scripts/build_plant_hydrology_acquisition_plan.py
\`\`\`

Optional input/output overrides (single PowerShell command):

\`\`\`powershell
python scripts/build_plant_hydrology_acquisition_plan.py --technical-items data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv --coes-hydrology-dir data/interim/coes/hydrology_daily --ana-dir data/interim/ana --senamhi-dir data/interim/senamhi --crosswalk data/interim/institutional_crosswalk/institutional_crosswalk.csv --output-dir data/interim/plant_hydrology_acquisition
\`\`\`

A missing optional catalogue or daily series is recorded as an input note; the
builder does not invent a series or fail the entire central inventory solely
because a provider has not yet supplied its export. The COES seed catalogue is
required because it defines the inventory being planned.

## Outputs

Created under \`data/interim/plant_hydrology_acquisition/\`:

- \`central_acquisition_matrix.csv\`: one row per COES seed central, with
  hydraulic profile signals, exact candidate counts, approval state and next
  engineering/acquisition action.
- \`central_series_requirements.csv\`: one row per central and required or
  conditional variable: generation target, streamflow, reservoir volume/level,
  precipitation and temperature.
- \`source_candidates.csv\`: point/station candidates with provider-native ID,
  variable, units, metadata match rationale, source period and crosswalk status.
- \`central_technical_signals.csv\`: the source-ficha labels/values that triggered
  hydraulic profile classification; these are review leads, not assertions.
- \`central_hydrology_acquisition_plan.json\`: counts, input notes, methods,
  limitations and output manifest.

## Linking and scientific-use rules

1. Exact central-name in a COES point name/resource/equipment field can create a
   candidate. A COES point with an exact company **and** exact basin match can
   also create a candidate. Company-only matches are discarded.
2. An ANA/SENAMHI station candidate requires exact basin or river metadata
   matching a central basin/river signal extracted from its technical ficha.
   If the ficha does not disclose the required basin/river, the builder does
   not return every regional station as a pseudo-match.
3. No fuzzy matching, nearest-neighbour assignment or coordinate-only link is
   used. A candidate remains \`CANDIDATE_NOT_LINKED\` until the institutional
   crosswalk has \`status=VALIDATED\`, a crosswalk ID/version, evidence
   reference, reviewer and review date, and passes the shared validator.
4. A station-to-basin edge alone is not a station-to-central edge. A valid
   station-to-basin edge must be paired with a validated basin-to-plant edge,
   or a direct validated station-to-plant edge, to become linked.
5. COES caudal must be classified as the right physical point (intake, natural
   flow, turbine flow, discharge, etc.) and placed upstream/downstream relative
   to the plant before it is a hydrological predictor. COES volume must be
   verified as reservoir storage and its Hm3 semantics checked.
6. ANA/SNIRH/ONRH observations, SENAMHI station observations, COES SICOES
   measurements, PISCOp precipitation and ERA5-Land reanalysis remain distinct
   product classes. PISCO-ARNOVIC is modelled hydrology, not gauged discharge.
7. Each eventual model feature still requires event time, available-at time,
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
