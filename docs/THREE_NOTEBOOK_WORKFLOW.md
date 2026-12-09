# Flujo de notebooks — SINELEC-2026-P02

## Estado del repositorio al 2026-12-08

Rama inspeccionada: `feature/coes-meter-export-ingestion-gate`. PR #10 permanece abierto y sin fusionar. El commit de partida fue `2ab0c71508961fe4efdfef1daf853f33c30b83e4`; el workflow `quality` #638 asociado a ese SHA terminó en `success`.

## Interfaz principal

| Notebook | Responsabilidad | Implementaciones existentes reutilizadas |
|---|---|---|
| `01_raw_bronze_silver.ipynb` | Auditoría BRONZE/SILVER de las cinco particiones COES 2018–2026 **y** auditoría SICOES de fichas técnicas centrales: extracción, perfil de 44 atributos, cruces wide/long/dictionary, paneles pandas y manifiesto SHA-256 local | `scripts/audit_coes_wide_exports.py`, `scripts/build_coes_interval_silver.py`, `scripts/acquire_coes_hydro_static.py`, `scripts/profile_coes_central_ficha.py`, `scripts/assess_coes_central_static_features.py`, `scripts/audit_coes_charcani.py`, `scripts/compare_coes_charcani.py` |
| `02_silver_gold.ipynb` | Screening de cobertura/calidad de series, auditoría/priorización con crosswalk y compuerta de target GOLD | `scripts/analyze_coes_series_readiness.py`, `scripts/build_coes_series_audit.py`, `scripts/build_coes_gold_daily.py`, `configs/coes_gold.yaml` |
| `03_gold_model_evaluation.ipynb` | Baseline, readiness y entrenamiento tabular opt-in | `scripts/run_experiment.py`, `scripts/train_coes_daily_tabular.py` |

Los notebooks son interfaces de ejecución y análisis; la lógica reutilizable reside en scripts y módulos probados. La sección SICOES del notebook 01 adquiere/reutiliza RAW de fichas técnicas por defecto (`RUN_COES_ACQUISITION=True`) y presenta únicamente matrices agregadas por atributo. La auditoría CDispatch Charcani es opt-in mediante `RUN_CHARCANI_AUDIT=True` y requiere los JSON RAW locales. No publica los CSV fuente ni filas por central. Ejecuta desde la raíz del repositorio y utiliza el intérprete del entorno activo.

## Lo que sí existe

- Adaptadores y adquisidores separados por fuente, parsers SICOES y auditorías de payload.
- Preservación de RAW y manifiestos/hash en distintos flujos de adquisición.
- Perfiles fuente-nativos para SICOES y una tabla Silver maestra ancha que consolida las cinco particiones COES de 15 minutos, con catálogo, cobertura diaria, anomalías y rachas de ceros auditables.
- La compuerta Gold permanece desactivada: no se adquirió el CSV diario separado y las semánticas de los valores de 15 minutos siguen sin verificar.
- Runners de experimento y entrenamiento con readiness y particiones cronológicas.
- Pruebas automatizadas y workflow de calidad.

## Lo que todavía NO debe declararse terminado

1. **Pipeline transversal completo:** las implementaciones disponibles son específicas por fuente; no hay un orquestador único RAW→BRONZE→SILVER→GOLD que procese todas las fuentes con contratos comunes.
2. **Parquet/DuckDB:** no hay una capa persistente transversal Parquet/DuckDB conectada a estos notebooks. Los flujos actuales conservan artefactos CSV/JSON y datos originales. Los DataFrames de notebook no sustituyen esa persistencia.
3. **Gold y features:** el panel Silver de intervalos no es todavía un target Gold. Unidad MW, estadístico de intervalo, timestamp, frontera de medición, identidad de serie y fecha oficial de operación requieren evidencia. No se ha derivado MWh/día ni integrado covariables hidrológicas/metereológicas.
4. **Horizontes:** el runner Tabular diario está configurado para D+1, D+3, D+7 y D+14.
5. **Evaluación probabilística integral:** no declarar CRPS, cobertura, calibración o pinball por horizonte/central hasta comprobar que el modelo emite distribuciones/quantiles y que los evaluadores consumen esas salidas.
6. **CLI unificada:** existen comandos específicos por etapa/fuente, no la interfaz `python -m hydropower_forecasting.cli {raw,bronze,silver,gold,train,evaluate}`.
7. **Notebook execution:** el workflow CI valida formato nbformat y sintaxis AST de celdas, pero no ejecuta los notebooks end-to-end con los datos/credenciales del usuario.

## Estado científico de fuentes

- **COES SICOES H1–H96:** preservar los campos originales y perfiles; no asumir semántica física, estadístico, unidad ni frontera. La coincidencia numérica con total diario no prueba por sí sola la definición.
- **COES CDispatch LECT6:** mantener separado de SICOES; no asumir que MW representa energía ni que la medición corresponde a generación neta de central.
- **COES waMediciones/MedidoresGeneracion:** payload sin fecha utilizable o identidad suficiente permanece fuera de series temporales.
- **COES Portal:** se seleccionaron cinco particiones wide históricas (2018–2026). El panel Silver unificado conserva el timestamp fuente, series candidatas, valores cero y faltantes. La exportación diaria separada con el campo `Total Energía Activa (MWh)` no fue adquirida; su ruta fue retirada de la configuración Gold.
- **MINEM:** capacidad/directorio son contexto estático; no son generación histórica. Unidades/vigencia requieren evidencia.
- **OSINERGMIN:** el inventario conocido tiene vintage 2014; no presentarlo como vigente.
- **ANA/SNIRH, SENAMHI, PISCO y ERA5-Land:** no integrar sin exportaciones válidas, metadata espacial/temporal, licencia/condiciones y área de influencia documentadas.

## Instalación y ejecución (PowerShell)

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pip install jupyterlab
python -m pip check
python -m pytest -q
python scripts/validate_notebook_syntax.py
jupyter lab
```

Ejecuta 01 para ambas ramas de fuentes COES, 02 para screening/auditoría de series y la compuerta GOLD, y 03 para readiness/evaluación. En la sección SICOES del notebook 01, un clon limpio mantiene `RUN_COES_ACQUISITION=True`; configura `REFRESH_CENTRAL_PAGES=True` solo cuando quieras renovar el HTML. La extracción central y el descubrimiento de unidades se reportan separadamente. El notebook 02 mantiene Gold en `HOLD` y 03 no inicia entrenamiento empírico sin autorización científica.

## Fuentes de verdad

- `docs/RAW_ACQUISITION_RUNBOOK.md`
- `docs/COES_SICOES_METER_LIST_ACQUISITION.md`
- `docs/COES_WIDE_BRONZE_SILVER_GOLD.md`
- `docs/COES_MEDIDORES_GENERACION_RUNBOOK.md`
- `docs/PHASE_3_EXECUTION_STATUS_2026-12-07.md`
- `docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md`

Este documento separa capacidades existentes de trabajo pendiente. Un archivo presente, un parser exitoso o una ejecución CI verde no demuestran validez científica del target.

## Integración de fichas CSV y reutilización de resultados (2026-12-09)

Se mantiene el inventario de **exactamente tres notebooks**; no se crea un notebook adicional:

1. **Notebook 01** ingiere los 154 CSV de fichas técnicas (77 centrales + 77 hojas de unidades), además del flujo RAW/BRONZE/SILVER existente. La salida normalizada central/unidad queda en `data/interim/coes/technical_sheet_exports/`. El parser compara SHA-256 de las entradas y de sus salidas: si no cambiaron, devuelve `REUSED_VALID_CACHE`. La adquisición SICOES de red está desactivada por defecto para no volver a consultar las fichas en cada ejecución.
2. **Notebook 02** conserva los caches de screening y auditoría por hashes. Reutiliza los puentes de identidad central/unidad únicamente mientras su manifiesto siga correspondiendo al hash del identity review. Después une los IDs COES exactos a las dimensiones extraídas desde las 77 fichas CSV. Genera un panel de target diario candidato con atributos estáticos solo para las series con cruce documental.
3. **Notebook 03** permanece como interfaz de evaluación/entrenamiento, con entrenamiento opt-in y bloqueado mientras el target y los predictores no superen las compuertas científicas.

No se fuerzan rebuilds de BRONZE/SILVER, screening, priorización, target candidato, fichas ni panel estático cuando las entradas y salidas verificadas mantienen sus SHA-256. Para recalcular una etapa de forma deliberada se utiliza el flag `--force` del script correspondiente (cuando está disponible).

El panel unido no convierte automáticamente las 154 fichas en predictores históricos. La fecha de consulta es un snapshot actual y los atributos pueden cambiar con rehabilitaciones, cambios de configuración o vigencias; hace falta comprobar su disponibilidad `as-of` para cada fecha de pronóstico. Del mismo modo, el target MWh/día es candidato bajo el supuesto de interval-average MW y no tiene identidad de medidor ni frontera certificada. Por ello `gold_authorized=False` y `training_authorized=False` se mantienen explícitamente.
