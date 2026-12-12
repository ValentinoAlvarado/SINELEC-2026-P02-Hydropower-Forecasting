# COES — conciliación de potencia activa y panel candidato por unidad

**Fecha de auditoría:** 2026-12-09  
**Estado:** `UNIT_GRAIN_MWH_CANDIDATES_BUILT_GOLD_HOLD`  
**Alcance:** cinco particiones wide COES 2018–2026, selección de Potencia Activa (MW), fichas técnicas de central/unidad y reconocimiento de la tabla diaria de Medidores de Generación.

## Dictamen

La integración `0.25 × suma(P_i)` ya no se trata como una suposición arbitraria. Queda respaldada como **derivación candidata** por la configuración del parámetro del portal y por una conciliación empírica contra el campo visible `Total Energía Activa (MWh)` en el reconocimiento del portal. El proyecto permite generar energía diaria candidata para días con 96 intervalos válidos.

La promoción a Gold permanece bloqueada por una cuestión distinta y específica: los cinco CSV wide no conservan `Ptomedicodi` en sus columnas, y PR-20 distingue varias fronteras de medición posibles. Las fichas técnicas permiten asociar una parte de las series a unidades COES, pero no indican qué punto de medición y qué frontera produjo cada serie wide. La fecha histórica `available_at` tampoco está demostrada.

## Evidencia de datos y procesamiento

La ejecución local registrada en Notebook 01 informó:

| Control | Resultado |
|---|---:|
| Particiones RAW COES | 5 |
| Filas temporales consolidadas | 309 696 |
| Series/columnas candidatas | 230 |
| Mapeos Bronze→Silver de columna | 893/893 exactos |
| Timestamps duplicados | 0 |
| Errores de cadencia | 0 |
| Días serie-fecha en QC | 578 143 |
| Días con candidato MWh calculado en la ejecución anterior | 521 109 |
| Días retenidos en HOLD | 57 034 |

La conciliación Bronze→Silver valida la trazabilidad de archivo/posición/encabezado para las 893 columnas y sus 230 series candidatas. No convierte el encabezado en un código de medidor físico.

El screening registró 230 series con al menos un día completo; 135 presentan días incompletos o celdas inválidas; 2 series contienen negativos en revisión; 228 tienen rachas de cero que requieren inspección. Los ceros se conservan y no se interpretan automáticamente como indisponibilidad. Los negativos se mantienen en HOLD y no se integran al candidato diario.

Los resultados arriba citados proceden del manifiesto y las salidas locales registrados por Notebook 01/02; los CSV RAW voluminosos permanecen en el entorno local e ignorados por Git.

## Evidencia de magnitud y conversión

El reconocimiento de la tabla principal del portal COES, documentado en `COES_DAILY_ENERGY_PORTAL_RECONNAISSANCE_2026-12-07.md`, registró:

- Parámetro seleccionado en la interfaz: `Potencia Activa (MW)`.
- Columnas intradiarias de 15 minutos y campo visible `Total Energía Activa (MWh)`.
- 118 filas hidroeléctricas con 96/96 valores numéricos.
- 20 totales iguales a cero; se mantienen como cero y no se reinterpretan.
- Diferencia absoluta entre el total MWh visible y `0.25 × suma(96 valores MW)`: mediana 0.00025 MWh, máxima 0.0035 MWh y 3 filas con diferencia mayor que 0.002 MWh.

La concordancia fuerte y sistemática respalda que, para la selección `Potencia Activa (MW)`, la integral discreta de potencia media sobre 15 minutos reproduce el total diario MWh mostrado, dentro del redondeo observado. La forma dimensional es:

`MWh = MW × 0.25 h × 96 intervalos`.

Esta evidencia es suficiente para emitir un **candidato derivado**, no una certificación metrológica por cada punto de medición ni una autorización de uso operativo. El reconocimiento no conservó el CSV original ni un manifiesto de filtros de esa inspección, y no demuestra por sí solo la frontera física de las filas.

## Qué aportan realmente las 154 fichas técnicas

La ejecución local de la extracción de fichas CSV reportó 154 archivos, 77 entidades centrales y 175 unidades de generación. El puente unidad-serie aplica:

1. Regla de identidad documental única para la serie.
2. Mapeo explícito de sufijo de serie a alias de unidad en configuración.
3. Identificador COES de central contra ficha de central.
4. Alias/unidad dentro del catálogo de la central correspondiente.
5. Relación de equipo `Equicodi`/`Equipadre` en `ListaEquipo`.
6. Ficha de unidad 32, metadata de unidad y coincidencia de archivo/hash de la fuente RAW.

El resultado de Notebook 02 fue:

| Resultado del puente | Series |
|---|---:|
| Asociadas a ficha de unidad candidata | 21 |
| Unidades COES únicas | 21 |
| Centrales COES únicas | 6 |
| Sin regla documental única | 208 |
| BESS separado/excluido | 1 |
| Total | 230 |

Los 21 enlaces son más sólidos que una coincidencia de nombre: se verifican los códigos COES y el padre técnico, y se conserva la trazabilidad RAW. Son asociaciones exactas serie→ficha de unidad, pero **no** una identificación de `Ptomedicodi` ni de frontera del medidor. Por eso el nuevo builder crea un panel candidato por unidad COES sin asignar un `canonical_unit_id` ni promover esos registros a Gold.

## Frontera de medición: lo que dice PR-20

Osinergmin Resolución N.° 173-2024-OS/CD, PR-20, Anexo 1, sección 6.10.1, reconoce para instalaciones de generación puntos de medida distintos:
- bornes del generador;
- servicios auxiliares (SSAA);
- punto de conexión al SEIN.

También contempla registros de energía activa entregada/recibida y períodos configurables de integración de 15 minutos. Esto explica por qué no es válido sumar, netear ni tratar como equivalentes todos los puntos de una central. El identificador de ficha de unidad y el identificador `Ptomedicodi` son namespaces distintos; el mapping debe conservar ambos y demostrar a qué punto y frontera pertenece el dato.

Referencia primaria: https://cdn.www.gob.pe/uploads/document/file/7092541/6098155-resolucion-173-2024-os-cd.pdf

## Artefactos incorporados

| Artefacto | Función |
|---|---|
| `configs/coes_interval_semantics.corroborated.yaml` | Contrato versionado de evidencia empírica y límites del candidato. |
| `scripts/build_coes_daily_energy_candidates.py` | Integra 96 intervalos a MWh solo bajo manifiesto corroborado/aprobado; en otro caso, HOLD. |
| `scripts/build_coes_unit_target_candidates.py` | Une por `source_series_id` los candidatos diarios con las 21 asociaciones serie–unidad y valida hashes/cardinalidad. |
| `data/processed/coes_unit_target_candidates_2018_2026/coes_unit_daily_energy_candidates.csv` | Salida local ignorada por Git, una fila por unidad-ficha candidata y fecha. |
| `notebooks/01_raw_bronze_silver.ipynb` | Ejecuta la derivación candidata desde Silver existente. |
| `notebooks/02_silver_gold.ipynb` | Construye el panel candidato por unidad y muestra sus compuertas pendientes. |

El builder por unidad rechaza series duplicadas que apunten a la misma unidad: antes de agregarlas se debe resolver si son medidores duplicados, puntos de frontera distintos o contribuciones no solapadas. No se suma por conveniencia.

## Estado final de admisión

| Capa | Estado |
|---|---|
| Integridad temporal/columnas de las cinco particiones | PASS estructural; 0 timestamps duplicados y 0 errores de cadencia en la ejecución registrada |
| Parámetro activo MW | Corroborado por configuración de adquisición y reconocimiento del selector |
| Potencia media 15 min → energía MWh | Corroboración empírica contra 118 totales diarios |
| Asociaciones serie→ficha unidad | 21 candidatos exactos en 6 centrales |
| Series restantes | 208 HOLD + 1 BESS excluido |
| `Ptomedicodi` para las cinco columnas wide | No disponible en el esquema de esas columnas |
| Frontera física por punto | No resuelta |
| `available_at` histórico y vintages de publicación | No establecido |
| Gold oficial diario | HOLD; no sustituir por el panel candidato |
| Entrenamiento AutoGluon | HOLD |

**Conclusión:** se resuelven el fundamento de la conversión física como candidato y 21 asociaciones de series con unidades COES. No se afirma que las 21 sean target oficial neto a bornes del generador: falta su punto y frontera de medida, la disponibilidad histórica y el mapping del resto de la población. Gold y entrenamiento permanecen bloqueados hasta superar esas compuertas.
