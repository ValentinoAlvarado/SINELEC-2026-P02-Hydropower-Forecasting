# P02 — ejecución local integral del pipeline de datos

## Objetivo

Este flujo recupera los artefactos ya adquiridos y ejecuta la preparación de datos disponible en el repositorio. No vuelve a descargar fuentes públicas si ya están en un artefacto de Actions, no modifica RAW y no entrena modelos.

El pipeline procesa:

1. Restauración verificable de los artefactos centrales, PISCOp y PISCO-ARNOVIC.
2. AOI oficiales ANA Pfafstetter de capa 8 (cuencas).
3. Candidatos espaciales estación–cuenca ANA/SENAMHI.
4. PISCOp v3 a Parquet por año y cuenca, como precipitación retrospectiva candidata.
5. PISCO-ARNOVIC v1.1 a Parquet por año y COMID, como caudal modelado.
6. Auditoría de la red hidrográfica PISCO-ARNOVIC.
7. Auditoría de fichas técnicas COES.
8. Auditorías SICOES de disponibilidad, faltantes y semántica de intervalos.
9. Inventario de archivos local y registro de los datos que realmente faltan.

## Preparación en Windows / PowerShell

Desde la raíz del repositorio y sobre la rama feature/coes-meter-export-ingestion-gate:

~~~powershell
git status --short
git fetch origin
git pull --ff-only origin feature/coes-meter-export-ingestion-gate

# Reutiliza el entorno existente; no lo recrees si ya existe.
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,hydromet,excel-ingestion]"
python -m pip check
~~~



Se recomienda disponer de **10 GB libres como mínimo**, preferiblemente 15 GB. La restauración recupera varios GB de NetCDF originales y la conversión crea Parquet particionado. El pipeline verifica el espacio disponible antes de procesar.

Para restaurar los artefactos privados del repositorio, instala GitHub CLI e inicia sesión:

~~~powershell
gh auth login
$env:GITHUB_TOKEN = gh auth token
~~~

El token necesita permiso Actions: read sobre el repositorio. El descargador utiliza la API oficial de GitHub; no lanza workflows ni realiza nuevas adquisiciones. Los ZIP originales se eliminan tras restaurarlos, salvo que se use --keep-artifact-archives.

## Una sola ejecución

~~~powershell
python scripts/run_p02_local_data_pipeline.py
~~~

El pipeline registra un log independiente por etapa y continúa con las etapas independientes si una adquisición/restauración falla. Al terminar devuelve código distinto de cero si una etapa de procesamiento falló. Las ausencias de datos oficiales o de permisos aparecen en el registro de requisitos, no se ocultan como un éxito científico.

La salida de cada subproceso se transmite línea a línea a la terminal/Actions y, simultáneamente, queda guardada en su archivo de log. Así pueden verse los contadores de avance de PISCOp y PISCO-ARNOVIC sin esperar a que termine toda la etapa. Los timeouts conservan el código de salida `124` y el log parcial.

El workflow central de GitHub Actions ejecuta los NetCDF con bloques de 64 días, exige al menos 10 GB libres antes de materializar Silver y permite hasta 5 horas para el procesamiento (el job completo tiene un límite de 6 horas). PISCOp v3 declara 16 436 días y una grilla de 210 × 174; PISCO-ARNOVIC declara 16 436 días × 11 913 COMID. Si la máquina local dispone de menos memoria, ejecuta `--chunk-days 32` o `--chunk-days 8`; no reduzcas el control de espacio en disco para forzar una ejecución.

Opciones útiles:

~~~powershell
# Ya restauraste los artefactos y no quieres consultar GitHub
python scripts/run_p02_local_data_pipeline.py --skip-restore

# Diagnósticos rápidos, sin materializar los NetCDF completos
python scripts/run_p02_local_data_pipeline.py --skip-heavy

# Repetir con bloques de 32 días para reducir memoria
python scripts/run_p02_local_data_pipeline.py --chunk-days 32

# Guardar también los ZIP recuperados de GitHub
python scripts/run_p02_local_data_pipeline.py --keep-artifact-archives

# No sobrescribe RAW si existe un archivo local distinto.
# Sólo después de revisar el conflicto, permitir explícitamente reemplazo:
python scripts/run_p02_local_data_pipeline.py --overwrite-conflicting-raw
~~~

No uses --allow-low-disk salvo que hayas confirmado que los volúmenes de trabajo y salida tienen espacio suficiente.

## Exportaciones de hidrología COES (caudal y volumen)

El importador de cinco libros Excel utiliza por defecto `~/Downloads/New folder`. En Windows, coloca allí exactamente un archivo por cada stem:

| Archivo esperado | Categoría |
|---|---|
| `2018-2021_Caudal.xlsx` | Caudal |
| `2022-2026_Caudal.xlsx` | Caudal |
| `2018-2020_Volumen.xlsx` | Volumen |
| `2021-2023_Volumen.xlsx` | Volumen |
| `2024-2026_Volumen.xlsx` | Volumen |

La conversión preserva los XLSX originales bajo `data/raw/coes/hydrology/xlsx/`, exporta cada hoja a CSV bajo `data/raw/coes/hydrology/csv/` y escribe `data/manifests/coes/hydrology_excel_to_csv_manifest.json`. Cada CSV tiene un sidecar `__numeric_cells.csv` que registra, por coordenada de celda, si Excel entregó un entero o un flotante. El manifiesto guarda SHA-256 de los originales, CSV y sidecars.

El sidecar evita inferir separadores decimales a ciegas: un valor Excel numérico `1.234` se interpreta como 1.234; el mismo texto sin tipado se preserva como texto y queda en `AMBIGUOUS_NUMERIC_FORMAT_HOLD`. Los ceros se conservan como `0` y no se confunden con celdas vacías. La ingesta diaria produce caudal y volumen en datasets separados bajo `data/interim/coes/hydrology_daily/`, sin consolidar puntos ni convertirlos automáticamente en centrales. El wrapper solo reutiliza un manifiesto long existente si también encuentra, valida por SHA-256 y comprueba las columnas de linaje de cada `duplicate_reconciliation_report`. Los manifiestos creados antes de este audit se reconstruyen una vez, aunque sus CSV long tengan hashes válidos, para no omitir la conciliación de duplicados. El builder no elimina duplicados: genera un reporte por variable bajo `data/interim/coes/hydrology_daily/duplicate_reconciliation/`, con fecha, código de punto, número de ocurrencias, estado de reconciliación y linaje por archivo/hoja/fila/columna. Distingue valores numéricos idénticos de valores incompatibles, pero conserva todas las filas originales en el candidato long y mantiene el gate `BUILT_WITH_DATA_RECONCILIATION_HOLDS` hasta que se apruebe una regla de consolidación.

Si existe un manifiesto de conversión antiguo sin sidecars, el workflow lo respalda con sufijo `.stale-<sha256>` y solicita reconstruirlo desde los cinco XLSX locales. Si un CSV previo difiere del contenido que vuelve a exportar el libro, la conversión se detiene y lo preserva: inspecciona la diferencia antes de autorizar un reemplazo explícito. No uses `--force` de forma automática.

Para ejecutar solo esta etapa:

~~~powershell
python scripts/run_coes_hydrology_ingestion.py --config configs/coes_hydrology_manual_exports.yaml --source-dir "$HOME\Downloads\New folder"
~~~

El resultado es un candidato de origen con metadatos de punto, unidad y procedencia. La identidad del punto de medición con una unidad/central, la conciliación de periodos superpuestos, la semántica de la magnitud y `available_at` permanecen en revisión; por tanto, el output no autoriza Gold ni entrenamiento.

## Qué produce

Los reportes principales se escriben bajo outputs/p02_local_data_pipeline/:

| Archivo / directorio | Contenido |
|---|---|
| pipeline_report.json | Resultado de todas las etapas, comandos, tiempos y estado final. |
| logs/ | Salida completa de cada script y errores reproducibles. |
| artifact_restore_manifest.json | Run, ID, expiración, archivos restaurados e integridad de cada artefacto. |
| missing_data_requirements.csv | 15 requisitos, evidencia local, dependencias de acceso y estado. |
| missing_data_requirements.json | El mismo registro en formato estructurado. |
| local_asset_inventory.json | Inventario de archivos y manifiestos locales sin exportar filas de observaciones. |
| sicoes_daily_target_availability/ | Auditoría fila a fila, por serie y excepciones de los perfiles de generación. |
| sicoes_interval_semantics/ | Diagnóstico de las relaciones entre los 96 slots y el total publicado. |
| sicoes_missingness/ | Periodos y series con total diario ausente. |
| station_basin_candidates/ | Candidatos ANA/SENAMHI a cuenca por punto-en-polígono, sin promoción a crosswalk. |
| station_observation_requests/ | Cola CSV priorizada de solicitudes oficiales, con variable/unidad/frecuencia que deben verificarse. |
| pisco_arnovic_network/ | Topología, aristas, componentes, ciclos y validación de nodos. |

Los Parquet se guardan bajo:

- data/interim/external/pisco_arnovic_silver/recipe=*/year=YYYY/
- data/interim/external/gridded_silver/piscop_v3_parquet/recipe=*/year=YYYY/

El primero contiene hasta 16,436 × 11,913 = 195,802,068 registros COMID-día. Los negativos se conservan y marcan; no se recortan a cero. El segundo contiene hasta 16,436 × 231 = 3,796,716 registros cuenca-día. Las filas con cobertura espacial inferior al umbral quedan nulas y marcadas HOLD.

Ambos productos conservan hashes y manifiestos de procedencia. PISCO-ARNOVIC se marca modelled_not_observed=true. En PISCOp, `Z1` es un índice numérico, no un eje CF de fechas: el adaptador utiliza el fallback diario del manifiesto únicamente para este producto y verifica exactamente inicio, fin, número de días y dimensión NetCDF. El estado temporal queda como `MANIFEST_DAILY_AXIS_FALLBACK_HOLD`; el producto sigue siendo retrospectivo y la licencia de archivo es inferida/no explícita. `available_at` permanece vacío cuando la publicación histórica no está probada.

## Observaciones oficiales que todavía requieren acceso

El pipeline no inventa las series que no vienen en los inventarios:

- **ANA/SNIRH/ONRH:** el inventario de estaciones y los polígonos no incluyen los históricos de caudal/nivel. Debes obtener un export oficial autenticado o una descarga pública revisada, con unidad, estación y fechas. El importador institucional ya está implementado.
- **SENAMHI:** el WFS es inventario, no lluvia ni temperatura observada. La cola station_observation_requests/ limita la búsqueda a candidatos con geometría compatible y registra la metadata pendiente. Se implementó un wrapper local Garúa 0.32.0 que abre el navegador oficial. Instálalo y consulta estaciones:

  ~~~powershell
  python -m pip install "garua==0.32.0"
  garua --health
  garua --search Mantaro
  ~~~

  Revisa código, tipo, estado y periodo de la estación. El request JSON debe completar variable, unidad, frecuencia, zona horaria, periodo, columna de fecha y licencia con evidencia del portal. El usuario completa cualquier desafío/validación que abra el navegador; el pipeline no automatiza ni evade controles de acceso.
- **COES SICOES generación histórica:** existe un snapshot de noviembre de 2026 (5,100 perfiles, 170 puntos), pero el target diario y la identidad de esos puntos no están validados. Para actualizar periodos históricos se requiere COES_COOKIE y una lista documentada de IDs numéricos de empresa en COES_COMPANIES. No se convierten los nombres de empresa a IDs por inferencia.
- **COES hidrología:** no confundir perfiles de generación con afluencia, caudal turbinado, volumen de embalse, descarga o vertimiento. Esas series requieren los exports propios y su identidad hidráulica.
- **ERA5-Land:** requiere cuenta/token CDS, aceptación de términos y AOI. Se mantiene como sensibilidad, no como pronóstico meteorológico.
- **NWP:** la covariable futura requiere hindcasts/vintages con issue_time, available_at y valid_time; la reanálisis no sustituye ese archivo.

La cola station_observation_acquisition_queue.csv sirve como guía de exportación por estación-variable; todas las filas quedan en HOLD hasta revisar código oficial, parámetro, unidad, periodo, derechos y publicación. El registro exacto está en data/reference/required_external_data_register.csv y el estado detectado localmente se genera como missing_data_requirements.csv.

## Condición para Gold y entrenamiento

**Este pipeline no autoriza Gold ni entrenamiento.** La preparación puede producir Silver candidato completo para PISCOp y PISCO-ARNOVIC, pero todavía faltan evidencias de target oficial, mediciones observadas ANA/SENAMHI/COES, publicación temporal (available_at), identidad point→unit→plant, y crosswalk hidráulico basin/COMID→central. Los polígonos Pfafstetter se validan únicamente contra su propio código y geometría; no se asignan a las centrales por cercanía.

No se deben:

- reconstruir los 659 totales SICOES ausentes sumando slots sin metrología;
- interpretar los 96 slots como MW o multiplicarlos por 0.25 h mientras no se pruebe el estadístico y la frontera;
- tratar PISCO-ARNOVIC como aforo observado;
- convertir una coincidencia punto-en-polígono en un crosswalk institucional VALIDATED;
- retrotraer las fichas COES de 2026 como si fueran metadatos disponibles en años anteriores.
