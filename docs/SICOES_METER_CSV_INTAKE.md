# SICOES generation-meter CSV intake

The SICOES generation-meter page exposes date, company, generation-type and
parameter filters and offers CSV/Excel export. The public annual WebApi probe
does not supply usable row dates in its preserved response. Use the UI export
as a separate, auditable acquisition route.

## Procedure

1. Open https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion.
2. Select an explicit date interval, company, generation type and parameter.
3. Export CSV. Keep the downloaded file byte-for-byte; do not open/save it in
   spreadsheet software before hashing.
4. Run the intake validator from the repository root:

```powershell
python scripts/validate_coes_meter_export.py `
  --csv data/raw/coes/medidores_generacion_export.csv `
  --date-from 2025-01-01 --date-to 2025-01-31 `
  --company "EXACT UI SELECTION" `
  --generation-type "Hidroelectrica" `
  --parameter "EXACT UI SELECTION"
```

The command writes a sidecar `.manifest.json` with SHA-256, byte count,
retrieval timestamp, exact filter selections, schema fingerprint, date/point
coverage, duplicate point-date groups, 96-slot completeness and identity-field
non-null rates. The source CSV is never modified.

5. If structural validation passes, run the existing conservative crosswalk:

```powershell
python scripts/crosswalk_coes_medidores.py `
  --meter-file data/raw/coes/medidores_generacion_export.csv
```

## Interpretation

A structural PASS only means the export has a parseable date, point ID, all 96
native slots, no duplicate point/date keys and no rows outside the requested
date range. It does **not** establish engineering units, interval statistic,
meter boundary, plant identity, license or suitability for the target.

The manifest deliberately leaves plant crosswalk, unit/statistic, boundary,
daily MWh aggregation and training on HOLD/NOT AUTHORIZED. Do not override
those gates from the CSV's column names or numeric shape alone.

## Automated tests

```powershell
python -m pytest -q tests/test_validate_coes_meter_export.py
```
