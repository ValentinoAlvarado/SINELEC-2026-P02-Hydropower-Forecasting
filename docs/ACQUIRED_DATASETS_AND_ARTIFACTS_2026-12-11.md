# P02 — inventario de datasets ya adquiridos y su estado de integración

**Corte:** 11 de diciembre de 2026  
**Rama:** `feature/coes-meter-export-ingestion-gate`  
**Regla operativa:** reutilizar los artefactos RAW ya adquiridos. No volver a descargar una fuente cuando el artefacto íntegro existe; trabajar desde él y registrar checksum, versión y manifest.

## 1. No confundir adquisición con elegibilidad para Gold

El proyecto ya automatizó y ejecutó descargas reales. Los siguientes estados son diferentes:

1. **Acquired / RAW:** el original del proveedor y su manifest/checksum se descargaron y guardaron como artefacto de GitHub Actions.
2. **Bronze / inventory:** se validó formato, integridad o estructura; un catálogo geoespacial no equivale a una serie de observaciones.
3. **Silver:** la fuente se normalizó a registros con identidad, unidad, soporte espacial y tiempo.
4. **Crosswalk validated:** el registro quedó vinculado a una cuenca, punto hidráulico, unidad o central con evidencia versionada.
5. **Gold / training:** el dato supera unidad, target, frontera, tiempo de publicación, integridad, derechos y causalidad.

Por tanto, `panel_eligible=false` no significa que el archivo no se haya adquirido. Significa que todavía no puede entrar en el panel de entrenamiento como esa clase de variable.

## 2. Artefactos reales ya presentes en GitHub Actions

| Dataset / artefacto | Run | Artifact ID | Tamaño | Evidencia y contenido |
|---|---:|---:|---:|---|
| ANA Pfafstetter IDEP | 48423494447 | 16343901949 | 202.1 MB | 462 features en dos capas; 231 códigos hidrográficos únicos; GeoJSON originales, catálogo candidato y AOI GeoJSON. |
| PISCOp v3.0 | 48423494447 | 16343399337 | 1.57 GB | NetCDF original de precipitación; unidad declarada mm; 16,436 pasos diarios; periodo declarado 1981–2025. |
| PISCO-ARNOVIC v1.1 | 48423494447 | 16342702670 | 904.7 MB | NetCDF de caudal modelado y GeoPackages de ríos/cuencas; 16,436 pasos temporales; 11,913 COMID; unidad declarada m³/s. |
| SENAMHI WFS station inventory | 48423494447 | 16343359614 | 11.2 MB | 5,343 features geoespaciales de inventario distribuidos en capas WFS; catálogo CSV y capabilities XML. |
| COES central acquisition plan (baseline) | 48542732801 | 16404408795 | 19.2 MB | Originales y extracción de fichas técnicas; inventario COES, perfiles SICOES, catálogos ANA/SENAMHI y plan por central. |
| COES central acquisition plan (Pfafstetter restored; reusable inventory) | 48724413658 | 16491824054 | 82.8 MB | 77 fichas de central; 156 fichas/unidades; 5,100 perfiles SICOES; 2,266 candidatas ANA; 5,343 SENAMHI; 231 AOI Pfafstetter cargadas; 462 requisitos y 170 candidatos. |
| COES central acquisition plan (reuse-only rebuild) | 48724712277 | 16492008926 | 82.0 MB | Mismas 77 centrales/462 requisitos/170 candidatos; 231 AOI Pfafstetter; catálogos ANA/SENAMHI y SICOES restaurados sin re-descarga. |

Ejecuciones: [adquisición hidrometeorológica paralela del 9 de diciembre](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48423494447) · [adquisición hidrometeorológica renovada del 11 de diciembre](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48723265189) · [plan por central del 10 de diciembre](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48542732801).

El run 48423494447 creó un primer juego de artefactos con retención de 14 días que expiran el 23 de diciembre de 2026. Se actualizó el workflow público a 30 días y se ejecutó de nuevo con éxito el 11 de diciembre: el juego vigente del run 48723265189 expira el 10 de enero de 2027. El artefacto central del 10 de diciembre expira el 9 de enero de 2027. Los artefactos de Actions no son archivos versionados dentro del repositorio Git; deben restaurarse o conservarse en almacenamiento persistente antes de su vencimiento.

## 3. Qué datos contienen realmente

### 3.1 ANA

- El catálogo ANA IDEP contiene **2,266 estaciones candidatas**: 586 hidrométricas, 736 pluviométricas y 944 climáticas candidatas. El propio catálogo registra estados heterogéneos de estación; no se debe considerar que todas estaban operativas.
- La adquisición Pfafstetter contiene 462 elementos distribuidos en dos capas y 231 códigos hidrográficos únicos.
- **No** se adquirieron en esas ejecuciones series históricas diarias de aforo/limnimetría. Tampoco hay un enlace validado estación → unidad hidrográfica → central.
- El endpoint Mantaro específico de geosnirh agotó sus reintentos por timeout; la adquisición IDEP nacional sí terminó correctamente.

### 3.2 SENAMHI

- El WFS descargó 5,343 geometrías/elementos de inventario en nueve capas.
- Es un catálogo geoespacial de estaciones y elementos; el manifest confirma `historical_station_observations_acquired=false`.
- No se debe presentar este inventario como precipitación o temperatura diaria observada. Las series históricas de estaciones son otro producto de adquisición.

### 3.3 PISCOp v3.0

- El original NetCDF de precipitación ya está descargado en el artefacto de 1.57 GB.
- El log de adquisición registra la variable `precipitation`, unidad `mm`, 16,436 pasos temporales y cobertura declarada 1981–2025.
- Está disponible como producto gridded retrospectivo para sensibilidad. Todavía no es un panel por central: falta agregar cada celda a AOI/cuenca versionada y resolver la disponibilidad histórica `available_at` para cada origen.

### 3.4 PISCO-ARNOVIC v1.1

- El original NetCDF y las redes GeoPackage de ríos/cuencas ya fueron descargados y validados estructuralmente.
- El header declara 16,436 fechas, 11,913 COMID y caudal en m³/s.
- Es **caudal simulado por modelo**, no aforo de estación. Puede ser una covariable retrospectiva de sensibilidad; no reemplaza ANA/SNIRH ni una medición operativa.
- Falta un enlace versionado COMID / red hidrográfica → cuenca de central. No se promueve por proximidad geográfica.

### 3.5 COES SICOES

El artefacto central restauró la descarga fuente-nativa ya adquirida y su staging:

- 27 páginas RAW de perfiles.
- 489,600 registros de slots de intervalo.
- 5,100 perfiles diarios de punto × fecha, para 170 puntos, entre 2026-11-01 y 2026-11-30.
- Los 5,100 perfiles contienen 96 de 96 slots; **659 perfiles tienen vacío el total diario publicado**.
- El portal etiqueta la columna total como MWh, pero el manifest marca su semántica y frontera como no verificadas. Los slots permanecen sin unidad/estadístico aprobado; el manifest prohíbe etiquetarlos MW/MWh o integrarlos para reconstruir el target.

El plan encontró 164 grupos de perfiles candidatos asociados de manera única a etiquetas de centrales del inventario y seis grupos ambiguos/no enlazados. Eso es descubrimiento de candidatos, no identidad física validada. El SICOES adquirido cubre noviembre de 2026; no es una historia hidrológica multianual ni contiene por sí mismo afluencia, volumen de embalse o caudal turbinado.

### 3.6 Fichas técnicas COES

El artefacto del 10 de diciembre contiene 77 fichas de centrales y 156 fichas/unidades técnicas descargadas, además de diccionarios y extracciones wide/long. En el diccionario de 44 atributos de central:

| Atributo COES | Disponibilidad observada en las 77 fichas | Interpretación de trabajo |
|---|---:|---|
| `p46_potencia_efectiva` | 77/77; MW declarado | Primera definición candidata de capacidad estática. |
| `p1483_potencia_garantizada` | 77/77; MW declarado | Definición alternativa; no apilar por defecto con potencia efectiva. |
| `p932_rendimiento` | 77/77; MW/(m³/s) declarado | Parámetro técnico disponible, pero su regla debe verificarse antes de tratarlo como predictor independiente. |
| `p1972_caudal_turbinado_a_potencia_efectiva` | 9/77; m³/s declarado | Caudal de diseño/operación a potencia efectiva; solo elegible para un subconjunto y tras revisar su procedencia. |
| `p2270` / `p2271` volúmenes máx./mín. de regulación diaria-horaria | 12/77 cada uno; hm³ declarado | Límites de operación de embalse, no observaciones diarias del volumen real. |
| `p1507_reservorio_dia_hora_caudal_descarga` | 6/77; m³/s declarado | Campo escaso con mezcla de valores y referencias; requiere validación del contenido. |
| `p1488_tipo` | 59/77 | Categoría técnica que requiere normalización. |
| `p1977_fecha_inicio_de_operacion_comercial` | 50/77 | Fecha útil para antigüedad cuando se valida su formato y vigencia. |
| `p1492_esquema_hidraulica` | 7/77 | Referencias a documentos/esquemas; hay que extraer y versionar el contenido, no usar la URL como predictor. |

La cobertura proviene del diccionario recalculado contra el wide de 77 centrales. Es snapshot descargado el 10 de diciembre, no prueba de que el dato hubiera estado disponible en los orígenes históricos 2018–2025. El atributo `p932` tiene unidad declarada; no debe llamarse eficiencia adimensional. Su posible dependencia con potencia efectiva y caudal debe resolverse con la ficha y su fórmula, no inferirse por el nombre.

## 4. Hallazgo de integración y corrección aplicada

El run 48542732801 restauró las fichas y SICOES, pero no restauró el artefacto Pfafstetter del run hidrometeorológico. Por eso el plan produjo `ana_pfafstetter_basin_aoi_rows=0`, pese a que el catálogo de 462 features ya existía en el artefacto 16343901949. El workflow central llamaba además al endpoint geosnirh antiguo, que agotó timeout.

La corrección en esta rama hace que el workflow central localice el último run público hidrometeorológico exitoso, descargue su artefacto ANA Pfafstetter, restaure el catálogo y sus originales, y solo llame al adquiridor IDEP si el catálogo no está presente. También aumenta a 30 días la retención de los cuatro artefactos del workflow público en las próximas ejecuciones.


### Ejecución de integración central del 11 de diciembre

El run [#48724413658](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48724413658) restauró el artefacto público Pfafstetter y los inventarios ANA/SENAMHI del plan central anterior. Su artefacto `16491824054` se subió correctamente (82,802,336 bytes; vence 10-ene-2027).

El manifiesto del plan confirma en las dos últimas reconstrucciones (runs #48724413658 y #48724712277):

- 231 AOI candidatos Pfafstetter cargados, 231 códigos hidrográficos.
- 77 centrales y 462 requisitos de series.
- 170 candidatos de fuente.
- 5,100 perfiles SICOES de 170 puntos.
- 2,266 candidatos de estación ANA y 5,343 elementos de inventario SENAMHI.
- **0 centrales con AOI de cuenca asignada**, **0 filas de crosswalk institucional validadas** y **0 centrales con enlaces validados**.

El run #48724712277 es la reconstrucción posterior con reutilización de todas las entradas: los pasos de restauración, reutilización ANA/SENAMHI/Pfafstetter/COES/SICOES, construcción del plan y subida del artefacto terminaron correctamente. No ejecutó re-descargas de inventarios que ya estaban presentes.

La ejecución terminó con conclusión `cancelled` porque una modificación posterior del workflow canceló la re-adquisición opcional de fichas; sin embargo, los pasos de extracción, construcción del plan, resumen y subida del artefacto finalizaron correctamente. Este artefacto acredita la restauración del Pfafstetter y el recálculo del plan, no una validación de cuenca–central.

## 5. Próximo trabajo: integración, no redescarga

1. Reutilizar el catálogo ANA Pfafstetter ya descargado para reconstruir el plan por central y medir coincidencias hidrológicas candidatas; las coincidencias de nombre no se promocionan como crosswalk aprobado.
2. Extraer métricas de PISCOp por las cuencas/AOI candidatas y materializar Silver con versión, checksum, método espacial, celdas contribuyentes y política de faltantes.
3. Materializar el NetCDF PISCO-ARNOVIC por COMID/día y usar la red GeoPackage para un cruce hidrográfico documentado. Mantenerlo como simulación.
4. Mantener separados el inventario de estaciones ANA/SENAMHI y sus series históricas: el catálogo ya existe, pero la observación diaria todavía requiere un archivo/consulta adicional del producto de series.
5. Resolver los 170 puntos SICOES contra unidad/central y documentar estadístico, unidad, frontera y `available_at`. No integrar los 96 slots como MW/MWh ni reconstruir los 659 totales ausentes.
6. Solo después ensamblar covariables por entidad y forecast origin, con pruebas `event_time/available_at <= forecast_origin`.

**Conclusión de ingeniería:** no falta volver a automatizar la adquisición de PISCOp, PISCO-ARNOVIC, ANA Pfafstetter, inventarios ANA/SENAMHI ni fichas COES/SICOES de noviembre. Falta restaurar, procesar, cruzar y validar lo que ya se descargó. Las series históricas observadas de estaciones y las series SICOES históricas de caudal/volumen son adquisiciones distintas que no deben fingirse presentes.
