# COES hydro technical-sheet JSON acquisition

## Verified browser request
The downloaded COES JavaScript calls `POST /Portal/equipamiento/fichatecnica/GenerarDetalleFichaTecnica`, with JSON response handling and form fields `tipo`, `idTipo`, `idElemento`, `idFicha`. The first two values are read from hidden inputs `hfTipoElemento` and `hfTipoElementoId`; the latter two are checked against `hfCodigo` and `hfCodigoFicha`. They are not hard-coded.

## Run
After the 77 raw HTML pages are present:
```powershell
python scripts/acquire_coes_hydro_technical_sheet_json.py
```
Raw JSON and SHA-256 manifests are written to `data/raw/coes/technical_sheets/json/`.

## Interpretation
A successful JSON response is source acquisition, not an engineering dataset. Inspect the response hierarchy (including `ListaAllItems`, `ListaTreeItems`, `FichaTecnica`, `ListaHijo`, `ListaEquipo`, `ListaEquipo2`, and `ListaGrupo`) before building a long-form extractor. Preserve labels, raw values, units, hierarchy, source hashes and nulls. The 77-element inventory remains screenshot-derived until reconciled with the live COES catalogue. Only invariant plant attributes can become AutoGluon static features; time-varying attributes need validity intervals and as-of joins.
