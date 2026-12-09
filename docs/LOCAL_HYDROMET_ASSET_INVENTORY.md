# Inventario local de activos hidrometeorológicos

Este comando resuelve el primer diagnóstico antes de importar o descargar más fuentes. Busca archivos locales ya existentes sin subirlos a GitHub ni compartir sus filas con ChatGPT.

## Uso

Desde la raíz del proyecto:

    python scripts/inventory_local_hydromet_assets.py

Para inspeccionar carpetas externas o discos de datos, repite --root:

    python scripts/inventory_local_hydromet_assets.py --root data --root C:\\HydroData --root D:\\Downloads

Para guardar un JSON local:

    python scripts/inventory_local_hydromet_assets.py --root data --root C:\\HydroData --output outputs/local_hydromet_inventory.json

Los valores de tabla no se imprimen. Para CSV/TXT se leen únicamente encabezados; para XLSX, nombres de hojas y encabezados; para NetCDF, dimensiones, coordenadas y metadatos de variables; para GeoJSON, tipos de geometría y propiedades; para ZIP, nombres y tamaños de miembros sin extraerlos. El hash SHA-256 es opcional mediante --hash y puede tardar con originales grandes.

## Qué devuelve

- Ubicación y tamaño de cada archivo identificado.
- Clasificación tentativa ANA, SENAMHI, PISCOp, ERA5-Land o AOI.
- Encabezados y metadatos estructurales, no registros de observaciones.
- Manifiestos encontrados y comprobación de existencia de su ruta RAW declarada.
- Estado de las rutas canónicas esperadas por el pipeline.

El inventario no modifica, mueve, extrae, convierte ni elimina originales. Excluye entornos virtuales, cachés y carpetas de Git. Si se incluyen otros directorios mediante --root, el usuario controla su alcance.

## Siguiente paso

Comparte únicamente el JSON de inventario o la salida de consola. Con esos metadatos se preparará el importador específico para los formatos y ubicaciones que realmente existan en la máquina local.
