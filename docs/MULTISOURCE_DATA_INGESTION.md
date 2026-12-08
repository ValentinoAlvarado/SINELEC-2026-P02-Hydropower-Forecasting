# P02 — adquisición multisource oficial

## Objetivo

Construir un inventario trazable de centrales, empresas, capacidad y estaciones hidrometeorológicas usando fuentes oficiales independientes de COES. Los datos originales se conservan en `data/raw/external/`; los manifiestos y hashes en `data/manifests/external/`. No se promueven automáticamente a variables de entrenamiento.

## Ejecución

Desde la raíz del repositorio, con el entorno virtual activo:

```powershell
python scripts/ingest_official_sources.py --source all
```

Para aislar una fuente:

```powershell
python scripts/ingest_official_sources.py --source osinergmin
python scripts/ingest_official_sources.py --source minem
```

El proceso:
1. Descarga la capa oficial OSINERGMIN de centrales hidroeléctricas (ArcGIS REST).
2. Comprueba GeoJSON, campos esperados y número de entidades.
3. Registra la cosecha temporal explícita de la capa (2014); no la etiqueta como inventario vigente.
4. Consulta CKAN `package_show` para los dos datasets MINEM y descarga todos los recursos CSV/XLSX publicados.
5. Conserva bytes originales, URL efectiva, fecha UTC, licencia declarada, tipo MIME, tamaño y SHA-256.
6. Se niega a sobrescribir archivos raw existentes. Para una nueva versión, usar un directorio/versionado separado.

## Fuentes y alcance

### OSINERGMIN GIS — centrales hidroeléctricas

Servicio:
`https://gisem.osinergmin.gob.pe/serverch/rest/services/Electricidad/Electricidad/MapServer/3`

La descripción oficial dice expresamente que el conjunto representa centrales existentes al año 2014 y que fue generado con información MEM, COES y empresas del sector. Los campos publicados incluyen empresa, nombre de central, sistema, potencia instalada, potencia efectiva, fuente energética, turbina, salto, caudal, ubicación y coordenadas.

- `TIPO_SISTEMA=I`: sistema interconectado; `A`: aislado.
- `POT_INST`: alias del servicio declara MW.
- `POT_EFEC`: potencia efectiva; la unidad no queda explícita en el alias.
- `CAUDAL_M3`: el alias dice M3, sin base temporal; no normalizar a m³/s.
- `SALTO`: campo string; validar antes de convertir a metros.
- Fuente sin licencia explícita en los metadatos del servicio: conservar, pero mantener revisión de derechos pendiente.

No usar esta capa para afirmar estado operativo actual ni para vincular por sí sola un `Ptomedicodi` de COES.

### MINEM — datos abiertos

El ingestor resuelve los recursos actuales publicados para:
- Capacidad instalada de generación eléctrica.
- Directorio de empresas del sector Energía y Minas.

El catálogo declara licencia Open Data Commons Attribution. Estos recursos sirven para corroborar empresa y capacidad, no como series de generación de frecuencia subdiaria.

### MINEM — concesiones de generación eléctrica

La PNDA publica un recurso GeoJSON de concesiones de generación eléctrica, con frecuencia mensual y licencia Open Data Commons Attribution. Representa áreas de concesión definitiva, concesión eléctrica rural, autorizaciones y concesiones temporales. Es evidencia geoespacial regulatoria; no demuestra por sí sola que una central esté construida, conectada u operativa. Debe cruzarse con inventarios de instalaciones y registros de operación.

Dataset: https://www.datosabiertos.gob.pe/dataset/concesiones-de-generaci%C3%B3n-el%C3%A9ctrica

### MINEM — Anuario Estadístico de Electricidad 2024

La publicación oficial anuncia archivos Excel por capítulo y anexo. Priorizar:
- Capítulo 3: Generación eléctrica 2024.
- Anexo 6: Centrales por unidad de generación 2024.
- Anexo 7: Producción mensual de energía 2024.

El anuario es una referencia anual/mensual de contraste. Antes de procesar, inspeccionar hojas, encabezados, unidades, granularidad y notas. No convertir cifras mensuales a datos horarios ni completar faltantes de COES con ellas.

### SENAMHI

El catálogo nacional de datos hidrometeorológicos dirige a servicios de consulta y descarga. La descarga histórica diaria de estaciones meteorológicas requiere registro de usuario. No se automatiza un inicio de sesión ni se elude esa condición. Descargar desde la cuenta autorizada y conservar el archivo original, ficha de estación, variable, unidad, zona horaria, frecuencia, periodo y términos.

### ANA — SNIRH

El Observatorio SNIRH permite explorar por unidad hidrográfica, temática y capas. Para cada estación candidata se requiere exportar/registrar metadatos y series, documentando estación, cuenca, variable, unidad, datum (si aplica), frecuencia, periodo y método de descarga. No inferir caudal o nivel solo por proximidad a una central.

## Integración y jerarquía de evidencia

La correspondencia entre central, unidad generadora, empresa, punto COES, embalse y estación hidrológica debe conservar:
- identificador original de cada sistema;
- identificador canónico interno, sin reemplazar el original;
- regla de enlace y evidencia documental;
- fuente y periodo de validez;
- nivel `PASS`, `HOLD` o `FAIL`.

Jerarquía: identificadores oficiales documentados > relación equipo/empresa con evidencia > ubicación y red hidrográfica corroboradas > nombre normalizado como candidato. Nombre o proximidad no son evidencia suficiente para promover una relación a PASS.

## Puerta de entrenamiento

La adquisición exitosa no equivale a validez científica. `training_authorized` permanece `false` hasta verificar identidad de central/unidad, unidad física, semántica de la variable, tiempo observado, zona horaria, frecuencia, disponibilidad de publicación y derechos de uso. La capa OSINERGMIN 2014 y la capacidad MINEM son metadatos de contexto, nunca targets temporales.

## Auditoría local de los archivos adquiridos

Después de una adquisición con estado PASS, inspeccionar los cinco recursos descargados sin modificar los originales:

```powershell
python scripts/audit_multisource_inventory.py
```

El auditor verifica tamaño y SHA-256 contra el resumen de adquisición, inspecciona el GeoJSON, los encabezados y duplicados CSV, y las hojas/filas candidatas de cada XLSX. Genera:

- `outputs/multisource_inventory_audit/multisource_inventory_audit.json`
- `outputs/multisource_inventory_audit/multisource_inventory_audit.md`

La detección de encabezados es exploratoria: no confirma unidades ni semántica. El auditor no crea un crosswalk de centrales, no transforma capacidad en generación y mantiene `training_authorized=false`.


## Contrato implementado en Fase 2

Las exportaciones ANA/SENAMHI autorizadas se registran mediante scripts/import_institutional_export.py y se normalizan a Silver con scripts/normalize_institutional_export.py. La especificación de campos y controles está en docs/PHASE_2_MULTISOURCE_RUNBOOK.md. La auditoría de disponibilidad real de los bytes RAW y la compuerta Gold está en scripts/audit_multisource_readiness.py.
