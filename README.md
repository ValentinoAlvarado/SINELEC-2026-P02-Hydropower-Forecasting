## Procesamiento COES histórico — RAW → BRONZE → SILVER

El flujo principal de preparación de datos está en
[notebooks/01_raw_bronze_silver.ipynb](notebooks/01_raw_bronze_silver.ipynb).
Trabaja sobre las cinco particiones históricas COES ya ubicadas localmente:

- data/raw/coes/energy_daily/2018-2019.csv
- data/raw/coes/energy_daily/2020-2021.csv
- data/raw/coes/energy_daily/2022-2023.csv
- data/raw/coes/energy_daily/2024-2025.csv
- data/raw/coes/energy_daily/2026.csv

Activa el entorno y abre Jupyter:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pip install ipykernel
jupyter lab
```


El notebook calcula hashes de los cinco originales, ejecuta la auditoría
BRONZE y construye una única tabla maestra Silver de 15 minutos, además de
catálogos de series candidatas, calidad diaria, rachas de ceros, celdas
problemáticas y manifiestos reproducibles.

Comando CLI equivalente para construir la tabla maestra:

```powershell
python scripts/build_coes_interval_silver.py --config configs/coes_interval_silver_2018_2026.yaml
```


Los ceros explícitos se conservan y se marcan para revisión; no se eliminan ni
se convierten en faltantes. La primera lectura positiva es solo una fecha
candidata, no una fecha oficial de inicio de operación. La selección del portal
del proyecto está fijada en Potencia Activa (MW), y la conciliación de 118 filas
del portal frente a `Total Energía Activa (MWh)` respalda
`0.25 × sum(P_i)` como **derivación candidata**. El manifiesto
`configs/coes_interval_semantics.corroborated.yaml` registra la evidencia y
sus límites.

Notebook 01 puede generar el MWh/día candidato desde Silver. Notebook 02
asocia 21 de las 230 series a 21 fichas de unidad en seis centrales mediante
reglas exactas de IDs COES, relaciones padre/Equicodi y hashes; una serie BESS
se excluye y 208 continúan en HOLD. El artefacto
`data/processed/coes_unit_target_candidates_2018_2026/` es un panel candidato
por unidad de ficha, no Gold: los CSV wide no conservan `Ptomedicodi` por
columna, PR-20 distingue fronteras físicas (bornes del generador, SSAA y
punto de conexión al SEIN), y no se ha demostrado `available_at` histórico.

La ruta separada
`data/raw/coes/energy_official_daily/coes_generation_energy_daily.csv`
no fue adquirida. Gold y entrenamiento permanecen en HOLD hasta resolver
punto, frontera, no doble conteo y disponibilidad histórica.
### Fichas técnicas estáticas y series temporales

Las 77 fichas centrales y sus hojas de unidades se exportaron localmente a 154 CSV bajo
`data/raw/coes/technical_sheets/`. Notebook 01 las convierte en dimensiones central/unidad
con hashes y caché; Notebook 02 cruza esas dimensiones con las 230 series temporales usando
IDs COES y reglas documentales explícitas. El resultado es un panel candidato, no Gold:
los CSV son snapshots de diciembre de 2026 y no prueban disponibilidad histórica de los
atributos en los orígenes de pronóstico 2018–2026. La identidad física del medidor, frontera
de medición y semántica metrológica del target siguen en HOLD.

Runbook: [docs/COES_STATIC_TEMPORAL_CSV_INTEGRATION.md](docs/COES_STATIC_TEMPORAL_CSV_INTEGRATION.md).

### Fuentes externas: adquisición, Silver y disponibilidad

Notebook 02 orquesta los bloques opcionales de fuentes externas; mantiene separados los
datasets estáticos, las observaciones temporales y los pronósticos. Los identificadores
canónicos de producto/versión están en `configs/daily_external_sources.yaml`.

- **ANA/SENAMHI:** importar únicamente exportaciones institucionales autorizadas con
  `scripts/import_institutional_export.py`; normalizarlas con
  `scripts/normalize_institutional_export.py`. El normalizador conserva
  `dataset_id`, `source_record_id`, `observed_at`, `available_at` y SHA-256,
  y reutiliza Silver cuando la receta y el checksum coinciden. El adaptador
  `scripts/build_institutional_station_panel_silver.py` exige un vínculo estación–cuenca
  `VALIDATED`, versionado, documentado y con vigencia explícita. Las observaciones no
  resueltas se conservan separadas.
- **Adquisición pública ANA/SENAMHI:** el workflow
  `.github/workflows/p02-public-hydromet-parallel.yml` se ejecuta en push a los scripts
  de adquisición de esta rama y también admite `workflow_dispatch`. Descarga y valida
  PISCOp, PISCO-ARNOVIC, polígonos ANA/IDEP e inventario geoespacial WFS de SENAMHI.
  Publica originales y manifiestos como artefactos separados de GitHub Actions. El job
  termina en failure si una fuente obligatoria no supera su validación.
- **PISCOp v3.0:** `scripts/acquire_piscop_v3.py` verifica identidad/versión Figshare,
  byte count, MD5, SHA-256 y el eje diario NetCDF 1981–2025. El archivo carece de una
  coordenada CF de tiempo; el adaptador utiliza el eje único de 16 436 capas y el periodo
  del catálogo oficial, dejando ese fundamento temporal en el manifiesto. Es precipitación
  gridded, no aforo. La publicación de 2026 impide asumir disponibilidad histórica en
  orígenes 2018–2025.
- **PISCO-ARNOVIC v1.1:** `scripts/acquire_pisco_arnovic.py` descarga cuatro componentes
  de THREDDS: encabezado de fuente, NetCDF de caudal simulado diario y GeoPackages de red
  fluvial/cuencas. El encabezado del NetCDF acredita el update 2025, 16 436 días
  (1981–2025), 11 913 COMID y `flow` en m³/s; el README heredado del recurso aún dice
  1981–2020 y no refleja el NetCDF actualizado. La calibración documentada permanece
  1981–2020 con 43 aforos. Es simulación ARNO/VIC + RAPID, no observación de caudal.
  El escaneo completo registró 13,993 negativos de 195,802,068 valores finitos
  (0.0071465 %), cero faltantes/no finitos y mínimo −905.796875 m³/s. El manifiesto
  marca `NEGATIVE_VALUES_REVIEW_REQUIRED`; se preservan sin clipping ni reemplazo.
  ARNOVIC queda fuera de Silver/panel/entrenamiento hasta revisar la metodología
  y el significado de esos valores.
- **ANA:** `scripts/acquire_ana_station_catalogs.py` descarga inventarios de estaciones
  candidatos. Para los polígonos Pfafstetter, `scripts/acquire_ana_hydrographic_units_idep.py`
  usa las capas públicas 7 y 8 del FeatureServer IDEP/GeoIDEP, conserva páginas GeoJSON,
  códigos `CODIGO`, jerarquía `NIVEL1–NIVEL7`, áreas y SHA-256. Sustituye el ZIP de
  `geosnirh.ana.gob.pe`, que agotó el timeout. Los polígonos son AOI candidatos, no
  observaciones ni una asignación automática de centrales a cuencas. Las observaciones
  históricas ANA siguen sujetas a exportación/acceso ONRH/SADHO.
- **SENAMHI inventario geográfico:** `scripts/acquire_senamhi_station_catalogue.py`
  descargó 5 343 puntos candidatos de capas WFS específicas de estaciones/SEMAP. Conserva
  GeoJSON fuente y metadata con hash. No son registros de precipitación, temperatura o
  caudal. Para observaciones históricas se dispone de API REST autorizada o descarga local
  Garúa 0.32.0 con navegador e interacción humana.
- **ERA5-Land:** el workflow `.github/workflows/era5-land-acquisition.yml` ya permite
  adquisición por CDS API, pero requiere el secret `CDSAPI_KEY`, aceptación manual de
  términos y un AOI/periodo/variables aprobados.

- **Silver gridded:** `scripts/build_gridded_hydromet_silver.py` exige un AOI GeoJSON
  con `crosswalk_status=VALIDATED`, `crosswalk_id`, `crosswalk_version`,
  `crosswalk_evidence_ref` y `entity_mapping_method`. Conserva IDs de celdas y
  agregación geodésica. Sin vintage probado, `available_at` permanece vacío y los
  productos no entran al panel causal.

Un catálogo, un modelo simulado o un reanálisis no equivalen a una observación de aforo.
Una fuente se considera adquirida solo si existen sus bytes RAW y un manifiesto con
checksums y metadata. La descarga no autoriza Gold ni entrenamiento.

Runbooks: `docs/INSTITUTIONAL_STATION_PANEL_SILVER.md`,
`docs/MULTISOURCE_DATA_INGESTION.md` y `docs/ANA_NATIONAL_STATION_CATALOG_ACQUISITION.md`.

# SINELEC 2026 — P02
## Pronóstico probabilístico de generación hidroeléctrica en centrales seleccionadas del SEIN, condicionado por variables hidrológicas y régimen de regulación

Paquete Python independiente. El repositorio se encuentra en fase de establecimiento de ingeniería y auditoría de datos; todavía no hay resultados predictivos reales.

## Entorno
Objetivo: **Python 3.13.2**. Crear un entorno virtual dentro del repositorio:
```bash
py -3.13 -m venv .venv
.venv\\Scripts\\activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m pip check
python -m pytest -q
```
Registra las versiones efectivas con `python --version` y `python -m pip freeze`. No se afirma compatibilidad de wheels hasta instalar y probar en el entorno objetivo.

La ruta de entrenamiento probabilístico AutoGluon de P02 es CUDA-only: usa PyTorch 2.10.0 + CUDA 12.8 (`torch==2.10.0+cu128`, `torchvision==0.25.0+cu128`) y el estimador `NN_TORCH`. No se permite fallback a CPU. Instala el extra con el índice CUDA fijado en `pyproject.toml`:
```powershell
uv sync --python .\.venv\Scripts\python.exe --extra dev --extra autogluon --extra torch
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.version.cuda, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```
Los tests de contrato pueden ejecutarse sin GPU; el entrenamiento real requiere una GPU NVIDIA CUDA visible.

## Flujo Silver → Gold y evaluación

El notebook `notebooks/02_silver_gold.ipynb` ejecuta la compuerta Gold. En la configuración actual escribe una salida vacía con estado HOLD porque no existe una tabla oficial diaria adquirida y las semánticas de los intervalos todavía no están verificadas. El notebook `notebooks/03_gold_model_evaluation.ipynb` se reserva para readiness, experimentos y entrenamiento solo después de aprobar Gold.

## Ejecución
```bash
python scripts/run_pipeline.py --config configs/experiment.yaml
python scripts/run_experiment.py --config configs/experiment.yaml --plants configs/plants.yaml
```
El runner audita datos y genera manifiestos. Los módulos científicos incluyen adquisición segura, transformación causal, baselines, regresión y evaluación walk-forward; el entrenamiento integrado permanece bloqueado hasta verificar la cohorte, target, disponibilidad temporal y datos reales.

## Adquisición

El descargador solo procesa entradas en `download_sources` de `configs/data.yaml` con URL HTTPS explícita, host aprobado, licencia, unidades y metadatos. No infiere endpoints. En el estado actual no hay definiciones directas verificadas, por lo que el comando debe devolver HOLD:

```bash
python scripts/download_data.py --config configs/data.yaml
```

Para fuentes autenticadas, define la variable de entorno indicada por `auth_env`; nunca incluyas tokens en YAML ni en Git.

## Fuentes oficiales multisource

Descarga reproducible de inventario hidroeléctrico OSINERGMIN y recursos MINEM:

```powershell
python scripts/ingest_official_sources.py --source all
```

Runbook: `docs/MULTISOURCE_DATA_INGESTION.md`. La adquisición de SENAMHI y ANA requiere seleccionar/exportar series y metadatos desde sus portales oficiales; el procedimiento y sus restricciones están documentados. Descargar no equivale a validar ni autoriza entrenamiento.

### ANA — catálogo automatizado de estaciones candidatas

Descarga las capas geográficas disponibles sin seleccionar manualmente cuencas ni centrales:

```powershell
python scripts/acquire_ana_station_catalogs.py
```

El cliente obtiene el inventario de puntos de ANA_WMS/IDEP y la capa específica de aforos del Mantaro, conserva las respuestas originales por lotes, genera CSV candidato y manifiesto SHA-256. Es un catálogo geográfico, no una serie histórica de caudal o precipitación; la completitud nacional, los derechos de reutilización y el crosswalk estación-central permanecen en HOLD. Runbook: [docs/ANA_NATIONAL_STATION_CATALOG_ACQUISITION.md](docs/ANA_NATIONAL_STATION_CATALOG_ACQUISITION.md).

### Perfilado del catálogo ANA ya adquirido

Después de descargar el catálogo nacional, reutiliza el CSV existente para clasificar estaciones por tipo y subtipo, sin volver a consultar ANA:

```powershell
python scripts/profile_ana_station_catalog.py --input data/interim/ana/ana_station_candidates_20261208T082255.334171Z.csv
```

Genera una versión derivada y un perfil JSON en `data/interim/ana/catalog_audits/`; conserva intacto el CSV original. Distingue candidatos hidrométricos, pluviométricos y climáticos no confirmados como pluviométricos. También clasifica los años `ANO_INICIO/ANO_FINAL` como metadatos candidatos para la ventana 2018–2026 y genera un CSV separado de códigos de estación duplicados. La intersección de años no demuestra disponibilidad de observaciones. No adquiere series históricas ni autoriza entrenamiento. El inventario presenta una coincidencia estrecha con conteos publicados por ANA en su Plan Nacional de Recursos Hídricos de 2013; revisar el runbook antes de tratarlo como red vigente.

## Auditoría del inventario descargado

Tras descargar OSINERGMIN y MINEM, inspecciona integridad, estructura de archivos, encabezados, hojas y duplicados:

```powershell
python scripts/audit_multisource_inventory.py
```

Los informes quedan en `outputs/multisource_inventory_audit/`. La auditoría no valida todavía unidades ni autoriza entrenamiento.

## Procesamiento y evaluación

Los módulos `data.processing`, `models.forecast`, `metrics` y `evaluation.walk_forward` son importables desde el paquete. La evaluación walk-forward disponible es de un paso y una entidad por llamada; no sustituye todavía un protocolo multi-central con features hidrológicas causalmente alineadas. Las métricas normalizadas quedan nulas si no se proporciona un denominador verificado y compatible con la unidad del target.


## AutoGluon TimeSeries — modelo diario principal

El target principal del paper es `generation_energy_mwh` en MWh/día, frecuencia `1D`, zona `America/Lima`. La ruta de forecasting principal usa `autogluon.timeseries==1.6.3` y `TimeSeriesPredictor`, con dos perfiles comparables:

- **Chronos-2:** past covariates + known future covariates; static metadata solo se expande a known covariates después de validar vintage y vigencia.
- **TemporalFusionTransformer (TFT):** past + known covariates y `TimeSeriesDataFrame.static_features` nativas para características estáticas verificadas.

Los horizontes principales D+1, D+3 y D+7 se ejecutan secuencialmente con un mismo origen/holdout. D+14 es opcional y se omite si el panel no sostiene una ventana común. Las salidas incluyen predicciones cuantílicas, métricas, leaderboard cuando esté disponible, predictor persistido y manifiestos SHA-256. Corridas completas con hashes/modelo/horizonte idénticos se reutilizan; `--force` solicita un nuevo ajuste.

**Notebook 03 no entrena por defecto.** Primero ejecuta los controles de disponibilidad multisource, runtime/CUDA/RAM y calidad del panel diario. El entrenamiento solo se habilita cuando todas las compuertas científicas del target y las fuentes pasan. No se promueven los candidatos COES/SICOES actuales a Gold por el mero hecho de disponer de un archivo.

Instalación en Windows / PowerShell (desde la raíz del repositorio):

```powershell
.\\scripts\\setup_autogluon_environment.ps1
```

El instalador crea `.venv` con Python 3.13 si hace falta, ejecuta `uv lock` para resolver **todos** los extras declarados, sincroniza el lock y verifica dependencias, AutoGluon-TimeSeries, PyTorch y visibilidad CUDA. El lock resuelto por CI se conserva como artefacto; `uv lock` local garantiza que tu archivo versionado quede sincronizado antes de `uv sync --locked`.

Ejecución de controles diarios desde la raíz:

```powershell
.\\.venv\\Scripts\\python.exe scripts/audit_multisource_readiness.py
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_runtime.py --config configs/experiment_daily_mwh_autogluon.yaml
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_runtime.py --config configs/experiment_daily_mwh_autogluon_tft.yaml
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_daily_panel.py --config configs/experiment_daily_mwh_autogluon.yaml
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_daily_panel.py --config configs/experiment_daily_mwh_autogluon_tft.yaml
```

El entrenamiento está desactivado por defecto en Notebook 03. El trainer también bloquea antes de `fit` si la RAM/VRAM libres están por debajo de los umbrales YAML. Ningún preflight sustituye la autorización científica de target, identidad, frontera y disponibilidad.

## AutoGluon Tabular — rutas auxiliares

AutoGluon Tabular permanece disponible para experimentos auxiliares que tengan un contrato tabular propio, por ejemplo el proxy independiente de despacho CDispatch. No sustituye al modelo principal de forecasting diario de energía ni debe presentarse como el modelo hidrológico multivariante P02. Véase [docs/AUTOGLUON_INTEGRATION.md](docs/AUTOGLUON_INTEGRATION.md).

Matriz de modelos, covariables, static features, CLIs y gates: [docs/AUTOGLUON_DAILY_MODEL_MATRIX.md](docs/AUTOGLUON_DAILY_MODEL_MATRIX.md).

## Arquitectura
- `src/`: lógica reusable.
- `scripts/`: puntos de entrada.
- `configs/`: configuración YAML.
- `notebooks/01_raw_bronze_silver.ipynb`: adquisición/auditoría COES: fichas técnicas SICOES, Charcani CDispatch opt-in y pipeline BRONZE/SILVER de 15 minutos.
- `notebooks/02_silver_gold.ipynb`: screening de cobertura/calidad y auditoría de series COES, más la compuerta y construcción GOLD condicionada a evidencia.
- `notebooks/03_gold_model_evaluation.ipynb`: readiness, experimentos y evaluación, gated por Gold.
- `tests/`: pruebas.
- `data/raw/`: fuentes originales inmutables y excluidas de Git.
- `data/manifests/`: trazabilidad.
- `outputs/runs/`: manifiestos únicos por ejecución.
- `outputs/`: artefactos experimentales.

Consulte `docs/INITIAL_AUDIT.md`, `docs/DATA_CONTRACT.md`, `docs/EXPERIMENT_PROTOCOL.md` y `docs/SOFTWARE_STANDARD.md`.

## COES Portal — monthly hydroelectric generation export

The hydroelectric Portal export is implemented separately from the COES executed-dispatch API. It adapts the working Gridvia Analytics HTTP sequence without changing that repository:

- `GET /Portal/mediciones/medidoresgeneracion` to establish the session/cookies;
- `POST /validarexportacion` and `POST /exportar` with `tiposGeneracion=1` (hydroelectric);
- `GET /descargar?tipo=3` to retrieve the CSV response.

Run a one-month validation first:

```powershell
python scripts/download_coes_hydro_portal.py --start-year 2025 --start-month 1 --end-year 2025 --end-month 1
```

If COES requires a manually supplied cookie, set `COES_PORTAL_COOKIE` in the environment; do not commit cookies or credentials. Once the sample response is confirmed as the expected hydro export, expand the date range, for example:

```powershell
python scripts/download_coes_hydro_portal.py --start-year 2018 --start-month 1 --end-year 2026 --end-month 5
```

Raw monthly responses are written unchanged to `data/raw/coes/medidores_generacion_portal/`, with SHA-256 and retrieval metadata in `download_manifest.json`. Existing raw files are not overwritten; reruns skip files already present. The downloader preserves the Gridvia CSV acceptance heuristic and HTTP sequence. The company-ID list is inherited from the Gridvia query configuration and **is not proven to cover every hydro generator**. Therefore this export is an acquisition starting point, not a complete SEIN census. It does not infer plant crosswalks, timestamp semantics, measurement statistic, units, or measurement boundary. Review the first downloaded CSV and official COES metadata before any consolidation or model use. Training remains HOLD.

## COES historical dispatch extraction and profiling

The annual COES extraction is kept separate from the model-training pipeline. It preserves the original API responses in `data/raw/coes/dispatch_year/`, queries inclusive windows of no more than seven days, and writes a SHA-256 digest for every raw chunk.

Run from the repository root after installing the project environment:

```powershell
python scripts/download_coes_dispatch_year.py 2025 6
python scripts/profile_coes_dispatch_year.py
```

The profiler verifies every chunk against the annual audit manifest before producing catalogue, candidate, coverage, interval-statistics, data-quality and source-manifest outputs under `data/interim/coes_dispatch_year/`. The raw and generated data directories are intentionally excluded from Git; commit code and metadata, not bulk source observations.

The candidate list is only a name-prefix screen (`C.H.` / `P.C.H.`) and is explicitly marked `UNVERIFIED`. The quality report remains `HOLD`: dispatch is not automatically plant-metered generation, interval timing is not established, and MW is not MWh. Do not train AutoGluon from these files until primary source documentation validates plant identity, interval semantics, units, licensing and target construction.


## Provisional COES executed-dispatch model experiment

A separate development track is available to train on actual COES executed-dispatch observations without mislabelling them as plant-metered generation. It uses points 151/152/153 (Charcani III/IV/V) as provisional source-point candidates, and its target is the daily arithmetic mean of the 48 source-native H1-H48 MW-labelled slots. The target remains `dispatch_mean_mw`; it is not MWh and does not establish a plant measurement boundary.

After downloading the annual source chunks (the existing downloader preserves raw responses and SHA-256 hashes), run:

```powershell
python scripts/download_coes_dispatch_year.py 2025 6
python scripts/profile_coes_dispatch_year.py
python scripts/build_coes_dispatch_proxy_dataset.py
```

The model's explicit objective is **`dispatch_mean_mw` (MW)**, configured in `configs/coes_dispatch_proxy.yaml`. This is a daily mean of source-native H1-H48 values labelled MW; it is not energy in MWh and is not certified plant-metered generation.

On the configured NVIDIA workstation with the project CUDA environment installed, execute:

```powershell
python scripts/train_coes_dispatch_proxy.py --config configs/coes_dispatch_proxy.yaml
```

The trainer builds causal per-point lags (1, 2, 3, 7, 14, 28 days), shifted rolling means, and calendar features; holds out the last 60 dates; uses a chronological inner validation tail; and fits AutoGluon quantile regression with `NN_TORCH` on one CUDA GPU. It writes holdout quantiles, pinball/median-MAE metrics, a model and a CUDA evidence report under `outputs/coes_dispatch_proxy/`. It fails closed if CUDA is unavailable, the target contract fails, or the data split is insufficient.

**Interpretation boundary:** this experiment forecasts a COES executed-dispatch proxy only. It is useful for exercising the forecasting workflow and obtaining provisional predictive diagnostics, but its metrics must not be presented as measured hydroelectric generation performance or used to claim the hydrological value-add scenario B. The official plant-generation study remains on HOLD pending primary evidence for point identity, measurement statistic, interval semantics, units, boundary, and reuse conditions.


## AutoGluon-TimeSeries — target and covariate contract

See `docs/AUTOGLUON_TARGET_AND_COVARIATE_CONTRACT.md` and `configs/autogluon_target_registry.yaml` for the separated MWh, MW/15-minute and dispatch-proxy targets, exact past/known covariate roles and timestamp-availability rules. The generic AutoGluon-TimeSeries runner uses Chronos-2 for separate daily-MWh and 15-minute-MW profiles. The CLI now defaults to `configs/experiment_15min_multisource.yaml`, whose target is `active_power_mw_15min` (MW per 15-minute interval; primary horizon 96 steps = 24 h). Use `--config configs/experiment_daily_mwh_autogluon.yaml` only for the separate daily-energy target (MWh). `--prediction-length-steps` accepts only horizons predeclared in the selected profile. The 15-minute active-power profile remains HOLD: the preserved COES API snapshots contain H1-H96 active-generation profiles but no valid per-record date, verified engineering unit/statistic, point-to-plant crosswalk or measurement boundary. Do not construct a dated series or fit a model from those undated arrays. Training remains blocked until source labels, point crosswalk, units, hydrological station mapping and covariate vintages are approved.

Install the TimeSeries extra after refreshing the lockfile:

```powershell
uv lock
uv sync --python .\\.venv\\Scripts\\python.exe --extra dev --extra autogluon-timeseries
```


### AutoGluon-TimeSeries commands

Build the canonical daily MWh panel after obtaining a verified plant cohort, complete COES interval-energy inputs or verified interval-average MW, target availability semantics, and ANA/SENAMHI station-to-basin/plant crosswalks:

```powershell
.\.venv\Scripts\python.exe scripts/build_daily_mwh_panel.py
```

The builder creates one row per approved plant and operational calendar date, integrates 96 verified 15-minute mean-MW intervals into MWh, joins only past hydrology observations available before each forecast origin, and preserves incomplete days as NaN. It writes source/build and quality-control manifests. Its default configuration is intentionally HOLD because the current source identity, measurement statistic/boundary, target availability and station crosswalk gates are not approved.

Detailed data contract: [docs/DAILY_MWH_PANEL_CONTRACT.md](docs/DAILY_MWH_PANEL_CONTRACT.md).

Source preparation and blank input schemas: [docs/DAILY_MWH_DATA_INGESTION.md](docs/DAILY_MWH_DATA_INGESTION.md); templates are in [templates/](templates/).

Primary paper target (daily energy, MWh), default D+1:

```powershell
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py
```

Run the required daily horizons (D+1, D+3 and D+7). D+14 is included only when the verified panel supports a common 14-day window and the minimum causal training history; otherwise the required horizons run on a common 7-day window:

```powershell
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py --all-horizons
```

Every run first writes a mandatory, non-overwriting QC report under `outputs/quality_control_daily/`. Missing dates in the expected calendar spine fail QC; missing measurements stay as `NaN` and hold model fitting. No row deletion, zero substitution or automatic imputation is allowed.

Exploratory 15-minute active power (MW), 24-hour horizon:

```powershell
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py --config configs/experiment_15min_multisource.yaml
```

A predeclared horizon sensitivity run (for example, 8 × 15 minutes):

```powershell
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py --config configs/experiment_15min_multisource.yaml --prediction-length-steps 8
```

Install the pinned TimeSeries extra after updating the project lockfile:

```powershell
uv lock
uv sync --python .\.venv\Scripts\python.exe --extra dev --extra autogluon-timeseries
.\.venv\Scripts\python.exe -c "import torch, importlib.metadata as m; from autogluon.timeseries import TimeSeriesPredictor; print(m.version('autogluon.timeseries'), torch.__version__, torch.version.cuda, torch.cuda.is_available())"
```


## COES documented waMediciones API — raw acquisition probe

COES documents a separate JSON Web API for generation meters:

- `POST https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion?fechaInicio={fechaInicio}`
- The documented response is a collection of `MeMedicion96DTO` records, including generator/company metadata and H1–H96 fields.
- Endpoint documentation: https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio

Probe annual requests while preserving each response byte-for-byte:

```powershell
python scripts/download_coes_wa_mediciones.py --start-year 2025 --end-year 2025
```

The script deliberately does not convert H1–H96 into dated intervals, filter the official cohort, infer units, or authorize model training. It records candidate hydro labels for inspection only. A successful HTTP response is not evidence that the requested year is complete or that the fields represent the intended plant-level target. Training remains HOLD until the date mapping, measurement statistic, units, measurement boundary, point-to-plant crosswalk and API coverage are independently verified.


## COES hydroelectric active-power series (2018–latest complete month)

For the P02 generation target, run the focused extractor. It reproduces the COES portal selection: hydroelectric generation, company scope TODOS (portal-provided company IDs), and Potencia Activa (MW). It does not request reactive power, executed dispatch, or contextual inventories.

```powershell
python scripts/extract_coes_hydro_active_power.py --start-year 2018 --start-month 1 --end-year 2026 --end-month 11
```

Raw monthly CSVs and SHA-256 metadata are stored under `data/raw/coes/medidores_generacion_portal`. Existing files are period-validated before being skipped. This extraction does not authorize training until units, timestamps, plant identity, coverage and measurement semantics are validated.

The broader multisource orchestrator `scripts/extract_all_historical_sources.py` is reserved for later complementary-source acquisition; do not use it to build the active-power target.


## COES wide-export Bronze–Silver–Gold pipeline

The five timestamp-indexed COES Portal exports are a source contract separate from the SICOES HTML listing and the waMediciones JSON endpoints. See `docs/COES_WIDE_BRONZE_SILVER_GOLD.md`.

Run the structural Bronze audit and source-column catalog:

```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports.yaml
python scripts/build_coes_wide_silver.py --config configs/coes_wide_silver.yaml
python scripts/build_coes_gold_daily.py --config configs/coes_gold.yaml
python scripts/train_coes_daily_tabular.py --config configs/autogluon_daily_tabular.yaml
```

The wide 15-minute profiles are retained as source-native observations and daily quality diagnostics. Their unit/statistic, date convention, plant/unit crosswalk and measurement boundary are not inferred. The canonical Gold target is official daily COES energy in MWh/day only; the Gold builder returns HOLD until an official daily target and an exact verified identity crosswalk are provided. No 15-minute sum is substituted for that target. AutoGluon Tabular is gated separately for D+1/D+3/D+7 with chronological validation and a hard 1200-second limit per fit; the runner trains only when Gold has verified daily targets and sufficient history.


## Historical COES crosswalk evidence

The raw meter payloads and point-catalog crosswalk outputs are intentionally excluded from the current tree. The original 177-record catalogue, 432 distinct meter point IDs, zero exact matches and original payload SHA-256 values are documented in docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md.


## Fase 2 — integración multisource institucional

La auditoría de fuentes, el runbook de importación ANA/SENAMHI, los crosswalks y los controles temporales D+1/D+3/D+7 están documentados en:

- docs/PHASE_2_MULTISOURCE_AUDIT.md
- docs/PHASE_2_MULTISOURCE_RUNBOOK.md
- docs/evidence/PHASE2_OFFICIAL_SOURCE_EVIDENCE.md

La fase mantiene Gold y entrenamiento en HOLD hasta aprobar el target diario oficial COES, su identidad física y los vínculos estación/cuenca/central.


## Interfaz experimental — tres notebooks

1. [01_raw_bronze_silver.ipynb](notebooks/01_raw_bronze_silver.ipynb) — adquisición/auditoría de fuentes COES: exportaciones históricas de 15 minutos (BRONZE/SILVER), fichas técnicas SICOES (perfil y clasificación de 44 atributos) y auditoría CDispatch Charcani opt-in.
2. [02_silver_gold.ipynb](notebooks/02_silver_gold.ipynb) — screening de series, auditoría de cohortes/crosswalk y compuerta metrológica GOLD.
3. [03_gold_model_evaluation.ipynb](notebooks/03_gold_model_evaluation.ipynb) — baseline, readiness, entrenamiento y evaluación opt-in.

Estado, limitaciones científicas y componentes todavía pendientes: [docs/THREE_NOTEBOOK_WORKFLOW.md](docs/THREE_NOTEBOOK_WORKFLOW.md). La interfaz de notebooks no implica que el pipeline multisource Parquet/DuckDB, la adquisición de unidades ni el target diario estén completos.


## COES wide historical exports (full scope 2018–2026)

The local raw folder contains five source partitions:
`2018-2019.csv`, `2020-2021.csv`, `2022-2023.csv`, `2024-2025.csv` and `2026.csv`. The reported full time range is 2018-01-01 00:15 through 2026-11-01 00:00. Do not rerun the download merely to audit them.

Run from the repository root:

```powershell
python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
python scripts/build_coes_wide_silver.py --config configs/coes_wide_silver_2018_2026.yaml
```

The audit should report 309,696 timestamp rows if the reported endpoints have complete 15-minute cadence and no gaps or overlaps. Verify that count and the five partition boundaries in the generated Bronze manifest. The audit establishes structure, not unit/statistic/plant identity. If all 96 readings are verified as interval-average active power in MW, the conditional daily energy equation is `MWh/day = 0.25 × sum(96 quarter-hour MW values)`. Keep Gold and training blocked until measurement semantics, interval convention, point-to-unit-to-plant mapping and parent/child duplicate prevention are proven. The detailed scope note is `docs/evidence/COES_WIDE_EXPORTS_FULL_PERIOD_2018_2026.md`.


## PISCOp y ERA5-Land: procesamiento espacial por cuenca

Los adquisidores existentes conservan los originales NetCDF y sus manifiestos. El nuevo procesador genera Silver por cuenca con pesos de área geodésica, verificaciones SHA-256, control de cobertura espacial, agregación temporal explícita y caché reproducible. Consulte [docs/GRIDDED_HYDROMET_SILVER.md](docs/GRIDDED_HYDROMET_SILVER.md).

No se incluyen polígonos ficticios: el AOI debe construirse con geometrías oficiales en WGS84. Tampoco se infiere un vínculo cuenca–central ni la disponibilidad histórica de un producto. Todos los resultados quedan sin autorización para entrenamiento hasta cerrar esas compuertas.


## ANA y SENAMHI: exportaciones de estaciones

Los adaptadores conservan originales autorizados, registran procedencia y normalizan series por variable sin inventar unidades ni disponibilidad. El procedimiento de importación/normalización, el formato de metadatos y los comandos están en [docs/ANA_SENAMHI_STATION_EXPORTS.md](docs/ANA_SENAMHI_STATION_EXPORTS.md). El catálogo de estaciones ANA no se trata como observaciones de caudal.


## Inventario local de fuentes hidrometeorológicas

Antes de volver a adquirir o copiar fuentes, identifica qué CSV, Excel, NetCDF, GeoJSON, manifiestos y ZIP ya existen localmente con `python scripts/inventory_local_hydromet_assets.py`. El diagnóstico solo devuelve encabezados/metadatos estructurales, rutas y tamaños; no exporta filas de observaciones ni modifica originales. Véase [docs/LOCAL_HYDROMET_ASSET_INVENTORY.md](docs/LOCAL_HYDROMET_ASSET_INVENTORY.md).


El inventario local de fuentes ahora prioriza `data/`, los directorios de restauración y los ZIP, con límite configurable de 5000 activos. Evita el auto-inventario del JSON anterior; véase [docs/LOCAL_HYDROMET_ASSET_INVENTORY.md](docs/LOCAL_HYDROMET_ASSET_INVENTORY.md).


Para analizar el resultado sin volver a escanear archivos, utiliza `python scripts/summarize_local_hydromet_inventory.py --input outputs/local_hydromet_inventory.json`. El resumidor trabaja solo sobre el JSON y destaca los NetCDF, ZIP, GeoJSON, JSON y archivos con nombres hidrometeorológicos.


## Diagnóstico local de ANA, PISCOp y AOI

Después del inventario general, inspecciona los errores locales de PISCOp, el perfil estadístico del catálogo ANA, las geometrías AOI de Bajo Piura/Catacaos y los encabezados que podrían corresponder a series observadas:

    python scripts/inspect_local_hydromet_assets.py --output outputs/local_hydromet_diagnostic.json

El diagnóstico no lee filas de observaciones, no muestra atributos de estaciones ni extrae ZIP a disco. Documentación: [docs/LOCAL_HYDROMET_DIAGNOSTIC.md](docs/LOCAL_HYDROMET_DIAGNOSTIC.md).


## Pipeline local integral de datos P02

Para restaurar los artefactos adquiridos, procesar PISCOp/PISCO-ARNOVIC a Parquet, construir candidatos estación–cuenca y ejecutar las auditorías COES/SICOES con un solo comando, consulta docs/P02_LOCAL_DATA_PIPELINE.md:

~~~powershell
python -m pip install -e ".[dev,hydromet]"
python scripts/run_p02_local_data_pipeline.py
~~~

El pipeline no realiza entrenamiento ni inventa observaciones/crosswalks faltantes. Deja un reporte de ejecución y un registro accionable de requisitos externos.


## Auditoría operativa de cierre P02

Ejecuta la auditoría de requisitos desde los archivos reales de la máquina, sin confundir inventarios con observaciones ni candidatos con datos admitidos:

```powershell
.\.venv\Scripts\python.exe scripts/audit_p02_closeout.py
```

Produce `outputs/p02_closeout_audit/readiness.json`, `requirements.csv` y `report.md`. La guía de ejecución y la lista de entregas externas están en [docs/P02_CLOSEOUT_RUNBOOK.md](docs/P02_CLOSEOUT_RUNBOOK.md). La auditoría no cambia gates, no modifica RAW y no entrena modelos.
