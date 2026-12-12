# P02 — contrato de datos del panel diario de energía hidroeléctrica

## Decisión de resolución

El objetivo principal del artículo y del modelo es energía eléctrica diaria por central:

- Target: **generation_energy_mwh**.
- Unidad: MWh/día.
- Frecuencia: **1D**.
- Zona horaria de calendario: **America/Lima**.
- Intervalo objetivo del día D: [D 00:00, D+1 00:00), hora local.
- Timestamp canónico: inicio del día, D 00:00.
- Origen de pronóstico day-ahead: un nanosegundo antes del inicio del día objetivo.
- Horizontes principales: D+1, D+3 y D+7.
- Horizonte opcional: D+14, habilitado solo cuando todas las entidades cubren una ventana terminal común de 14 días y el historial de entrenamiento disponible en el mismo origen satisface el mínimo configurado.
- Si D+14 no tiene cobertura suficiente, D+1/D+3/D+7 se mantienen comparables sobre una ventana común de 7 días; no se fuerza el horizonte de 14 días ni se bloquean los tres horizontes principales.

Potencia MW, energía MWh y despacho CDispatch son variables distintas. El proxy diario de despacho nunca se convierte ni se renombra como energía de generación medida.

## Espina de calendario obligatoria

La cohorte aprobada debe aportar una fila por entidad con:

| Campo | Significado |
|---|---|
| entity_id | Identificador canónico de la central/unidad definida como entidad |
| plant_name | Nombre oficial reconciliado |
| operation_start_date | Primer día incluido en el período operativo validado |
| operation_end_date | Último día incluido, inclusive |
| operation_window_status | Debe ser VERIFIED |
| operation_window_source_ref | Referencia oficial para las fechas de inicio y fin de operación |
| approval_status | Debe ser APPROVED |
| identity_status | Debe ser VERIFIED |
| target_unit_status | Unidad MW confirmada |
| power_statistic_status | Potencia media del intervalo confirmada |
| measurement_boundary_status | Frontera de medida confirmada |
| target_availability_status | Semántica de publicación de la etiqueta confirmada |
| regulation_regime | Clase de regulación dominante documentada |
| regulation_regime_status | Debe ser VERIFIED |
| regulation_regime_source_ref | Referencia técnica primaria de la clasificación |
| regulation_regime_classification_rationale | Justificación breve basada en almacenamiento/reglas de operación |
| effective_capacity_mw | Potencia efectiva validada, en MW |
| gross_head_m | Salto bruto validado, en m |
| metadata_available_at | Publicación/vigencia informacional del registro de metadatos, timezone-aware |
| metadata_source_ref | Fuente primaria de capacidad efectiva y salto bruto |
| metadata_valid_from / metadata_valid_to | Período de validez física/administrativa del metadato |
| metadata_status | Debe ser VERIFIED |

El constructor genera una fila por cada fecha comprendida entre inicio y fin de operación. No infiere fechas desde los registros de medición. Las fuentes se incorporan mediante LEFT JOIN / unión temporal as-of. Así, la ausencia de un registro de medidor no elimina la fecha del panel.

Una central fuera de su período operativo no genera una fila. Una central dentro del período pero sin medición sí conserva su fila, con target NaN. Una parada confirmada solo es cero cuando el medidor registra explícitamente los 96 intervalos en cero; ausencia de registros no es cero.

## Régimen de regulación y metadatos estáticos

El título exige que el pronóstico esté condicionado no solo por hidrología, sino también por el régimen de regulación. El panel diario incorpora por entidad el régimen dominante clasificado y verificado, la potencia efectiva y el salto bruto. Cada registro debe incluir su referencia técnica, justificación de la clasificación, vintage de publicación y período de validez que cubra el día pronosticado. No se asigna una clase por el nombre o el tamaño de la central.

La taxonomía del proyecto utiliza el horizonte dominante de regulación y almacenamiento:
- **run_of_river:** no existe almacenamiento útil significativo para desplazar generación entre períodos.
- **intraday_pondage:** almacenamiento limitado para modular generación dentro del día.
- **short_term_reservoir:** almacenamiento regulable principalmente en escalas diarias o semanales.
- **seasonal_reservoir:** almacenamiento que permite trasladar disponibilidad de agua entre estaciones hidrológicas.
- **multiannual_reservoir:** almacenamiento con capacidad de transferencia entre años hidrológicos.

Son categorías de trabajo del protocolo; la asignación concreta requiere documento técnico/operativo primario y justificación. La categoría describe el sistema hidráulico relevante para la entidad modelada. En centrales en cascada o con múltiples embalses se debe definir explícitamente la frontera hidráulica o dividir la entidad cuando un único régimen no represente adecuadamente la instalación. Una clasificación no demostrada o mixta no resuelta bloquea el entrenamiento.

Chronos-2 no recibe aquí el argumento nativo de AutoGluon static_features. Las categorías se transforman en variables one-hot y la potencia efectiva y el salto bruto se expanden explícitamente como known covariates constantes a lo largo de los tiempos históricos y futuros de cada entidad. La expansión solo se permite cuando metadata_available_at <= forecast_origin y metadata_valid_from <= target_date <= metadata_valid_to. Si un dato cambia, debe dividirse la entidad en épocas de validez separadas o construirse una historia versionada; no se replica un metadato futuro sobre años anteriores.

## Agregación de energía diaria

La ruta actual admite potencia media verificada en intervalos de 15 minutos:

E_D = sum(i=1..96) P_media_i × 0.25 h

donde P_media_i se expresa en MW y E_D en MWh. Se requiere una cobertura completa de 96 intervalos, una sola observación por entidad e inicio de intervalo, duración exacta de 15 minutos y frontera de medición constante.

Si falta un intervalo, existe un duplicado, una unidad no está verificada o la estadística del valor no corresponde a potencia media, no se calcula la energía diaria. El panel conserva la fecha y deja generation_energy_mwh = NaN. No se interpola, no se prorratea el total parcial y no se convierte la potencia instantánea en energía.

La disponibilidad de la etiqueta diaria es la máxima disponibilidad de las observaciones que componen la suma, siempre que todas las etiquetas de intervalo tengan metadatos de disponibilidad válidos. No se sustituye por interval_end, Medifecha ni el momento local de descarga.

## Covariables hidrológicas y meteorológicas

Cada archivo de covariables debe estar previamente reconciliado a entity_id mediante un cruce de estación–cuenca–central revisado. El formato de entrada requiere:

- entity_id: central a la que se ha asociado científicamente la observación.
- event_time: tiempo del fenómeno/observación.
- available_at: tiempo en que la observación quedó disponible para el pronóstico.
- Una o más variables numéricas con unidades declaradas.

Para el día objetivo D, el constructor selecciona la última observación disponible que cumpla simultáneamente available_at <= forecast_origin y event_time <= forecast_origin. Aplica una antigüedad máxima por fuente. Una observación diaria del mismo día objetivo, todavía no publicada en el origen, no se utiliza. Los NWP y los pronósticos hidrológicos futuros requieren vintages y un contrato de known covariates independiente; este constructor no los reclasifica como observaciones pasadas.

Estado actual de selección (11-dic-2026):

- **Los artefactos RAW sí están adquiridos.** PISCOp v3 contiene 16,436 pasos diarios (1981–2025) de precipitación en mm; PISCO-ARNOVIC contiene 16,436 pasos de caudal simulado y geometría para 11,913 COMID. ANA IDEP aporta 2,266 candidatos de estación y 462 features Pfafstetter; SENAMHI WFS aporta 5,343 elementos de inventario.
- El inventario ANA/SENAMHI no equivale a series históricas observadas. Sus observaciones diarias no están en los artefactos examinados; los catálogos no deben convertirse en valores del panel.
- PISCOp y PISCO-ARNOVIC están adquiridos como productos retrospectivos; todavía falta materializarlos como Silver por AOI/cuenca y resolver `available_at`. PISCO-ARNOVIC debe permanecer etiquetado como modeloado, no como aforo.
- COES SICOES ya aporta 5,100 perfiles de generación candidatos para 170 puntos durante noviembre de 2026, con 96 slots por perfil; 659 totales diarios publicados están vacíos y su semántica/unidad/frontera no están aprobadas.
- Las fichas COES ya están adquiridas: p46 potencia efectiva y p1483 potencia garantizada están presentes en 77/77; p932 rendimiento con unidad declarada MW/(m³/s) en 77/77; p1972 caudal a potencia efectiva en 9/77; límites de volumen p2270/p2271 en 12/77. Son snapshots, no series históricas.
- El bloqueo para activar variables exógenas no es volver a adquirir todos estos archivos: es construir Silver, enlazar cada dato al grano del target, demostrar su disponibilidad en el origen y superar las reglas de unidad/frontera/validación.

La matriz completa, las reglas de no redundancia y la separación entre AutoGluon TimeSeries y el benchmark tabular están en [`docs/DAILY_HYDRO_FEATURE_SELECTION.md`](DAILY_HYDRO_FEATURE_SELECTION.md) y [`configs/daily_hydro_feature_selection.yaml`](../configs/daily_hydro_feature_selection.yaml).

## Control de calidad previo al entrenamiento

El QC se ejecuta obligatoriamente antes de cada ajuste. Produce quality_control_report.json, row_missingness.csv y calendar_gaps.csv. Audita, al menos:

1. Integridad de identificadores y unicidad de entity_id × interval_start.
2. Continuidad diaria entre las fechas operativas aprobadas, incluidas fechas iniciales y finales.
3. Procedencia y estado VERIFIED de las fechas de inicio/fin de operación; timezone explícito, medianoche local, duración de 24 horas y origen estrictamente anterior.
4. Cobertura de 96 intervalos, duplicados, valores finitos y no negativos del target.
5. Unidades, estadístico, frontera de medición y disponibilidad de etiquetas.
6. Faltantes y cobertura por central, variable y fuente.
7. Trazabilidad de event_time y available_at y ausencia de información futura.
8. Clasificación de régimen VERIFIED, unidades/rangos de capacidad efectiva y salto bruto, fecha de publicación y período de validez del metadato, y su disponibilidad antes de cada origen de pronóstico.

Las filas del calendario no se eliminan. Los faltantes de medición permanecen como NaN. No se sustituyen por cero, no se interpolan y no se aplican los rellenos automáticos de la librería. Si falta el target o cualquier covariable seleccionada, el entrenamiento queda en HOLD hasta aprobar una política explícita, validada y preespecificada. Un error estructural del calendario es FAIL; una medición ausente en una fecha presente es HOLD. La autorización científica es una compuerta adicional, independiente del QC.

## Horizontes y evaluación

D+1, D+3 y D+7 son los horizontes principales y se ejecutan como predictores independientes porque cada TimeSeriesPredictor tiene un prediction_length único. Comparten el mismo origen y una ventana terminal común de 7 días. D+14 es opcional: se incorpora únicamente cuando todas las entidades cubren una ventana de 14 días y existe historial de entrenamiento causal suficiente en ese mismo origen. Cuando se habilita, los cuatro horizontes comparten la ventana de 14 días. Si no se habilita, los tres horizontes principales mantienen su comparación sobre 7 días.

La reserva de una sola ventana terminal es una comprobación inicial de alineación multi-horizonte; no constituye por sí sola un backtest publicable. Para las conclusiones del artículo se requiere walk-forward de múltiples orígenes, con folds cronológicos externos y ajuste/selección temporal dentro del train. Reportar pinball loss por cuantil, WQL, cobertura y anchura de intervalos, MAE/RMSE de la mediana, tasa de cruce de cuantiles y número de observaciones efectivamente evaluadas por horizonte y central.

## Construcción reproducible

Una vez obtenidas las evidencias primarias y validadas todas las compuertas del archivo configs/build_daily_mwh_panel.yaml, ejecutar:

    python scripts/build_daily_mwh_panel.py
    python scripts/train_autogluon_timeseries.py --config configs/experiment_daily_mwh_autogluon.yaml --all-horizons

El constructor debe permanecer en HOLD mientras existan compuertas false. El estado actual del repositorio no contiene una cohorte aprobada ni series originales de ANA/SENAMHI enlazadas con las centrales; por tanto, no hay autorización para producir métricas empíricas del SEIN.
