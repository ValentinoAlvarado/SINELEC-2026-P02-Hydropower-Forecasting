# P02 — guía de preparación de datos del panel diario

Esta guía describe los archivos de entrada del constructor diario. Los CSV de `templates/` son **solo encabezados**: no contienen observaciones ni resultados sintéticos.

## 1. Cohorte y período operativo

Completar `templates/approved_hydro_daily_cohort_template.csv` y guardar el resultado en:

`data/interim/cohort/approved_hydro_daily_cohort.csv`

Cada fila representa una entidad de modelado identificada por un `entity_id` estable. La entidad puede ser una central o una unidad, pero la frontera debe coincidir con la frontera del medidor del target. No combinar varios medidores en una unidad sin una regla de agregación aprobada.

Campos críticos:
- `operation_start_date` y `operation_end_date` son fechas inclusivas sustentadas por una fuente oficial.
- `operation_window_status` = `VERIFIED` y `operation_window_source_ref` identifica la fuente.
- `approval_status` = `APPROVED`; `identity_status` = `VERIFIED`.
- Unidad, estadístico de potencia, frontera de medición y disponibilidad de etiquetas deben tener estado `VERIFIED`.
- `regulation_regime` requiere referencia técnica y justificación de clasificación; no se deduce del nombre de la central.
- Potencia efectiva, salto bruto y metadatos de regulación requieren referencia, fecha de disponibilidad y período de validez.

Taxonomía de régimen dominante:
- `run_of_river`: sin almacenamiento útil significativo para desplazar generación entre períodos.
- `intraday_pondage`: almacenamiento limitado para modular generación dentro del día.
- `short_term_reservoir`: regulación principalmente diaria o semanal.
- `seasonal_reservoir`: traslado de disponibilidad de agua entre estaciones hidrológicas.
- `multiannual_reservoir`: almacenamiento con transferencia entre años hidrológicos.

La clase debe ser respaldada por documentación técnica/operativa. En una cascada o complejo con varios embalses debe definirse la frontera hidráulica de la entidad; si no existe una clase dominante justificable, no forzarla.

## 2. Target COES de 15 minutos

Completar `templates/coes_interval_target_template.csv` y guardar en:

`data/interim/coes_hydro_15min/coes_hydro_active_power_15min.csv`

Cada registro representa un intervalo de 15 minutos:
- `interval_start` y `interval_end` deben ser timestamps timezone-aware y definir un intervalo exacto de 15 minutos.
- `forecast_origin` debe ser `interval_start - 1 ns`.
- `active_power_mw_15min` solo es admisible cuando la fuente acredita que el dato es potencia activa **media** del intervalo y su unidad es MW.
- `ptomedicodi` y `measurement_boundary` deben corresponder al crosswalk aprobado.
- `target_available_at` debe ser el tiempo documentado en que la etiqueta quedó publicada/disponible. No copiar la hora de descarga, `Medifecha` ni el fin del intervalo como sustituto.
- `source_file` identifica el archivo/raw payload de origen.

El día solo se integra cuando están presentes y son válidos los 96 intervalos de 15 minutos. La energía diaria es la suma de potencia media multiplicada por 0.25 h. Si falta un intervalo, el target del día es `NaN`. No interpolar, rellenar con cero ni prorratear la suma parcial.

**Importante:** el esquema COES H1–H96 por sí solo no demuestra que los valores sean MW de potencia media ni acredita la frontera de medición. No crear este CSV interpretando los valores sin su unidad, variable/estadístico y correspondencia punto–central verificados.

## 3. ANA — caudal diario observado

Completar `templates/ana_hydrology_daily_template.csv` y guardar en:

`data/interim/covariates/ana_hydrology_daily.csv`

- `entity_id` se asigna mediante un crosswalk estación–cuenca–central respaldado por la red hidrológica y documentos de cuenca.
- `station_id` y `basin_id` conservan la identidad original de la estación y cuenca.
- `event_time` representa el tiempo al que corresponde el caudal diario observado.
- `available_at` registra cuándo estuvo disponible esa observación para un pronóstico.
- `streamflow_m3_s` debe tener unidad y estadístico diario declarados (por ejemplo, promedio diario); el contrato no los infiere.

No emparejar por cercanía geográfica solamente. Documentar estación, río, cuenca, régimen y justificación del vínculo con cada central.

## 4. SENAMHI — precipitación y temperatura diaria

Completar `templates/senamhi_station_daily_template.csv` y guardar en:

`data/interim/covariates/senamhi_station_daily.csv`

- `precipitation_mm` es precipitación acumulada en mm para el período diario documentado.
- `air_temperature_mean_c` es temperatura media diaria en °C, calculada según el estadístico/horario que publica la fuente.
- Mantener `station_id`, `basin_id`, `event_time`, `available_at`, archivo fuente y bandera de calidad.

Para el mismo día objetivo, una observación diaria no se utiliza como predictor pasado si aún no estaba publicada en el forecast origin. El constructor aplica el corte temporal; no adelantar datos por la fecha nominal de la observación.

## 5. Disponibilidad y calidad

Para todas las fuentes:
- Conservar archivos originales en `data/raw/`; no corregir ni sobrescribir los originales.
- Mantener hashes SHA-256, nombres de archivo, versión/fecha de extracción, unidades, licencias y condiciones de reutilización en manifiestos.
- Registrar duplicados, faltantes, datos físicamente inválidos y cambios de estación/medidor.
- No sustituir `available_at` por el momento local de descarga.
- No convertir retrospectiva/reanálisis en known-future covariates.
- No modificar `configs/build_daily_mwh_panel.yaml` a VERIFIED sin evidencia primaria y revisión de los manifiestos.

Un faltante de medición mantiene la fecha del calendario y el valor `NaN`. Una fecha inexistente dentro del período operativo aprobado constituye un fallo estructural. El QC no imputa ni elimina fechas.

## 6. Ejecución

Con los cuatro archivos completados y la cohorte/crosswalk aprobados:

1. Revisar y aprobar las compuertas de `configs/build_daily_mwh_panel.yaml` con sus referencias.
2. Ejecutar `python scripts/build_daily_mwh_panel.py`.
3. Inspeccionar el manifiesto de construcción, `quality_control_report.json`, `row_missingness.csv` y `calendar_gaps.csv`.
4. Solo si QC = PASS y todas las compuertas científicas están aprobadas, ejecutar `python scripts/train_autogluon_timeseries.py --all-horizons`.

El estado actual es HOLD: los plantillas no son datos y no se deben llenar con ejemplos sintéticos para habilitar entrenamiento.
