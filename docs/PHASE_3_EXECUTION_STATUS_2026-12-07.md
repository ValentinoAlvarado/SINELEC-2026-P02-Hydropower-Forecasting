# SINELEC 2026 P02 — ejecución Fase 3 (corte 2026-12-07, America/Lima)

## 1. Alcance real de esta ejecución

Repositorio: `ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting`  
Rama: `feature/coes-meter-export-ingestion-gate`  
HEAD remoto inspeccionado antes de este cambio: `1e814446dd661ae98824be8773cf658f5f29f09d`.  
PR: [#10](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/pull/10), abierto; no mergeado.

Se inspeccionó la rama y el árbol remoto, los manifiestos, adaptadores y compuertas existentes. Se reconoció en modo de solo lectura el portal COES y se revisó su esquema visible. Después se habilitó el workflow de adquisición pública MINEM/OSINERGMIN para esta rama, se ejecutó en GitHub Actions y se descargaron cinco originales con manifiestos. Los bytes permanecen en un artefacto temporal de Actions, fuera de Git; cada SHA-256 y el ZIP fueron verificados localmente. La exportación COES de energía diaria y las descargas ANA/SENAMHI siguen pendientes.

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
| MINEM — capacidad instalada | `ACQUIRED` | CSV y XLSX originales en artefacto Actions #17; 482 filas × 6 columnas; hashes verificados. 198 filas hidráulicas (146 interconectadas, 52 aisladas). | Sin periodo de vigencia ni unidad explícita verificada para `POTENCIA_INSTALADA`; es inventario estático, no generación. Silver y uso como atributo físico permanecen `HOLD`. |
| MINEM — directorio empresarial | `ACQUIRED` | CSV y XLSX originales en artefacto Actions #17; XLSX 8,840 filas, 8,750 nombres únicos y hashes verificados. | No es padrón de generadores: 8,643 registros MINERAS y 197 HIDROCARBUROS. 197 sin documento; cuatro documentos duplicados. CSV tiene cuatro registros malformados; no propagar campos de contacto. Silver `HOLD`. |
| OSINERGMIN — GIS hidroeléctrico | `ACQUIRED` | GeoJSON original de 125 features en artefacto Actions #17; 112 I, 13 A; geometría EPSG:4326; SHA-256 verificado. | La capa se describe como vintage 2014. Unidad/escala de `POT_INST` no resuelta (máximo 98,316); licencia no explícita. Solo inventario histórico; validación de atributos `HOLD`. |
| MINEM — concesiones | `HOLD` | Recurso geoespacial de concesiones identificado; la publicación indica frecuencia mensual y ODC Attribution. | No adquirido. Una concesión acredita un acto/área regulatoria, no operación comercial vigente ni generación efectiva. |
| PISCO | `HOLD` | Producto documentado de precipitación, temperatura y PET; diarios, 0.1°, periodo estable publicado 1981–2016. | No adquirido. Fijar producto/versión, unidades, calendario y términos del recurso. |
| PISCOt v1.2 | `HOLD` | Tmax/Tmin diarios 1981–2020 en NetCDF; 0.01° y alternativas 0.05°/0.10°, con inventario de estaciones usado en el producto. | No adquirido. Seleccionar la resolución necesaria, validar la malla y registrar que es producto grillado, no estación observada independiente. |
| PISCO-HyD-ARNOVIC | `HOLD` | Producto público de caudal medio diario simulado para 11,913 tramos fluviales, 1981–2020; NetCDF grande y capas GeoPackage; método PISCO + ARNO/VIC + RAPID. | No adquirido. Es caudal modelado, no aforo ANA. Esperar un crosswalk hidrográfico aprobado antes de descargar el NetCDF completo y extraer reaches. |
| ERA5-Land | `HOLD` | Reanálisis horario, 0.1°, desde 1950; licencia CC-BY. | No adquirido; extracción CDS requiere cuenta. No usar valores retrospectivos de días futuros como si hubiesen estado disponibles en el origen del forecast eléctrico. |
| IMERG V07 | `HOLD` | NASA declara V07B, cobertura desde 1998, 0.1° (~10 km), 30 min y diario; Early/Late/Final con latencias distintas. | No adquirido; algunos flujos requieren Earthdata. Registrar variante, unidad (tasa frente a acumulación), latencia, vintage y disponibilidad. |
| GSMaP | `HOLD` | Producto catalogado en la configuración del proyecto. | Sin versión/archivo adquirido en esta fase. No descargar hasta justificar aporte adicional frente a PISCO/IMERG/ERA5-Land. |
| SM2RAIN-ASCAT | `HOLD` | Producto catalogado; variantes diarias y resoluciones distintas. | Sin versión/archivo adquirido. Seleccionar versión y periodo antes de solicitar un producto grande y redundante. |
| SEAS5 | `HOLD` | Producto de pronóstico estacional catalogado con vintages mensuales. | Sin vintages descargados. No usar reanálisis o pronósticos actuales para rellenar históricos; evaluar utilidad específica para D+1/D+3/D+7. |



## 3.1. Adquisición efectiva MINEM / OSINERGMIN — GitHub Actions #17

**Ejecución:** [p02-multisource-ingestion #17](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/47971561569)  
**Commit de ejecución:** `de2ad91474fcb9d25d073ae324454aa215c41f61`  
**Resultado del job:** `success`.  
**Artefacto:** `p02-official-multisource-data`, 843,817 bytes, SHA-256 `60fb7d89531d05c9446e9ec99cfa49afbb2574d6abf8837d4f2c550ad6b82165`, disponible hasta el 2027-01-07 02:32:23 UTC.

Se descargaron cinco originales (HTTP 200), se empaquetaron junto con sus manifiestos y se verificó la integridad ZIP, tamaño, SHA-256 de cada archivo frente a su manifiesto y correspondencia con el contenido del artefacto. Los cinco hashes coinciden además con los manifiestos históricos MINEM/OSINERGMIN del 2026-12-06. Los originales se mantienen fuera de Git, dentro del artefacto temporal de Actions.

| Fuente | Archivos adquiridos | Estado |
|---|---:|---|
| MINEM — capacidad instalada | CSV + XLSX | `ACQUIRED` |
| MINEM — directorio empresarial | CSV + XLSX | `ACQUIRED` |
| OSINERGMIN — inventario hidroeléctrico | GeoJSON | `ACQUIRED` |

**MINEM — capacidad instalada.** XLSX con 482 filas × 6 columnas y cero celdas vacías. Se identifican 198 registros con el rótulo fuente `Hidraúlico`: 146 interconectados y 52 aislados; 76 nombres empresariales y 196 nombres de central. CSV (CP1252, punto y coma) y XLSX coinciden tras recortar espacios periféricos. No hay fecha ni periodo de vigencia; la unidad de `POTENCIA_INSTALADA` no está probada. Es inventario contextual, no generación efectiva.

**MINEM — directorio empresarial.** XLSX con 8,840 filas, 8,750 nombres empresariales únicos, 197 sin número de documento y cuatro identificadores no vacíos duplicados. Clasifica 8,643 como `MINERAS` y 197 como `HIDROCARBUROS`; no es padrón de generadores eléctricos. El CSV contiene cuatro registros con ancho incorrecto. Preferir XLSX y no propagar email, domicilio, representante ni teléfono a tablas derivadas.

**OSINERGMIN — inventario GIS.** 125 features (112 `I`, 13 `A`), CRS EPSG:4326; todos tienen nombre, empresa y coordenadas, y la geometría concuerda con los atributos dentro de 5.1e-9 grados. La descripción de la capa declara vintage 2014. El alias de `POT_INST` declara MW, pero los valores alcanzan 98,316 y tres superan 1,000; requiere reconciliación de escala. `PUEST_OPER` es un campo fecha cuyos valores decodifican entre 1912 y 2025, contradicción temporal con el vintage 2014. `ESTADO=ES` se define como `EN SERVICIO`, pero la vigencia actual de 2026 no está probada. La licencia no está explícita.

**Decisión de integración:** los cinco originales son `ACQUIRED`; MINEM/OSINERGMIN siguen `HOLD` para normalización científica y validación. No se creó crosswalk por similitud nominal. Gold y entrenamiento continúan bloqueados. El detalle reproducible y los checksums están en `docs/evidence/MINEM_OSINERGMIN_ACQUISITION_AUDIT_2026-12-08.md` y el manifiesto JSON versionado.


## 4. Lectura técnica de las fuentes

### COES

La tabla de la página de Medidores de Generación representa el candidato de adquisición más prioritario. La columna visible `Total Energía Activa (MWh)` ofrece una ruta potencial de target directo; no es todavía un target aprobado. La revisión del 2026-11-01 halló 118 filas filtradas por patrón textual `C.H.`, cada una con 96 valores numéricos, y una alta consistencia entre el total publicado y la integral condicional de los 96 intervalos. El resultado es solo exploratorio y se documenta por separado. No inferir frontera de medición, integridad temporal o estatus de disponibilidad a partir de esa consistencia.

La ruta `api/MedidoresGeneracion` y la consulta CDispatch `api/Mediciones` tienen contratos diferentes. No sustituir uno por otro. La ruta CDispatch de 48 intervalos no queda validada como generación física medida y no debe ser el target por defecto.

### ANA y SENAMHI

Los adaptadores actuales son importadores de exportaciones locales, no clientes autenticados ni extractores automáticos. No deben ampliarse con scraping o bypass de sesión. Para cada archivo se necesita la ficha oficial de estación y la procedencia de observación/publicación.

### Productos grillados/modelados

PISCO, PISCOt, ERA5-Land e IMERG pueden añadir covariables espaciales, con sus distintas fuentes y latencias. PISCO-HyD-ARNOVIC es caudal simulado y debe permanecer separado de aforos. ERA5-Land es reanálisis; una serie retrospectiva no es un pronóstico meteorológico archivado. Para predictores futuros a cada origen eléctrico se necesitan vintages de pronóstico (issue time, valid time y fecha/hora de disponibilidad).

## 5. Bronze, Silver, crosswalk y Gold

- **Bronze multisource:** MINEM capacidad (CSV/XLSX), MINEM directorio (CSV/XLSX) y OSINERGMIN GeoJSON fueron descargados y checksum-verificados en artefacto Actions #17. Manifiesto versionado en `data/manifests/external/phase3_20261208_official_multisource_artifact.json`; los originales siguen fuera de Git y el artefacto expira el 2027-01-07 UTC.
- **Silver multisource:** no construido; no se promocionan unidades/capacidades sin diccionario ni registros OSINERGMIN sin revisión legal y temporal.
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

### B. MINEM y OSINERGMIN — conservar los originales adquiridos

- Descargar el artefacto `p02-official-multisource-data` antes de su expiración el 2027-01-07 02:32:23 UTC y conservarlo en almacenamiento de investigación controlado. Su SHA-256 es `60fb7d89531d05c9446e9ec99cfa49afbb2574d6abf8837d4f2c550ad6b82165`.
- No añadir archivos raw a Git. Si se materializan en el clon local, colocarlos en `data/raw/external/` (ignorado por Git) y verificar los checksums del manifiesto.
- Para directorio MINEM, priorizar XLSX; no reparar ni sobrescribir el CSV original. Evitar incorporar columnas de contacto a derivados.
- Mantener OSINERGMIN 2014 como inventario histórico; no inferir operación vigente ni unidades de capacidad.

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
