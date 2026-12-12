# Estado de adquisición de fuentes — P02

Fecha de revisión: 2026-12-06. Este registro separa una interfaz pública visible de un endpoint de descarga automatizable.

## COES — generación

- Portal de mediciones: https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion
- El portal expone filtros por fechas, empresa, tipo de generación y parámetro, y muestra una opción de exportación CSV.
- La documentación pública del servicio WebApi COES enumera GET api/MedidoresGeneracion?fechaInicio={fechaInicio}; describe 96 intervalos de 15 minutos (H1–H96) y el campo PTOMEDICODI. La documentación disponible no resuelve de forma suficiente la semántica/unidad de todos los valores ni el mapeo de cada punto a una central para construir el dataset científico.
- Estado: HOLD para ingesta automatizada hasta verificar el diccionario de puntos, unidad, tipo de magnitud, intervalo temporal, autenticación/condiciones de uso y licencia aplicable.

## COES — hidrología

- Consulta: https://sicoes.coes.org.pe/Portal/Operacion/HistoricoHidrologia/
- La interfaz permite filtrar empresa, cuenca, instalación, parámetros, punto de medición y resoluciones horaria, diaria, semanal, mensual y anual.
- La página pública consultada no expone en su contenido visible un endpoint HTTP de exportación reproducible ni especifica licencia de reutilización.
- Estado: HOLD para descarga automatizada. La exportación manual, si se usa, debe acompañarse de los metadatos de filtros, fechas, unidades, fecha de extracción y procedencia.

## SENAMHI — PHISIS

- Monitoreo hidrológico: https://www.senamhi.gob.pe/servicios/main.php?p=monitoreo-hidrologico
- Pronóstico hidrológico: https://www.senamhi.gob.pe/servicios/?p=pronostico-hidrologico
- La plataforma publica monitoreo de niveles/caudales y pronósticos diarios de caudal en cuencas con modelos hidrológicos implementados, con horizonte informado de hasta tres días.
- Estado: HOLD para adquisición automatizada hasta identificar un mecanismo de descarga oficial, estructura de datos, licencia/condiciones, marcas issued_at/valid_time y metadatos de estación.
- Regla científica: un pronóstico externo solo puede utilizarse si su emisión (issued_at) es anterior o igual al origen del pronóstico eléctrico; conservar issued_at y valid_time.

## Reglas de implementación

1. No usar la página de consulta como si fuera un endpoint de descarga.
2. No inferir endpoints internos a partir del HTML o de nombres de controles.
3. No asignar licencias por defecto. Si la fuente no declara licencia, registrar literalmente que no se encontró una licencia explícita y mantener HOLD hasta decisión de uso.
4. No inferir unidades a partir del nombre de una variable o del formato numérico.
5. Preservar el archivo original y registrar URL, instante de recuperación, versión, licencia, unidades, tamaño y SHA-256.
6. Para datos manualmente exportados, registrar usuario/fecha de extracción, filtros usados y archivo original sin modificar.


## Ejecución local multisource — 2026-12-06

La ejecución local de `scripts/ingest_official_sources.py --source all` quedó registrada por el usuario con resultado `OVERALL: PASS` y código de salida 0. Se generaron cinco archivos raw, cinco manifiestos individuales y un resumen global:

| Institución/dataset | Recursos descargados | Resultado |
|---|---:|---|
| OSINERGMIN GIS, inventario hidroeléctrico | 1 GeoJSON | 125 features; 112 con `TIPO_SISTEMA=I` |
| MINEM, capacidad instalada | 2 (CSV/XLSX) | Descarga HTTP 200 |
| MINEM, directorio de empresas | 2 (CSV/XLSX) | Descarga HTTP 200 |

Los cinco manifiestos individuales registran URL, fecha UTC, tamaño y SHA-256. El resumen registra `training_authorized=false` y `forecasting_authorized=false`.

### Interpretación

- Los dos pares MINEM CSV/XLSX son representaciones alternativas de dos datasets, no cuatro fuentes independientes.
- El GIS OSINERGMIN tiene cosecha declarada 2014; los 112 registros clasificados como interconectados no se consideran un inventario operativo vigente.
- La descarga exitosa no resuelve unidades, semántica temporal, licencia GIS ni crosswalk COES.
- La auditoría estructural local está implementada en `scripts/audit_multisource_inventory.py`; su informe de contenido debe revisarse antes de promover cualquier registro.
- SENAMHI y ANA continúan en HOLD hasta disponer de exportaciones oficiales por estación/variable con metadatos y condiciones de uso. En Fase 2 se añadieron importadores locales para registrar esos originales cuando se obtengan; la interfaz no se contabiliza como adquisición ni valida la cobertura.


## Actualización de implementación — Fase 2 (2026-12-07)

- Se incorporaron interfaces de importación local para ANA/SNIRH y SENAMHI; no automatizan autenticación ni scraping.
- Los importadores guardan una copia inmutable, SHA-256 y manifiesto por estación/variable, y dejan cobertura como DECLARED_NOT_YET_VERIFIED.
- El normalizador CSV/TXT verifica el hash Bronze, exige observed_at y available_at explícitos, conserva la unidad declarada y no imputa ni convierte trazas a cero.
- El validador de crosswalk exige evidencia hidrográfica/documental y no admite proximidad como criterio suficiente.
- Gold mantiene HOLD: estos adaptadores no suplen los archivos reales, el crosswalk ni la aprobación del target COES.
