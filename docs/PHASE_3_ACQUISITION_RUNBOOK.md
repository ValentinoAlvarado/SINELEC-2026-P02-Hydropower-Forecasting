# SINELEC P02 — Fase 3: adquisición hidrológica y meteorológica

**Rama:** \`feature/coes-meter-export-ingestion-gate\`  
**Estado:** adquisición reproducible añadida; cada fuente se marca adquirida solo cuando existe un artefacto con bytes y hashes revalidables.

## 1. Criterio de selección de estaciones y cuencas

\`configs/plants.yaml\` conserva \`plants: []\`. El Complejo Mantaro sigue siendo una nota candidata \`HOLD\`, no una cohorte aprobada. No se identificó un inventario de centrales/unidades que permita fijar polígonos, coordenadas de descarga, cuencas contribuyentes o estaciones representativas. En consecuencia:

- no se asignan estaciones ANA/SENAMHI por distancia;
- no se crea una bbox de ERA5-Land por aproximación;
- PISCO se adquiere como producto nacional de grilla, pero no se agregan píxeles a una central;
- las asociaciones estación–cuenca–central permanecen como candidatas hasta tener pertenencia oficial a unidad hidrográfica, conectividad de red, captación/embalse o documento de ingeniería.

## 2. Matriz de auditoría y adquisición

| Fuente | Evidencia del original | Cobertura/estaciones | Estado de adquisición | Próxima acción |
|---|---|---|---|---|
| COES generación diaria | Existe adquisición previa en el flujo de proyecto, pero el original no está en el checkout Git actual ni en el artefacto MINEM/OSINERGMIN auditado | No se certifica aquí periodo, cantidad de centrales ni hash del target; leer el manifiesto local original | **Parcial — reutilizar, no redescargar** | Restaurar el original adquirido previamente y revalidar tamaño/SHA-256, periodo, unidad, frontera y \`available_at\`. Esta fase no invoca API/portal COES |
| ANA estaciones observadas (SNIRH/ONRH) | No hay exportaciones originales de series históricas por estación/parámetro. El timeout del endpoint Mantaro de un intento anterior sigue siendo evidencia de fallo para esa vía concreta; no invalida la adquisición nacional de polígonos IDEP | 37 estaciones Mantaro descritas por catálogo, no descargadas ni inspeccionadas como series | **HOLD — observaciones no adquiridas** | Obtener por canal autorizado ficha y serie con estación, variable, unidad, frecuencia, periodo, flags, disponibilidad y términos; conservar bytes y SHA-256 |
| SENAMHI estaciones observadas | No se adquirieron series históricas por estación/variable. El inventario geoespacial WFS sí fue descargado en el run #21, pero no equivale a observaciones meteorológicas o hidrológicas | 5 343 puntos candidatos de ocho capas WFS; sin series observadas ni crosswalk | **HOLD — observaciones no adquiridas** | Obtener cuenta/API autorizada, seleccionar estación y variable, descargar serie/ficha y términos, y registrar `observed_at` y `available_at` con evidencia |
| PISCOp v3.0 | Run #21 `48423494447` completó adquisición y upload del NetCDF y manifiesto; ZIP artifact ID `16343399337`, 1 568 826 016 bytes, SHA-256 `b01dae8a93b02cbfb475c5496583f596063edc02ed8e52fdbabae064b001f8fc` | Producto diario de catálogo 1981-01-01–2025-12-31, 0,1°; 16 436 capas. El archivo carece de coordenada CF `time`; el adquiridor usa fallback explícito de catálogo y recuento de capas | **Adquirido Bronze — validación de adquisición PASS** | Restaurar el ZIP antes de expirar, verificar SHA-256 del original contra manifiesto y preparar AOI oficial; `available_at` causal sigue HOLD por publicación 2026 |
| PISCO-ARNOVIC v1.1 | Run #21 `48423494447` subió los cuatro originales: encabezado, NetCDF de caudal simulado, red fluvial GPKG y cuencas GPKG; artifact ID `16342702670`, 904 711 758 bytes, SHA-256 ZIP `bd5670ef8f617051b760ee95b3afe59aba1cea3baa6cc168bff368254339a959` | 16 436 días, 1981–2025, 11 913 COMID; 13 993 negativos (0,0071465 %) en 195 802 068 finitos; mínimo −905,796875 m³/s | **Adquirido Bronze — `NEGATIVE_VALUES_REVIEW_REQUIRED`; `panel_eligible=false`** | Revisar metodología ARNO/VIC y ruteo RAPID; no recortar, imputar, pasar a Silver ni entrenar mientras no se resuelva la anomalía y el crosswalk hidráulico |
| ERA5-Land | No hay original adquirido; existe script y workflow manual con control de acceso | Reanálisis global horario; periodo y bbox no configurados porque no hay cuenca/AOI aprobada | **Bloqueado por credenciales, aceptación y AOI** | Crear cuenta CDS, aceptar términos, añadir secret \`CDSAPI_KEY\` y suministrar bbox hidrográfica aprobada |
| ANA Pfafstetter (IDEP/GeoIDEP) | Run #21 `48423494447` adquirió capas 7 y 8 de ANA; artifact ID `16343901949`, 202 145 926 bytes, SHA-256 ZIP `5094d2df3cc74fb24d443648c7d202804a19373d7cb1a012f3084ee2f618530b` | 231 entidades por capa, 462 entidades totales y 231 códigos únicos | **Adquirido Bronze — geometría candidata** | Validar AOI/crosswalk cuenca–central con divisorias, conectividad aguas arriba y evidencia de ingeniería; no asignar por nombre o proximidad |
| SENAMHI WFS — inventario geoespacial | Run #21 `48423494447` adquirió ocho capas WFS; artifact ID `16343359614`, 11 171 274 bytes, SHA-256 ZIP `70757567f546b9bec16d4c96c1ffe9245e96797f8d6b45c5a3d91aabf0687389` | 5 343 puntos candidatos; geometría/atributos de inventario, no datos observados | **Adquirido Bronze — inventario, no series** | Descargar/autorizar series históricas aparte; validar estación→cuenca→central y condiciones de reutilización |
| SM2RAIN-ASCAT v2.1.2 | Registro de catálogo; no hay archivos | Catálogo 2007–2022, diario, aprox. 10,2 GB global | **Diferido** | No descargar archivos globales antes de delimitar AOI y mostrar valor incremental frente a PISCO/IMERG |
| GSMaP | Catálogo JAXA; no hay originales | Producto satelital de precipitación; versión/vintage exacta pendiente | **Bloqueado por registro/términos** | Registro JAXA y aceptación de términos/atribución |
| IMERG V07 | Catálogo NASA GPM; no hay originales | 0,1° y 30 min; se debe elegir Early/Late/Final | **Bloqueado por Earthdata** | Cuenta Earthdata Login y autorización de aplicación GES DISC/Earthdata Cloud |
| SEAS5 | Catálogo ECMWF; no hay vintages adquiridos | Pronóstico estacional mensual/ensamble; no es producto de estación | **Pendiente de relevancia** | Confirmar si los lead times cubren D+1/D+3/D+7 y recuperar hindcasts/vintages con issue, miembro y disponibilidad |
| MINEM capacidad instalada | CSV y XLSX originales descargados del artefacto anterior y hashes revalidados en esta auditoría | 482 filas; 198 etiquetas hidráulicas, 146 interconectadas. No es serie temporal. Unidad y vigencia no acreditadas | **Adquirido Bronze** | Ejecutar reconstrucción Silver desde el artefacto anterior; no redescargar |
| MINEM directorio | CSV y XLSX originales descargados y hashes revalidados | 8.840 filas; 8.747 nombres normalizados únicos; 197 filas sin documento; 8 filas con ID duplicado; 4 registros CSV malformados. Incluye entidades que no necesariamente son generadoras | **Adquirido Bronze** | Silver omite contactos y no trata el directorio como registro de generadores |
| OSINERGMIN GIS | GeoJSON original descargado y hash revalidado | Capa 2014 declarada; 125 features, 112 de sistema interconectado. La semántica del campo de caudal y unidades/capacidad presenta límites | **Adquirido Bronze** | Silver informativo; licencia de reutilización y vigencia actual permanecen HOLD |

### Artefacto original MINEM/OSINERGMIN comprobado

- GitHub Actions run: \`47971561569\`
- Artifact ID: \`16128402558\`
- Nombre: \`p02-official-multisource-data\`
- ZIP: 843.817 bytes
- SHA-256 del ZIP: \`60fb7d89531d05c9446e9ec99cfa49afbb2574d6abf8837d4f2c550ad6b82165\`
- Expira: 2027-01-07 02:32:23 UTC
- Descarga: https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/47971561569/artifacts/16128402558

Los SHA-256 de cada original están en los manifiestos entregados dentro del ZIP. La auditoría de esta fase descargó el ZIP y revalidó sus cinco originales. El artefacto original no contiene Silver; el workflow de reconstrucción está separado y no llama a los portales.

## 3. PISCOp v3.0 — precipitación diaria

Producto seleccionado: PISCOp v3.0, NetCDF diario \`PISCOp_d.nc\`, periodo de catálogo 1981–2025 y resolución 0,1°. La publicación científica indica disponibilidad de NetCDF diario y mensual en Figshare y remite al portal de investigadores de SENAMHI. El producto combina observaciones pluviométricas, productos satelitales y procedimientos de relleno; no debe confundirse con aforos observados ni con series originales de las estaciones que aportaron al producto.

El workflow efectivo de adquisición pública es `.github/workflows/p02-public-hydromet-parallel.yml`, que ejecutó el run #21. El adquiridor `scripts/acquire_piscop_v3.py` valida identidad Figshare, tamaño, MD5 y SHA-256. Para el NetCDF sin coordenada CF `time`, acepta el eje únicamente cuando hay una sola dimensión de 16 436 capas y esa dimensión pertenece a la variable gridded; construye el calendario diario 1981-01-01–2025-12-31 desde la cobertura del catálogo y registra `FIGSHARE_SENAMHI_PRODUCT_CATALOGUE_LAYER_COUNT_FALLBACK`. Ejes ambiguos o recuentos incorrectos se rechazan. Las pruebas de contrato cubren el eje CF, el fallback sin CF y ambos rechazos.

El script no escanea todos los píxeles ni crea Silver. Las unidades se leen de los atributos del NetCDF; no se convierten. La disponibilidad histórica \`available_at\` no se deduce de la fecha de descarga actual, de modo que la causalidad del backtest sigue \`HOLD\`. No asigna la grilla a centrales sin AOI y evidencia hidrográfica.

**Adquisición confirmada:** run #21 `48423494447`, artifact `p02-piscop-v3-48423494447` (ID `16343399337`). El ZIP y SHA-256 están registrados en la tabla y en `docs/P02_HYDROLOGY_DATA_ACQUISITION.md`. La verificación de extracción del ZIP en esta sesión no se completó por un fallo de la acción de descarga del conector; los logs de Actions sí muestran el nombre del NetCDF, manifiesto, tamaño y digest del ZIP subido. En el entorno local, revalidar el hash interno del NetCDF contra el manifiesto antes de integrarlo.

## 4. ERA5-Land — reanálisis horario

El workflow \`.github/workflows/era5-land-acquisition.yml\` es manual. Los inputs requieren fecha inicial/final y bbox norte/oeste/sur/este. No existe bbox predeterminada. El proceso se niega a ejecutarse sin la variable de confirmación de aceptación de términos y el secret \`CDSAPI_KEY\`. Divide la petición en ventanas mensuales, valida el eje horario y conserva un NetCDF por mes con manifiesto de fuente y SHA-256.

Variables seleccionadas: temperatura a 2 m, precipitación total, evaporación total/potencial, escorrentía superficial/total según producto y componentes U/V del viento a 10 m. Las unidades reales se recuperan de atributos del NetCDF.

Pasos de habilitación:
1. Crear/usar cuenta de Copernicus Climate Data Store.
2. Abrir https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land y aceptar los términos del dataset.
3. Crear un token API personal siguiendo https://cds.climate.copernicus.eu/en/how-to-api.
4. En GitHub → Settings → Secrets and variables → Actions → New repository secret, crear \`CDSAPI_KEY\` con el token. Nunca guardar el token en Git, notebook, log o manifiesto.
5. Determinar una bbox con evidencia de cuenca aprobada; la cohorte vacía impide elegirla automáticamente.
6. Ejecutar Actions → \`p02-era5-land-acquisition\` → Run workflow; seleccionar \`accept_terms=yes\`, periodo y bbox.

ERA5-Land es reanálisis, no un pronóstico histórico operativo. La descarga hoy no prueba que los valores estuvieran disponibles en el origen histórico. \`available_at\` y su estado causal se mantienen HOLD.

## 5. ANA/SNIRH y SENAMHI estaciones

ANA estaciones observadas: el intento anterior de descargar `OA_Mantaro/SW_Estaciones_Aforo/FeatureServer/0` sigue fallido (37 estaciones descritas por metadata, no adquiridas). Esto es independiente de la adquisición posterior de polígonos nacionales Pfafstetter: el run #21 descargó las capas 7 y 8 del FeatureServer IDEP/GeoIDEP de ANA (231 entidades por capa). Los polígonos son AOI candidatos, no aforos ni una asociación automática de centrales. La ficha de fuente identifica a ANA como publicador y declara “Sin restricciones de uso”; aun así, el crosswalk cuenca→central exige evidencia hidrográfica e ingeniería.

SENAMHI estaciones observadas: siguen pendientes las series históricas por estación/variable y su `available_at`; el run #21 solo adquirió un inventario geoespacial WFS de 5 343 puntos candidatos en ocho capas. El inventario no contiene valores de precipitación, temperatura, nivel ni caudal. La descarga de observaciones requiere cuenta/API autorizada, selección de estación/variable y conservación de ficha, serie original y condiciones de uso.

Cuando los originales estén descargados, se importan sin tocar los bytes:

\`\`\`powershell
python scripts/import_institutional_export.py --source ana --file "C:/data/ana_export.csv" --metadata "C:/data/ana_metadata.json"
python scripts/import_institutional_export.py --source senamhi --file "C:/data/senamhi_export.csv" --metadata "C:/data/senamhi_metadata.json"
\`\`\`

El JSON de metadatos debe documentar timestamps reales de solicitud/descarga, periodos recibido/pedido, estación, cuenca, variable, unidad, frecuencia, URL y licencia. El normalizador Silver actual soporta CSV/TXT y exige columnas inequívocas de \`event_time\` y \`available_at\`. No sustituir \`available_at\` por \`retrieved_at\`; no convertir trazas a cero; no imputar faltantes. XLSX/NetCDF necesita parser específico.

## 6. Reutilización MINEM/OSINERGMIN y reconstrucción Silver

No ejecutar \`scripts/ingest_official_sources.py --source all\`: ese comando descarga nuevamente ambos proveedores. El workflow dedicado \`.github/workflows/rebuild-existing-multisource-silver.yml\` restaura el artefacto histórico \`p02-official-multisource-data\` desde run \`47971561569\`, vuelve a validar los cinco originales y ejecuta \`build_static_multisource_silver.py\`. Publica artefactos separados para OSINERGMIN, MINEM capacidad, MINEM directorio y auditoría del crosswalk.

La normalización Silver existente conserva:
- SHA-256 de cada original de Bronze;
- capacidad MINEM como valor de origen sin imponer unidad/periodo de validez;
- metadatos empresariales con campos de contacto suprimidos;
- vintage/limitaciones OSINERGMIN, discrepancias de coordenadas y campos de unidades no confirmadas;
- pares MINEM–OSINERGMIN por nombre normalizado solo como \`CANDIDATE\`, no \`VALIDATED\`.

Ejecutar en Actions → \`p02-rebuild-existing-minem-osinergmin-silver\` → Run workflow; mantener \`source_run_id=47971561569\`. No ejecutar \`p02-multisource-ingestion\`.

## 7. Fuentes complementarias: utilidad, acceso y coste

- **SM2RAIN-ASCAT:** producto satelital diario de precipitación. El release global v2.1.2 es del orden de 10,2 GB para 2007–2022. Duplica en parte el papel de PISCO/IMERG y obliga a descargar archivos globales. Se difiere hasta que AOI y análisis comparativo muestren mejora incremental. Debe confirmarse licencia exacta del registro Zenodo antes de reutilizar.
- **GSMaP:** precipitación satelital horaria de JAXA; requiere registro y aceptar términos JAXA, con atribución. No se descargó porque la cuenta/aceptación no está disponible y aún falta AOI validada. Coste monetario no declarado para la descarga de investigación, pero hay coste administrativo de registro y condiciones.
- **IMERG V07:** 30 min/0,1°. Acceso mediante Earthdata Login y autorización de la aplicación GES DISC/Earthdata Cloud. La elección Early/Late/Final altera latencia y disponibilidad; Final tiene mayor retraso. No se descargó sin credenciales. Debe fijarse un único vintage para comparar.
- **SEAS5 / SEAS5.1:** único producto de la lista que es pronóstico estacional. Su utilidad marginal para D+1/D+3/D+7 es dudosa sin hindcasts y vintages archivados alineados. Requiere emisión, miembro, fecha válida y available_at. Diferido hasta demostrar cobertura de lead times y reconstrucción causal.
- **PISCO:** priorizado como precipitación diaria areal con periodo largo y cobertura regional pertinente.
- **ERA5-Land:** complementa precipitación con temperatura, evaporación, runoff y viento horarios, pero es reanálisis y no puede presentarse como forecast histórico disponible en el origen.

## 8. Descarga y extracción en Windows/PyCharm

Desde GitHub → Actions, abrir el run finalizado y descargar el ZIP del artefacto correspondiente. Para PISCO/ERA5 usar la carpeta temporal primero:

\`\`\`powershell
$zip = "$env:USERPROFILE\Downloads\p02-pisco-v3-<run_id>.zip"
$dest = ".\restore_pisco"
Expand-Archive -LiteralPath $zip -DestinationPath $dest
Get-ChildItem -Recurse $dest
\`\`\`

Verificar el hash antes de copiar:

\`\`\`powershell
Get-FileHash ".\restore_pisco\data\raw\pisco\PISCOp_d_v3.0_1981-2025.nc" -Algorithm SHA256
\`\`\`

Comparar exactamente el valor con \`raw.sha256\` en \`piscop_v3_daily.json\`. Luego copiar a \`data/raw/pisco\` y \`data/manifests/pisco\` en la raíz del repositorio. No sobrescribir originales: comparar antes si el destino ya existe.

MINEM/OSINERGMIN: extraer artefactos correspondientes a \`data/raw/external\`, \`data/manifests/external\` y \`data/interim/external/silver\`, sin mezclar Silver con Bronze. Los archivos bajo \`data/raw\` están ignorados por Git deliberadamente; no forzar su seguimiento.

Los artifacts del run #21 tienen retención de 14 días y expiran el 23-dic-2026 UTC. Descarga ahora los originales a almacenamiento local u object storage institucional versionado, conserva URI, SHA-256 y manifiestos, y revalida cada hash. No versionar los NetCDF/GPKG pesados en Git.

## 9. Puertas científicas que siguen cerradas

1. Cohorte de centrales/unidades aprobada: falta.
2. COES medidor→unidad→central y frontera de medición: HOLD.
3. ANA/SENAMHI estación→cuenca→central: HOLD.
4. Unidades, frecuencia y estadístico de cada serie: usar solo metadatos de origen.
5. \`event_time\` / \`available_at\` y política de publicación: sin inferir.
6. Grillas PISCO/ERA5: AOI/aggregación/crosswalk pendientes.
7. Licencias OSINERGMIN/ANA/SENAMHI y otros releases: revisar por recurso.
8. Gold y entrenamiento: no autorizados; no se ejecutan en esta fase.


## 10. Resultados efectivamente producidos en Actions

### Silver MINEM/OSINERGMIN

La ejecución \`47983976262\` finalizó **SUCCESS**. Restauró el artefacto histórico \`47971561569\` y validó los cinco originales contra el manifiesto antes de construir Silver. No ejecutó \`ingest_official_sources.py\` ni solicitó datos a los portales.

| Artefacto | Artifact ID | ZIP (bytes) | SHA-256 ZIP | Contenido principal |
|---|---:|---:|---|---|
| \`p02-osinergmin-bronze-silver-47983976262\` | 16134445491 | 28.452 | \`c06e64560dc7b9cabe7d6c2ad0930bde9e9ac6303e022c9c86fb9af8e15d4a27\` | GeoJSON Bronze, manifiesto, Silver GIS, informe de calidad |
| \`p02-minem-capacity-bronze-silver-47983976262\` | 16134221622 | 50.527 | \`85f2c6335f15c7b339fe13961948ec88ae54d7f203017abd308b4fa871cd272b\` | CSV/XLSX Bronze, manifiestos, Silver de capacidad |
| \`p02-minem-company-directory-bronze-silver-47983976262\` | 16134350931 | 986.200 | \`09ceed3ee1a289164b03ac86c71b4b8e787880d81834f2c97081ade5753d8d66\` | CSV/XLSX Bronze, manifiestos, Silver con contactos suprimidos |
| \`p02-multisource-crosswalk-audit-47983976262\` | 16133168407 | 1.926 | \`62116c982ceeddd03b93b2a7fe61c0265869cd0a82fa1bd46cfe01b3c48bfaa6\` | Crosswalk candidates, Silver manifest y quality report |

Los cuatro artefactos expiran el **2027-01-07 UTC**. Descárgalos antes de esa fecha.

### Hashes SHA-256 de originales y salidas Silver

| Proveedor/dataset | Archivo original (bytes) | SHA-256 original | Silver (bytes) | SHA-256 Silver |
|---|---|---|---:|---|
| OSINERGMIN GIS 2014 | \`osinergmin_hydro_plants_2014.geojson\` (80.699) | \`259c7ee0855bbcd0a024a4ce88c9751e8e3d16f93b6d47c664d551bd17cbba05\` | \`silver_osinergmin_hydro_inventory.csv\` (90.066) | \`d00e214f7af4c0aa37b793759d4f0f4686e4c300273646f02b26ca32f73c395b\` |
| MINEM capacidad | CSV (46.337) | \`769b44e96f99bfd0abaa13d7aa666420dd78e2a5addb4e46fadb08719dcb01ff\` | \`silver_minem_installed_capacity.csv\` (167.279) | \`d1e59774ba64f613b69bda96219d6bdc39a19ef5a85ae3ab7ba9d464952a405b\` |
| MINEM capacidad | XLSX (29.448) | \`312133070be63e535cc6c84f4c29aff79ec9f3a835e6b1f5ed0b89fba9573e17\` | Igual salida Silver anterior | \`d1e59774ba64f613b69bda96219d6bdc39a19ef5a85ae3ab7ba9d464952a405b\` |
| MINEM directorio | CSV (725.041) | \`7312f06cb138a5bbb712c37d130f9a1939a6222fda7e6b7d4a02715bd69ab9ca\` | \`silver_minem_company_directory_redacted.csv\` (2.447.246) | \`30fa61e2598de7b95fc7d74ccdbb6c8e21b2bd731689277b94b283fa2150220e\` |
| MINEM directorio | XLSX (536.847) | \`d026730d3a22327fd47d79d7db9a97d941fcabd80ed5ec84e2b4238d84e9fa97\` | Igual salida Silver anterior | \`30fa61e2598de7b95fc7d74ccdbb6c8e21b2bd731689277b94b283fa2150220e\` |

Silver manifest SHA-256: \`silver_manifest.json\` and report are included in each source artifact. Shared Silver output checksums recorded by that manifest:
- \`crosswalk_minem_osinergmin_candidates.csv\`: \`784aa7854a857961bbe6d8833d93025c05a6ce59fa4507b26f59b7a55fd27328\`
- \`quality_report.json\`: \`d17f0fed56aa60ab111885434df15267414e4fab17913f389b553260c0897ea6\`

### Interpretación de los controles de calidad

- Bronze: 5/5 originales verificados por SHA-256.
- MINEM capacidad: 482 filas; 198 hidráulicas según etiqueta de origen (146 interconectadas y 52 aisladas); unidad **UNVERIFIED**, vigencia temporal no proporcionada.
- MINEM directorio: 8.840 filas; 8.747 nombres normalizados únicos; 197 sin número de documento; 8 filas marcadas como duplicados de documento; 4 registros CSV malformados; campos de contacto ausentes del Silver.
- OSINERGMIN: 125 features; 112 sistema interconectado y 13 aislados; vintage declarado 2014; 1 capacidad instalada faltante, 3 valores fuera de escala (>1000 en unidad fuente no verificada), 3 capacidades efectivas faltantes y 11 caudales faltantes. La capa incluye fecha de puesta en operación hasta 2025 aunque se declara vintage 2014, limitación que debe aclararse.
- Crosswalk: 0 pares por nombre normalizado y 0 relaciones verificadas. No se infiere ninguna asociación MINEM–OSINERGMIN ni planta–cuenca.
- Estado global: \`SILVER_BUILT_WITH_EXPLICIT_SEMANTIC_HOLDS\`. Gold y entrenamiento permanecen desautorizados.

### PISCO — intento anterior bloqueado, superado por run #21

Run \`47983785287\`, artifact \`16133671559\`, ZIP SHA-256 \`660444110eb2a424e725071fca47ed8ae85599ec7d5e5a163869cbff2eca077a\`, 496 bytes: únicamente contiene \`manifests/pisco/acquisition_status.json\` con \`BLOCKED_OR_FAILED\`. No existe original NetCDF en ese artefacto. Motivo: el API Figshare no devolvió licencia explícita en detalle de artículo ni de versión. Requiere aclaración escrita del SENAMHI o corrección del registro Figshare.

### Hidrometeorología pública — adquisición confirmada en run #21

Run: https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48423494447  
Rama: `feature/coes-meter-export-ingestion-gate`  
Commit ejecutado: `7cc112fbc1c105b8a6463f08430364ed95949aa7`  
Estado del job `acquire`: **SUCCESS**. Los cuatro pasos de adquisición, los cuatro uploads y la compuerta final terminaron correctamente. Los ZIP tienen retención hasta el 23-dic-2026 UTC.

| Artefacto | Artifact ID | ZIP (bytes) | SHA-256 ZIP |
|---|---:|---:|---|
| `p02-piscop-v3-48423494447` | 16343399337 | 1 568 826 016 | `b01dae8a93b02cbfb475c5496583f596063edc02ed8e52fdbabae064b001f8fc` |
| `p02-pisco-arnovic-v1-1-48423494447` | 16342702670 | 904 711 758 | `bd5670ef8f617051b760ee95b3afe59aba1cea3baa6cc168bff368254339a959` |
| `p02-ana-pfafstetter-48423494447` | 16343901949 | 202 145 926 | `5094d2df3cc74fb24d443648c7d202804a19373d7cb1a012f3084ee2f618530b` |
| `p02-senamhi-station-inventory-48423494447` | 16343359614 | 11 171 274 | `70757567f546b9bec16d4c96c1ffe9245e96797f8d6b45c5a3d91aabf0687389` |

Los logs del job registran en ARNOVIC los cuatro archivos originales: `PISCO_ARNOVIC_v1.1_header_info.txt`, `PISCO_ARNOVIC_v1.1.nc`, `riv_pisco_arnovic_v1.1.gpkg` y `cat_pisco_arnovic_v1.1.gpkg`. El escaneo de la matriz `flow` encontró 13 993 valores negativos; no se modificaron ni recortaron.

**Interpretación:** PISCOp y ARNOVIC son productos grillados/modelados, no aforos de estaciones del SEIN. ANA-Pfafstetter y SENAMHI WFS son geometría e inventarios, no series medidas. La adquisición Bronze está cerrada, pero la admisión Silver/Gold requiere AOI/crosswalk verificable, revisión de calidad, disponibilidad histórica y derechos de uso. No existe autorización para entrenamiento.