# Delimitación de brechas de investigación

## 1. Conclusión negativa importante

No es defendible afirmar que el pronóstico de generación hidroeléctrica diaria no exista. La literatura pública localizada incluye, como mínimo, un trabajo de 2026 cuyo objetivo es generación diaria en sistemas de cascada con restricciones físicas y dependencias espaciotemporales. También se identificaron modelos de corto plazo para plantas de pasada, modelos mensuales de producción multi-planta y revisiones de forecasting de series temporales para generación hidroeléctrica.

El vacío no puede derivarse de “Q-F devuelve pocos resultados” ni de que una base de datos no indexe una publicación. La presencia/ausencia global de estudios debe contrastarse con Q-A–Q-D, snowballing y WoS Core Collection.

## 2. Brecha defendible (condicionada a la revisión WoS completa)

P02 puede estudiar la **construcción, trazabilidad y evaluación de pronósticos probabilísticos de energía hidroeléctrica diaria en un contexto operativo con disponibilidad temporal auditable y regímenes de regulación heterogéneos**, aplicado a una cohorte verificable del SEIN.

La contribución no será “nuevo algoritmo de deep learning” ni “primer pronóstico diario hidroeléctrico”. Debe sustentarse en cuatro dimensiones verificables:

1. **Target metrológico:** demostrar que cada observación corresponde a energía MWh/día o a potencia activa media MW integrada sobre intervalos completos, con frontera estable y sin confundir despacho, potencia y energía.
2. **Información as-of:** reconstruir qué datos estaban realmente publicados en cada origen, separando `event_time/observed_at`, `available_at`, `forecast_origin` y `target_time`.
3. **Heterogeneidad hidráulica y operativa:** evaluar si el vínculo hidrología–generación difiere entre plantas de pasada, regulación intradiaria y embalses, siempre que la clasificación y metadata sean verificables.
4. **Predicción probabilística y validación temporal:** estimar cuantiles diarios en D+1/D+3/D+7 y D+14 si los datos lo permiten, con expanding-window rolling-origin y lead-time exacto, comparando baselines en los mismos orígenes y fechas.

La brecha local respecto del SEIN permanece como **hipótesis bibliográfica** hasta ejecutar WoS y completar la búsqueda de citas, no como hecho demostrado.

## 3. Pregunta de investigación propuesta

¿En qué medida la incorporación de información hidrológica e hidrometeorológica disponible en tiempo real histórico, junto con metadatos de regulación verificados, mejora la precisión y calibración de los pronósticos probabilísticos de energía hidroeléctrica diaria de centrales seleccionadas del SEIN frente a modelos basados únicamente en la historia de generación y el calendario, cuando todos los métodos se evalúan con los mismos orígenes de pronóstico mediante validación walk-forward expansiva?

## 4. Objetivo general

Desarrollar y evaluar un pipeline reproducible de pronóstico probabilístico de energía hidroeléctrica diaria (MWh/día) para una cohorte verificable de centrales seleccionadas del SEIN, integrando observaciones hidrológicas e hidrometeorológicas y metadatos de regulación con control explícito de disponibilidad temporal y evaluación walk-forward expansiva.

## 5. Objetivos específicos

1. Establecer un inventario de centrales, unidades, medidores y estaciones hidrológicas/meteorológicas, con identificación por claves oficiales, evidencia, vigencia, unidad y procedencia.
2. Definir y validar la semántica del target diario, incluyendo frontera de medición, estadístico de potencia si se integra desde 15 minutos, cobertura completa y momento de publicación.
3. Construir el panel canónico diario, preservando calendario, faltantes, fuentes originales, hashes y timestamps de disponibilidad.
4. Clasificar el régimen de regulación con documentación técnica/operativa y generar covariables conocidas solo desde la fecha en que estuvieron disponibles.
5. Comparar persistence, seasonal-naive, Ridge, Extra Trees, HistGradientBoosting cuantílico y AutoGluon en horizontes predefinidos, usando exactamente los mismos folds/orígenes y muestras.
6. Evaluar exactitud puntual, pérdida cuantílica, calibración, cobertura, anchura de intervalos y estabilidad por régimen/horizonte.
7. Medir el valor incremental de covariables hidrológicas y regulación frente al escenario histórico-calendario, separando mejora predictiva de explicación causal.

## 6. Hipótesis contrastables

Solo se deben preregistrar si existe un tamaño de muestra y cantidad de orígenes suficiente:

- **H1 (incremento hidrológico):** el escenario con covariables hidrológicas disponibles en el origen reduce el pinball loss/WQL respecto del escenario histórico-calendario sobre la misma intersección entidad–origen–target.
- **H2 (heterogeneidad):** la ganancia predictiva de covariables hidrológicas difiere por régimen de regulación. No se presupone qué clase mejora más; se estima la interacción/regla por clase con incertidumbre.
- **H3 (calibración):** el modelo probabilístico seleccionado produce intervalos con cobertura empírica más próxima a la nominal y anchura competitiva frente a baselines probabilísticos.

No se formula una hipótesis de superioridad de AutoGluon ni de una arquitectura neural concreta. No se formularán hipótesis causales solo a partir de importancia SHAP o correlación.

## 7. Fronteras de transferencia

| Evidencia de origen | Qué es transferible | Qué no se puede transferir directamente |
|---|---|---|
| Run-of-river con streamflow/reanálisis | Hipótesis de dependencia caudal–generación, features de memoria hidrológica | Desempeño numérico, horizonte, calibración y papel del reanálisis |
| Cascadas diarias con STGCN-GRU y pérdidas físicas | Importancia de topología, rampas y límites de potencia cuando existe topología/dato | Arquitectura completa sin red de cascada, descargas y límites verificados |
| Producción mensual multi-planta | Estratificación por capacidad/regulación y rezagos largos | Horizonte mensual y sensibilidad de 3–6 meses como lags operativos diarios |
| Forecast de nivel/caudal | Covariables y ensembles hidrológicos aguas arriba | Tratar nivel/caudal como energía ni convertirlos directamente a MWh |
| QRF/boosting cuantílico hidrológico | Métodos de cuantiles y scoring probabilístico | Métricas NSE/KGE de caudal como métrica primaria de MWh |

## 8. Condiciones que pueden cancelar o reducir la contribución

- Si no existe target medido con unidad, frontera, tiempo efectivo y `available_at` verificables, el estudio no pasa de auditoría de datos.
- Si solo se conserva CDispatch ejecutado, el experimento es un proxy de despacho MW; no se etiqueta como generación MWh.
- Si no hay series de caudal o meteorología vinculadas por red de cuenca y fecha disponible, no se afirma “condicionado por hidrología”; se limita a escenario histórico/calendario.
- Si la cohorte no incluye más de un régimen verificado, no se realiza comparación entre regímenes.
- Si existe una sola ventana final, no se declara robustez walk-forward multi-origen.
