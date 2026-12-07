# Síntesis crítica de la literatura recuperada

**Corte:** 2026-12-06.  
**Fuente de registros:** páginas editoriales y metadatos DOI accesibles públicamente; no es una exportación de WoS.  
**WoS CC:** pendiente de ejecución institucional.  
**Alcance:** síntesis inicial de registros públicos, no revisión sistemática completa.

## 1. Hallazgo central

El pronóstico de generación hidroeléctrica no es un problema nuevo. Ya existen revisiones de series temporales para sistemas hidroeléctricos, modelos de corto plazo para plantas de pasada con variables hidrometeorológicas, modelos de producción mensual para múltiples centrales y, de forma especialmente importante, un estudio de 2026 que declara pronóstico diario de generación en cascadas de embalses con restricciones físicas y relaciones espaciotemporales.

Por ello, una afirmación como “no existen estudios de pronóstico diario de generación hidroeléctrica” sería incorrecta. La contribución defendible de P02 debe delimitarse en otra parte: reproducibilidad de la construcción del target MWh/día, trazabilidad de los medidores y su frontera física, disponibilidad real de la información en el instante de pronóstico, separación entre regímenes de regulación y evaluación probabilística multi-horizonte bajo backtesting temporal.

## 2. Comparación de estudios seleccionados

| Estudio | Tarea y sistema | Datos/variables | Método y evaluación | Resultado reportado | Lectura para P02 |
|---|---|---|---|---|---|
| Barzola-Monteses et al. (2025) | Revisión de forecasting de series temporales para sistemas de generación hidroeléctrica | Estudios de distintas geografías y resoluciones; variables objetivo/regresoras revisadas | Estadística, regresión/ML, deep learning, soft computing e híbridos; revisión PRISMA declarada por sus autores | El texto público reporta 611 registros iniciales, 73 estudios en el alcance final de forecasting de series temporales; ANN/híbridos son frecuentes | Revisión de referencia; sus 73 artículos y bibliografía son una fuente central para snowballing. No volver a declarar como vacío el forecasting hidroeléctrico en general |
| Pesantez-Valdiviezo & Veintimilla-Reyes (2026) | Revisión de IA/ML para generación y operación hidroeléctrica (2014–2024) | Literatura con registros históricos y variables operativas/hidrometeorológicas | Revisión y reevaluación temática de 51 candidatos; 13 estudios en corpus analítico principal | En abstract: ANN 53.8%, híbridos 61.5%, registros históricos 84.6%; holdout frecuente y rolling-origin/walk-forward poco reportados | Evidencia reciente de brecha de robustez temporal y datos operativos; confirmar método completo y referencias desde texto íntegro |
| Peng et al. (2025) | Predicción de corto plazo en plantas hidroeléctricas de pasada | Generación, reanálisis hidrometeorológico, streamflow y temperatura del suelo | DAC-BiGRU; comparadores LSTM, CNN-LSTM, CNN-GRU y SVM | RMSE reportado 8.8% inferior a comparadores; streamflow y temperatura del suelo mejoran resultados reportados | Evidencia directa para plantas run-of-river y variables hidrometeorológicas. El reanálisis retrospectivo no equivale a NWP disponible en tiempo real |
| Du et al. (2026) | Producción mensual en 116 plantas de seis regiones de China | Salida previa, afluencia, precipitación y temperatura con diferentes rezagos; capacidad y regulación | Bi-LSTM-MHSA-EKFC; SHAP; partición 80/20 descrita públicamente | NSE mediano 0.83 en región suroeste; mayor capacidad/regulación asociada con mayor predictibilidad | Justifica heterogeneidad por regulación/capacidad. La escala mensual y la validación reportada no demuestran desempeño diario ni transferencia al SEIN |
| “An interpretable physics-informed AI model…” (2026) | Generación diaria en cascadas del río Jinxi, Fujian, China | Generación, descarga de generación y outflow; relaciones espaciotemporales de cascada | STGCN-GRU-KR-P; pérdidas físicas por límite de potencia y rampas; SHAP/SAHP reportado | Para un día: correlación >0.93 y NSE >0.85; RMSE/MAE menores que baselines, magnitudes exactas NR en el resumen accesible | Contraejemplo directo a la novedad “daily hydro generation”. Refuerza física, cascadas y variables hidráulicas. Debe recuperarse el texto completo y la autoría en WoS |
| “Water level forecasting…” (2026) | Pronóstico de nivel en centrales hidroeléctricas | Tres datasets reales de capacidades de almacenamiento distintas | Time-series Dense Encoder y optimización NSGA-III; comparación con ML | Mejora de hasta 44.16% frente a baseline implementado según abstract | Es transferencia de nivel/estado, no generación MWh. Data availability restringida; no importar su target como sustituto del target P02 |
| Papacharalampous et al. (2019) | Postprocesamiento probabilístico hidrológico a gran escala | 34 años de precipitación, temperatura, evapotranspiración y streamflow en 511 cuencas de EE. UU. | Quantile regression, generalized random forests/QRF, gradient boosting, boosting lineal y redes neuronales cuantílicas; GR4J como predictor hidrológico | Benchmark de cuantiles y bandas de predicción con scores probabilísticos propios | Fundamenta baselines cuantílicos/QRF/boosting y postprocesamiento. Transferible metodológicamente; no es evidencia directa de energía de planta |
| Troin et al. (2021) | Revisión de ensembles de pronóstico de streamflow | Más de 700 estudios revisados; modelización hidrológica, observaciones y forcings meteorológicos | Clasifica pronósticos estadísticos, climatológicos y ensembles basados en NWP; discute asimilación/postprocesamiento | Revisión de cuatro décadas de métodos, ventajas y limitaciones | Fundamenta el tratamiento de incertidumbre de caudal y la separación entre meteorología retrospectiva y NWP |
| Gneiting et al. (2023) | Diagnóstico y evaluación de pronósticos cuantílicos | Cuantiles y bandas de predicción en múltiples aplicaciones | Pinball/consistent scoring, calibración incondicional/condicional y reliability diagrams | Distingue coverage simple de calibración condicional | Base principal para evaluación probabilística de P02; coverage no basta |
| Gneiting & Raftery (2007) | Teoría de proper scoring rules | Distribuciones predictivas y observaciones | CRPS, scores logarítmicos, scores de cuantiles e intervalos | Formaliza propriety de scores y evaluación probabilística honesta | Usar CRPS si se dispone de distribución/ensemble; no calcularlo a partir de un conjunto incompleto de cuantiles sin justificar reconstrucción |
| Gneiting, Balabdaoui & Raftery (2007) | Calibración y sharpness de pronósticos probabilísticos | Densidades/CDF predictivas | Diagnóstico de calibración y concentración de distribuciones | Propone maximizar sharpness sujeto a calibration | Reportar conjuntamente cobertura y anchura de intervalos |
| Tashman (2000) | Diseño de tests out-of-sample | Series temporales y horizontes de forecasting | Fixed vs rolling origin, actualización de estimadores, ventanas y múltiples períodos de test | Recomendaciones para diseño y reproducibilidad de evaluación fuera de muestra | Fundamenta expansión temporal; un holdout final único no es suficiente para sostener robustez |
| Hyndman & Koehler (2006) | Medidas de precisión de pronósticos | Series en diferentes escalas | Compara métricas de error; propone MASE | Señala degeneración de varias métricas usuales en situaciones comunes | MAE/RMSE en MWh son interpretables; MASE complementa comparación entre centrales si se congela el denominador de entrenamiento |
| Diebold & Mariano (1995) | Comparación de exactitud predictiva | Diferenciales de pérdida entre pronósticos competidores | Prueba DM con pérdidas no cuadráticas/asimétricas y dependencia serial bajo condiciones | Método de inferencia para comparación de precisión | Opcional tras acumular orígenes suficientes; no reemplaza comparación pareada por origen ni debe forzarse con una sola ventana |

Los títulos con metadatos incompletos mantienen NR en la matriz. No se han inferido autores, países, unidades ni proveedores no disponibles en el registro público resumido. Los metadatos detallados y límites de verificación están en `selected_studies.csv` y `public_source_register.csv`.

## 3. Qué está suficientemente estudiado

1. Se han estudiado métodos estadísticos, redes neuronales, ML y enfoques híbridos para generación hidroeléctrica; el campo no está vacío.
2. Se han usado afluencia/caudal, precipitación, temperatura, nivel y otros datos hidrometeorológicos como entradas.
3. La regulación/capacidad cambia la predictibilidad: hay evidencia multi-planta de diferencias entre sistemas grandes/regulados y pequeños/de pasada.
4. Existen estudios de generación diaria en cascadas y estudios de corto plazo en plantas de pasada.
5. Se dispone de una base metodológica madura para forecasting probabilístico hidrológico, calibración, cuantiles, scoring rules y validación temporal.

## 4. Aspectos que siguen abiertos para el caso P02

Estos son **vacíos de integración y evidencia para el sistema/dataset de P02**, no una afirmación de ausencia universal de publicaciones:

- Contrato metrológico de cada target: ¿MWh diario observado directamente o energía integrada desde potencia media? ¿Qué punto, unidad, frontera y auxiliares incluye?
- Relación trazable punto COES–unidad–central–empresa con vigencia histórica, no solo nombres parecidos.
- `observed_at` vs `available_at`: cuándo ocurrió el fenómeno y cuándo estuvo realmente publicado para cada origen de pronóstico.
- Inclusión de covariables hidrológicas con relación cuenca–estación–central defendible y cobertura temporal.
- Evaluación diaria probabilística en horizontes predefinidos y múltiples orígenes expansivos con el mismo conjunto de fechas/entidades para todos los modelos.
- Evaluación por tipo de regulación (pasada, pondage, embalse estacional, multi-anual) sin extrapolar una clase a partir del nombre o tamaño.
- Trazabilidad y reproducibilidad del dataset y de las decisiones de QC.

## 5. Variables justificadas y variables en cuarentena

### Variables candidatas para P02

| Variable | Razón física/empírica | Condición de admisión |
|---|---|---|
| Generación histórica diaria MWh | Persistencia, estacionalidad y dependencia temporal | Medida en frontera estable, unidad MWh, timestamp del intervalo y publicación trazables |
| Caudal/afluencia m³/s | Disponibilidad hídrica; sensible especialmente en plantas de pasada y embalses | Estación/cauce/cuenca vinculados con evidencia; estadístico, unidad y `available_at` |
| Nivel/almacenamiento útil | Estado de almacenamiento y regulación | Serie de embalse con referencia, unidad, vigencia y publicación |
| Descarga/outflow/turbine flow | Relación entre operación hidráulica y energía | Frontera/medición verificada; no confundir con caudal natural |
| Precipitación y temperatura | Forzantes hidrometeorológicos y memoria de cuenca | Estación/celda/cuenca vinculada y fecha de publicación; evaluar rezagos y disponibilidad |
| Régimen de regulación | Modifica la relación entre caudal e inyección/generación | Clasificación respaldada por ficha técnica y operación, con vintage/validez |
| Capacidad efectiva y salto bruto | Límites aproximados de conversión y características de planta | Metadatos oficiales o técnicos versionados; no tratarlos como variables instantáneas |

### Variables que no se justifican todavía

- ERA5/PISCO o reanálisis como **conocido-futuro**: son retrospectivos; pueden utilizarse como predictor histórico o análisis de sensibilidad, no como pronóstico que habría estado disponible en el origen.
- NWP: solo cuando se conserve issue time/vintage, `available_at` y `valid_time` correspondientes al origen y objetivo.
- Despacho programado, indisponibilidad planificada y descarga programada: requieren snapshot de publicación anterior al origen. El valor observado ex post es leakage.
- `Meditotal`, H1–H96, CDispatch H1–H48 o `PotenciaActiva`: no inferir por el nombre si es MW/MWh, intervalo medio/instantáneo, generación neta/bruta o frontera; COES API/schema y la fila concreta necesitan confirmación.
- Capacidad instalada como denominador de nMAE/nRMSE: MW no es un denominador directamente compatible con errores diarios MWh sin definición y justificación específicas.

## 6. Métodos recomendados por escalón

1. **Baselines obligatorios:** persistence del último target disponible; seasonal-naive semanal estrictamente disponible en el origen; climatología/mediana histórica de calendario como referencia adicional si hay años suficientes.
2. **Estadística/ML tabular:** Ridge o Elastic Net; Extra Trees/Random Forest; HistGradientBoosting con pérdida cuantílica. Permiten auditar si la complejidad produce valor incremental.
3. **Motor probabilístico:** conservar la integración AutoGluon existente. Usar un predictor compatible con target, covariables pasadas y known covariates con vintages; no cambiar de engine por preferencia.
4. **Física/híbridos:** primero codificar restricciones comprobables (no negatividad, capacidad efectiva vigente, balances hidráulicos si están disponibles, rampas si se definen con operación). Un PINN/STGCN o cascada no es transferible sin topología y estados observables.
5. **Transfer learning/Chronos/transformers:** opción comparativa, no requisito. No pueden compensar 1) un target sin semántica, 2) puntos sin central, ni 3) series de corta longitud.
6. **Modelos de caudal:** sirven como predictor aguas arriba o fuente de ensembles; un pronóstico de caudal no es el pronóstico de energía.

## 7. Métricas recomendadas

**Primarias**
- MAE en MWh/día, reportado por horizonte y por cohorte; escala física interpretable.
- RMSE en MWh/día como métrica secundaria sensible a errores grandes.
- Pinball loss en cada cuantíl predefinido y agregación WQL definida exactamente en el protocolo/configuración; se reportará por horizonte.
- Cobertura empírica de intervalos 50%, 80% y 90%, junto con anchura media (MWh/día).

**Complementarias**
- CRPS si el modelo proporciona una distribución predictiva completa o ensemble compatible; justificar método de reconstrucción si parte de cuantiles.
- Calibration/reliability plots por cuantíl y por régimen; quantile-crossing rate.
- MASE como métrica escalada si el denominador se calcula únicamente con entrenamiento y está definido para cada serie/horizonte.
- NSE/KGE son útiles en hidrología/caudal, pero no reemplazan automáticamente MAE/RMSE en energía MWh.
- MAPE/sMAPE no deben ser primarias si existen ceros o valores cercanos a cero.
- nMAE/nRMSE se mantienen NR/HOLD hasta justificar un denominador dimensionalmente compatible.

## 8. Protocolo experimental que se deriva de la literatura

- **Objetivo:** generación energética diaria MWh, día local `[D 00:00, D+1 00:00)` en America/Lima.
- **Construcción:** 96 intervalos de potencia media MW verificada × 0.25 h = MWh/día; solo con cobertura íntegra y frontera de planta validada. Día incompleto = target NaN/HOLD; no se prorratea ni rellena cero.
- **Orígenes:** expanding-window rolling-origin; el origen avanza cronológicamente. Para cada origen y cada horizonte D+1, D+3, D+7 y D+14 (D+14 opcional según soporte) se predice el lead exacto. Cada etiqueta histórica y feature debe cumplir `available_at <= origin_time`; para covariables pasadas también `event_time <= origin_time`.
- **Comparabilidad:** todos los modelos comparados en los mismos pares entidad–origen–fecha objetivo. El test no se usa para selección de modelos ni ajuste de hiperparámetros. Hiperparámetros por validación temporal interna.
- **Horizontes:** predictor/experimento independiente por horizonte o mecanismo multi-horizon que entregue el cuantil correspondiente; la métrica D+h se calcula en el lead h, no como promedio de los pasos 1…h. El mismo origen debe servir a todos los horizontes comparables.
- **Ablación:** A = historia de generación + calendario; B = A + variables hidrológicas/hidrometeorológicas disponibles en origen; C = B + regulación/operación validada. Comparar solo la intersección común de muestras y reportar pérdidas de cobertura por disponibilidad.
- **Estratificación:** separar plantas de pasada, regulación intradiaria/pondage y embalse según evidencia; no hacer una categoría por central sin soporte. Reportar resultados agregados y por régimen solo si el n lo permite.
- **QC:** antes de cada ajuste: integridad, calendario, duplicados, unidades, fronteras, disponibilidad, faltantes, valores físicos, metadata-vintage, leakage. No imputar targets ni ocultar huecos.
- **Incertidumbre:** cuantiles 0.05, 0.10, 0.25, 0.50, 0.75, 0.90 y 0.95; comprobar monotonicidad y calibración.
- **Transparencia:** publicar manifiestos, hashes, configuración, versiones, orígenes, filas excluidas por disponibilidad, modelos, cuantiles y limitaciones.

## 9. Límites de la síntesis

La matriz pública aún es un conjunto inicial, no una muestra exhaustiva ni un censo de WoS. Algunas fuentes se revisaron mediante título/abstract/editorial metadata; los campos no visibles se etiquetaron NR. No se verificó pertenencia de cada DOI a WoS Core Collection, no hay accession numbers, y los conteos bibliográficos de los artículos revisados no se reutilizan como conteos de esta revisión. La búsqueda y el cribado institucional en WoS, la recuperación de textos completos y el snowballing son pasos necesarios antes de cerrar el artículo científico.

## 10. Referencias bibliográficas de la matriz pública

1. Barzola-Monteses, J., Gómez-Romero, J., Espinoza-Andaluz, M., & Fajardo, W. (2025). Time series forecasting techniques applied to hydroelectric generation systems. *International Journal of Electrical Power & Energy Systems, 164*, 110424. https://doi.org/10.1016/j.ijepes.2024.110424
2. Du, P., Ming, B., Hussain, F., Fang, W., Yan, Z., Yang, X., Huang, Q., & Liu, P. (2026). An explainable deep learning approach for hydropower production forecasting: Evidence from 116 plants in China. *Energy, 355*, 141237. https://doi.org/10.1016/j.energy.2026.141237
3. Diebold, F. X., & Mariano, R. S. (1995). Comparing predictive accuracy. *Journal of Business & Economic Statistics, 13*(3), 253–263. https://doi.org/10.1080/07350015.1995.10524599
4. Gneiting, T., & Raftery, A. E. (2007). Strictly proper scoring rules, prediction, and estimation. *Journal of the American Statistical Association, 102*(477), 359–378. https://doi.org/10.1198/016214506000001437
5. Gneiting, T., Balabdaoui, F., & Raftery, A. E. (2007). Probabilistic forecasts, calibration and sharpness. *Journal of the Royal Statistical Society: Series B, 69*(2), 243–268. https://doi.org/10.1111/j.1467-9868.2007.00587.x
6. Gneiting, T., Wolffram, D., Resin, J., Kraus, K., Bracher, J., Dimitriadis, T., Hagenmeyer, V., Jordan, A. I., Lerch, S., Phipps, K., & Schienle, M. (2023). Model diagnostics and forecast evaluation for quantiles. *Annual Review of Statistics and Its Application, 10*, 597–621. https://doi.org/10.1146/annurev-statistics-032921-020240
7. Hyndman, R. J., & Koehler, A. B. (2006). Another look at measures of forecast accuracy. *International Journal of Forecasting, 22*(4), 679–688. https://doi.org/10.1016/j.ijforecast.2006.03.001
8. Papacharalampous, G., Tyralis, H., Langousis, A., Jayawardena, A. W., Sivakumar, B., Mamassis, N., Montanari, A., & Koutsoyiannis, D. (2019). Probabilistic hydrological post-processing at scale: Why and how to apply machine-learning quantile regression algorithms. *Water, 11*(10), 2126. https://doi.org/10.3390/w11102126
9. Peng, W., Jiang, Z., Yao, H., Zhang, L., & Yu, J. (2025). Short-term hydropower generation prediction model for run-of-river hydropower plants considering hydrometeorological factors. *Renewable Energy, 254*, 123790. https://doi.org/10.1016/j.renene.2025.123790
10. Pesantez-Valdiviezo, J. C., & Veintimilla-Reyes, J. (2026). Hydropower generation forecasting with Artificial Intelligence and Machine Learning: A systematic review of modeling approaches, input variables, and validation practices. *Energy Reports, 16*, 109789. https://doi.org/10.1016/j.egyr.2026.109789
11. Tashman, L. J. (2000). Out-of-sample tests of forecasting accuracy: An analysis and review. *International Journal of Forecasting, 16*(4), 437–450. https://doi.org/10.1016/S0169-2070(00)00065-0
12. Troin, M., Arsenault, R., Wood, A. W., Brissette, F., & Martel, J.-L. (2021). Generating ensemble streamflow forecasts: A review of methods and approaches over the past 40 years. *Water Resources Research, 57*(7), e2020WR028392. https://doi.org/10.1029/2020WR028392
