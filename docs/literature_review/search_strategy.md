# Estrategia de búsqueda bibliográfica — SINELEC 2026 P02

**Versión:** 1.0  
**Fecha de preparación:** 2026-12-06 (America/Lima)  
**Ámbito previsto:** Web of Science Core Collection (WoS CC), 2000–2026  
**Estado de ejecución WoS:** PREPARADA, NO EJECUTADA  
**Tipo de revisión:** revisión de alcance y síntesis crítica estructurada. No se declara una revisión PRISMA.

## 1. Pregunta y unidad de búsqueda

La búsqueda se diseña para identificar estudios de pronóstico de generación hidroeléctrica y estudios metodológicos transferibles de hidrología, operación de embalses y forecasting probabilístico. El objeto principal de P02 es **energía eléctrica diaria generada por una central, en MWh/día**. No se tratarán como equivalentes:

- energía diaria (MWh/día);
- potencia activa instantánea o media (MW);
- energía/medición de intervalos de 15 minutos;
- potencia o energía de despacho ejecutado (proxy operativo);
- caudal/afluencia (m³/s), nivel (m) o almacenamiento (m³).

La literatura se clasificará en tres niveles: **directa** (pronostica generación/producción hidroeléctrica), **transferible** (pronostica caudal, afluencia, nivel, almacenamiento o descarga relevante para la operación hidroeléctrica) y **metodológica** (validación temporal, predicción probabilística, calibración y métricas).

## 2. Matriz de bloques conceptuales

| Bloque | Función en la revisión | Términos ingleses y variantes que deben buscarse |
|---|---|---|
| B1. Problema físico/tecnológico | Producción eléctrica hidroeléctrica y conversión de energía potencial del agua | hydropower; hydro-power; hydro power; hydroelectric; hydro-electric; hydroelectric power; hydroelectricity; waterpower; hydro generation; hydroelectric generation; hydropower production; electricity generation; energy output; power output |
| B2. Sistema/equipo | Unidad física, frontera de medición y topología de generación | hydropower plant*; hydroelectric plant*; hydroelectric station*; hydropower station*; hydroelectric generating unit*; turbine-generator*; hydraulic turbine*; reservoir; dam; cascade reservoir*; run-of-river; run of river; pondage; pumped-storage hydropower; PSH; plant boundary; generator terminal; point of interconnection |
| B3. Variables objetivo y físicas | Identificar estado hidrológico, almacenamiento, conversión y generación | generation energy; daily energy; MWh; active power; MW; generation discharge; turbine discharge; water release; streamflow; river flow; runoff; inflow; reservoir inflow; outflow; discharge; water level; reservoir level; storage; useful storage; gross head; hydraulic head; precipitation; rainfall; temperature; evapotranspiration; soil moisture; snowmelt; sediment; ecological flow; spill; available capacity; installed capacity; effective capacity |
| B4. Métodos computacionales/físicos | Modelos que representan o restringen la física y la operación | hydrological model*; rainfall-runoff; water balance; reservoir simulation; physical model*; process-based; physics-informed; physics-guided; hybrid model*; coupled hydrological-energy model*; system dynamics; optimization; hydro scheduling; unit commitment; stochastic optimization; robust optimization |
| B5. Aprendizaje automático | Métodos candidatos sin privilegiar anticipadamente un ganador | machine learning; statistical learning; artificial intelligence; artificial neural network*; ANN; MLP; feedforward neural network; support vector regression; SVR; random forest*; extra trees; gradient boosting; XGBoost; LightGBM; CatBoost; quantile regression; quantile regression forest*; generalized random forest*; Gaussian process*; Bayesian model*; LSTM; GRU; RNN; CNN; temporal convolutional network*; transformer*; attention; N-BEATS; N-HiTS; DeepAR; Chronos; AutoML; AutoGluon; ensemble learning; transfer learning |
| B6. Validación | Evitar fuga temporal y medir generalización | rolling-origin; rolling origin; walk-forward; walk forward; expanding window; sliding window; time-series cross-validation; temporal cross-validation; blocked cross-validation; prequential; out-of-sample; hindcast; backtest*; forecast origin; data leakage; temporal leakage; leave-one-plant-out; leave-one-basin-out; spatial transfer; cross-basin validation |
| B7. Métricas | Exactitud puntual y calidad probabilística | MAE; mean absolute error; RMSE; root mean square error; MASE; mean absolute scaled error; MAPE; sMAPE; NSE; Nash-Sutcliffe efficiency; KGE; Kling-Gupta efficiency; R-squared; pinball loss; quantile loss; weighted quantile loss; WQL; CRPS; continuous ranked probability score; interval score; weighted interval score; coverage; prediction interval coverage probability; PICP; interval width; sharpness; calibration; reliability; quantile crossing |
| B8. Aplicación/contexto | Horizontes, decisiones y sistema eléctrico | day-ahead; day ahead; D+1; short-term; medium-term; long-term; daily; hourly; 15-minute; weekly; monthly; seasonal; hydropower scheduling; reservoir operation; reservoir behavio?r; water allocation; dispatch; unit commitment; balancing; power system operation; renewable integration; cascade coordination; energy market; electricity market; SEIN; Peru; Andean basin; tropical basin |

**Reglas de sinonimia.** No se supondrá que los acrónimos son únicos: por ejemplo, ANN, GRU, NSE, WQL y PSH deben acompañarse de términos hidroeléctricos o hidrológicos. Los nombres de algoritmos se mantendrán como sinónimos de recuperación, no como filtros de inclusión. Se buscarán expresiones con y sin guion (hydro-electric/hydroelectric; run-of-river/run of river; day-ahead/day ahead) y singular/plural. WoS aplica lematización y variantes ortográficas en Topic salvo cuando las comillas o los comodines cambian esa conducta; por eso las frases exactas se combinarán con términos no entrecomillados y comodines cuando corresponda.

## 3. Sintaxis WoS Core Collection: reglas verificadas

Se deben ejecutar las cadenas en **Advanced Search**, no en Smart Search. La etiqueta `TS=` busca Topic: título, resumen, Author Keywords y Keywords Plus. Las comillas fuerzan frase exacta. Los operadores booleanos son `AND`, `OR` y `NOT`; el operador de proximidad se expresa como `NEAR/x` (x = máximo de palabras entre términos). Se utilizan paréntesis explícitos para la precedencia.

**Corrección de truncamiento:** el guion `-` NO es el operador de truncamiento de WoS. El comodín de truncamiento general es `*` (cero o más caracteres); `?` representa exactamente un carácter y `$` cero o un carácter. El guion se conserva en términos compuestos como `run-of-river` o `day-ahead`; para excluir se usa `NOT`, no un guion aislado. Fuente oficial: [Search Rules](https://webofscience.zendesk.com/hc/en-us/articles/25350084904721-Search-Rules), [Search Operators](https://webofscience.zendesk.com/hc/en-us/articles/20016122409105-Search-Operators), [Core Collection Search Fields](https://webofscience.zendesk.com/hc/en-us/articles/26916258216209-Web-of-Science-Core-Collection-Search-Fields).

**Precaución con NEAR:** no introduzcas `AND` dentro de la misma expresión `NEAR/x`; WoS documenta esta combinación como inválida. Las cadenas siguientes colocan las expresiones de proximidad dentro de grupos OR y separan el resto mediante AND.

## 4. Consultas Advanced Search listas para copiar

### Q-A — Consulta principal del problema

Objetivo: recuperar pronóstico/predicción de generación/producción hidroeléctrica sin restringir por algoritmo, horizonte o tipo de planta.

```text
TS=((hydropower OR "hydro power" OR hydroelectric OR "hydro-electric" OR hydroelectricity OR waterpower OR "hydroelectric power" OR ("hydropower plant" OR "hydropower plants") OR ("hydroelectric plant" OR "hydroelectric plants") OR ("hydropower station" OR "hydropower stations") OR ("hydroelectric station" OR "hydroelectric stations")) AND (generat* OR production OR "energy output" OR "power output" OR "electricity production") AND (forecast* OR predict* OR nowcast* OR estimat*))
```

### Q-B — Consulta metodológica de aprendizaje automático

Objetivo: recuperar métodos estadísticos, ML, deep learning, cuantiles e híbridos aplicados a hidrología o generación hidroeléctrica. No excluir métodos tradicionales.

```text
TS=((hydropower OR hydroelectric OR "hydro power" OR streamflow OR reservoir OR hydrolog*) AND (forecast* OR predict* OR estimat*) AND ("machine learning" OR "deep learning" OR ("artificial neural network" OR "artificial neural networks") OR ANN OR MLP OR ("support vector machine" OR "support vector machines") OR SVR OR ("random forest" OR "random forests") OR "extra trees" OR ("gradient boosting" OR "gradient boosted") OR XGBoost OR LightGBM OR CatBoost OR LSTM OR GRU OR RNN OR CNN OR transformer* OR attention OR "quantile regression" OR ("quantile regression forest" OR "quantile regression forests") OR AutoML OR AutoGluon OR Chronos OR "physics informed" OR "physics-informed" OR ("hybrid model" OR "hybrid models") OR ("Gaussian process" OR "Gaussian processes") OR Bayesian OR model$))
```

### Q-C — Consulta de variables físicas, operación y contexto

Objetivo: localizar literatura de caudales/afluencias, embalses, regulación y operación; permite identificar covariables hidrológicas incluso cuando el artículo no pronostica directamente generación.

```text
TS=((hydropower OR hydroelectric OR "hydro power" OR "hydroelectric power") AND (streamflow OR "river flow" OR inflow OR "reservoir inflow" OR outflow OR discharge OR runoff OR "water level" OR "reservoir level" OR "reservoir storage" OR "useful storage" OR precipitation OR rainfall OR temperature OR "soil moisture" OR evapotranspiration OR "hydraulic head" OR "gross head" OR "turbine discharge" OR "water release" OR spill OR "run of river" OR "run-of-river" OR ("cascade reservoir" OR "cascade reservoirs") OR "reservoir operation" OR "reservoir regulation" OR "hydropower scheduling" OR "installed capacity" OR "effective capacity" OR "plant availability" OR behavio?r))
```

### Q-D — Consulta de evaluación, validación y métricas

Objetivo: recuperar validación temporal y evaluación probabilística; se mantiene el nexo hidroeléctrico/hidrológico para evitar una búsqueda genérica de métricas sin contexto.

```text
TS=((hydropower OR hydroelectric OR "hydro power" OR hydrolog*) AND (forecast* OR predict*) AND ("rolling origin" OR "walk forward" OR "walk-forward" OR "expanding window" OR "time series cross validation" OR "temporal cross validation" OR "out-of-sample" OR backtest* OR prequential OR calibrat* OR "pinball loss" OR "continuous ranked probability score" OR CRPS OR "weighted quantile loss" OR WQL OR ("prediction interval" OR "prediction intervals") OR "interval coverage" OR sharpness OR reliability OR "quantile crossing" OR "Nash-Sutcliffe" OR "Kling-Gupta"))
```

### Q-E — Refinamiento por proximidad para recuperación directa

Objetivo: disminuir coincidencias donde hydropower y forecast aparecen lejos y en contextos distintos. Es una sensibilidad, no un reemplazo de Q-A.

```text
TS=((hydropower OR hydroelectric OR "hydro power" OR "hydroelectric power") AND ((generation NEAR/3 forecast*) OR (generation NEAR/3 predict*) OR (production NEAR/3 forecast*) OR (production NEAR/3 predict*)))
```

### Q-F — Consulta restringida de comparación (sensibilidad de alcance)

Objetivo: delimitar trabajos que mencionan explícitamente generación/producción hidroeléctrica, periodicidad diaria o day-ahead y distribución probabilística. Esta consulta es intencionalmente más estricta y no sirve como búsqueda exhaustiva.

```text
TS=(("hydropower generation" OR "hydroelectric generation" OR "hydropower production" OR "hydroelectric power generation") AND (forecast* OR predict*) AND (daily OR "day ahead" OR "day-ahead") AND (probabilistic OR quantile* OR ("prediction interval" OR "prediction intervals") OR "prediction interval" OR "deep learning" OR "machine learning"))
```

## 5. Diseño de ejecución en WoS

1. Entrar desde el portal bibliotecario institucional y comprobar que la sesión muestra **Web of Science Core Collection**. No asumir que Smart Search equivale a Advanced Search.
2. Seleccionar Core Collection y registrar los índices realmente habilitados (por ejemplo, SCI-EXPANDED, ESCI, CPCI-S y/o CPCI-SSH). No escribir que se consultaron todos si la suscripción no los incluye.
3. Registrar timespan exacto **2000–2026**, fecha de búsqueda local y zona horaria; conservar todos los tipos documentales en la búsqueda inicial. El filtro de idioma se aplicará durante cribado, no antes.
4. Ejecutar Q-A a Q-D por separado; después Q-E y Q-F. Guardar cada query en Search History y exportar Full Record and Cited References en lotes manejables (CSV/Excel/Plain Text/EndNote según las opciones institucionales).
5. Exportar como mínimo: WoS Accession Number (UT), DOI, título, autores, año, fuente, volumen, número, páginas/article number, abstract, Author Keywords, Keywords Plus, document type, affiliations, cited references y times cited.
6. Deduplicar primero por DOI normalizado; después por título normalizado + año + primer autor cuando DOI falte. Mantener las decisiones y el identificador de origen.
7. Cribar título/resumen; recuperar texto completo; clasificar evidencia como directa, transferible o metodológica. Registrar motivos de exclusión a texto completo.
8. Ejecutar búsqueda de referencias/citas hacia atrás y hacia adelante en las revisiones directamente pertinentes (Barzola-Monteses et al.; Pesantez-Valdiviezo & Veintimilla-Reyes). Incorporar nuevos candidatos por snowballing, registrando la fuente.
9. Repetir Q-A/Q-B/Q-C/Q-D antes de cerrar la revisión si el cribado muestra sinónimos ausentes (por ejemplo, plant output, hydropower production, hydroelectric yield, discharge-to-power conversion).

No aplicar filtro `NOT` para eliminar ANN, optimization, reservoir operation, scheduling, deterministic, simulation o statistical models: estas familias son necesarias para baselines y contexto.

## 6. Comparación lógica: consulta amplia frente a restringida

| Dimensión | Q-A amplia | Q-F restringida | Riesgo de restringir |
|---|---|---|---|
| Objetivo | Generación/producción hidroeléctrica pronosticada por cualquier método | Generación/producción diaria o day-ahead y métodos probabilísticos/ML | Pierde modelos deterministas, estadísticos, de optimización y estudios sin la etiqueta exacta daily/day-ahead |
| Variables | No exige un predictor particular | No exige variables, pero la descripción puede concentrarse en trabajos de ML | Puede excluir estudios que usan caudal o niveles sin indexar probabilistic/ML |
| Métodos | Incluye ARIMA, regresiones, modelos físicos, redes y modelos híbridos si están indexados con forecast | Exige ML/deep learning/quantile/interval/probabilistic | Sesgo de método y publicación |
| Aplicabilidad | Alta sensibilidad, mayor carga de cribado | Mayor precisión temática inicial | La ausencia de resultados en Q-F no demuestra ausencia de literatura |

No se atribuyen números de artículos a estas consultas. Su diferencia es lógica y deberá medirse con el conteo real de WoS.

## 7. Estado de ejecución e historial

A la fecha de preparación no existe una sesión autenticada de WoS CC disponible para esta ejecución. Q-A–Q-F están **preparadas, no ejecutadas**. El archivo `search_history.csv` conserva esta distinción; los campos de resultados WoS permanecen vacíos, no en cero. La literatura de fuentes públicas se guarda aparte y no se presenta como exportación WoS.

El diagrama de selección no se dibuja hasta contar con los números reales de registros identificados, duplicados, cribados, textos completos evaluados y motivos de exclusión. El trabajo actual no es una revisión sistemática PRISMA.

## 8. Fuentes metodológicas de la sintaxis

- Clarivate. [Web of Science Core Collection Search Fields](https://webofscience.zendesk.com/hc/en-us/articles/26916258216209-Web-of-Science-Core-Collection-Search-Fields).
- Clarivate. [Search Operators](https://webofscience.zendesk.com/hc/en-us/articles/20016122409105-Search-Operators).
- Clarivate. [Search Rules](https://webofscience.zendesk.com/hc/en-us/articles/25350084904721-Search-Rules).
- Clarivate. [Core Collection Advanced Search Field Tags](https://webofscience.zendesk.com/hc/en-us/articles/26916347018257-Web-of-Science-Core-Collection-Advanced-Search-Field-Tags).
