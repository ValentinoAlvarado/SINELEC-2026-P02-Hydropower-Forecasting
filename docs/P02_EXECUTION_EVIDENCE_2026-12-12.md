# P02 — evidencia de ejecución y diagnóstico
**Fecha:** 12 de diciembre de 2026  
**Rama:** `feature/coes-meter-export-ingestion-gate`  
**Commit local de la ejecución:** `78b82e663e6448b8eeaaf475acb075fe1ac7859c`

## 1. Resultado ejecutivo

La ejecución local de `scripts/run_p02_local_data_pipeline.py --chunk-days 64` terminó con:

| Indicador | Resultado |
|---|---:|
| Etapas totales | 17 |
| Exitosas | 12 |
| Fallidas | 0 |
| Con advertencias | 2 |
| Omitidas explícitamente | 3 |
| Requisitos de observación | 15 |
| Crosswalks validados | 0 |
| Autorización Gold | false |
| Autorización de entrenamiento | false |

Estado final: `PROCESSING_COMPLETED_WITH_WARNINGS`. Esto significa que la preparación disponible terminó sin fallos de etapa; no significa que todas las fuentes científicas requeridas estén adquiridas ni que Gold esté habilitado.

La ejecución central de GitHub Actions `48983396301`, sobre el mismo commit, terminó con `PROCESSING_COMPLETED_EXTERNAL_DATA_REQUIRED`, 12 etapas exitosas, 0 fallidas, 0 advertencias y 5 etapas omitidas. Publicó:
- Silver y diagnósticos: artifact `16621247831`, 1,170,960,104 bytes.
- Plan central: artifact `16621049228`, 196,510,729 bytes.

La ejecución remota no incluía los cinco XLSX privados/locales de hidrología COES; por ello su resumen reporta cero filas COES. La ejecución local sí los procesó. No son resultados contradictorios: tienen distinto alcance de fuentes.

## 2. Materialización hidrometeorológica

### PISCOp v3 — precipitación

- 16,436 días, desde 1981-01-01 hasta 2025-12-31.
- 231 AOI de cuencas ANA.
- 3,796,716 filas cuenca-día.
- 45 particiones anuales Parquet.
- Estado del builder: `BUILT`.
- Distribución de calidad:
  - `HOLD_TIME_AXIS_FALLBACK_AND_INFERRED_LICENSE`: 3,763,844.
  - `HOLD_LOW_SPATIAL_COVERAGE`: 32,872.
- Gold y entrenamiento permanecen desautorizados.

La salida local usó receta `70bd45104d92`; la salida remota usó receta `b25859d4db46`. Ambas reportaron los mismos recuentos de filas y calidad, pero no deben declararse idénticas por receta: durante la restauración local se preservaron manifiestos PISCOp existentes que tenían SHA-256 distintos a los miembros del artefacto nuevo. El NetCDF PISCOp local sí coincidió byte por byte con el artefacto restaurado (`83b661911d140bfb709690a8cf13f961efb13cc9ded141790e4313884d64f268`). No se sobrescribieron esos manifiestos locales.

### PISCO-ARNOVIC v1.1 — caudal simulado

- 16,436 días × 11,913 COMID.
- 195,802,068 filas; 45 particiones anuales.
- La ejecución local reutilizó una salida existente con receta `2ef474ea765c`.
- La ejecución remota construyó una salida nueva (`BUILT`) con receta `a721eb285e65`, también con 195,802,068 filas.
- 13,993 valores negativos; 0 valores faltantes/no finitos.
- El producto está identificado como caudal hidrológico modelado, no caudal observado.

Los originales NetCDF y GeoPackage locales coincidieron byte por byte con los artefactos nuevos. Los manifiestos locales, en cambio, tuvieron hashes distintos y se preservaron; por eso las recetas local/remota tampoco deben tratarse como la misma versión reproducible hasta conciliar sus manifiestos.

### Topología PISCO-ARNOVIC

La auditoría local reportó:
- 11,913 nodos y 11,645 aristas.
- DAG = true; 0 componentes cíclicos.
- 268 componentes débiles y 268 outlets.
- Cada componente tiene un outlet; `topology_status=PASS`.
- 268 nodos sin `nextdown` se interpretan en el resumen junto con 268 outlets; se conserva el detalle del GeoPackage y del audit antes de cualquier correspondencia con centrales COES.

## 3. Exportaciones locales de hidrología COES

Se verificaron cinco XLSX originales, cinco hojas CSV y sus hashes. Los originales no se modificaron ni se subieron a Git.

| Conjunto | Filas candidatas originales | Filas long generadas | Puntos | Unidad |
|---|---:|---:|---:|---|
| Caudal | 3,246 | 169,576 | 46 | m³/s |
| Volumen | 3,256 | 216,572 | 62 | Hm³ |

Cobertura observada en ambos candidatos: 2018-01-01 a 2026-10-31. Se detectaron ocho empresas y seis cuencas presentes en los metadatos fuente; estos atributos siguen siendo metadatos del reporte, no un crosswalk validado a unidades generadoras.

Integridad numérica:
- Caudal: 169,576 valores tipados como numéricos en Excel; 0 vacíos, 0 no numéricos, 0 ambiguos.
- Volumen: 216,572 valores tipados como numéricos en Excel; 0 vacíos, 0 no numéricos, 0 ambiguos.
- Los sidecars registran tipo y coordenada de la celda; los valores numéricos no se deducen únicamente por separadores decimales.

Conciliación:
- Caudal: 21,180 filas duplicadas por clave fecha/punto; 0 duplicados con valor textual diferente según el detector actual.
- Volumen: 16,560 filas duplicadas por clave fecha/punto; 0 duplicados con valor textual diferente según el detector actual.
- Ambos datasets quedaron en `BUILT_WITH_DUPLICATE_RECONCILIATION_HOLD`. Las filas no se eliminaron ni consolidaron.
- Los CSV long se publicaron como nuevas versiones con hash y se preservaron los candidatos previos.

La siguiente mejora añade un CSV por variable que identifica cada clave duplicada y su linaje por archivo/hoja/fila/columna. No se deduplicará automáticamente hasta revisar ese informe.

## 4. SICOES — disponibilidad y semántica del target

La auditoría utilizó 5,100 perfiles para 170 puntos de medición durante 2026-11-01 a 2026-11-30.

| Estado del total diario fuente | Filas |
|---|---:|
| Positivo | 3,879 |
| Ausente | 659 |
| Cero | 507 |
| Negativo | 55 |

Hechos relevantes:
- Los 659 totales ausentes coinciden con perfiles que sí tienen 96 valores de intervalo numéricos y suma de intervalos positiva.
- Hay un total diario cero con intervalos no nulos.
- Los 55 totales negativos están en una cohorte candidata BESS; no se asumen hidroeléctricos.
- No hay filas duplicadas por serie/fecha en ese snapshot.
- Los 659 ausentes permanecen ausentes; no se reconstruyen con los 96 intervalos.
- La unidad/estadística de cada slot de intervalo y la unidad/boundary del total diario no están verificadas.
- La multiplicación por 0.25 h y cualquier reconstrucción de MWh siguen prohibidas.

## 5. Catálogos y adquisición de observaciones

- ANA: 2,266 registros de inventario de estaciones.
- SENAMHI: 5,343 registros de inventario de estaciones.
- Candidatos interiores por punto-en-polígono: 2,250 ANA y 5,321 SENAMHI.
- Cola conjunta: 7,609 solicitudes; 0 listas para descarga.
- Crosswalks validados estación-cuenca, cuenca-central y central-planta: 0.
- Exportaciones de observaciones ANA: 0.
- Exportaciones de observaciones SENAMHI: 0.
- ERA5-Land: no se adquirió ni materializó.

La contención espacial solo genera candidatos. No certifica estación activa, cuenca contribuyente, disponibilidad histórica, variable, unidad o relación con una central.

## 6. Restauración: conflicto de manifiestos

El restaurador local encontró que los NetCDF/GeoPackage principales ya estaban presentes e idénticos a los artefactos nuevos. En PISCOp y PISCO-ARNOVIC, los manifiestos de adquisición existentes tenían hashes distintos a los manifiestos nuevos; el restaurador preservó los archivos locales y omitió los miembros conflictivos del ZIP. No hizo reemplazos respaldados.

Esto explica por qué algunas recetas locales y remotas tienen firmas diferentes pese a coincidir los conteos y las calidades agregadas. No se debe afirmar equivalencia byte por byte entre salidas Silver hasta comparar los manifiestos de cada receta.

## 7. Decisiones operativas

1. No repetir el pipeline completo: PISCOp y PISCO-ARNOVIC ya se materializaron localmente y en Actions.
2. Ejecutar únicamente el importador COES cuando se necesite regenerar los CSV de conciliación; la nueva versión generará el audit de duplicados sin volver a descargar los NetCDF.
3. Inspeccionar las diferencias entre los manifiestos locales y los del artefacto antes de reemplazar cualquiera.
4. Obtener exportaciones autorizadas de observaciones ANA/SENAMHI y resolver identidades de punto/central/cuenca.
5. Mantener Gold y entrenamiento en HOLD hasta validar target diario, unidad, frontera de medición, disponibilidad temporal, crosswalk y derechos de uso.

**Conclusión:** la infraestructura de adquisición y Silver está operativa y probada con los datos disponibles. El bloqueo ya no es la materialización PISCO; está en reconciliación de duplicados COES y en los datos/relaciones metrológicas e hidrológicas aún no validados.
