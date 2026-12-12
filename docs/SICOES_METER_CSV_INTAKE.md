# SICOES generation-meter CSV intake

## Acquisition protocol (adapted from Gridvia_Analytics)

The project's Gridvia implementation in `src/sources/coes.py` provides the
verified acquisition pattern to port: establish a session against the portal,
POST `/validarexportacion`, POST `/exportar`, then GET `/descargar?tipo=...`.
It downloads month-by-month, retries with a renewed session, and caches files
to avoid re-downloading completed months. Do not reuse its solar company list,
parameter IDs or solar plant aliases for the hydropower study.

Portal: https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion

## Automated monthly acquisition (Gridvia protocol port)

The downloader now reproduces the session/export sequence in
`Gridvia_Analytics/src/sources/coes.py`, but makes the company, generation-type
and central filter IDs explicit. It does not reuse Gridvia's solar company list
or its plant aliases.

```powershell
python scripts/download_sicoes_hydro_monthly.py `
  --date-from 2018-01-01 --date-to 2025-12-31 `
  --companies "<COES COMPANY IDS>" `
  --generation-type "<HYDRO GENERATION TYPE ID>" `
  --central "<ALL OR SELECTED CENTRAL FILTER ID>" `
  --parameter "<EXACT ACTIVE-POWER PARAMETER ID>"
```

The script downloads partial or complete calendar months, retries once with a
new session, and stores original response bytes plus a per-window manifest.
Each filename includes a deterministic filter fingerprint, so different filter
selections never overwrite one another. A cached export is reused only when the
date window, all filter IDs and the raw SHA-256 match. An optional
session cookie can be supplied through the `COES_COOKIE` environment variable.
All four filter inputs must be copied from the live SICOES controls; do not guess
or borrow IDs from the dispatch API or another COES screen. The parameter ID
is mandatory and is recorded per file; there is no implicit default parameter.
A successful HTTP response is not enough: inspect the CSV header/content and
manifest before using the data. The download process preserves blank dates
unchanged; the validator records the requested window start as a separate
provisional anchor for each undated row.

## Operator acquisition

1. Select an explicit date window in the portal and choose the hydro company,
   generation type, central (where available) and active-generation parameter.
   Record the exact option values (not only their visible labels) for all four filters.
2. Export CSV and store each original response under
   `data/raw/coes/sicoes_generation_meter/` without editing it.
3. Keep the exact submitted filters, endpoint, retrieval timestamp, HTTP status,
   bytes and SHA-256 beside every downloaded file.
4. Run the validator below. It retains blank `Medifecha` rows and assigns the
   query-window start only to a separate provisional anchor field. It does not
   change the source CSV and never calls that anchor an observed date.

## Validation

```powershell
python scripts/validate_coes_meter_export.py `
  --csv data/raw/coes/sicoes_generation_meter/export.csv `
  --date-from 2025-01-01 --date-to 2025-01-31 `
  --company "EXACT UI SELECTION" `
  --generation-type "Hidroelectrica" `
  --parameter "EXACT UI SELECTION"
```

The manifest records every undated source row with its CSV row number,
`Ptomedicodi`, provisional window-start anchor, and the explicit role
`QUERY_WINDOW_START_NOT_OBSERVED`. Do not join provisional anchors into a
measured generation panel. They are acquisition bookkeeping until validated
against dated portal exports, meter metadata, and other primary records.

## Reusable project crosswalk

The existing command is valid:

```powershell
python scripts/crosswalk_coes_medidores.py --meter-file <JSON_OR_CSV>
```

It uses `hydropower_forecasting.data.coes_medidores_crosswalk.run_crosswalk`
and produces candidate meter-to-CDispatch associations. It is not the SICOES
downloader and must not be treated as a plant-identity approval. The separate
measurement-point catalogue command accepts repeated files:

```powershell
python scripts/probe_coes_measurement_catalog.py `
  --meter-file <RAW_METER_JSON> `
  --meter-file <SECOND_RAW_METER_JSON>
```

## Plant inventory

`configs/plants.yaml` is currently empty by design. The Charcani audit contains
a documented candidate set (points 151, 152, 153; C.H. Charcani III, IV, V),
and the OSINERGMIN 2014 GeoJSON manifest is available as historical inventory
evidence. Neither alone authorizes silently populating the experimental cohort.
The acquisition pipeline must preserve all downloaded point IDs, then create a
candidate inventory with evidence references and explicit status; selection
and historical active dates are a separate validation step.

## Interpretation

A structural PASS means only that the CSV can be parsed, has the required point
key and 96 H columns, contains no malformed nonempty dates, out-of-window
dated rows, blank point IDs or duplicate dated point/date keys. A PASS with
undated rows preserves those rows and exposes them for subsequent resolution.

Neither status establishes units, interval statistic, measurement boundary,
plant identity, licence or target suitability. No daily MWh aggregation,
imputation or model training is authorized.


## COES hydro technical-sheet inventory (77 elements)

The user-provided COES inventory screenshots identify 77 hydroelectric technical
sheet elements. The catalog is stored in
`configs/coes_hydro_technical_sheets.json`. Every detail page follows the
verified URL contract:

```
https://www.coes.org.pe/Portal/equipamiento/fichatecnica/IndexDetalle?idFicha=31&idElemento={id_elemento}
```

Acquire the original HTML pages (without manual opening) using:

```powershell
python scripts/acquire_coes_hydro_technical_sheets.py
```

The downloader stores one byte-preserved HTML response and SHA-256 manifest
per element under `data/raw/coes/technical_sheets/`, plus an acquisition
summary. This is a raw acquisition stage, not yet a technical-field extraction:
the COES page may render some details dynamically. Inspect the saved HTML and
identify any secondary data endpoints before claiming that capacity, head,
turbine, reservoir or regulation fields have been extracted. Inventory names
and companies are transcribed from the supplied screenshots and are not a
substitute for the COES detail-page contents.


## 96-slot interval semantics gate

The COES Medidores de Generación API documents the H1..H96 quarter-hour
sequence (H1=00:15 through H96=00:00). This supports the interval structure
and interval-ending label convention. It does not, by itself, establish the
physical unit or statistical meaning of the values for the exact SICOES export
parameter/filter.

The current profile audit found a median ratio of 4.000000 between the sum of
the 96 source-native values and the portal-reported daily total for profiles
with positive totals. This is consistent with, but does not prove, a hypothesis
of 15-minute average MW versus daily MWh. Keep units and statistic unverified.

Run the diagnostic:

    python scripts/audit_sicoes_interval_semantics.py

See docs/SICOES_INTERVAL_SEMANTICS_AUDIT.md for evidence, outputs, limitations,
and the documentary requirements. Do not apply Simpson/trapezoidal quadrature,
multiply values by 0.25 h, reconstruct daily MWh, promote Gold, or train until
the exact parameter metadata confirms the measurement statistic, unit,
interval convention, daily-total definition/boundary, and point identity.

## Daily target availability audit

The SICOES daily source-native profiles already acquired for the current study
can be screened for availability of the portal-reported daily total without
reacquiring data or reconstructing energy from the 96 slots.

Run:

    python scripts/audit_sicoes_daily_target_availability.py

Default input: data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv
Default outputs: outputs/sicoes_daily_target_availability_audit/

See docs/SICOES_DAILY_TARGET_AVAILABILITY_AUDIT.md for output definitions and
interpretation. The script uses exact point/company/central/unit keys,
distinguishes missing target rows from absent profile dates, screens literal
BESS names separately, and leaves technology identity unverified for all
non-BESS records. It does not impute missing totals, derive MWh from H1..H96,
promote Gold, or authorize training.
