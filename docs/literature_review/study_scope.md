# Alcance científico y protocolo derivado de la literatura

## 1. Identidad del estudio

**Título:** Pronóstico probabilístico de generación hidroeléctrica en centrales seleccionadas del SEIN, condicionado por variables hidrológicas y régimen de regulación.

**Objetivo primario:** estimar la distribución predictiva de generación energética diaria, en MWh/día, para una cohorte de centrales con identidad, target y covariables auditados.

**Unidad experimental:** una entidad de generación con frontera de medición constante. No combinar medidores de distintas unidades/centrales para construir un target de planta sin una regla de agregación documentada.

**Calendario:** America/Lima. El día D es [D 00:00, D+1 00:00). Timestamp canónico `interval_start`; origen de pronóstico `interval_start - 1 ns`.

**Horizontes preespecificados:** D+1, D+3, D+7. D+14 queda opcional y solo se evalúa cuando la longitud/cobertura de las series soporta la misma ventana común y los mismos orígenes. Cada resultado D+h se evalúa en el lead h exacto, no en el promedio de los primeros h días.

## 2. Alcance positivo y negativo

Incluye centrales hidroeléctricas de pasada y con almacenamiento solo cuando se verifique su identidad, régimen y ventana operativa. La clasificación candidata es run-of-river, pondage/regulación intradiaria, short-term reservoir, seasonal reservoir y multiannual reservoir; la clase necesita evidencia técnica/operativa, no una inferencia por nombre o capacidad.

No incluye como target de generación MWh: caudal, nivel, almacenamiento, potencia no definida, capacidad instalada, despacho programado o CDispatch executed-dispatch proxy. Estos pueden ser covariables o experimentos separados.

## 3. Contrato físico del target

### Ruta A — energía observada directamente

Usar el dato diario solo si la fuente confirma que es energía activa generada, unidad MWh, frontera del medidor, periodo diario, reglas de revisión y timestamp de publicación/available_at.

### Ruta B — integración de potencia de intervalos

Admitir únicamente potencia activa media del intervalo en MW, de duración fija, con medidor/punto y frontera verificados. Para intervalos de 15 minutos:

`MWh_D = Σ_{i=1}^{96} P^{avg}_{i,MW} × 0.25 h`

Requisitos: exactamente 96 intervalos válidos y únicos, sin huecos, sin solapamiento, alineados al calendario local y asociados a una frontera constante. Si falta un intervalo o dato no válido, target diario = NaN y el QC decide HOLD. El cero es válido únicamente con 96 ceros medidos. No interpolar, rellenar, prorratear ni convertir `dispatch_mean_mw` a generación.

## 4. Diseño temporal de evaluación

- Expanding-window rolling-origin: se entrena con toda la historia elegible hasta el origen y se avanza el origen de manera cronológica.
- Etiquetas históricas: `target_available_at <= origin_time`, además de `target_time < target_time_to_be_forecast`.
- Covariables pasadas: `event_time <= origin_time` y `available_at <= origin_time`; aplicar máximo de antigüedad por fuente.
- Covariables futuras conocidas: solo si se conserva issue time/vintage, `available_at <= origin_time` y `valid_time = target_time`.
- Reanalysis (ERA5/PISCO) no equivale a pronóstico NWP disponible en el origen. Se puede usar como predictor retrospectivo con disponibilidad real registrada o en análisis de sensibilidad; no como covariable futura.
- Preprocesamiento, imputación (si en futuro se autoriza para features), selección y escalamiento se ajustan solo con entrenamiento. El target no se imputa.
- Para cada horizonte se conserva un conjunto de orígenes común entre modelos. Se guarda el par `entity_id, forecast_origin, target_time, horizon_days`.
- Se reporta cobertura de muestra por central y horizonte; el análisis principal compara escenarios en su intersección común, con una tabla adicional de muestra ampliada por escenario.

**Brecha de implementación observada en el runner AutoGluon diario:** la versión inspeccionada reserva una única ventana terminal y un forecast origin común por horizonte. Esto permite una comparación de origen común, pero **no equivale todavía a un backtest expanding-window con múltiples orígenes**. Para declarar el experimento científico C completo, el entrenador debe iterar sobre una secuencia de orígenes temporales predefinidos, ajustar dentro de cada fold, filtrar etiquetas/features por `available_at <= origin_time`, persistir predicciones OOS por origen y calcular métricas agregadas por lead. La corrección de D+h a lead exacto elimina el error de puntuar los pasos 1…h como si fueran D+h; no resuelve por sí sola la necesidad de múltiples orígenes.

## 5. Escenarios de información

| Escenario | Variables | Interpretación |
|---|---|---|
| A — historia/calendario | Lags y rolling históricos de generación que estaban publicados antes del origen; calendario determinista | Baseline predictivo |
| B — hidrología/hidrometeorología | A + caudal/afluencia/nivel/almacenamiento observados y precipitación/temperatura disponibles antes del origen | Valor incremental de condiciones físicas observadas |
| C — regulación/operación | B + régimen, capacidad efectiva, salto bruto, disponibilidad/despacho/descargas solo si su metadata/vintage estaba disponible | Valor incremental de información operativa y heterogeneidad |

Los escenarios B/C no se entrenan si la fuente no cumple crosswalk, unidad, disponibilidad y QC. La comparación de valor incremental no se interpreta como efecto causal.

## 6. Modelos y baselines

1. **Persistence:** último target válido disponible al origen, respetando publicación de etiqueta.
2. **Seasonal-naive semanal:** valor de mismo día de semana del ciclo anterior que sea estrictamente observable en el origen. Para D+14 no se permite tomar D+7 si todavía es futuro respecto al origen; usar el valor semanal más reciente disponible (que puede coincidir con la persistencia para el mismo día de semana).
3. **Ridge:** baseline lineal con regularización, escalamiento ajustado dentro del fold.
4. **Extra Trees:** modelo de árboles aleatorizados, útil para interacciones no lineales sin afirmar causalidad.
5. **HistGradientBoosting cuantílico:** cuantiles independientes o estrategia multicuantílica con control explícito de cruces.
6. **AutoGluon existente:** conservar y comparar la configuración compatible con el target diario y covariables disponibles. El estudio de 15 minutos/MW permanece separado.

Un modelo complejo no gana por diseño. Todos se comparan sobre exactamente la misma lista de orígenes y targets. No elegir hiperparámetros con el test externo.

## 7. Métricas

**Primarias:** MAE (MWh/día), pinball loss por cuantíl y WQL según definición fijada de antemano.

**Secundarias:** RMSE (MWh/día), cobertura de intervalos 50/80/90%, anchura de intervalos, calibración condicional/reliability, quantile-crossing rate, CRPS solo si se dispone de una distribución o ensemble válido, MASE con denominador calculado solo desde el segmento de entrenamiento.

No usar MAPE/sMAPE como métricas primarias ante ceros o valores cercanos a cero. No calcular nMAE/nRMSE sin denominador dimensional y operativamente justificado. NSE/KGE se reservan principalmente a objetivos hidrológicos como caudal; no sustituyen métricas de energía.

## 8. Análisis por régimen y robustez

- Reportar métrica por central, por horizonte y agregada (macro-promedio por central además de micro-promedio por observación).
- Informar cuántas centrales/fechas integran cada grupo; con pocas centrales, describir en vez de inferir.
- Probar sensibilidad de definición de régimen, faltantes, cambios de medidor y temporadas húmeda/seca solo con criterios preregistrados.
- Evaluar generalización espacial leave-one-plant-out o leave-one-basin-out únicamente si hay suficientes centrales/cuencas independientes.
- La prueba Diebold-Mariano es opcional para diferencias de pérdida pareada, con manejo de solapamiento/serialidad y suficiente cantidad de orígenes; no usar con una sola ventana.

## 9. Criterios de salida

- **A — software:** tests, CLI, QC, manifests, control de leakage, notebook y modelos ejecutables.
- **B — datos:** fuentes oficiales descargadas, archivos originales íntegros/hash, unidad/semántica/fecha/available_at, crosswalk y cohorte aprobados.
- **C — experimento:** entrenamiento y rolling-origin en datos reales, folds y predicciones OOS guardados, métricas reproducibles y limitaciones.
- Si A pasa y B no, reportar HOLD; no producir métricas empíricas. Si B pasa y C no, reportar dataset listo y experimento no ejecutado. Solo C permite discutir desempeño.

## 10. Condición actual de P02

La cohorte `configs/plants.yaml` debe permanecer vacía mientras no existan medidor–unidad–central reconciliado, semántica de medición confirmada, fecha efectiva/available_at, cobertura y licencia. Los snapshots COES auditados que presentan fechas centinela/campos de identificación vacíos no son un panel temporal de generación medido. Las mediciones CDispatch y el proxy de despacho se conservan como fuentes/experimentos separados, no se transforman en MWh.

La revisión bibliográfica no modifica estas compuertas. La literatura ayuda a definir el diseño; no puede sustituir los metadatos ni validar la cohorte.
