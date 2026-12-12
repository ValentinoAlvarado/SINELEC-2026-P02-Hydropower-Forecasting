# Diagnóstico hidrometeorológico local — ANA, PISCOp y AOI

Ejecuta desde la raíz del proyecto:

    python scripts/inspect_local_hydromet_assets.py --output outputs/local_hydromet_diagnostic.json

El diagnóstico lee el estado de adquisición PISCOp, el perfil estadístico del catálogo ANA y sus manifiestos. También inspecciona en memoria los Shapefiles dentro de los ZIP Bajo Piura y Catacaos que están en Downloads y en la copia de GeoRisk Explorer. No extrae los ZIP a disco ni lee valores de atributos de las entidades.

Se inspeccionan encabezados CSV/TXT, encabezados XLSX y la presencia/metadatos básicos de NetCDF dentro de los árboles locales conocidos. El informe distingue archivos candidatos a series temporales por los nombres de columna de fecha, variable y estación; no lee filas de observaciones.

Para incluir una carpeta externa adicional:

    python scripts/inspect_local_hydromet_assets.py --extra-root "D:\\HydroData" --output outputs/local_hydromet_diagnostic.json

## Qué debe interpretarse

- ANA station catalogue: inventario de ubicaciones y metadatos candidatos; no es una serie de caudal, nivel o precipitación. Los manifiestos declaran `historical_series_obtained=false`.
- PISCOp: si el estado local reporta `BLOCKED_OR_FAILED`, su campo `error` explica qué compuerta impidió descargar el NetCDF. No reintentar ni modificar el adquisidor hasta revisar ese error.
- AOI Bajo Piura/Catacaos: la geometría, CRS, extensión y nombres/tipos de campos se inspeccionan sin mostrar atributos. Son candidatos piloto, no cuencas oficiales autorizadas para todos los generadores.
- Series observadas: un archivo solo se clasifica como candidato de serie si su encabezado tiene una columna temporal y otra de medición. Esto no valida unidades, completitud ni disponibilidad histórica.

El resultado no contiene valores de observaciones y puede compartirse como JSON sin adjuntar los originales.
