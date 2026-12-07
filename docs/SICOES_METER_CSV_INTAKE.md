# SICOES generation-meter CSV intake

The SICOES generation-meter page exposes date, company, generation-type and
parameter filters and offers CSV/Excel export. This export route is separate
from the annual WebApi snapshots. Do not assume that a null `Medifecha` means
the row or its H1-H96 values should be discarded.

## Acquisition unit and query window

Acquire each selected hydroelectric company/plant separately where the portal
filters permit it. Use the exact date interval required by the study and the
active-generation parameter. Preserve each original CSV byte-for-byte and
record the exact company, generation type, parameter, date range and retrieval
time. Do not merge different plants or parameters into one raw file.

For every exported file:

1. Open https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion.
2. Select the date interval, company, generation type and parameter.
3. Export CSV and store it under `data/raw/coes/sicoes/<company_slug>/<from>_<to>/`.
4. Keep the source file unchanged; do not open/save it in spreadsheet software
   before hashing.
5. Run the validator:

```powershell
python scripts/validate_coes_meter_export.py `
  --csv data/raw/coes/sicoes/<company_slug>/<from>_<to>/export.csv `
  --date-from 2025-01-01 --date-to 2025-01-31 `
  --company "EXACT UI SELECTION" `
  --generation-type "Hidroelectrica" `
  --parameter "EXACT UI SELECTION"
```

The manifest records SHA-256, byte count, exact filters, schema, point/date
coverage, duplicate dated point keys, slot non-null counts and identity
metadata completeness.

## Null date handling

- A blank source date is retained. It is counted as `blank_dates`, not treated
  as a malformed date and not used as a reason to discard the row.
- The manifest records the CSV row number, point ID and query-window start as
  `provisional_date` with role
  `QUERY_WINDOW_START_NOT_OBSERVED`.
- This provisional anchor is bookkeeping only. It is not inserted into the
  source CSV, is not an observed event date, and cannot enter the daily target.
- A non-empty but unparseable date remains a structural failure.
- Dated rows are checked against the requested window; duplicate dated
  point/date keys remain a failure. Undated rows are not silently deduplicated.
- A file with otherwise valid structure and blank dates receives
  `PASS_WITH_UNDATED_ROWS`, not a fully date-resolved PASS.

The date anchor can later be reconciled against the actual SICOES filter,
portal request parameters, export metadata, API response and neighboring
periods. Do not replace source nulls in-place.

## Crosswalk and scientific gates

The existing conservative crosswalk command is:

```powershell
python scripts/crosswalk_coes_medidores.py --meter-file <path-to-export>
```

It produces point/equipment candidates only. It does not prove plant identity.
A structural pass does not establish engineering units, interval statistic,
measurement boundary, plant identity, licence or suitability for the target.

Plant crosswalk, unit/statistic, measurement boundary, daily MWh aggregation
and model training remain HOLD/NOT AUTHORIZED until primary evidence resolves
them. Do not infer that H1-H96 are average MW solely from their shape or names.

## Automated tests

```powershell
python -m pytest -q tests/test_validate_coes_meter_export.py
```
