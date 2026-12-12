# COES SICOES — Medidores de Generación (/lista)

## Observed contract
Browser Network evidence confirms a successful same-origin XHR:
- POST `https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion/lista`
- `application/x-www-form-urlencoded; charset=UTF-8`
- response `text/html; charset=utf-8`
- form fields: `fechaInicial`, `fechaFinal`, `empresas`, `tiposGeneracion`, `central`, `parametro`, `nroPagina`
- observed IDs: hydro generation=1, central COES=1, active-power parameter=1
- HTML table headings: date, measurement point, company, central, unit, Total Energía Activa (MWh), 96 time labels.

The session cookie is not committed. Client obtains a fresh ASP.NET session from the landing page; optionally COES_COOKIE can be supplied as an environment variable.

## Client
`scripts/download_sicoes_hydro_monthly.py` performs the observed POST, increments `nroPagina`, validates an HTML table response, preserves every page byte-for-byte and writes SHA-256 request manifests. Repeated identical page hashes stop the crawl. A short-page stop is explicitly heuristic because the browser evidence did not include the `paginado` request contract or total-page metadata.

Example:
```powershell
$companies = "14260,69,15214,11772,12439,11777,10481,12056,12362,13196,15478,12896,10628,15707,10420,12708,13165,10901,15571,12584,11480,11095,17,11153,58,19,10684,22,30,27,40,11228,23,24,2,11389,14173,11412,206,11544,11058,12097,10552,11429,12884,15624,15392,10725,11527,10647,15331,14973,11981,11840,11841,12974,10974,11258,11644,11444,11940,12364,11149,11528,12634,15849,12624,13726,12479,14807,11185,13,10916,13965,14537,67,108,11217,12480,15259,11102,13120,11218,11063,149,11323,10784,13966,15009,61,10913,10587,8,138,12758,11103,15080,10,15683,11410,14342,13984,167,10422,180,11146,15014,4,5,9,76,11563,10636,11129,11509,12096,11395,13783,18,48,10582,11064,47,11100,10755,12190,11053,10984,11101,11486,6,11567,10767,11894"
python scripts/download_sicoes_hydro_monthly.py --date-from 2026-11-01 --date-to 2026-11-30 --companies $companies --generation-type 1 --central 1 --parameter 1
```

## Scientific status
The HTML table exposes an MWh-labelled daily total and 96 time-labelled cells. It does not by itself establish whether interval cells are MW averages or interval MWh, exact interval boundary convention, meter boundary, historical publication availability, or reuse licence. No MWh target is derived from interval cells, no zero is inferred from absent cells, and no training authorization is granted.

## Pagination
`nroPagina` is observed. Total-pages/page-size metadata was not supplied. Client status distinguishes short-page heuristic, repeated-page detection and page-limit truncation. Acquisition completeness remains subject to review of the `paginado` network request and actual page counts.


## Date-resolved daily profile output

The preparation command now produces two distinct data products:

- `data/interim/coes/sicoes_meter_intervals_raw.csv`: long-form rows preserving each displayed interval value, original interval label, row/column coordinates, source HTML filename and SHA-256.
- `data/interim/coes/sicoes_hydro_daily_profiles.csv`: one row per source date and displayed measurement-point identity, with 96 source-native slots (`source_slot_01` … `source_slot_96`), the portal-reported `Total Energía Activa (MWh)` field, and completeness diagnostics.

The profile builder is implemented in `scripts/build_sicoes_hydro_daily_profiles.py`. It uses the original source-column order and preserves the interval labels in the manifest. It rejects unparseable/sentinel dates, blank point IDs, duplicate date/point/interval observations and profiles without 96 distinct source labels. Missing values remain missing. It does not infer interval timestamps or convert the slots to MW/MWh.

The portal's reported daily total is retained as `reported_total_energy_active_mwh`, but its definition, measurement boundary and publication availability remain subject to independent verification. This is a dated historical source-profile dataset; it is not yet an approved `generation_energy_mwh` modelling target. The manifest explicitly keeps `training_authorized=false`.


## Reproducible monthly acquisition command

The orchestration script `scripts/prepare_sicoes_hydro_intervals.py` splits the requested date range into non-overlapping calendar-month windows, downloads each window, parses every retained page, and builds the daily source-native profiles. For the currently supplied P02 scope (company ID `14260`, 2026-01-01 through 2026-11-30), the command is:

```powershell
python scripts/prepare_sicoes_hydro_intervals.py --date-from 2026-01-01 --date-to 2026-11-30 --companies 14260
```

The notebook and `.env.example` carry those defaults. The per-window manifests remain the authority for pagination status. A repeated page stops a window operationally but does not certify full pagination; page-limit exhaustion returns a nonzero status. The top-level acquisition audit retains each monthly result and sets no scientific training authorization.
