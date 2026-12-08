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
| ANA/SNIRH | No hay original; existen adaptador e importador institucional | Sin estación, ficha, variable o serie recibida | **Bloqueado por exportación** | Exportar ficha y serie oficiales desde SNIRH y adjuntar condiciones/licencia |
| SENAMHI estaciones | No hay original; existen adaptador e importador | Sin estación/serie recibida | **Bloqueado por cuenta y selección** | Acceder con cuenta autorizada al servicio histórico, elegir estación/variable y descargar ficha, serie y términos |
| PISCOp v3.0 | El downloader y workflow están añadidos. Aún exige un run exitoso y un artefacto cuyo original SHA-256 se revalide | Catálogo: precipitación diaria 1981-01-01–2025-12-31, 0,1°. Es grilla nacional/transfronteriza; no es una colección de estaciones original | **Pendiente de verificación del run** | Revisar \`p02-pisco-v3-<run_id>\`; solo declarar adquirido si tiene NetCDF original y manifiesto con SHA-256 |
| ERA5-Land | No hay original adquirido; existe script y workflow manual con control de acceso | Reanálisis global horario; periodo y bbox no configurados porque no hay cuenca/AOI aprobada | **Bloqueado por credenciales, aceptación y AOI** | Crear cuenta CDS, aceptar términos, añadir secret \`CDSAPI_KEY\` y suministrar bbox hidrográfica aprobada |
| SM2RAIN-ASCAT v2.1.2 | Registro de catálogo; no hay archivos | Catálogo 2007–2022, diario, aprox. 10,2 GB global | **Diferido** | No descargar archivos globales antes de delimitar AOI y mostrar valor incremental frente a PISCO/IMERG |
| GSMaP | Catálogo JAXA; no hay originales | Producto satelital de precipitación; versión/vintage exacta pendiente | **Bloqueado por registro/términos** | Registro JAXA y aceptación de términos/atribución |
| IMERG V07 | Catálogo NASA GPM; no hay originales | 0,1° y 30 min; se debe elegir Early/Late/Final | **Bloqueado por Earthdata** | Cuenta Earthdata Login y autorización de aplicación GES DISC/Earthdata Cloud |
| SEAS5 | Catálogo ECMWF; no hay vintages adquiridos | Pronóstico estacional mensual/ensamble; no es producto de estación | **Pendiente de relevancia** | Confirmar si los lead times cubren D+1/D+3/D+7 y recuperar hindcasts/vintages con issue, miembro y disponibilidad |
| MINEM capacidad instalada | CSV y XLSX originales descargados del artefacto anterior y hashes revalidados en esta auditoría | 482 filas; 198 etiquetas hidráulicas, 146 interconectadas. No es serie temporal. Unidad y vigencia no acreditadas | **Adquirido Bronze** | Ejecutar reconstrucción Silver desde el artefacto anterior; no redescargar |
| MINEM directorio | CSV y XLSX originales descargados y hashes revalidados | 8.840 filas; 8.750 nombres normalizados únicos; 197 filas sin documento y 4 filas con ID duplicado; cuatro registros CSV irregulares. Incluye compañías que no necesariamente son generadoras | **Adquirido Bronze** | Silver debe omitir contactos y no tratar el directorio como registro de generadores |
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

El workflow \`.github/workflows/pisco-v3-acquisition.yml\` se dispara manualmente y al introducirse cambios en su downloader/configuración. Consulta el registro Figshare, identifica el fichero diario por nombre y comprueba la licencia de los metadatos del propio archivo antes de transferir datos. Solo permite CC BY 4.0 o CC0; si la licencia falta o difiere, escribe un estado \`BLOCKED_OR_FAILED\` y sale sin descargar. Después verifica el tamaño y MD5 publicados por Figshare, calcula SHA-256 y verifica que el NetCDF tenga coordenada diaria continua entre los límites declarados.

El script no escanea todos los píxeles ni crea Silver. Las unidades se leen de los atributos del NetCDF; no se convierten. La disponibilidad histórica \`available_at\` no se deduce de la fecha de descarga actual, de modo que la causalidad del backtest sigue \`HOLD\`. No asigna la grilla a centrales sin AOI y evidencia hidrográfica.

**Artefacto esperado:** \`p02-pisco-v3-<run_id>\`. La existencia del workflow/script no equivale a adquisición. La tabla de resultados de la ejecución debe completarse solo después de descargar el artefacto y verificar el SHA-256 del original.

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

ANA: el observatorio permite explorar información por unidad hidrográfica/capas, pero no se ha probado un endpoint masivo estable ni existe una estación seleccionada de forma justificada. Se requiere exportar ficha y serie con estación, río, unidad hidrográfica, variable, unidad, frecuencia, periodo, datum/coordenadas cuando corresponda, URL/método y licencia.

SENAMHI: la descarga histórica de series requiere registro/cuenta autorizada. Se requiere seleccionar la estación y variable y preservar ficha, serie original y condiciones de uso. No existe aún cuenta/credencial ni estación escogida.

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

Los artifacts de GitHub Actions tienen retención temporal (30 días en los workflows nuevos). Descargar al entorno local o moverlos a almacenamiento de objetos institucional con versionado antes de la expiración. Para archivos globales de varios GB, utilizar object storage con versionado, URI, SHA-256 y manifiesto; no versionar grandes NetCDF en Git.

## 9. Puertas científicas que siguen cerradas

1. Cohorte de centrales/unidades aprobada: falta.
2. COES medidor→unidad→central y frontera de medición: HOLD.
3. ANA/SENAMHI estación→cuenca→central: HOLD.
4. Unidades, frecuencia y estadístico de cada serie: usar solo metadatos de origen.
5. \`event_time\` / \`available_at\` y política de publicación: sin inferir.
6. Grillas PISCO/ERA5: AOI/aggregación/crosswalk pendientes.
7. Licencias OSINERGMIN/ANA/SENAMHI y otros releases: revisar por recurso.
8. Gold y entrenamiento: no autorizados; no se ejecutan en esta fase.
