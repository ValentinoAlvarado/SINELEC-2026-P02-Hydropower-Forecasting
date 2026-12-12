# P02 — contrato de variables conocidas y estáticas (1D)

## 1. Propósito

Separar de forma ejecutable tres clases que no son intercambiables:

- **Known future covariates:** valores determinísticos o vintages de pronóstico conocidos en el origen y disponibles para cada timestamp futuro.
- **Static features:** atributos de central versionados, conservados en una tabla de una fila por entidad.
- **Past-only covariates:** observaciones y productos retrospectivos cuyo evento y disponibilidad no superan el origen.

La resolución primaria es diaria (1D), zona horaria `America/Lima`.

## 2. Known variables habilitadas

El generador `build_daily_known_covariates` crea estas columnas para cualquier grilla diaria histórica o futura:

| Columna | Definición | Naturaleza |
|---|---|---|
| `calendar__day_of_week_sin/cos` | Fase cíclica del día de semana | Determinística |
| `calendar__day_of_year_sin/cos` | Fase cíclica del día del año | Determinística |
| `calendar__month_sin/cos` | Fase cíclica del mes | Determinística |
| `calendar__is_weekend` | Indicador sábado/domingo | Determinística |

El generador no consulta observaciones. La grilla de entrada debe incluir todos los timestamps futuros del horizonte. Exige timestamp timezone-aware a medianoche local y claves `entity_id/timestamp` únicas.

El perfil diario de AutoGluon selecciona solo el par semanal y el par anual (cuatro columnas). `calendar__month_sin/cos` se omite porque repite una representación anual; `calendar__is_weekend` se omite porque se deriva del día de semana. La utilidad puede seguir generando las siete columnas para otros experimentos, pero no todas se pasan al baseline.

### Candidatas futuras deshabilitadas

NWP, pronóstico de caudal, despacho planificado, indisponibilidad planificada y liberación planificada solo se habilitarán cuando se conserve la vintage completa: `issue_time`, `available_at`, `valid_time` y referencia de fuente. Debe cumplirse `issue_time <= forecast_origin`, `available_at <= forecast_origin` y `valid_time == target_timestamp`.

Una observación futura, reanálisis retrospectivo o dato descargado después del origen nunca se convierte en known future.

## 3. Static variables

El registro estático conserva una fila por `entity_id`. El primer contrato exige:

| Columna canónica | Unidad/tipo | Regla |
|---|---|---|
| `static__effective_capacity_mw` | MW | Finita, positiva, verificada |
| `static__gross_head_m` | m | Finita, positiva, verificada |
| `static__regulation_regime` | categoría | Taxonomía cerrada y justificación documental |

Campos opcionales que pueden evaluarse solo si están presentes en el registro verificado: volumen útil de embalse, tipo de turbina y área de cuenca. No se infieren a partir del nombre de la central ni se imputan. La capacidad instalada no se añade junto con la capacidad efectiva como segunda medida de capacidad; la etiqueta genérica de tecnología no se añade junto con el tipo específico de turbina.

Cada registro exige `metadata_source_ref`, `metadata_available_at`, `metadata_valid_from`, `metadata_valid_to`, referencia y justificación del régimen. El periodo de validez debe cubrir el periodo operativo declarado. La metadata debe haber estado disponible en el origen del pronóstico.

## 4. Compatibilidad del modelo

La compatibilidad técnica del adaptador no significa que las estáticas deban entrar en el baseline:

1. **Chronos-2 baseline actual:** `configs/experiment_daily_mwh_autogluon.yaml` declara `static_metadata: {}`. Por tanto, el baseline autoregresivo/calendárico no depende de fichas técnicas ni replica snapshots actuales sobre la historia.
2. **Ablación estática futura para Chronos-2:** el adaptador `expand_static_as_known_covariates` puede expandir atributos sobre la grilla temporal, pero solo cuando `metadata_available_at <= forecast_origin` y la vigencia cubre cada día histórico/futuro.
3. **Variante TFT:** `configs/experiment_daily_mwh_autogluon_tft.yaml` conserva una ruta nativa `static_features`. No se ejecuta con valores de ficha 2026 retrotraídos a 2018–2025; requiere una tabla versionada y disponible en cada origen.
4. La tabla estática se mantiene separada como fuente de verdad. No se debe etiquetar como native static features una columna repetida por timestamp.

## 5. Past-only — no confundir con known future

ANA observado, estaciones SENAMHI observadas, PISCO retrospectivo, ERA5-Land reanálisis, nivel/almacenamiento/descarga observados y la historia del target son past-only. Cada observación debe tener `event_time` y `available_at`, ambos <= `forecast_origin`.

Estado de adquisición: los catálogos ANA (2,266 candidatos) y SENAMHI WFS (5,343 features) ya fueron descargados, pero no son series de observaciones. PISCOp v3 (precipitación) y PISCO-ARNOVIC v1.1 (caudal simulado) también fueron descargados como RAW; requieren procesamiento Silver, agregación espacial versionada y evaluación de disponibilidad antes de servir como covariables retrospectivas. No se debe clasificar PISCO-ARNOVIC como aforo.

Los perfiles SICOES de generación de noviembre de 2026 (5,100 perfiles/170 puntos) están adquiridos, pero no son una serie histórica hidrológica y sus totales/slots no tienen autorización metrológica para el target. No hay exógenas past-only activas hasta cerrar los contratos de series, crosswalk y causalidad; eso no significa que sus RAW estén pendientes de adquisición.

## 6. Implementación y pruebas

- Implementación: `src/hydropower_forecasting/data/daily_covariates.py`.
- Configuración: `configs/daily_covariates.yaml`.
- Tests: `tests/test_daily_covariates.py`.

Este cambio implementa el contrato y los generadores; no promueve ninguna central, no fabrica valores estáticos, no habilita NWP ni autoriza el entrenamiento del target COES. El registro de centrales sigue sujeto a evidencia primaria y a los gates vigentes.
