# ANA y SENAMHI: observaciones de estaciones → Silver

El código de importación y normalización está implementado. La adquisición de las series históricas requiere exportaciones oficiales descargadas por el usuario; este flujo no inicia sesión, no automatiza credenciales ni extrae endpoints privados.

## Portales de origen

- ANA / SNIRH: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
- SENAMHI / descarga de datos hidrometeorológicos: https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos

Un catálogo de estaciones identifica ubicaciones y metadatos; no equivale a mediciones históricas de caudal, nivel, precipitación o temperatura. Descarga por estación y variable los archivos originales disponibles/autorizados.

## Registrar el original

Prepara un JSON de metadatos con, como mínimo, los siguientes campos (los valores deben provenir del archivo/portal y no de una inferencia):

- station_id y, cuando esté oficialmente determinado, basin_id.
- variable, declared_unit y declared_frequency.
- requested_start, requested_end, received_start y received_end.
- requested_at_utc y retrieved_at_utc con zona horaria.
- source_url, access_method, license_status y source_timezone IANA.
- period_evidence: cómo se comprobó el periodo que contiene el archivo.

El adaptador ANA exige station_id y basin_id. Si el portal no publica cuenca, documenta explícitamente basin_id como UNRESOLVED; no completes una cuenca por proximidad nominal. El adaptador SENAMHI exige el código de estación y la variable explícita. El importador registra el SHA-256 y conserva los bytes originales sin modificaciones.

Comando para ANA:

    python scripts/import_institutional_export.py --source ana --file <EXPORT_ORIGINAL.csv> --metadata <ANA_METADATA.json>

Comando para SENAMHI:

    python scripts/import_institutional_export.py --source senamhi --file <EXPORT_ORIGINAL.csv> --metadata <SENAMHI_METADATA.json>

La salida imprime el manifiesto y almacena el original en data/raw/external/<source_id>/ y el manifiesto en data/manifests/external/<source_id>/. No incluyas archivos RAW grandes ni credenciales en Git.

## Normalizar una variable

Inspecciona primero los nombres de columnas del CSV/TXT original. Ejecuta una normalización por cada variable y exportación. Los nombres de columnas se pasan explícitamente; no se adivinan.

Cuando el archivo incluye una columna de fecha/hora de publicación disponible y su semántica está documentada:

    python scripts/normalize_institutional_export.py --manifest <MANIFEST.json> --observed-at-column <COLUMNA_FECHA_OBSERVACION> --available-at-column <COLUMNA_DISPONIBILIDAD> --value-column <COLUMNA_VALOR>

Cuando el archivo no incluye una marca de disponibilidad histórica, omite --available-at-column:

    python scripts/normalize_institutional_export.py --manifest <MANIFEST.json> --observed-at-column <COLUMNA_FECHA_OBSERVACION> --value-column <COLUMNA_VALOR>

En el segundo caso, el normalizador sí produce Silver para perfilado de datos, pero deja available_at vacío, publica availability_status=NOT_ESTABLISHED y marca quality_status=HOLD_AVAILABILITY_NOT_ESTABLISHED. Nunca sustituye esa marca por retrieved_at_utc, pues la hora de descarga no demuestra cuándo el dato estuvo disponible para un pronóstico histórico.

## Controles

El flujo comprueba SHA-256 del original, duplicados de timestamp, parseo numérico, códigos faltantes y valores traza (T no se convierte a cero). Localiza los timestamps sin zona en source_timezone y los almacena en UTC. Conserva variable, unidad, estación, cuenca y hash de origen; no convierte unidades, no imputa valores y no autoriza entrenamiento.

La salida se guarda en data/interim/multisource/<source_id>/<station_id>/ con un sidecar de auditoría. Repetir la normalización no sobrescribe resultados previos. Para corregir parámetros, conserva la salida existente y utiliza una nueva carpeta output_root si necesitas una nueva receta.

## Compuerta Gold / modelado

Para utilizar una serie como covariable debe verificarse el vínculo estación–cuenca–central, la unidad y semántica de medición, el periodo de operación, derechos de uso, calidad temporal y disponibilidad real en cada origen del pronóstico. Sin available_at histórico verificable, el resultado sigue HOLD y no puede entrar al entrenamiento causal.
