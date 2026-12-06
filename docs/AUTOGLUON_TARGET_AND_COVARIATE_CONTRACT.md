# P02 — contrato de targets y covariables para AutoGluon

## 1. Regla de diseño

Un `TimeSeriesPredictor` de AutoGluon pronostica **una columna target por predictor**. Las centrales/unidades se representan como series distintas (`entity_id` / `item_id`); no se deben apilar MW, MWh, caudal y despacho como si fueran múltiples targets intercambiables. Cada target y cada horizonte requieren un predictor/ejecución independiente.

La fuente de verdad de los perfiles es `configs/autogluon_target_registry.yaml`. El experimento de potencia a 15 minutos usa `configs/experiment_15min_multisource.yaml`.

## 2. Targets fijados

| Perfil | Target | Unidad | Frecuencia | Horizonte | Uso |
|---|---|---:|---:|---:|---|
| Primario del paper | `generation_energy_mwh` | MWh | 1 día | 1 día | Objetivo científico principal |
| Operativo exploratorio | `active_power_mw_15min` | MW | 15 min | 96 pasos = 24 h | Diagnóstico de potencia; no reemplaza el objetivo MWh |
| Proxy independiente | `dispatch_mean_mw` | MW | 1 día | 1 día | Proxy de despacho CDispatch; no es generación medida de planta |

No se permite convertir ni renombrar:
- `active_power_mw_15min` como energía MWh;
- `dispatch_mean_mw` como generación hidroeléctrica medida;
- `installed_capacity_mw` como target de generación.

El objetivo primario del paper sigue siendo energía diaria MWh por central. El entrenador AutoGluon-TimeSeries que existe hoy está acotado al perfil exploratorio de 15 minutos. El proxy CDispatch conserva su entrenador Tabular separado.

## 3. Covariables del target exploratorio de 15 minutos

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

## 4. Distinción temporal obligatoria

| Campo | Significado |
|---|---|
| `observed_at` | Alias de fin del intervalo observado |
| `interval_start` | Inicio del intervalo de potencia de 15 min |
| `interval_end` | Fin del intervalo; timestamp de la fila objetivo |
| `forecast_origin` | Momento de corte para construir covariables de esa fila; debe coincidir con `interval_start` |
| `event_time` | Momento del fenómeno medido por una covariable |
| `available_at` | Momento en que esa covariable pudo ser utilizada |
| `target_available_at` | Momento en que la etiqueta target estuvo disponible para el sistema de pronóstico |

Reglas:
1. Cada past covariate debe cumplir `event_time <= forecast_origin` y `available_at <= forecast_origin`.
2. Para entrenar el origen externo, cada etiqueta histórica debe cumplir `target_available_at <= forecast_origin`.
3. Las filas del holdout se reservan para scoring. Sus targets nunca entran a `predict()`.
4. Las past covariates del horizonte futuro no se proporcionan al modelo.
5. Las known covariates futuras deben cubrir exactamente los timestamps de los 96 pasos y todos los `item_id`.

El recurso COES documenta `FechaUltimoEnvio`, `EnvioFechaPeriodoAct` y campos de fecha como tipos `date`, pero el Help público no define cuál representa la primera disponibilidad operacional del valor ni su granularidad temporal. Por ello no se mapea automáticamente ninguno de esos campos a `target_available_at`. Se requiere evidencia semántica del servicio y validación de valores antes de usarlo. Véase [COES MedidoresGeneracion POST Help](https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio).

## 5. Modelo AutoGluon seleccionado

Se fija `Chronos2` de `autogluon.timeseries==1.6.3` para el modelo multivariante porque admite nativamente past-only y known-future covariates. DeepAR admite covariables conocidas y static features, pero no past-only covariates; no debe ser el único modelo cuando el objetivo científico exige utilizar caudales y meteorología observados. La matriz oficial de capacidades está en [AutoGluon TimeSeries Model Zoo](https://auto.gluon.ai/1.6/tutorials/timeseries/forecasting-model-zoo.html).

La configuración selecciona Chronos-2 con CUDA y fine-tuning LoRA. El entrenador debe pasar:
- `train_data`: target + past covariates + known covariates históricos;
- `known_covariates_names`: únicamente las columnas conocidas durante todo el horizonte;
- `predict(data=train_data, known_covariates=future_known)`: sin past covariates futuras.

Las variables de calendario se generan también en `future_known`. Las variables NWP/operativas futuras no se habilitan hasta implementar la carga y comprobación de vintages.

Chronos-2 no declara soporte nativo para `static_features` en la matriz de capacidades de AutoGluon. Capacidad instalada, salto, tipo de turbina y régimen de regulación se conservan en el registro de centrales; para incorporarlos al entrenamiento se debe evaluar por separado un modelo que sí admita static features (por ejemplo, TemporalFusionTransformer), o justificar una codificación dinámica constante sin falsear la naturaleza temporal de los campos.

## 6. Escenarios experimentales recomendados

Para estimar el aporte incremental sin cambiar origen ni target:

- **A — autorregresivo:** historia del target + calendario determinístico.
- **B — hidrológico:** A + caudal ANA + precipitación y temperatura SENAMHI disponibles al origen.
- **C — hidrología y regulación:** B + estado operacional, nivel/volumen/liberación de embalse y disponibilidad, solo cuando estén verificados.

Los modelos A/B/C deben usar exactamente las mismas entidades, timestamps de test, origen, horizonte y target. Debe reportarse la pérdida de cobertura por disponibilidad de covariables. No se debe comparar A con B si B se evalúa en un subconjunto temporal diferente sin reportar y controlar esa diferencia.

## 7. Instalación

Se añadió el extra `autogluon-timeseries` fijado a 1.6.3 en `pyproject.toml`. Como el lockfile debe reflejar esta dependencia adicional, desde la raíz del repositorio se debe regenerar y revisar `uv.lock` antes de usar modo bloqueado:

```powershell
uv lock
uv sync --python .\\.venv\\Scripts\\python.exe --extra dev --extra autogluon-timeseries
.\\.venv\\Scripts\\python.exe -c "from autogluon.timeseries import TimeSeriesPredictor; print('AutoGluon-TimeSeries import OK')"
```

El entrenamiento continúa en HOLD mientras las compuertas científicas, la etiqueta target y la disponibilidad temporal no estén verificadas. Instalar el paquete no autoriza el experimento.
