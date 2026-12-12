# P02 — contrato de targets y covariables para AutoGluon

## 1. Regla de diseño

Un `TimeSeriesPredictor` de AutoGluon pronostica **una columna target por predictor**. Las centrales/unidades se representan como series distintas (`entity_id` / `item_id`); no se deben apilar MW, MWh, caudal y despacho como si fueran múltiples targets intercambiables. Cada target y cada horizonte requieren un predictor/ejecución independiente.

La fuente de verdad de los perfiles es `configs/autogluon_target_registry.yaml`. El experimento de potencia a 15 minutos usa `configs/experiment_15min_multisource.yaml`.

## 2. Targets fijados

| Perfil | Target | Unidad | Frecuencia | Horizonte | Uso |
|---|---|---:|---:|---:|---|
| Primario del paper | `generation_energy_mwh` | MWh | 1 día | D+1, D+3, D+7, D+14 | Objetivo científico principal |
| Operativo exploratorio | `active_power_mw_15min` | MW | 15 min | 96 pasos = 24 h | Diagnóstico de potencia; no reemplaza el objetivo MWh |
| Proxy independiente | `dispatch_mean_mw` | MW | 1 día | 1 día | Proxy de despacho CDispatch; no es generación medida de planta |

No se permite convertir ni renombrar:
- `active_power_mw_15min` como energía MWh;
- `dispatch_mean_mw` como generación hidroeléctrica medida;
- `installed_capacity_mw` como target de generación.

El objetivo primario del paper sigue siendo energía diaria MWh por central. El entrenador AutoGluon-TimeSeries acepta perfiles independientes por target y frecuencia: daily MWh y exploratory 15-min MW usan configuraciones y predictores separados. El proxy CDispatch conserva su entrenador Tabular separado: sus features actuales son rezagos/medias móviles de `dispatch_mean_mw` y calendario; no se seleccionan covariables ANA/SENAMHI ni se deben presentar puntos CDispatch como medición de generación de una central.

## 3. Covariables del target primario diario de energía (MWh)

El perfil primario usa un target por central y día:

- Target: `generation_energy_mwh`.
- Unidad: MWh por día.
- Timestamp de target: `interval_start` (inicio del día operativo en `America/Lima`).
- Horizontes principales: D+1, D+3 y D+7. Cada horizonte se ajusta con un `TimeSeriesPredictor` independiente.
- Horizonte opcional: D+14, solo cuando existe una ventana terminal común de 14 días y el historial causal mínimo se mantiene en el mismo origen.
- Si D+14 no está soportado, los tres horizontes principales se ejecutan desde el mismo origen y corte de entrenamiento usando una ventana común de 7 días. Si D+14 sí está soportado, todos comparten una ventana común de 14 días.
- Past covariates seleccionadas para el escenario B:

| Columna canónica | Variable | Fuente | Unidad |
|---|---|---|---|
| `ana_hydrology_daily__streamflow_m3_s` | Caudal observado diario (estadístico diario predefinido y documentado) | ANA | m³/s |
| `senamhi_station_daily__precipitation_mm` | Precipitación diaria observada | SENAMHI | mm |
| `senamhi_station_daily__air_temperature_mean_c` | Temperatura media diaria observada | SENAMHI | °C |

Past covariates opcionales: `ana_hydrology_daily__river_stage_m` y `senamhi_station_daily__relative_humidity_pct`. No se deben seleccionar hasta que la estación, la cuenca, la central, la unidad, la frecuencia y la disponibilidad queden reconciliadas.

Candidatas operacionales: `reservoir_daily__water_level_m`, `reservoir_daily__useful_storage_m3`, `reservoir_daily__release_m3_s`, `reservoir_daily__spill_m3_s`, `coes_operations_daily__forced_outage_flag` y `coes_operations_daily__available_capacity_mw`. Son past covariates únicamente cuando sus mediciones/estados se conocían antes del origen. El despacho real nunca se debe presentar como covariable conocida del futuro.

Productos retrospectivos PISCO y ERA5-Land quedan en el grupo de sensibilidad histórica. No son predicciones meteorológicas ni known covariates futuras.

Known covariates determinísticas activas del perfil diario:
- `calendar__day_of_week_sin`
- `calendar__day_of_week_cos`
- `calendar__day_of_year_sin`
- `calendar__day_of_year_cos`
- `calendar__month_sin`
- `calendar__month_cos`
- `calendar__is_weekend`

Known covariates de regulación estática, activas solo tras verificación de la cohorte:
- Régimen dominante `regulation_regime` con taxonomía `run_of_river`, `intraday_pondage`, `short_term_reservoir`, `seasonal_reservoir`, `multiannual_reservoir`; se codifica one-hot en `plant_regulation_regime__*`.
- Potencia efectiva `effective_capacity_mw` y salto bruto `gross_head_m`, representados como `plant_static__effective_capacity_mw` y `plant_static__gross_head_m`.
- Se exige estado `VERIFIED`, `regulation_regime_source_ref`, `regulation_regime_classification_rationale`, `metadata_source_ref`, `metadata_available_at`, `metadata_valid_from` y `metadata_valid_to`. Se verifica disponibilidad antes del origen y vigencia para cada fecha.
- La clase describe el horizonte dominante de almacenamiento/regulación; centrales en cascada o con varios embalses requieren una frontera hidráulica documentada. No se fuerza una etiqueta cuando el régimen es mixto o está sin resolver.

Esta implementación expande los metadatos como known covariates en cada timestamp; no afirma que Chronos-2 consuma AutoGluon native static_features. Si el régimen/capacidad/salto cambian en el tiempo, la entidad debe dividirse en épocas de validez o construirse un registro versionado antes de entrenar. Los niveles no clasificados bloquean el ajuste.

Known covariates externas candidatas, pero deshabilitadas: pronósticos NWP de precipitación/temperatura, pronósticos operativos de caudal, despacho programado, indisponibilidad programada y liberación programada. Requieren forecast vintage con `issue_time`/ `available_at <= forecast_origin` y `valid_time` igual al día objetivo.

**Condición del target:** el daily MWh debe ser energía integrada sobre un día completo y una frontera de medida constante. Si se deriva de 96 intervalos de potencia en MW, cada valor debe ser la potencia media de su intervalo, la unidad debe estar verificada y no debe faltar ningún intervalo: `MWh_day = sum(P_avg_MW × 0.25 h)`. No se convierten valores instantáneos ni se imputan huecos para cerrar la suma. Para las fuentes COES actualmente auditadas no existe todavía fecha de disponibilidad de etiqueta validada ni reconciliación central–medidor aprobada; este perfil está configurado, pero permanece en HOLD.

## 4A. Control de calidad obligatorio del panel diario

El control de calidad se ejecuta antes de comprobar autorización científica y antes de importar/ajustar AutoGluon. Cada intento escribe un directorio único con `quality_control_report.json`, `row_missingness.csv` y `calendar_gaps.csv`.

La tabla canónica debe construirse como una espina de calendario `entity_id × cada fecha diaria` dentro del período operativo validado de cada central; las fuentes se incorporan mediante `LEFT JOIN`. El control verifica que no se hayan eliminado fechas, que cada timestamp sea timezone-aware y represente la medianoche de `America/Lima`, que no existan duplicados, que cada intervalo dure exactamente un día y que el origen de pronóstico respete la regla temporal.

Los huecos de medición se conservan como `NaN`. Nunca se sustituyen por cero, nunca se interpolan y nunca se eliminan sus filas. El informe cuantifica faltantes por target, predictor, entidad y fecha. Un faltante de target o de una covariable seleccionada produce `HOLD` para entrenamiento hasta que exista una estrategia explícita, validada y preespecificada; no se deja que el relleno automático por defecto de la librería decida el tratamiento. Una fecha ausente del calendario esperado es un fallo estructural distinto de una fecha presente cuyo dato esté ausente.

También se auditan valores finitos y físicamente admisibles, unidades, frontera de medición, `target_available_at`, trazabilidad de `event_time`/`available_at`, causalidad respecto del origen y cobertura por entidad/fuente. La aprobación de QC no sustituye las compuertas científicas de identidad de central, unidad, frontera de medida, cruce estación-cuenca y autorización de uso.

## 4. Covariables del target exploratorio de 15 minutos

### Past covariates seleccionadas (escenario hidrológico B)

Estas columnas se usan solo si se acompañan de `event_time` y `available_at` del mismo origen y están disponibles en la tabla canónica:

| Columna canónica | Variable física | Fuente |
|---|---|---|
| `ana_hydrology__streamflow_m3_s` | Caudal observado | ANA |
| `senamhi_station__precipitation_mm` | Precipitación observada | SENAMHI |
| `senamhi_station__air_temperature_c` | Temperatura observada | SENAMHI |

El set opcional para ampliación de cobertura incluye nivel del río y humedad relativa. El set de regulación/operación incluye nivel y almacenamiento del embalse, descarga, vertimiento, indisponibilidad y despacho real. Estas columnas no se incorporan automáticamente: necesitan identificador de estación/central, unidad, cobertura y semántica validados.

PISCO y ERA5-Land quedan como productos retrospectivos de sensibilidad, no como variables futuras. No se incorporan simultáneamente por defecto junto con la estación SENAMHI; primero se comparan cobertura, redundancia y valor incremental.

### Known covariates activas

Se generan en el pipeline porque son determinísticas para todo el horizonte:

- `calendar__minute_of_day_sin`
- `calendar__minute_of_day_cos`
- `calendar__day_of_week_sin`
- `calendar__day_of_week_cos`
- `calendar__day_of_year_sin`
- `calendar__day_of_year_cos`
- `calendar__is_weekend`

### Known covariates candidatas, aún deshabilitadas

Solo se podrán activar cuando exista una vintage emitida antes del origen y valores para cada timestamp futuro:

- Pronóstico NWP de precipitación, temperatura y viento de SENAMHI u otro proveedor meteorológico validado.
- Pronóstico hidrológico de caudal, si ANA/proveedor publica una predicción operativa.
- Despacho programado COES.
- Indisponibilidad programada.
- Liberación programada de embalse.

`available_at` o `issue_time` debe ser menor o igual al origen del pronóstico, y `valid_time` debe coincidir con cada timestamp del horizonte. Una observación futura descargada después del origen **no** se convierte en known covariate.

## 5. Distinción temporal obligatoria

| Campo | Significado |
|---|---|
| `observed_at` | Alias de fin del intervalo observado |
| `interval_start` | Inicio del intervalo de potencia de 15 min |
| `interval_end` | Fin del intervalo; timestamp de la fila objetivo |
| `forecast_origin` | Momento de corte para construir covariables de esa fila; se fija en `interval_start - 1 ns` para que sea estrictamente anterior al intervalo objetivo |
| `event_time` | Momento del fenómeno medido por una covariable |
| `available_at` | Momento en que esa covariable pudo ser utilizada |
| `target_available_at` | Momento en que la etiqueta target estuvo disponible para el sistema de pronóstico |

Reglas:
1. Cada past covariate debe cumplir `event_time <= forecast_origin` y `available_at <= forecast_origin`.
2. Para entrenar el origen externo, cada etiqueta histórica debe cumplir `target_available_at <= forecast_origin`.
3. Las filas del holdout se reservan para scoring. Sus targets nunca entran a `predict()`.
4. Las past covariates del horizonte futuro no se proporcionan al modelo.
5. Las known covariates futuras deben cubrir exactamente los timestamps del horizonte configurado y todos los `item_id`.

El recurso COES documenta `FechaUltimoEnvio`, `EnvioFechaPeriodoAct` y otros campos como tipos `date`, pero el Help público no establece de forma suficiente cuál representa la primera disponibilidad del valor medido ni su granularidad. Ninguno se asigna automáticamente a `target_available_at`. Las capturas POST 2024/2025 disponibles no contienen fechas válidas por fila; por ello el target builder exige un campo de publicación explícitamente documentado y mantiene el entrenamiento bloqueado mientras no exista esa evidencia. Véase [COES MedidoresGeneracion POST Help](https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio).

## 6. Modelos AutoGluon TimeSeries

El motor principal del target diario es `autogluon.timeseries==1.6.3` mediante `TimeSeriesPredictor`. El proyecto mantiene dos perfiles complementarios con el mismo target, cohorte y protocolo temporal:

| Perfil | Modelo | Past covariates | Known covariates | Static features |
|---|---|---:|---:|---:|
| `experiment_daily_mwh_autogluon.yaml` | Chronos-2 | Sí | Sí | No nativamente; atributos estáticos verificados se expanden como known covariates con control de vintage |
| `experiment_daily_mwh_autogluon_tft.yaml` | TemporalFusionTransformer | Sí | Sí | Sí, mediante `TimeSeriesDataFrame.static_features` |

Chronos-2 es el perfil pretrained de referencia y parte de zero-shot (`fine_tune: false`). TFT es el perfil neuronal multivariante que aprovecha la dimensión estática nativa. La selección del modelo es explícita en cada YAML; no se mezclan sus configuraciones ni se presentan como si tuvieran idéntica parametrización. La matriz de capacidades del proveedor se documenta en [AutoGluon TimeSeries Model Zoo 1.6](https://auto.gluon.ai/1.6/tutorials/timeseries/forecasting-model-zoo.html).

### Datos que recibe cada modelo

- `train_data`: un único target por `item_id`, más covariables pasadas y known históricas admitidas por el perfil.
- `known_covariates_names`: solo columnas determinísticas o vintages de pronóstico disponibles para **todos** los timestamps del horizonte.
- `predict(data=train_data, known_covariates=future_known)`: no se suministran observaciones futuras de covariables pasadas.
- TFT recibe además una tabla `static_features` con una fila por `item_id`; no se duplican los atributos en cada fecha.
- Chronos-2 no recibe `static_features` nativas. El adaptador de su perfil solo expande los atributos estáticos verificados y válidos como known covariates, conservando las reglas de disponibilidad y vigencia.

### Gobierno de variables estáticas

Para TFT, los campos estáticos obligatorios del primer contrato son régimen de regulación, potencia efectiva y salto bruto. Los campos opcionales —capacidad instalada, capacidad útil de embalse, tipo de turbina, área de cuenca y tecnología— solo se incorporan si están presentes, completos, constantes por entidad y cuentan con evidencia. Los opcionales ausentes o incompletos se omiten y se reportan en el manifiesto; nunca se imputan.

Cada fila exige `metadata_status=VERIFIED`, referencia de fuente, `metadata_available_at`, intervalo `metadata_valid_from/metadata_valid_to` y justificación documental del régimen. La tabla estática debe tener una sola fila por entidad. Si un atributo cambia con el tiempo, se separa la entidad por épocas de validez o se construye una dimensión versionada; no se fuerza como estático.

### Horizonte y entrenamiento

Cada predictor ajusta un único `prediction_length`. El CLI ejecuta D+1, D+3 y D+7 secuencialmente con el mismo origen de pronóstico y la misma ventana terminal común de siete días. D+14 es adicional; solo se ejecuta si la cohorte soporta una ventana común de catorce días y conserva el historial causal mínimo. Chronos-2 y TFT se ajustan por separado, sin paralelizar los entrenamientos pesados.

Las covariables NWP, pronóstico de caudal, despacho programado, indisponibilidad programada y liberación futura permanecen deshabilitadas hasta disponer de vintage completa (`issue_time`, `available_at`, `valid_time`, referencia de fuente). Una observación futura, reanálisis retrospectivo o dato descargado después del origen no se clasifica como known future.

### Memoria, reproducibilidad y caché

Antes de ajustar, el CLI comprueba CUDA y memoria libre. Los perfiles fijan límites conservadores de RAM/VRAM; la ejecución se bloquea antes de `fit` cuando no se alcanzan. Cada ejecución guarda predictor, forecasts de holdout, leaderboard cuando la API lo entrega y manifiesto con hashes SHA-256 de datos y YAML. Corridas `COMPLETED` con hashes/modelo/horizonte idénticos se reutilizan; `--force` permite solicitar un nuevo ajuste deliberadamente.

La ruta principal se orquesta desde `notebooks/03_gold_model_evaluation.ipynb`, que llama a los CLIs y muestra resultados. No debe contener limpieza, ingeniería de variables ni joins implementados manualmente.

## 7. Escenarios experimentales recomendados

Para estimar el aporte incremental sin cambiar origen ni target:

- **A — autorregresivo:** historia del target + calendario determinístico.
- **B — hidrológico:** A + caudal ANA + precipitación y temperatura SENAMHI disponibles al origen.
- **C — hidrología y regulación:** B + estado operacional, nivel/volumen/liberación de embalse y disponibilidad, solo cuando estén verificados.

Los modelos A/B/C deben usar exactamente las mismas entidades, timestamps de test, origen, horizonte y target. Debe reportarse la pérdida de cobertura por disponibilidad de covariables. No se debe comparar A con B si B se evalúa en un subconjunto temporal diferente sin reportar y controlar esa diferencia.

## 8. Perfiles y horizontes independientes

- `configs/experiment_daily_mwh_autogluon.yaml`: target primario `generation_energy_mwh`, MWh/día, horizonte de un paso.
- `configs/experiment_15min_multisource.yaml`: target exploratorio `active_power_mw_15min`, MW/15 min, horizonte principal de 96 pasos (24 h), con sensibilidades 1, 4, 8, 24 y 96 pasos.
- `configs/autogluon_target_registry.yaml`: catálogo consolidado de los perfiles y de las covariables disponibles/candidatas.

Un `TimeSeriesPredictor` tiene un único target y un único `prediction_length`. El CLI permite seleccionar un horizonte solo si está incluido en la lista preespecificada del perfil. Cada combinación target/horizonte produce una ejecución y un directorio de artefactos distinto. La CLI predeterminada usa el perfil exploratorio de potencia activa active_power_mw_15min (MW a 15 min), definido en configs/experiment_15min_multisource.yaml. Para entrenar el target primario diario generation_energy_mwh (MWh/día), se debe indicar explícitamente --config configs/experiment_daily_mwh_autogluon.yaml.

La energía diaria MWh puede obtenerse de datos de potencia únicamente si se confirma que cada valor es potencia media del intervalo, la frontera de medición es la misma, la unidad MW está certificada y la cobertura temporal del día es completa. Para intervalos de 15 min, la integración sería `sum(P_interval_average_MW * 0.25 h)` sobre los 96 intervalos. No se integra potencia instantánea ni se imputan huecos para fabricar MWh.

## 9. Instalación

Se añadió el extra `autogluon-timeseries` fijado a 1.6.3 en `pyproject.toml`. Como el lockfile debe reflejar esta dependencia adicional, desde la raíz del repositorio se debe regenerar y revisar `uv.lock` antes de usar modo bloqueado:

```powershell
uv lock
uv sync --python .\\.venv\\Scripts\\python.exe --extra dev --extra autogluon-timeseries
.\\.venv\\Scripts\\python.exe -c "from autogluon.timeseries import TimeSeriesPredictor; print('AutoGluon-TimeSeries import OK')"
```

El entrenamiento continúa en HOLD mientras las compuertas científicas, la etiqueta target y la disponibilidad temporal no estén verificadas. Instalar el paquete no autoriza el experimento.
