# Selección de variables físicas para el pronóstico hidroeléctrico diario

**Objetivo:** `generation_energy_mwh`, en MWh/día.  
**Resolución:** diaria, `America/Lima`.  
**Grano:** exactamente el grano de identidad que apruebe Gold (unidad o central); no mezclar ni agregar ambos niveles sin una regla documentada.  
**Estado de entrenamiento:** HOLD mientras sigan cerradas las puertas de identidad, unidad, frontera de medida, disponibilidad y autorización científica.

## 1. Decisión de diseño

El primer modelo debe aprender de la historia del propio objetivo y de un conjunto pequeño de variables físicas independientes. No debe recibir columnas que vuelvan a codificar matemáticamente lo que ya está en la serie objetivo o en otra feature.

El baseline activo usa la historia endógena de `generation_energy_mwh` de AutoGluon más una representación cíclica mínima del calendario. No se crean `gen_mwh_lag_1/2/3/7` como covariables externas: son transformaciones de la misma historia del target que el predictor de series temporales ya recibe. **Los datasets RAW indicados más abajo ya fueron adquiridos por GitHub Actions**; la siguiente etapa es restaurarlos, construir Silver y validar sus relaciones y vintages. Los metadatos estáticos de las fichas COES 2026 tampoco se retrotraen a años anteriores sin prueba de disponibilidad y validez.

## Estado real de adquisición — corte 11 de diciembre de 2026

La adquisición no está pendiente para todas las fuentes. Los artefactos originales y sus manifiestos están inventariados en [`docs/ACQUIRED_DATASETS_AND_ARTIFACTS_2026-12-11.md`](ACQUIRED_DATASETS_AND_ARTIFACTS_2026-12-11.md). La distinción correcta es entre RAW adquirido, Silver normalizado, crosswalk validado y Gold aprobado.

| Producto | Lo que ya se descargó | Lo que todavía no representa |
|---|---|---|
| PISCOp v3.0 | NetCDF de precipitación, 16,436 días (1981–2025), mm | No es una tabla diaria por central: requiere agregación espacial por AOI/cuenca y contrato de disponibilidad histórica. |
| PISCO-ARNOVIC v1.1 | NetCDF de caudal simulado y GeoPackages de red hidrográfica; 16,436 días y 11,913 COMID, m³/s | Es caudal modelado, no aforo. Se conserva como sensibilidad retrospectiva y requiere COMID–cuenca–central. |
| ANA IDEP estaciones | 2,266 candidatas: 586 hidrométricas, 736 pluviométricas y 944 climáticas | Es inventario; no contiene las observaciones históricas diarias de esas estaciones. |
| ANA Pfafstetter | 462 features y 231 códigos hidrográficos únicos | Es geometría de referencia; no es un vínculo aprobado de cuenca a central. |
| SENAMHI WFS | 5,343 features de inventario en nueve capas | No son datos diarios de precipitación/temperatura; el manifiesto declara que no se adquirieron observaciones históricas. |
| COES SICOES | 5,100 perfiles diarios de 170 puntos durante noviembre de 2026; los 96 slots aparecen en cada perfil | 659 totales diarios publicados están vacíos; el total rotulado MWh, el estadístico de los slots, la frontera de medida y la identidad del punto continúan sin verificar. |
| COES fichas técnicas | 77 fichas de central, 156 fichas/unidades y 44 propiedades de central | Son snapshots técnicos, no series temporales con validez histórica demostrada. |

**Por tanto, sí existe información hidrológica y meteorológica descargada y automatizada.** Lo que falta para el modelo es transformar PISCOp/ARNOVIC en Silver por cuenca, obtener series observadas de estaciones —no solamente sus catálogos— y cerrar los crosswalks. No se debe volver a ejecutar una descarga exitosa solo porque su producto aún no esté en Gold.

El plan del 10 de diciembre ya contiene 77 centrales, 462 requisitos de series y 170 candidatos SICOES. Su resultado tenía cero enlaces institucionales validados y cero AOI Pfafstetter cargados porque el workflow central no restauró el artefacto ANA adquirido en el workflow paralelo. Esa restauración se corrigió en `.github/workflows/p02-central-acquisition-plan.yml`; el resultado de la nueva ejecución debe confirmar `ana_pfafstetter_basin_aoi_rows > 0`. Los crosswalks siguen sin promocionarse automáticamente.

## 2. Baseline tabular frente a AutoGluon TimeSeries

No se deben aplicar las mismas reglas de rezagos a ambos estimadores:

- **AutoGluon TimeSeries:** el target se entrega como serie temporal; los rezagos explícitos no se vuelven a añadir como covariables. Su baseline no requiere features exógenas todavía.
- **Benchmark tabular directo:** el estimador recibe una fila supervisada por origen y horizonte; aquí sí necesita historia explícita. El conjunto mínimo actual es `lag_1d`, `lag_7d` y `rolling_mean_7d`, más los cuatro términos cíclicos semanal/anual.
- Se eliminan `lag_14d`, `lag_28d`, `rolling_mean_14d` y `rolling_mean_28d`: las ventanas más largas se anidan y solapan con la ventana de siete días, sin justificación de valor incremental preespecificada. También se elimina el par mensual porque el ciclo anual ya está representado por día del año.
- `persistence_lag_1` y `seasonal_naive_lag_7` se conservan únicamente como pronósticos de referencia; no forman parte de la matriz de entrada del ExtraTrees.
- `source_series_id` es un identificador/grupo y, al codificarse, funciona como efecto fijo de la cohorte conocida, no como variable física. La partición cronológica evalúa las mismas series en fechas futuras; no demuestra generalización a unidades no vistas. Para esa pregunta hace falta un experimento leave-one-entity-out o retirar el identificador.

## 2. Shortlist física priorizada

| Prioridad | Variable física | Rol | Unidad orientativa | Criterio para incorporarla |
|---|---|---|---|---|
| 1 | Caudal de aporte / afluencia natural | Past-only | m³/s | Medición observada, punto hidráulico identificado, unidad, publicación y enlace cuenca–central/unidad documentados. Preferir caudal observado a caudal simulado. |
| 1 | Volumen útil almacenado **o** nivel de embalse | Past-only | m³ **o** m | Elegir un estado primario. Preferir volumen útil cuando la fuente lo entregue directamente; usar nivel como alternativa si no existe volumen validado o si la curva cota–volumen está documentada. |
| 1 | Caudal turbinado | Past-only | m³/s | Medición de unidad o punto de toma, con punto y unidad identificados. Usar únicamente valores ya observados y publicados en el origen; nunca el caudal realizado del día pronosticado. |
| 1 | Indisponibilidad / salida forzada | Past-only | Indicador | Estado operativo con unidad, equipo, inicio, fin y disponibilidad de publicación. La indisponibilidad planificada es known-future solo si el programa ya estaba publicado en el origen. |
| 1 | Capacidad disponible | Past-only o known-future | MW | Distinguir capacidad disponible observada de capacidad programada. Debe pertenecer al mismo grano físico que el target y estar disponible en el origen. |
| 2 | Precipitación de cuenca | Past-only | mm | Elegir una fuente principal por cuenca y vintage. Preferir pluviómetro con enlace hidrológico defendible para uso operacional; productos gridded quedan como sensibilidad hasta probar su disponibilidad histórica. |
| 2 | Caudal de descarga, liberación y vertimiento | Past-only | m³/s | Mantenerlos como señales distintas solo si son mediciones de puntos distintos. No añadir una suma calculada de las mismas componentes. |
| 2 | Temperatura máxima y mínima **o** temperatura media nativa | Past-only | °C | Aceptar el par Tmax/Tmin si ambos son mediciones nativas; no añadir además una media calculada a partir de ese par. No usar temperatura como sustituto de hidrología. |
| 2 | Potencia efectiva de la unidad | Static versioned | MW | Preferir la capacidad efectiva para el grano unidad. La capacidad central no se replica en unidades sin una relación de asignación validada. Exigir vintage, disponibilidad y validez histórica. |
| 2 | Salto bruto/neto | Static versioned | m | Conservar solo una definición primaria por unidad. Preferir salto neto si está documentado y versionado; no incorporar simultáneamente bruto y neto como si fueran independientes. |
| 3 | Tipo de turbina / configuración | Static categorical | Categoría / conteo | Una representación compacta y trazable. Si se usan conteos por tipo, reconciliar total y ceros; el total no se añade otra vez si es la suma de los conteos. |
| 3 | Área y morfometría de cuenca | Static basin | km² y parámetros del terreno | Solo después de cerrar AOI y crosswalk. Elegir pocos descriptores no equivalentes; no cargar simultáneamente todos los resúmenes derivados del mismo DEM sin justificación. |
| 3 | NWP de precipitación/temperatura | Known-future vintage | mm / °C | Solo con `issue_time`, `available_at`, `valid_time`, miembro y producto; issue y disponibilidad no posteriores al origen y valid_time igual al día pronosticado. |

**Ninguna exógena observada se activa automáticamente por haber descargado su catálogo o archivo RAW.** PISCOp ya está adquirido como producto gridded y PISCO-ARNOVIC como caudal simulado; ambos pueden alimentar análisis retrospectivos una vez materializados en Silver y enlazados por cuenca. Las series observadas ANA/SENAMHI y las series temporales operativas COES de caudal/volumen/indisponibilidad no están completas en los artefactos actuales.

## 3. Variables COES de fichas: decisión concreta

El artefacto del 10 de diciembre contiene 77 fichas de central y un diccionario de 44 atributos. La disponibilidad siguiente es cobertura de la instantánea, no disponibilidad histórica en cada forecast origin:

- **Potencia efectiva (`p46`):** 77/77, unidad declarada MW. Primera candidata de capacidad estática; validar grano, frontera, fecha de publicación y periodo de validez.
- **Potencia garantizada (`p1483`):** 77/77, MW. Definición alternativa a p46; comparar en ablación separada, no apilar por defecto.
- **Rendimiento (`p932`):** 77/77, unidad declarada MW/(m³/s). No es una eficiencia adimensional. Mantener en HOLD hasta verificar la fórmula y su dependencia con p46 y p1972; en el subconjunto común se observa una relación cercana entre el cociente p46/p1972 y p932, pero no es exacta en todos los registros.
- **Caudal turbinado a potencia efectiva (`p1972`):** 9/77, m³/s. Es un parámetro técnico de punto de diseño/operación declarado en la ficha, no una serie diaria; candidato de subpoblación tras revisión de punto y semántica.
- **Volúmenes máximo y mínimo diarios/horarios (`p2270/p2271`):** 12/77 cada uno, hm³. Son límites operativos estáticos, no mediciones diarias de almacenamiento. Solo calcular un rango útil cuando se demuestre que ambos corresponden al mismo reservorio y régimen.
- **Caudal de descarga diario/horario (`p1507`):** contenido en seis fichas; la columna mezcla valores y referencias documentales, por lo que necesita extracción y validación antes de tratarse como numérica.
- **Tipo de central (`p1488`):** 59/77; candidata categórica tras normalizar las categorías y resolver los valores mixtos.
- **Fecha de inicio de operación comercial (`p1977`):** 50/77; candidata para antigüedad del activo después de validar fechas.
- **Esquema hidráulico (`p1492`):** siete referencias documentales; extraer el contenido técnico, no usar la URL como predictor.
- **Potencia mínima (`p941`) y servicios auxiliares (`p330`):** adquiridos en la ficha; separar restricciones operativas y consumo propio, y resolver la frontera neta/bruta antes de utilizarlos.

La cobertura de fichas de unidad no debe agregarse automáticamente a la central. El catálogo de adquisición contiene 156 unidades; la relación de cada unidad con la etiqueta debe conservar el identificador COES y su evidencia.
## 4. Redundancias que se excluyen

| Familia | No incluir simultáneamente | Razón |
|---|---|---|
| Historia del target | Lags explícitos del target como covariables externas | Reduplican la historia endógena que recibe AutoGluon. |
| Capacidad | Instalada + efectiva + garantizada como tres predictores equivalentes | Son definiciones alternativas/relacionadas de capacidad; elegir la que corresponda al grano y al target. Capacidad disponible operativa puede añadirse aparte si es una medición temporal independiente. |
| Salto | Bruto y neto como columnas intercambiables | El salto neto depende de pérdidas y condiciones hidráulicas; definir uno para la ficha estática y no duplicar ambos por defecto. |
| Embalse | Nivel + volumen como dos medidas del mismo estado sin curva cota–volumen | La relación es específica del embalse. Elegir el volumen útil directo o el nivel como alternativa; ambos solo con evidencia de información incremental. |
| Turbinas | Total de unidades + suma de unidades por tipo | El total se deriva de los conteos por tipo cuando la clasificación es exhaustiva. Elegir una única representación reconciliada. |
| Temperatura | Tmax + Tmin + Tmedia calculada de esos extremos | Tmedia sería una transformación determinista adicional; conservar Tmax/Tmin o una media nativa, no ambas representaciones. |
| Precipitación | ANA/SENAMHI/PISCO/ERA5/IMERG como columnas duplicadas del mismo soporte espacial | Son productos diferentes, con sesgos y vintages diferentes. Elegir una fuente principal por basin-AOI y dejar las demás para sensibilidad/ablación. |
| Calendario | Mes Fourier + día del año Fourier; fin de semana + ciclo semanal | Codifican la misma estacionalidad/semana. El baseline conserva solo seno/coseno semanal y anual. |
| Magnitudes derivadas del target | Factor de planta, factor de capacidad, energía específica o generación normalizada usando el target | Contienen el propio target en numerador o denominador y pueden filtrar la etiqueta. |
| Conversión hidráulico-eléctrica calculada | Eficiencia, rendimiento o potencia teórica calculados con caudal × salto y el mismo target | Son razones/identidades físicas derivadas. En el primer modelo se prefieren mediciones independientes; los indicadores calculados quedan para análisis de ingeniería, no como predictores del mismo target. |
| Balance de embalse | Caudal neto o liberación total calculados con afluencia, turbinado y vertimiento ya incluidos | No añadir sumas/diferencias de componentes que ya están como predictores. |

Estas exclusiones son algebraicas o de definición física; **no son afirmaciones de correlación estadística observada**. No se ha calculado correlación entre todas las features porque no hay un panel Gold aprobado. Cuando exista, la redundancia empírica se evaluará solo dentro de los folds de entrenamiento, mediante ablación por familia y sin consultar el holdout.

## 5. Calendario mínimo y baseline

El baseline diario conserva cuatro covariables conocidas determinísticas:

- `calendar__day_of_week_sin`
- `calendar__day_of_week_cos`
- `calendar__day_of_year_sin`
- `calendar__day_of_year_cos`

Se excluyen la pareja mensual y `calendar__is_weekend` porque duplican la representación anual/semanal seleccionada. La hora/minuto del día no aporta a una serie diaria.

## 6. Puertas antes de activar una feature

Cada feature necesita: entidad y grano compatibles con el target; unidad física; punto espacial/hidráulico; granularidad y zona horaria; fuente y checksum; `observed_at/event_time`; `available_at`; crosswalk versionado; regla de agregación espacial documentada; tratamiento de revisiones y periodos faltantes; licencia/reuso; y una decisión de uso como past-only, static versioned o known-future vintage.

**Secuencia del experimento:** (1) baseline autoregresivo; (2) añadir una familia hidrológica primaria; (3) añadir precipitación de una fuente; (4) añadir operación; (5) añadir static versioned; (6) probar NWP solo cuando las vintages históricas sean completas. Medir ablación sobre los mismos orígenes y horizontes; no seleccionar variables por correlación calculada sobre todo el dataset.
