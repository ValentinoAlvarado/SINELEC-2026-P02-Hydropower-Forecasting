# Inventario local de activos hidrometeorológicos

Este comando identifica datos locales ya existentes antes de repetir adquisiciones. El análisis sucede exclusivamente en tu computadora: no sube archivos ni filas de observaciones a GitHub o ChatGPT.

## Uso predeterminado

Desde la raíz del proyecto:

    python scripts/inventory_local_hydromet_assets.py --output outputs/local_hydromet_inventory.json

El escaneo predeterminado prioriza estas ubicaciones conocidas:

- data/
- restore_phase3/
- restore_minem_capacity/
- integration-inspection/
- Archivos ZIP ubicados en la raíz del proyecto.

No escanea indiscriminadamente notebooks, código, entornos virtuales, cachés ni el directorio outputs/. Tampoco vuelve a inventariar el informe JSON anterior.

## Añadir carpetas externas

Usa --root una vez por ubicación adicional:

    python scripts/inventory_local_hydromet_assets.py --root "D:\\HydroData" --root "C:\\Users\\plieg\\Downloads" --output outputs/local_hydromet_inventory.json

Para escanear data/ y las ubicaciones externas explícitamente:

    python scripts/inventory_local_hydromet_assets.py --root data --root restore_phase3 --root restore_minem_capacity --root integration-inspection --root "D:\\HydroData" --root "C:\\Users\\plieg\\Downloads" --output outputs/local_hydromet_inventory.json

El límite predeterminado es 5000 archivos, ya no 500. Usa --max-files 10000 cuando el inventario informe asset_limit_reached=true. Si el límite se alcanza, el JSON lo declara y no presenta el resultado como completo.

## Qué inspecciona

- CSV/TXT: solamente la primera línea de encabezados y el delimitador.
- XLSX: nombres de hojas, encabezados y dimensiones declaradas.
- NetCDF: dimensiones, coordenadas, variables, unidades y metadatos.
- GeoJSON: número de features, tipos de geometría y nombres de propiedades.
- ZIP: nombres, tamaños y clases tentativas de hasta 80 miembros. No extrae miembros ni lee contenidos.
- JSON: claves de manifiestos, rutas RAW, tamaños y hashes declarados.

Reconoce clases ANA, SENAMHI, PISCOp, ERA5-Land, COES, MINEM, OSINERGMIN y geometrías de cuenca. La clasificación se basa en rutas/nombres y debe confirmarse con los metadatos inspeccionados.

## Privacidad e integridad

No imprime registros ni valores de medición. No copia, convierte, mueve, elimina ni extrae datos. Al resumir, solo inspecciona el índice central de los ZIP; no lee los bytes de sus miembros. El cálculo de hashes es opcional mediante --hash y puede tardar con archivos grandes. Compartir únicamente el JSON resultante permite preparar los importadores sin transmitir los originales.

## Interpretación

El inventario distingue entre archivo encontrado, manifiesto existente, original referenciado y metadatos estructurales. Un archivo dentro de un ZIP no se considera adquirido/registrado en Bronze hasta que se extraiga deliberadamente mediante un flujo de importación y se genere su manifiesto con hash.


## Resumen de un inventario existente

Para no volver a explorar los originales, resume el JSON local ya generado:

    python scripts/summarize_local_hydromet_inventory.py --input outputs/local_hydromet_inventory.json

El resumidor abre el JSON del inventario y, adicionalmente, consulta solo el directorio central de los ZIP locales para recuperar nombres/tamaños de miembros. No extrae ni lee el contenido de los ZIP, ni vuelve a abrir CSV/XLSX/NetCDF. Devuelve extensiones, directorios con más archivos no clasificados, rutas candidatas por nombre/extensión, metadatos NetCDF, encabezados, estructura JSON y nombres de miembros ZIP. Por defecto limita cada colección detallada a 120 elementos; ajusta --max-items si hace falta.

    python scripts/summarize_local_hydromet_inventory.py --input outputs/local_hydromet_inventory.json --max-items 250 --output outputs/local_hydromet_inventory_summary.json
