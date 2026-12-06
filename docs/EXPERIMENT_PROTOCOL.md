# Protocolo experimental preespecificado

## Objetivo
Cuantificar la contribución predictiva incremental de covariables hidrológicas y metadatos de regulación para pronósticos day-ahead de generación por central.

## Unidad de predicción
Configurable: energía diaria (MWh/día) o potencia media diaria (MW). No mezclar ambas. La variable objetivo y agregación se fijan antes del backtest.

## Escenarios
- A: rezagos de generación y variables calendario.
- B: A más covariables hidrológicas causalmente disponibles y metadatos operativos/regulación verificables.
La comparación usa exactamente los mismos timestamps, folds y target. Reportar también la pérdida de muestra por disponibilidad de covariables.

## Backtesting
Rolling-origin / walk-forward. Cada origen predice el día siguiente. Ventana expansiva como default. Los transformadores e imputadores se ajustan exclusivamente en el train de cada fold. Separar tuning temporal interno del test externo.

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
