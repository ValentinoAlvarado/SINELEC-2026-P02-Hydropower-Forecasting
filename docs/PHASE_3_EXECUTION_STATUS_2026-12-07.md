# SINELEC 2026 P02 — ejecución Fase 3 (corte 2026-12-07, America/Lima)

## 1. Alcance real de esta ejecución

Repositorio: `ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting`  
Rama: `feature/coes-meter-export-ingestion-gate`  
HEAD remoto inspeccionado antes de este cambio: `1e814446dd661ae98824be8773cf658f5f29f09d`.  
PR: [#10](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/pull/10), abierto; no mergeado.

Se inspeccionó la rama y el árbol remoto, los manifiestos de adquisición, la auditoría multisource, los adaptadores ANA/SENAMHI, el importador institucional, los descargadores COES y las compuertas Bronze/Silver/Gold. También se inspeccionó la tabla visible del portal COES en el navegador conectado y se realizó una comprobación aritmética exploratoria de sus filas. No se tuvo acceso de escritura/descarga al portal desde esta sesión ni a un clon local funcional con conectividad de red.

**No se descargaron ni crearon archivos institucionales raw durante esta ejecución.** El contenido de esta fase no debe confundirse con una adquisición de datos.

## 2. Estado de CI del HEAD de partida

La ejecución GitHub Actions `quality` #533, asociada al HEAD `1e81444`, terminó con `success`. El job `tests` también terminó con `success`; los jobs opcionales `autogluon-quantile`, `autogluon-timeseries-contract` y `verify-pr-head-ref` quedaron `skipped`.

Ejecución: https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/47969798420

Esto valida el estado de software probado por ese workflow; no acredita cobertura ni semántica de datasets. No se ejecutó pytest localmente en esta sesión.

## 3. Inventario de adquisiciones y compuertas

Los estados siguientes se refieren a la disponibilidad verificable en el árbol Git de la rama inspeccionada, no a la posible existencia de archivos en el equipo local del investigador.

| Fuente | Estado | Evidencia disponible | Bloqueo / siguiente acción |
|---|---|---|---|
| COES — target diario | `HOLD` | Portal consultable; la tabla renderizada muestra punto, empresa, central, unidad y `Total Energía Activa (MWh)` junto con 96 intervalos. | Falta CSV original, filtros persistidos, cobertura histórica, diccionario del total, frontera de medición, disponibilidad y crosswalk validado. Ver `docs/evidence/COES_DAILY_ENERGY_PORTAL_RECONNAISSANCE_2026-12-07.md`. |
| COES — Web API MedidoresGeneracion | `HOLD` | Contrato público de H1–H96 y auditorías históricas descritas en documentación. | La documentación no resuelve unidad/estadístico y snapshots históricos anteriores no son raw actuales. La auditoría previa encontró 177 IDs de catálogo frente a 432 IDs de medidores, sin coincidencias exactas. |
| ANA / SNIRH | `HOLD` | Adaptador de importación local y portal/catálogo institucional identificados. | No hay originales de estaciones en `data/raw`; faltan cuenca, estación, variable, unidad, datum, periodo y términos de uso para cada exportación. Solicitar/descargar observaciones de estaciones pertinentes. |
| SENAMHI — estaciones | `BLOCKED` | Adaptador local implementado y servicio oficial de descarga identificado. | La descarga histórica diaria del servicio requiere cuenta autorizada. No hay archivos de estación ni metadatos en `data/raw`. No compartir credenciales; descargarlas localmente desde la cuenta autorizada. |
| SENAMHI — TENDHIS | `HOLD` | Interfaz de consulta/exportación documentada. | En la consulta del tablero revisada durante esta fase se mostraba cero estaciones publicando en ese momento; no se considera prueba de ausencia histórica nacional. Reintentar consulta cuando el servicio publique datos y guardar filtros/exportación. |
| MINEM — capacidad instalada | `HOLD` | Manifiestos previos registran CSV/XLSX descargados el 2026-12-06 y hashes; el dataset abierto declara ODC Attribution. | Los bytes originales referenciados por esos manifiestos no están en el árbol Git actual ni disponibles en este entorno. Recuperar el XLSX/CSV original y volver a validar hash/fecha/variables. No confundir potencia instalada con generación efectiva. |
| MINEM — directorio empresarial | `HOLD` | Manifiestos previos registran CSV/XLSX y hashes. La auditoría local previa leyó el XLSX (8,841 filas). | Los originales no están en el árbol Git. El CSV produjo error de parseo en la auditoría previa (línea 1852 con número de campos inesperado); priorizar el XLSX original y conservar el CSV para investigación de formato, no descartarlo. |
| OSINERGMIN — GIS hidroeléctrico | `HOLD` | Manifiesto previo de GeoJSON: 125 features, 112 con `TIPO_SISTEMA=I`, SHA-256 registrado. | La descripción oficial de la capa indica inventario a 2014; bytes no presentes en el árbol y términos de reutilización no resueltos. Solo evidencia histórica, no parque operativo vigente. |
| MINEM — concesiones | `HOLD` | Recurso geoespacial de concesiones identificado; la publicación indica frecuencia mensual y ODC Attribution. | No adquirido. Una concesión acredita un acto/área regulatoria, no operación comercial vigente ni generación efectiva. |
| PISCO | `HOLD` | Producto documentado de precipitación, temperatura y PET; diarios, 0.1°, periodo estable publicado 1981–2016. | No adquirido. Fijar producto/versión, unidades, calendario y términos del recurso. |
| PISCOt v1.2 | `HOLD` | Tmax/Tmin diarios 1981–2020 en NetCDF; 0.01° y alternativas 0.05°/0.10°, con inventario de estaciones usado en el producto. | No adquirido. Seleccionar la resolución necesaria, validar la malla y registrar que es producto grillado, no estación observada independiente. |
| PISCO-HyD-ARNOVIC | `HOLD` | Producto público de caudal medio diario simulado para 11,913 tramos fluviales, 1981–2020; NetCDF grande y capas GeoPackage; método PISCO + ARNO/VIC + RAPID. | No adquirido. Es caudal modelado, no aforo ANA. Esperar un crosswalk hidrográfico aprobado antes de descargar el NetCDF completo y extraer reaches. |
| ERA5-Land | `HOLD` | Reanálisis horario, 0.1°, desde 1950; licencia CC-BY. | No adquirido; extracción CDS requiere cuenta. No usar valores retrospectivos de días futuros como si hubiesen estado disponibles en el origen del forecast eléctrico. |
| IMERG V07 | `HOLD` | NASA declara V07B, cobertura desde 1998, 0.1° (~10 km), 30 min y diario; Early/Late/Final con latencias distintas. | No adquirido; algunos flujos requieren Earthdata. Registrar variante, unidad (tasa frente a acumulación), latencia, vintage y disponibilidad. |
| GSMaP | `HOLD` | Producto catalogado en la configuración del proyecto. | Sin versión/archivo adquirido en esta fase. No descargar hasta justificar aporte adicional frente a PISCO/IMERG/ERA5-Land. |
| SM2RAIN-ASCAT | `HOLD` | Producto catalogado; variantes diarias y resoluciones distintas. | Sin versión/archivo adquirido. Seleccionar versión y periodo antes de solicitar un producto grande y redundante. |
| SEAS5 | `HOLD` | Producto de pronóstico estacional catalogado con vintages mensuales. | Sin vintages descargados. No usar reanálisis o pronósticos actuales para rellenar históricos; evaluar utilidad específica para D+1/D+3/D+7. |

## 4. Lectura técnica de las fuentes

### COES

La tabla de la página de Medidores de Generación representa el candidato de adquisición más prioritario. La columna visible `Total Energía Activa (MWh)` ofrece una ruta potencial de target directo; no es todavía un target aprobado. La revisión del 2026-11-01 halló 118 filas filtradas por patrón textual `C.H.`, cada una con 96 valores numéricos, y una alta consistencia entre el total publicado y la integral condicional de los 96 intervalos. El resultado es solo exploratorio y se documenta por separado. No inferir frontera de medición, integridad temporal o estatus de disponibilidad a partir de esa consistencia.

La ruta `api/MedidoresGeneracion` y la consulta CDispatch `api/Mediciones` tienen contratos diferentes. No sustituir uno por otro. La ruta CDispatch de 48 intervalos no queda validada como generación física medida y no debe ser el target por defecto.

### ANA y SENAMHI

Los adaptadores actuales son importadores de exportaciones locales, no clientes autenticados ni extractores automáticos. No deben ampliarse con scraping o bypass de sesión. Para cada archivo se necesita la ficha oficial de estación y la procedencia de observación/publicación.

### Productos grillados/modelados

PISCO, PISCOt, ERA5-Land e IMERG pueden añadir covariables espaciales, con sus distintas fuentes y latencias. PISCO-HyD-ARNOVIC es caudal simulado y debe permanecer separado de aforos. ERA5-Land es reanálisis; una serie retrospectiva no es un pronóstico meteorológico archivado. Para predictores futuros a cada origen eléctrico se necesitan vintages de pronóstico (issue time, valid time y fecha/hora de disponibilidad).

## 5. Bronze, Silver, crosswalk y Gold

- **Bronze multisource:** no se incorporó ningún original nuevo. Los manifiestos MINEM/OSINERGMIN heredados describen descargas previas en una ruta Windows, pero los bytes no están en el árbol de la rama.
- **Silver multisource:** no se normalizó ninguna serie institucional nueva en esta ejecución.
- **Crosswalk físico:** no se creó ni promovió ninguna relación. Los registros candidato deben conservar `UNVERIFIED`/`CANDIDATE`; no usar fuzzy match ni distancia euclidiana como evidencia suficiente.
- **Gold:** `HOLD`; no existe un archivo COES oficial de target diario que supere la compuerta de identidad, unidad, límite físico, cobertura, SHA-256, `observed_at` y `available_at`.
- **Entrenamiento:** no autorizado; no se ejecutó AutoGluon ni se presentan métricas empíricas.

## 6. Acciones humanas exactas que desbloquean la siguiente iteración

### A. COES — exportación de prueba del target candidato

Portal: https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion

1. Seleccionar `01/11/2026` como fecha inicial y final.
2. Empresa: `TODOS`.
3. Tipo de generación: `HIDROELÉCTRICA`.
4. Parámetro: registrar exactamente el grupo y el parámetro seleccionado; la página revisada mostraba la opción `Potencia Activa (MW)`.
5. Consultar y exportar la **tabla principal** a CSV. No confundirla con el modal secundario de exportación de mediciones.
6. Verificar que el CSV conserve fecha, punto, empresa, central, unidad y `Total Energía Activa (MWh)`. No editar ni re-guardar en Excel.
7. Guardar el original con los metadatos de filtros, fecha/hora de exportación y captura de la pantalla. El archivo debe quedar en `data/raw/coes/energy_official_daily/` para la importación local existente.

Si el CSV no tiene esos campos, no etiquetarlo como target. Entregar el archivo exacto y el formato exportado para construir y probar el adaptador específico.

### B. MINEM y OSINERGMIN — restaurar los originales

- Recuperar desde el equipo donde se ejecutó la descarga del 2026-12-06 los archivos que señalan `data/manifests/external/*.json`, copiar sus bytes a `data/raw/external/` y volver a calcular SHA-256. Alternativamente, ejecutar de nuevo `python scripts/ingest_official_sources.py --source all` en el clon local conectado a Internet.
- Priorizar XLSX del directorio MINEM debido al error del CSV detectado en la auditoría; no modificar el original.
- Mantener la capa OSINERGMIN de 2014 como evidencia histórica, no como inventario vigente.

### C. SENAMHI — observaciones

- Usar la cuenta autorizada del servicio de descarga histórica: https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos
- Exportar por estación y variable (precipitación, Tmax, Tmin), para el periodo disponible y en el formato nativo.
- Adjuntar ficha de estación (código, nombre, latitud, longitud, altitud), unidad, frecuencia, cobertura, fecha de descarga, condiciones de uso y cualquier diferencia entre fecha observada y fecha publicada.
- No enviar contraseña, DNI ni cookies al repositorio.

### D. ANA — observaciones hidrológicas

- Consultar el Observatorio SNIRH: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
- Exportar por unidad hidrográfica/estación y variable de interés (caudal, nivel, embalse), con el archivo original, ficha de estación, coordenadas, datum, unidad, frecuencia, periodo, huecos/códigos de traza y condiciones de uso.
- Si la exportación no está habilitada para el recurso, solicitar al equipo SNIRH instrucciones y condiciones en `snirh@ana.gob.pe`.
- No elegir estaciones solo por proximidad a la central.

## 7. Criterio de salida de esta fase

Esta ejecución termina con una adquisición prioritaria identificada, un reconocimiento documentado del esquema COES y un conjunto preciso de exportaciones pendientes. No termina con un dataset multisource integrado.

La siguiente promoción de estado deberá basarse en bytes originales presentes, SHA-256 calculado localmente, metadatos exactos, cobertura verificada y evidencia semántica/espacial. Los estados `ACQUIRED`, `NORMALIZED` y `VALIDATED` no deben asignarse usando únicamente páginas web, manifiestos históricos o plantillas.
