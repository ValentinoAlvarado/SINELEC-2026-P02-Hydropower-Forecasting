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

No imprime registros ni valores de medición. No copia, convierte, mueve, elimina ni extrae datos. El cálculo de hashes es opcional mediante --hash y puede tardar con archivos grandes. Compartir únicamente el JSON resultante permite preparar los importadores sin transmitir los originales.

## Interpretación

El inventario distingue entre archivo encontrado, manifiesto existente, original referenciado y metadatos estructurales. Un archivo dentro de un ZIP no se considera adquirido/registrado en Bronze hasta que se extraiga deliberadamente mediante un flujo de importación y se genere su manifiesto con hash.
