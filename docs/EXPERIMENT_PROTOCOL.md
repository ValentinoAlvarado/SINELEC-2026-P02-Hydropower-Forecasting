# Protocolo experimental preespecificado

## Objetivo
Cuantificar la contribución predictiva incremental de covariables hidrológicas y variables de regulación para pronósticos probabilísticos diarios de energía generada por central, en horizontes principales D+1, D+3 y D+7, con D+14 como horizonte opcional sujeto a cobertura.

## Unidad de predicción
Objetivo principal: energía generada por día (`generation_energy_mwh`, MWh/día), con frecuencia `1D` y calendario local `America/Lima`. La potencia MW/15 min y el proxy CDispatch son experimentos separados y no sustituyen este objetivo.

Horizontes principales: D+1, D+3 y D+7. D+14 es opcional y se incorpora solo si todas las entidades cubren la ventana de 14 días y mantienen el historial causal mínimo en el mismo origen. Si no se soporta, la comparación principal usa una ventana común de 7 días; si se soporta, los cuatro horizontes comparten una ventana de 14 días.

## Escenarios
- A: rezagos de generación y variables calendario.
- B: A más covariables hidrológicas causalmente disponibles y metadatos operativos/regulación verificables. El régimen de regulación dominante se clasifica en run-of-river, intraday pondage, short-term reservoir, seasonal reservoir o multiannual reservoir, con referencia técnica y justificación. La categoría, la potencia efectiva y el salto bruto se codifican como known covariates explícitas solo si sus metadatos estaban publicados antes de cada origen y su período de validez cubre la fecha pronosticada. Las variables diarias de embalse/operación se incorporan aparte como past covariates cuando haya cobertura y vintage causal suficientes.
La comparación usa exactamente los mismos timestamps, folds y target. Reportar también la pérdida de muestra por disponibilidad de covariables.

## Backtesting
La evaluación definitiva debe ser rolling-origin / walk-forward con ventana expansiva y múltiples orígenes. En cada origen se evalúan D+1, D+3, D+7 y D+14 desde ese mismo instante, usando exactamente el mismo corte de entrenamiento. La reserva fija de 14 días implementada en el runner sirve para verificar alineación multi-horizonte, pero no sustituye el backtest multi-origen que se requiere para resultados publicables. Cualquier transformador o estrategia de imputación futura debe ajustarse exclusivamente dentro del train de cada fold.

## Control de calidad previo e innegociable

Antes de cualquier entrenamiento se ejecuta QC sobre el panel diario canónico. Debe existir una fila por central y fecha de calendario durante todo su período operativo validado. Se reportan duplicados, fechas faltantes, intervalos, timezone, valores no finitos, rangos físicos, faltantes, cobertura, unidades, frontera del medidor y disponibilidad temporal de target/covariables. El panel no elimina filas ni imputa automáticamente: los faltantes de medición se conservan como `NaN`; una fecha inexistente en el calendario constituye un error de construcción. Cualquier faltante en target o covariables seleccionadas mantiene el ajuste en HOLD hasta aprobar una política explícita. QC y autorización científica son compuertas independientes.

## Modelos
Persistencia y seasonal-naive como líneas base; regresión regularizada y árboles como modelos puntuales; Gradient Boosting cuantílico como primer estimador probabilístico si hay suficientes observaciones. Redes neuronales no son requisito inicial.

## Cuantiles
Default configurable: 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95. Aplicar corrección monotónica solo si está documentada y evaluada. No inferir una distribución paramétrica sin contrastar supuestos.

## Métricas
Pinball loss por cuantil. WQL con fórmula y normalización documentadas. Cobertura empírica y anchura de intervalos. MAE/RMSE para mediana o predicción puntual definida. nMAE/nRMSE deben usar un único denominador fijo por central (por ejemplo, capacidad efectiva verificada) y el mismo denominador para ambos escenarios; si capacidad no está verificada, reportar métricas no normalizadas.

## Subgrupos
Central, estación/temporada y régimen solo si la muestra por grupo permite estimación estable. Complejos en cascada no son observaciones independientes por defecto.

## Inferencia
La mejora de B sobre A se interpreta como asociación predictiva incremental bajo el protocolo, no causalidad física. Reportar intervalos de incertidumbre de las diferencias cuando sea viable.

## WQL implementado

Para el conjunto de cuantiles configurado, se reporta:
`WQL = 2 × Σ_q Σ_i ρ_q(y_i − qhat_{i,q}) / Σ_i |y_i|`,
donde `ρ_q` es la pérdida pinball. Como la función implementada devuelve la media por timestamp, la forma computacional equivalente es `WQL = 2 × Σ_q mean_i[ρ_q(y_i − qhat_{i,q})] / mean_i(|y_i|)`. El denominador se calcula sobre los mismos timestamps de test y se mantiene idéntico entre modelos comparados. Si `Σ_i |y_i| = 0`, WQL queda indefinido (NaN) y debe reportarse como tal.


## Contrato de covariables de AutoGluon-TimeSeries

Los perfiles de target, past covariates y known covariates se fijan en `configs/autogluon_target_registry.yaml`. Cada predictor tiene una sola columna target y un solo `prediction_length`; otros targets/horizontes se ejecutan como modelos independientes. Para el experimento exploratorio de 15 minutos se selecciona Chronos-2 porque AutoGluon documenta soporte nativo de past-only y known-future covariates. DeepAR no soporta covariables past-only en la matriz del Model Zoo y no puede ser el único motor de un modelo hidrológico multivariante.

El split externo utiliza un único `forecast_origin`; las etiquetas históricas entran a entrenamiento solo con `target_available_at <= forecast_origin`. Las covariables pasadas requieren `event_time <= forecast_origin` y `available_at <= forecast_origin`. Los valores futuros de past covariates no se entregan a `predict()`; las known covariates deben cubrir todo el horizonte con una vintage anterior al origen. La configuración diaria activa calendario determinístico y expansión de metadatos estáticos verificados (régimen de regulación one-hot, potencia efectiva y salto bruto) como known covariates. La expansión exige `metadata_available_at <= forecast_origin` y que el intervalo de validez cubra la fecha. No se utiliza el parámetro nativo static_features de AutoGluon para Chronos-2. NWP, despacho programado, indisponibilidad programada y liberación programada permanecen deshabilitados hasta validar sus vintages.

Los targets de energía diaria MWh, potencia activa MW/15 min y proxy de despacho medio MW son experimentos separados. No se convierten ni se mezclan entre sí.
