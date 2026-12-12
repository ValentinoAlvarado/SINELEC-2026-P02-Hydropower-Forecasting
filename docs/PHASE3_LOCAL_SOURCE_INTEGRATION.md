# P02 — restauración e integración local de fuentes multifuente

## MINEM / OSINERGMIN: adquisición reutilizada

Los cinco originales fueron adquiridos por GitHub Actions #17 y sus SHA-256 están registrados en:

- `data/manifests/external/phase3_20261208_official_multisource_artifact.json`
- Auditoría: `docs/evidence/MINEM_OSINERGMIN_ACQUISITION_AUDIT_2026-12-08.md`

No hay que repetir la descarga. El artefacto `p02-official-multisource-data` tiene cinco originales (dos MINEM capacidad, dos MINEM directorio y un GeoJSON OSINERGMIN). El script local `scripts/prepare_phase3_static_silver.py`:

1. Busca esos mismos bytes en `restore_phase3/`, `restore_minem_capacity/`, `integration-inspection/`, `integration-inspection.zip` y `data/raw/external/`.
2. Verifica tamaño y SHA-256 contra el manifiesto versionado.
3. Coloca los originales sin alterar en `data/raw/external/`; si el archivo canónico ya existe y coincide, lo reutiliza. Si existe con otro hash, no lo sobrescribe.
4. Escribe `data/manifests/external/multisource_ingestion_summary.json`, que consume el Silver builder existente.
5. Construye `data/interim/external/silver/` o devuelve `REUSED_VALID_SILVER` cuando los hashes de las entradas y salidas coinciden.

El script no hace peticiones de red. Si falta un original, informa el archivo y termina en HOLD; no intenta volver a descargarlo.

Ejecución:

```powershell
& .\.venv\Scripts\python.exe scripts\prepare_phase3_static_silver.py
```

Se pueden añadir raíces locales si la restauración está en otra carpeta:

```powershell
& .\.venv\Scripts\python.exe scripts\prepare_phase3_static_silver.py --search-dir "RUTA_LOCAL_EXISTENTE"
```

No se borran ni modifican las carpetas de restauración. Los RAW canónicos y Silver quedan en sus rutas normales ignoradas por Git.

## Alcance científico de MINEM / OSINERGMIN Silver

- MINEM capacidad: 482 registros de inventario, 198 con etiqueta hidráulica. La unidad de `POTENCIA_INSTALADA` y la vigencia temporal no están documentadas; no se promueve a `effective_capacity_mw`.
- MINEM directorio: es un directorio sectorial (principalmente mineras e hidrocarburos), no un padrón de generadores. Los campos de contacto no pasan a Silver.
- OSINERGMIN: 125 centrales de una capa descrita como vintage 2014. La escala de `POT_INST`, la contradicción temporal de `PUEST_OPER` y la licencia siguen en revisión.
- El cruce exacto de nombre normalizado MINEM–OSINERGMIN se conserva como `CANDIDATE`; no se interpreta como identidad física validada.

Por tanto, este Silver aporta inventario y atributos contextuales candidatos, no target ni series temporales observadas.

## ANA: catálogos y series observadas son productos distintos

Los archivos bajo `data/manifests/ana/` pueden documentar inventarios geográficos de estaciones. El catálogo ANA/IDEP nacional y la capa Mantaro descrita con 37 estaciones no contienen mediciones históricas de caudal por sí mismos.

Las series observadas deben provenir de exportaciones SNIRH/ONRH/ANDREA autorizadas y aportar estación, cuenca, variable, unidad, frecuencia, periodo, códigos de calidad, `observed_at` y evidencia de `available_at`. El importador local existente es `scripts/import_institutional_export.py --source ana`; el normalizador existente es `scripts/normalize_institutional_export.py`. No se automatiza autenticación ni se inventa una columna de disponibilidad.

## SENAMHI: observaciones de estación

Las observaciones históricas diarias requieren la cuenta autorizada y exportación por estación/variable. El adaptador `--source senamhi` registra el original y su manifiesto; no hace scraping ni intenta eludir autenticación.

Las variables priorizadas son precipitación, Tmax y Tmin. Se necesitan ficha de estación, unidades, frecuencia, periodo, códigos de faltantes, fecha de recuperación y condiciones de uso. Una descarga actual no demuestra disponibilidad histórica para un backtest: `available_at` debe tener fundamento documental.

## Productos grillados y otras fuentes

- PISCOp v3 diario es una fuente pública de precipitación, pero el NetCDF (~1.5 GB) no debe adquirirse/procesarse hasta definir cuenca/AOI, agregación espacial y política de disponibilidad histórica.
- ERA5-Land es reanálisis y requiere cuenta CDS/AOI; no se trata como pronóstico archivado.
- IMERG requiere acceso Earthdata y selección Early/Late/Final con latencias distintas.
- SEAS5 solo aporta predicción si se recuperan vintages históricos con `issue_time`, `available_at` y `valid_time`.

## Decisión operativa

Procesar ahora los originales MINEM/OSINERGMIN ya disponibles y perfilar los catálogos ANA existentes. No fabricar observaciones hidro-meteorológicas donde aún no existen exportaciones. El próximo incremento temporal de ANA/SENAMHI se hace desde archivos locales autorizados y conserva sus hashes, tiempos de evento/disponibilidad y metadatos.
