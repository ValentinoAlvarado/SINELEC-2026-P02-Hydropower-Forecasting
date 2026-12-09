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

## 8. Exportes CSV de las 77 fichas centrales y sus unidades (2026-12-09)

Se incorporó una segunda ruta de ingestión para los 154 CSV exportados desde Excel: un archivo `<central_id>__CENTRALES.csv` y otro `<central_id>__UNIDADES DE GENERACIÓN.csv` por ficha. El directorio de entrada local es `data/raw/coes/technical_sheets/`. El parser no consulta COES ni vuelve a abrir Excel.

Ejecución desde la raíz del repositorio:

```powershell
python scripts/ingest_coes_technical_sheet_exports.py
```

El módulo valida los pares por ID central, las identidades de ficha, extrae valores, etiquetas, códigos jerárquicos, unidades declaradas, ID de central y los IDs de unidades indicados en las cabeceras. Produce:

- `data/interim/coes/technical_sheet_exports/central_dimension.csv` y `unit_dimension.csv`: una fila por central/unidad, con atributos originales como columnas.
- `central_attributes_long.csv` y `unit_attributes_long.csv`: registros atributo-valor en formato largo, conservando etiqueta, código, sección, unidad y valor RAW.
- `technical_sheet_exports_manifest.json`: SHA-256 de los 154 CSV, conteos y checksums de salida.

Si todos los hashes de entrada y salida coinciden con el manifiesto, la ejecución devuelve `REUSED_VALID_CACHE` y no vuelve a parsear. Para forzar una reconstrucción deliberada, añade `--force`.

## 9. Unión con las series temporales y el target diario candidato

Notebook 02 reutiliza los puentes de identidad COES ya validados para series → central/unidad y une sus IDs exactos con las dimensiones CSV. No vuelve a inferir IDs por similitud de nombres. Los productos se guardan en `data/processed/coes_static_temporal_bridge_2018_2026/`.

Cuando existe `coes_daily_energy_candidates.csv`, el notebook produce además `data/processed/coes_static_target_candidate_panel_2018_2026/P02_COES_static_target_candidate_panel.csv`, que combina las filas serie-fecha de target candidato con atributos estáticos centrales/unidad para series con cruce documental. El script también es idempotente por SHA-256.

**Interpretación obligatoria:** esto es un panel de investigación candidato, no GOLD ni un dataset autorizado para entrenamiento. El target diario proviene del supuesto no verificado de 96 valores de potencia activa media MW por intervalos de 15 minutos; el cruce temporal no demuestra que la serie sea el medidor físico de la unidad. Además, las fichas CSV son snapshots consultados el 09/12/2026 y no prueban disponibilidad histórica de variables estáticas en los orígenes 2018–2026. Identidad de punto/medidor, frontera, estadístico, unidad y vintage siguen en HOLD.
