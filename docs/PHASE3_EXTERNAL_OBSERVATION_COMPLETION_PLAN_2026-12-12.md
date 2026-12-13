# P02 — plan de cierre de datasets externos (12-dic-2026)

## Alcance y continuidad

Esta rama parte de `feature/coes-meter-export-ingestion-gate`. No vuelve a adquirir ni modifica COES, PISCOp v3.0, PISCO-ARNOVIC v1.1, ANA Pfafstetter ni el inventario WFS de SENAMHI. Reutiliza los RAW, manifests y Silver existentes por sus hashes y recetas.

El objetivo de este incremento es cerrar la adquisición de las observaciones hidrometeorológicas que faltan y dejar preparado el uso de ERA5-Land sin duplicar infraestructura. Los artefactos adquiridos previamente deben restaurarse desde GitHub Actions con el manifest correspondiente; no se deben volver a descargar.

## Estado de partida comprobado

La evidencia de ejecución de 2026-12-12 reporta:
- 2,266 registros de inventario ANA y 5,343 registros de inventario SENAMHI.
- 231 AOI Pfafstetter disponibles.
- 2,250 candidatos ANA y 5,321 candidatos SENAMHI dentro de polígonos.
- Cero exportaciones históricas de observaciones ANA.
- Cero exportaciones históricas de observaciones SENAMHI.
- Cero crosswalks validados estación-cuenca, cuenca-central y central-planta.
- ERA5-Land no adquirido ni materializado.
- PISCOp y PISCO-ARNOVIC ya materializados; no repetir esas etapas.
- El target/modelado continúa bloqueado por requisitos propios de COES y no es objeto de este incremento.

## Orden de ejecución

### A. Reutilización e inventario

1. Restaurar los artefactos exitosos del workflow público y del workflow central.
2. Verificar SHA-256 de originales, manifests y salidas Silver.
3. Verificar hashes de AOI Pfafstetter y los inventarios ANA/SENAMHI.
4. Reutilizar Silver si su recipe/input hashes coinciden. No forzar reconstrucción general.
5. Generar la cola station-observation existente por variable y periodo solicitado; el inventario por sí solo no genera observaciones.

### B. ANA — observaciones hidrométricas

La adquisición de observaciones ANA es una dependencia externa real. No existe una serie histórica obtenida en la evidencia local inspeccionada.

Canales a utilizar:
- SNIRH/ONRH: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
- Reportes ONRH: https://snirh.ana.gob.pe/onrh/Reportes.aspx?R=PRIOS
- SADHO: https://snirh.ana.gob.pe/sadho/
- Contacto operativo ya documentado: snirh@ana.gob.pe

Solicitar/exportar únicamente estaciones priorizadas en el plan de centrales, inicialmente variables de caudal/aforo, nivel de río y nivel/volumen de embalse cuando estén disponibles. Para cada original conservar:
- Código exacto y nombre fuente de estación.
- Variable/parámetro y unidad declarada.
- Frecuencia, periodo pedido y periodo recibido.
- Zona horaria y convención de timestamp.
- Flags/códigos de calidad y faltantes.
- Marca de publicación/disponibilidad si el proveedor la expone.
- URL/canal, instante de adquisición, condiciones de uso y SHA-256.

Registrar cada archivo con:
```powershell
python scripts/import_institutional_export.py --source ana --file <EXPORT_ORIGINAL.csv> --metadata <ANA_METADATA.json>
```

La metadata debe documentar `basin_id: UNRESOLVED` mientras ANA no publique una relación inequívoca; el adaptador exige la clave y acepta su estado no resuelto explícito. La relación estación-cuenca debe resolverse mediante evidencia hidrográfica/documental y el validador institucional existente. No usar nearest-neighbour como vínculo validado.

### C. SENAMHI — observaciones de estaciones

El inventario público WFS ya está adquirido; no re-adquirirlo para fingir series. Obtener por estación/variable los CSV oficiales mediante:
- Portal/Observatorio: https://observatorio.senamhi.gob.pe/investigadores/
- Descarga histórica: https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos
- API REST: cuenta aprobada, API key y allowlist IP, cuando se use esa vía.
- Alternativa local ya integrada: Garúa 0.32.0. El usuario completa interactivamente los retos del navegador cuando aparezcan; no se automatiza ni elude autenticación/Turnstile.

Procedimiento:
1. Buscar con Garúa las estaciones pertinentes y verificar código oficial, tipo, estado y periodo en la ficha.
2. Preparar un JSON independiente por estación y variable a partir de `templates/senamhi_garua_request_template.json`.
3. Mantener unidad, frecuencia, zona horaria, fecha de evento y términos de uso como valores de fuente, no inferidos.
4. Descargar el periodo más amplio realmente ofrecido, registrando cobertura recibida.
5. Importar por `scripts/acquire_senamhi_garua_export.py`; después inspeccionar columnas originales y normalizar.

Instalación y búsqueda:
```powershell
python -m pip install "garua==0.32.0"
garua --health
garua --search Mantaro
garua --search Huaytapallana
garua --search La Oroya
garua --search Machupicchu
```

Descarga por el wrapper:
```powershell
python scripts/acquire_senamhi_garua_export.py --station <CODIGO_EXACTO> --metadata data/requests/senamhi/<CODIGO>_<VARIABLE>.json
```

El periodo 1981-01-01 a 2025-12-31 del template es una solicitud tentativa, no una afirmación de que la estación lo cubra. Editarlo a partir de la cobertura real indicada por SENAMHI. Crear un request por variable; no mezclar precipitación, Tmax y Tmin si el proveedor entrega unidades/frecuencias distintas.

### D. Normalización institucional ANA/SENAMHI

Inspeccionar los encabezados originales antes de ejecutar la normalización. Un CSV por variable/estación:
```powershell
python scripts/normalize_institutional_export.py --manifest <MANIFEST_RAW> --observed-at-column <COLUMNA_FECHA> --value-column <COLUMNA_VALOR> --source-timezone America/Lima
```

Agregar `--available-at-column` solo cuando esa columna sea fuente-nativa y esté documentada. Si no existe, Silver se puede construir para perfilado, pero `available_at` queda vacío y la serie no es elegible para evaluación causal. No sustituirlo por `retrieved_at_utc` ni por `observed_at`.

Para series con códigos de traza, faltantes o banderas especiales, conservar el código fuente y configurar explícitamente `--trace-code`/códigos faltantes si el parser lo admite; no transformar traza en cero. No convertir unidades ni imputar registros ausentes.

Construir el panel institucional candidato solo después de revisar el crosswalk:
```powershell
python scripts/build_institutional_station_panel_silver.py --normalized-silver <SILVER_CSV> --normalizer-sidecar <SIDECAR_JSON> --crosswalk data/interim/institutional_crosswalk/institutional_crosswalk.csv
```

### E. ERA5-Land — reanálisis horario

Reutilizar, sin duplicar:
- `scripts/acquire_era5_land.py`
- `.github/workflows/era5-land-acquisition.yml`

El adquiridor ya solicita siete variables: temperatura 2 m, precipitación total, evaporación total y potencial, escorrentía y componentes U/V del viento 10 m. Solicita NetCDF horario por mes, verifica el eje temporal, guarda SHA-256 y manifiesto inmutable y reutiliza meses cuyos hashes y request fingerprints coinciden.

Dependencias antes de ejecutar:
1. Cuenta Copernicus CDS.
2. Aceptación manual de términos del producto ERA5-Land en CDS.
3. Secret de repositorio `CDSAPI_KEY`; nunca almacenarlo en archivos, logs, notebooks ni commits.
4. AOI/BBOX derivada de una cuenca aprobada y revisada. No inventar una bbox de Mantaro ni usar una extensión nacional desproporcionada.

Workflow manual: `.github/workflows/era5-land-acquisition.yml`, con `accept_terms=yes`, fechas y límites N/W/S/E de la AOI aprobada. Se conserva artefacto separado por run. La reanálisis no equivale a un forecast vintage. `available_at` permanece nulo y causal backtest HOLD hasta probar disponibilidad/release histórica.

Variables nativas y unidades se leen del NetCDF real. No se convierten automáticamente acumulaciones a tasas ni se interpreta evaporación sin revisar signos y convenciones ECMWF. La integración espacial exige el mismo AOI/versionado que PISCOp, sin sustituir IDs de celda por central.

## Criterio de cierre de adquisición

Una fuente solo se etiqueta ACQUIRED cuando existen bytes originales y manifest con SHA-256. Una observación solo se etiqueta NORMALIZED cuando se verifica esquema/tiempo/unidad y existe Silver con sidecar. Una estación solo se vincula a cuenca/central cuando el crosswalk tiene evidencia documental/hidrográfica, versión y revisión.

Los estados son independientes:
- `ACQUIRED_RAW`: bytes fuente y manifest.
- `BUILT_SILVER_PROFILE_ONLY`: Silver normalizado, disponibilidad todavía no establecida.
- `CROSSWALK_CANDIDATE`: asociación espacial o nominal no validada.
- `CROSSWALK_VALIDATED`: relación aprobada y evidenciada.
- `PANEL_CANDIDATE`: datos utilizables como covariable candidata.
- `GOLD_AUTHORIZED`: requiere todos los controles científicos, temporales y derechos; no se activa en este incremento.

## No hacer

- No descargar COES de nuevo.
- No volver a descargar PISCOp, PISCO-ARNOVIC, Pfafstetter o WFS SENAMHI si artefactos/manifests válidos ya existen.
- No ejecutar el pipeline integral si basta con restaurar y normalizar fuentes nuevas.
- No asumir AOI, basin_id, unidad, frecuencia, timezone ni available_at.
- No habilitar Gold o entrenamiento como efecto de completar adquisición.
- No presentar ERA5-Land como pronóstico histórico archivado.

## Validación de cierre

Al integrar las observaciones nuevas:
1. Auditar cada manifest y SHA-256.
2. Comparar cobertura solicitada/recibida y completitud por estación-variable.
3. Ejecutar las pruebas de importación/normalización/crosswalk.
4. Rehacer únicamente paneles Silver afectados.
5. Actualizar el inventario de adquisiciones con conteos reales, periodos, hashes y estados.
6. Ejecutar quality CI y el test temporal pertinente.
7. Dejar explícitas las fuentes que siguen bloqueadas por permisos, disponibilidad o AOI.
