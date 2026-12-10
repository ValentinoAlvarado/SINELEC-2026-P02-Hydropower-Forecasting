# Flujo de notebooks — SINELEC-2026-P02

**Estado actualizado:** 2026-12-09  
**Rama:** \`feature/coes-meter-export-ingestion-gate\`  
**PR #10:** abierto; no fusionado.

El repositorio mantiene exactamente tres notebooks experimentales. La lógica de transformación está en módulos y scripts versionados; los notebooks orquestan procesos, inspeccionan resultados y registran decisiones. Los datos RAW, los derivados locales y los manifiestos de ejecución no se suben a Git.

## Interfaz principal

| Notebook | Responsabilidad | Flujo |
|---|---|---|
| \`01_raw_bronze_silver.ipynb\` | Adquisición/reutilización de evidencia SICOES, ingestión de las 154 fichas CSV, auditoría BRONZE/SILVER de las cinco particiones COES 15-min y target diario candidato | \`data/raw\` → auditoría/extracción → BRONZE → SILVER → target candidato |
| \`02_silver_gold.ipynb\` | Screening y priorización de 230 series, revisión documental de identidad, unión estática central/unidad y panel diario candidato | Silver + fichas CSV → identity review → crosswalk → panel estático-temporal candidato → compuerta Gold HOLD |
| \`03_gold_model_evaluation.ipynb\` | Readiness, baselines, entrenamiento opt-in y evaluación experimental | Solo procede tras aprobación científica de Gold |

No se crean notebooks auxiliares. La prueba \`tests/test_p02_three_notebook_workflow.py\` valida el inventario y la sintaxis de los tres.

## Notebook 01 — adquisición, extracción y preparación

### Fichas técnicas

La adquisición de red del extractor SICOES existente está desactivada por defecto (\`RUN_COES_ACQUISITION=False\`). Se extrae lo que ya existe localmente sin descargar de nuevo.

La segunda entrada son los 154 CSV exportados localmente desde 77 libros Excel:

- 77 hojas \`CENTRALES\`;
- 77 hojas \`UNIDADES DE GENERACIÓN\`;
- origen: \`data/raw/coes/technical_sheets/\`.

Se ejecuta \`scripts/ingest_coes_technical_sheet_exports.py\`. Valida los 77 IDs centrales contra \`configs/coes_hydro_technical_sheets.json\`, identifica los IDs de unidad del encabezado, asocia cada libro central/unidades por prefijo de archivo o por pareja única y exacta (empresa, central), y conserva atributos jerárquicos, códigos, unidades declaradas, valores originales y SHA-256.

Los derivados quedan en \`data/interim/coes/technical_sheet_exports/\`:

- \`central_dimension.csv\`: una fila por central;
- \`unit_dimension.csv\`: una fila por unidad con ID del padre;
- tablas \`central_attributes_long.csv\` y \`unit_attributes_long.csv\`;
- \`attribute_dictionary.csv\`;
- \`technical_sheet_exports_manifest.json\`.

Los hashes de las entradas y salidas se verifican antes de parsear. Si todo coincide, se reutiliza la dimensión (\`REUSED_VALID_CACHE\`). Los CSV/Excel originales y las dimensiones derivadas permanecen locales.

### Series temporales

Las cinco particiones 2018–2026 se mantienen como RAW inmutable. BRONZE y SILVER reutilizan manifiestos y salidas solo cuando coinciden los hashes, los parámetros y los checksums. El target diario continúa siendo candidato: 96 valores y la fórmula de integración no verifican por sí solos unidad, estadístico ni frontera de medición.

## Notebook 02 — integración estática y temporal

El notebook conserva la revisión de calidad y cobertura de las series, la priorización y la revisión documental explícita. Reutiliza screening, auditoría e identity review cuando sus entradas/salidas y hashes coinciden.

La integración estática-temporal:

1. Conserva las 230 filas de series del identity review; no elimina las que quedan sin correspondencia.
2. Resuelve el central mediante regla documental única e ID COES configurado, y valida nombre y empresa contra \`central_dimension.csv\`.
3. Cuando está disponible, reutiliza el puente de unidad COES previamente validado por IDs de ficha/equipo, relación padre y hashes; contrasta el ID exacto contra \`unit_dimension.csv\`. Si no existe ese puente, usa solo los alias explícitos configurados y una coincidencia exacta del código de unidad dentro de la central.
4. Mantiene BESS separado del conjunto hidroeléctrico.
5. Une los atributos estáticos candidatos con la tabla diaria de target candidato por \`source_series_id\`.

Salidas en \`data/processed/coes_static_temporal_bridge_2018_2026/\`:

- \`P02_COES_series_static_candidate_crosswalk.csv\`: una fila por serie y estado de correspondencia;
- \`P02_COES_series_static_candidate_features.csv\`: atributos de central/unidad por serie;
- \`P02_COES_static_target_candidate_panel.csv.gz\`: filas serie-fecha con target diario candidato y atributos estáticos;
- \`P02_COES_static_temporal_candidate_manifest.json\`: trazabilidad y compuertas.

El bridge vuelve a usar sus salidas solo si coinciden los SHA-256 de identity review, dimensiones, reglas, puente de unidad opcional y target diario opcional.

### Auditoría hidrológica PISCO-ARNOVIC\n\nNotebook 02 orquesta `scripts/audit_pisco_arnovic_network.py` (topología por COMID/NextDownID) y `scripts/audit_pisco_arnovic_external_geometry.py` (proximidad descriptiva entre extremos de segmentos fuente que comparten destinos externos). El segundo proceso requiere el extra `hydromet` por Shapely. No aplica un umbral de distancia arbitrario ni declara continuidad geométrica PASS: el segmento destino no está presente para comparar su geometría. Los CSV/JSON/MD resultantes se guardan localmente en `outputs/hydrology/pisco_arnovic_network/`. El estado de estas auditorías no autoriza asociación planta-cuenca ni entrenamiento.\n\n## Notebook 03 — entrenamiento y evaluación

El entrenamiento y los experimentos siguen siendo opt-in. No se activa automáticamente por el hecho de que se haya construido el panel candidato. La elegibilidad del target y de los predictores debe estar aprobada antes de ejecutar AutoGluon.

## Restricciones científicas que siguen vigentes

- Las 77 fichas CSV son snapshots consultados en diciembre de 2026. No demuestran disponibilidad histórica de cada atributo en los orígenes de pronóstico 2018–2026.
- La unión serie-unidad es candidata y no demuestra identidad del medidor físico ni del punto de medida.
- Punto/medidor, frontera de medición, estadístico temporal y unidad de ingeniería siguen sin verificación.
- El target sigue siendo \`generation_energy_mwh_candidate\`, calculado bajo el supuesto de potencia activa media MW por intervalo de 15 minutos. No está autorizado como target Gold.
- \`static_predictors_authorized=False\`, \`gold_authorized=False\` y \`training_authorized=False\` permanecen explícitos.
- El panel estático-temporal no reemplaza ni modifica la Silver maestra de 15 minutos.

Runbook detallado: \`docs/COES_STATIC_TEMPORAL_CSV_INTEGRATION.md\`.

## Ejecución local (PowerShell)

Desde la raíz del repositorio:

\`\`\`powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pip check
python -m pytest -q
jupyter lab
\`\`\`

Ejecuta Notebook 01 de arriba abajo y después Notebook 02. Si las entradas no cambiaron, las etapas con caché reutilizan sus resultados; no actives flags \`force\` salvo que quieras reconstruir deliberadamente una etapa. Notebook 03 permanece sin entrenamiento mientras sigan cerradas las compuertas científicas.

La validación CI comprueba sintaxis, tests y estructura de notebooks; no ejecuta los notebooks end-to-end sobre los datos privados locales del usuario. 
