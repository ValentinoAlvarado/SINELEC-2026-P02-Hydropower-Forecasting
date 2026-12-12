# P02 — runbook de cierre basado en evidencia local

**Rama de trabajo:** `feature/coes-meter-export-ingestion-gate`  
**Fecha de corte de la evidencia de referencia:** 12-dic-2026  
**Propósito:** determinar qué está realmente disponible en la máquina local, qué solo es candidato y qué evidencia externa falta para cerrar el estudio.

## 1. Regla de cierre

El repositorio ya contiene adquisición y preparación de varios productos. No repetir descargas de PISCOp, PISCO-ARNOVIC, inventarios ANA/SENAMHI, fichas técnicas ni los cinco CSV wide de COES solo para obtener un nuevo log.

La existencia de un archivo no equivale a admisión científica. En particular:

- un inventario de estaciones no es una serie de observaciones;
- PISCO-ARNOVIC es caudal modelado, no aforo observado;
- PISCOp es precipitación retrospectiva y no prueba `available_at` histórico;
- los perfiles SICOES de generación no son caudal o volumen hidráulico;
- la etiqueta `MWh` del portal no sustituye la verificación de unidad, estadístico y frontera del medidor;
- un vínculo por nombre o proximidad no es un crosswalk hidrográfico validado.

No se debe modificar `configs/coes_gold.yaml`, `configs/plants.yaml` ni los gates de entrenamiento para convertir un HOLD en PASS sin nueva evidencia primaria.

## 2. Auditoría local de cierre

Desde la raíz del repositorio, con el entorno `.venv` existente:

```powershell
.\.venv\Scripts\python.exe scripts/audit_p02_closeout.py
```

El script es de solo lectura respecto a RAW/Silver/Gold. Verifica:

- cada requisito de `data/reference/required_external_data_register.csv`;
- presencia, SHA-256 y columnas obligatorias de las series institucionales normalizadas;
- completitud de `observed_at` y `available_at`;
- los siete checks de `data/manifests/coes_daily_energy_approval.json` y el hash del target, si existe;
- relaciones institucionales `VALIDATED` usando el validador compartido del repositorio;
- perfiles SICOES y distribución de totales publicados;
- filas candidatas de caudal/volumen y presencia de informes de conciliación de duplicados;
- fichas técnicas, PISCOp, ERA5-Land, archivos operativos y vintages NWP.

Salidas:

- `outputs/p02_closeout_audit/readiness.json`: evidencia y compuertas completas;
- `outputs/p02_closeout_audit/requirements.csv`: una fila por requisito y estado actual;
- `outputs/p02_closeout_audit/report.md`: resumen legible.

El comando termina con código 0 si la auditoría pudo ejecutarse, aunque el resultado científico sea HOLD. Para usar el HOLD como código de salida 2 en automatización:

```powershell
.\.venv\Scripts\python.exe scripts/audit_p02_closeout.py --strict
```

## 3. Secuencia local que sí corresponde ejecutar

### Paso A — comprobar instalación y pruebas

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

### Paso B — validar la integración hidrológica COES ya adquirida

No volver a convertir manualmente los XLSX ni editar los CSV. Ejecutar el workflow, que valida originales, manifiesto, sidecars tipados, hashes y reportes de duplicados:

```powershell
.\.venv\Scripts\python.exe scripts/run_coes_hydrology_ingestion.py --config configs/coes_hydrology_manual_exports.yaml
```

El resultado esperado con los datos actuales puede seguir siendo `BUILT_WITH_DATA_RECONCILIATION_HOLDS`. Eso significa que se generaron candidatos y reportes; no que los puntos, variables o periodos ya estén reconciliados. Revisar:

- `data/interim/coes/hydrology_daily/coes_hydrology_daily_build_manifest.json`;
- `data/interim/coes/hydrology_daily/duplicate_reconciliation/`;
- `data/interim/coes/hydrology_raw_inventory/coes_hydrology_raw_inventory.json`.

Para cada grupo duplicado, revisar fecha, código de punto, variable, valores numéricos distintos y linaje de archivo/hoja/fila/columna. No deduplicar automáticamente ni sumar mediciones de puntos distintos.

### Paso C — refrescar el plan de datos sin descargar fuentes masivas

Si ya restauraste los artefactos y los NetCDF están materializados, ejecutar el pipeline en modo de diagnóstico ligero:

```powershell
.\.venv\Scripts\python.exe scripts/run_p02_local_data_pipeline.py --skip-restore --skip-heavy
```

Este paso vuelve a generar el registro de requisitos y los diagnósticos ligeros disponibles. No adquiere observaciones ANA/SENAMHI ni habilita Gold.

### Paso D — generar el registro definitivo de cierre

```powershell
.\.venv\Scripts\python.exe scripts/audit_p02_closeout.py
```

Leer primero `requirements.csv`, ordenar por `priority` y resolver P0 antes de gastar recursos en ERA5-Land o modelos GPU.

## 4. Datos que deben obtenerse fuera del repositorio

| Prioridad | Entrega externa | Campos mínimos que deben venir de la fuente |
|---|---|---|
| P0 | COES target diario de generación por punto/unidad/central | `Ptomedicodi`, empresa, central, unidad, total diario, unidad, estadístico, frontera, fecha efectiva, fecha de publicación/available-at y versión del export |
| P0 | ANA caudal observado | estación, parámetro, valor, m³/s, timestamp de evento, publicación, estado de estación y versión |
| P0 | ANA nivel de río/embalse | estación, datum/referencia vertical, valor, m, timestamp de evento, publicación y versión |
| P0 | COES/generador caudal natural, turbinado, descarga y vertimiento | punto/reservorio, tipo de variable, medido/estimado, unidad, fecha de evento, publicación y vínculo a unidad/central |
| P0 | SENAMHI precipitación observada | estación, precipitación, mm, fecha de observación, publicación, estado y versión |
| P0 | SENAMHI Tmax/Tmin | estación, Tmax, Tmin, °C, fecha de observación, publicación, estado y versión |
| P0 | Crosswalk medidor→unidad→central | identificadores COES exactos, vigencia `valid_from/valid_to`, frontera física, evidencia y revisor |
| P0 | Crosswalk cuenca→central | captación, embalse o tramo hidráulicamente relacionado, método, geometría/evidencia y vigencia |
| P1 | COMID→cuenca→central | red aguas arriba/abajo, COMID, captación/descarga y evidencia hidráulica; mantener ARNOVIC como modelo |
| P1 | Fichas técnicas históricas | versiones archivadas, campos/unidades, `available_at` y vigencia histórica; no retrotraer snapshots de 2026 |
| P1 | Indisponibilidades/capacidad y calendarios de descarga | unidad/reservorio, intervalo/fecha, estado/cantidad, unidad, `issue_time`, `available_at`, `valid_time`, versión |
| P1 | Licencia/vintage de PISCOp | licencia explícita del archivo, fecha de publicación, revisión y fundamento temporal |
| P2 | ERA5-Land | aceptación CDS, AOI aprobado, variables/unidades y manifiestos; solo sensibilidad retrospectiva |
| P2 | NWP/hindcast | `issue_time`, `available_at`, `valid_time`, miembro de ensamble, versión, unidad y variable |

Los archivos de estaciones deben importarse con `scripts/import_institutional_export.py` y normalizarse con `scripts/normalize_institutional_export.py`. Los importadores exigen metadatos y no inventan unidades ni timestamps. Los crosswalks se validan con `scripts/validate_institutional_crosswalk.py`; la proximidad no es evidencia suficiente.

## 5. Condición para modelar

**Escenario A** necesita primero un target Gold diario aprobado y una cohorte con identidad física validada. Después debe pasar QC del panel y preflight del runtime CUDA.

**Escenario B** requiere además series observadas hidrológicas/meteorológicas con `observed_at` y `available_at`, más los crosswalks estación→cuenca→central y cuenca→central validados. Las covariables solo se incorporan cuando estaban disponibles antes del origen de cada pronóstico.

No ejecutar los trainers de Chronos-2 o TFT mientras `configs/experiment_daily_mwh_autogluon.yaml` / `configs/experiment_daily_mwh_autogluon_tft.yaml` mantengan gates en `false`, el target no tenga aprobación con evidencia, o QC no devuelva PASS. No usar el proxy CDispatch ni el target MW/15min como sustitutos del target MWh/día.

## 6. Criterio de cierre del proyecto

El proyecto se considera técnicamente cerrado cuando se hayan versionado: originales y manifiestos reproducibles; target y cohorte Gold con evidencia; crosswalks y ventanas de validez; panel causal sin fugas temporales; protocolo de backtesting multi-origen; baselines y modelos comparables por los mismos folds/horizontes; predicciones cuantílicas y métricas (Pinball/WQL/cobertura/anchura); análisis de incertidumbre; pruebas; y documentación de limitaciones. La ejecución exitosa de un pipeline de adquisición por sí sola no satisface este criterio.

## Corrección de rutas RAW relativas — diciembre de 2026

El resolvedor de manifiestos PISCOp/ERA5-Land interpreta ahora las rutas relativas siempre
desde `repo_root`. No consulta primero el directorio actual del proceso, porque un archivo
homónimo en el CWD puede desviar una prueba o ejecución a un NetCDF diferente y provocar un
falso SHA-256 mismatch. Las rutas absolutas existentes siguen siendo explícitas; las rutas
absolutas de runners desaparecidos solo se relocalizan mediante su sufijo `data/` dentro
del repositorio. Se añadió una prueba de regresión con un archivo señuelo en el CWD.

Después de actualizar la rama, ejecuta primero la prueba focalizada y luego la suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_piscop_basin_silver_parquet.py
.\.venv\Scripts\python.exe -m pytest -q
```
