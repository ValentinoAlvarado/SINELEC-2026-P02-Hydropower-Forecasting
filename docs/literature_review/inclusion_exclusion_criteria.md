# Criterios de inclusión, exclusión y cribado

**Estado:** criterios predefinidos antes del acceso/exportación de WoS.  
**Ámbito:** pronóstico de generación hidroeléctrica; hidrología y operación transferibles; metodología de forecasting temporal/probabilístico.

## 1. Unidades de evidencia

Cada registro seleccionado recibe una categoría primaria:

- **D — Directa:** predice energía, potencia o producción hidroeléctrica de una central/sistema. Se registra explícitamente si la variable es MWh, MW, GWh, potencia instantánea, potencia media o una variable no especificada.
- **T — Transferible:** predice caudal, afluencia, nivel, almacenamiento, descarga, precipitación o variables hidrometeorológicas relevantes para la generación o regulación hidroeléctrica.
- **M — Metodológica:** aborda evaluación temporal, cuantiles, calibración, intervalos, incertidumbre, leakage o comparación estadística de pronósticos. No reemplaza evidencia hidroeléctrica directa.

La categoría D no se asigna a un estudio que solo predice caudal, nivel del embalse, despacho o capacidad instalada.

## 2. Inclusión

Incluir un estudio cuando cumpla al menos una de estas rutas:

**Ruta D — generación directa**
1. Estudia generación, producción o energía/potencia eléctrica de una central hidroeléctrica, planta de pasada, embalse o cascada.
2. Presenta una variable objetivo identificable o permite declarar NR si el resumen no la especifica.
3. Informa un método de pronóstico/predicción/estimación, regla física, método estadístico, ML, optimización predictiva o modelo híbrido.
4. Describe datos, horizonte/periodicidad o condición experimental al menos parcialmente.

**Ruta T — hidrología/operación transferible**
1. Estudia afluencia, caudal, nivel, almacenamiento, descarga, precipitación, humedad, temperatura o incertidumbre de pronóstico en una cuenca/embalse relevante.
2. Tiene relación operativa explícita con centrales, reservas, despacho o gestión de agua; o aporta métodos de forecast hidrológico probabilístico transferibles.
3. Informa procedencia de datos, resolución temporal y forma de validación cuando esté disponible.

**Ruta M — evaluación/método**
1. Trata forecasting de series temporales, validación temporal fuera de muestra, evaluación probabilística, calibración o métricas apropiadas.
2. Define una metodología transferible a datos diarios con dependencia temporal.
3. No se exige que use el algoritmo final que se adopte para P02.

**Tipos de documento:** artículos revisados por pares, revisiones, artículos de conferencias con metodología y datos suficientes, libros/capítulos metodológicos fundamentales y documentos técnicos oficiales que definan semántica de variables/operación. La fuente y su nivel de revisión se registran por separado.

**Idiomas:** inglés y español para el cribado principal; otros idiomas pueden incluirse si hay metadatos/traducción suficiente para evaluar el registro.

**Periodo de publicación:** 2000–2026 para la búsqueda principal; documentos fundacionales anteriores se incorporan por búsqueda de citas, justificando su carácter metodológico.

## 3. Exclusión

Excluir únicamente con motivo explícito:

- E1 — No hidroeléctrico y sin método transferible a forecasting hidrológico/energético.
- E2 — Estudia diseño/estructuras, materiales, turbinas, vibración o mantenimiento sin pronóstico de generación/variables hidrológicas.
- E3 — Solo predice demanda, precio, viento o solar sin nexo hidrológico/hidroeléctrico pertinente.
- E4 — Optimización determinista sin componente de pronóstico, incertidumbre ni relevancia metodológica directa; se podrá conservar como contexto de regulación, pero no como evidencia de forecast.
- E5 — Simulación o estudio sintético sin trazabilidad suficiente, si se pretende usar para inferir desempeño empírico de centrales reales. Puede retenerse como evidencia metodológica de software, nunca como resultado observado.
- E6 — Resumen/editorial/reseña sin datos o descripción metodológica suficiente para la matriz analítica.
- E7 — Duplicado de un registro ya conservado.
- E8 — Retractado o con alerta editorial relevante no resuelta.
- E9 — Variable/resultado no relacionado con generación o con una covariable hidrológica/operativa justificable.
- E10 — Datos, procedimiento o resultado insuficientemente descritos para verificar la afirmación central; se conserva como registro de contexto si ayuda a mapear el campo, pero no como evidencia de efecto.

No excluir por usar ARIMA, regresión lineal, modelos físicos, ANN, SVM, Random Forest, XGBoost, LSTM, GRU, Transformers, optimización u otro algoritmo. No excluir por ser un método distinto a AutoGluon.

## 4. Criterios de calidad de evidencia

Calificar cada artículo (alto / medio / bajo / NR) en estas dimensiones; no sumar un puntaje opaco para decidir inclusión:

| Dimensión | Evidencia alta | Evidencia media | Evidencia baja / NR |
|---|---|---|---|
| Identidad física | Planta, unidad/cuenca y frontera de variable claros | Sistema agregado parcialmente descrito | Identidad/medida ambigua |
| Dataset | Fuente, periodo, frecuencia, tamaño y reglas documentados | Faltan algunos detalles | Procedencia no identificable |
| Variable objetivo | Unidad, estadístico y periodo explícitos | Variable clara, unidad/estadístico parcial | Se confunde potencia, energía o proxy |
| Predictores | Variables, vintage y disponibilidad descritos | Lista incompleta | Variables sin procedencia |
| Validación | Cronológica, múltiples orígenes, separación clara de ajuste/selección/test | Holdout temporal único | Partición aleatoria o indeterminada |
| Comparabilidad | Mismos folds/targets para modelos y baselines | Comparación parcial | Comparación no alineada |
| Probabilístico | Score propio, calibración y sharpness/anchura | Solo cuantiles o cobertura | Intervalos sin evaluación |
| Reproducibilidad | Código/datos/protocolo o configuración disponible | Descripción replicable parcial | No reproducible |

Una publicación con validación débil puede formar parte de la descripción histórica del campo, pero no fundamentar la superioridad de un modelo ni la elección del protocolo de P02.

## 5. Proceso de cribado

1. Deduplicar por DOI normalizado. Si DOI falta, revisar título, año, primer autor y fuente.
2. Título/resumen: dos decisiones independientes idealmente; registrar Include / Exclude / Unclear y el motivo.
3. Texto completo: verificar variable, unidad, resolución, dataset, horizonte, método, validación y métricas.
4. Búsqueda de referencias/citas hacia atrás y adelante en revisiones clave.
5. Resolver desacuerdos conservando ambos comentarios y la regla que produjo la decisión.
6. Actualizar `literature_extraction_template.csv` y generar una tabla de registros incluidos.
7. Reportar counts exactos solo después de importar la exportación WoS y completar los motivos de exclusión.

## 6. Interpretación de resultados

Un estudio de caudal no valida directamente el pronóstico de MWh. Un modelo de potencia MW no valida energía MWh sin una transformación físicamente y metrológicamente confirmada. Un modelo de almacenamiento no es un modelo de generación. Una buena puntuación en una partición aleatoria no demuestra capacidad de forecasting futura. Estas distinciones se deben conservar en la síntesis y en el notebook.
