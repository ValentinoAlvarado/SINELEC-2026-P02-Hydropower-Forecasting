# COES hydro technical-sheet JSON acquisition and extraction

## Acquisition
The browser-discovered endpoint is `POST /Portal/equipamiento/fichatecnica/GenerarDetalleFichaTecnica`, using `tipo`, `idTipo`, `idElemento`, and `idFicha` from validated page hidden fields. Raw JSON is stored with SHA-256 manifests. The 77-element inventory is source evidence and must be reconciled with the live COES catalogue before treating it as a complete population.

## Extraction and notebook
Run the deterministic long-form extractor:

```powershell
.\.venv\Scripts\python.exe scripts/extract_coes_hydro_technical_features.py
```

Or execute `notebooks/03_coes_technical_features.ipynb`, which is an orchestration and audit container around the versioned script. The script writes:
- `coes_hydro_technical_items_long.csv`: one row per terminal item in `ListaAllItems`;
- `coes_hydro_equipment_long.csv`: associated equipment records, separate from plant attributes;
- `coes_hydro_ficha_metadata.csv`: ficha metadata and raw/decoded COES dates;
- `extraction_summary.json` and `coes_hydro_extraction_errors.csv`.

## Cleaning policy
Raw JSON is immutable. Explicit null tokens are normalized in a separate field; original values and labels remain available. Numeric parsing is only a candidate transformation (including decimal comma), not proof of comparable physical quantities. Units are taken only from declared source fields. No imputation, fuzzy entity matching, inferred regulation class, inferred capacity/head/flow, or automatic temporal validity is performed.

## Modeling eligibility
Only truly invariant, semantically verified plant attributes may be considered for AutoGluon static features. Versioned attributes require defensible validity intervals and as-of joins. Equipment-level attributes remain distinct from plant-level attributes. The notebook creates an editable review register; it does not authorize model training or claim empirical results.
