# PISCOp y ERA5-Land: NetCDF → cuenca → Silver

Este flujo procesa exclusivamente originales ya adquiridos. No descarga archivos, no genera polígonos y no asigna una cuenca a una central por similitud de nombres.

## Dependencias

Instala el extra geoespacial:

    python -m pip install -e ".[dev,hydromet]"

## 1. Inspección de originales

Antes de agregar, verifica los hashes SHA-256, dimensiones, variables, coordenadas y unidades exactas del NetCDF:

    python scripts/build_gridded_hydromet_silver.py --source-type piscop_v3 --manifest data/manifests/pisco/piscop_v3_daily.json --inspect
    python scripts/build_gridded_hydromet_silver.py --source-type era5_land --manifest-dir data/manifests/era5_land --inspect

La selección de variable nunca se infiere. Usa el nombre exacto listado en la inspección.

## 2. AOI obligatorio

Copia configs/hydromet_aoi.template.geojson a un archivo de trabajo y añade polígonos oficiales de cuenca en WGS84 (longitud, latitud). Cada Feature debe declarar:

- properties.aoi_id: identificador único del polígono.
- properties.entity_id: identificador explícito del objeto hidrológico, por ejemplo basin:<código-oficial>.
- properties.basin_id: código oficial de la cuenca.
- geometry: Polygon o MultiPolygon válido en EPSG:4326.

El repositorio no contiene un AOI oficial aprobado para las centrales seleccionadas. Por eso el procesador falla si el archivo está vacío, usa coordenadas fuera del rango WGS84, tiene geometría inválida o no cubre ninguna celda. No repara geometrías silenciosamente. La relación cuenca–central debe validarse por separado.

## 3. PISCOp v3.0

La adquisición existente guarda el NetCDF y un manifiesto Figshare/SENAMHI. El procesador comprueba licencia declarada, hash, tamaño, eje diario y unidad del atributo NetCDF; calcula la media espacial ponderada por área geodésica de las intersecciones celda-cuenca.

Ejemplo (reemplaza NOMBRE_EXACTO_NETCDF por una variable que aparezca en la inspección):

    python scripts/build_gridded_hydromet_silver.py --source-type piscop_v3 --manifest data/manifests/pisco/piscop_v3_daily.json --aoi data/aoi/approved_basins.geojson --variable NOMBRE_EXACTO_NETCDF --temporal-mode daily_value

No convierte unidades ni interpola celdas ausentes. La unidad se conserva como está declarada en el NetCDF. PISCOp es precipitación grillada histórica, no una predicción meteorológica ni una serie de estación.

## 4. ERA5-Land

El adquisidor existente crea un manifiesto por archivo mensual. Usa --manifest-dir para procesar los NetCDF mensuales que se hayan adquirido. El modo temporal es obligatorio y debe corresponder a la semántica física de la variable.

### Variables instantáneas

Para variables instantáneas como 2m_temperature o las componentes 10m_u_component_of_wind y 10m_v_component_of_wind, el modo hourly_mean calcula la media de los 24 valores horarios del día UTC. Un día sin 24 timestamps regulares queda en HOLD.

    python scripts/build_gridded_hydromet_silver.py --source-type era5_land --manifest-dir data/manifests/era5_land --aoi data/aoi/approved_basins.geojson --variable 2m_temperature --temporal-mode hourly_mean

### Variables acumuladas

Para total_precipitation, runoff, total_evaporation y potential_evaporation, el modo accumulation_at_00utc toma el acumulado en 00:00 UTC y lo asigna al día UTC anterior: representa las 24 horas que terminan en ese timestamp. No suma los acumulados crecientes de 01–23 UTC ni aplica una diferencia temporal genérica. Esta regla debe revisarse para cada variable antes del modelado.

    python scripts/build_gridded_hydromet_silver.py --source-type era5_land --manifest-dir data/manifests/era5_land --aoi data/aoi/approved_basins.geojson --variable total_precipitation --temporal-mode accumulation_at_00utc

Las unidades originales del CDS se conservan. La conversión a mm, la interpretación del signo de evaporación y la alineación al día local peruano requieren decisiones documentadas posteriores.

## 5. Método espacial y temporal

El procesador usa xarray para leer NetCDF, Shapely para intersecar el AOI con las celdas y pyproj.Geod (WGS84) para medir el área geodésica de cada intersección. El valor por timestamp es una media ponderada por área:

    x_basin(t) = sum(A_i * x_i(t)) / sum(A_i for valid cells)

La cobertura espacial se calcula respecto al área geodésica total del AOI. Por defecto se exige al menos 95%; si no se alcanza el umbral, el valor Silver queda nulo y la bandera registra HOLD. No se imputa ni se extrapola a celdas faltantes.

PISCOp usa su valor diario nativo. ERA5-Land separa media horaria de instantáneas y acumulado a 00 UTC del día anterior. Los registros se mantienen en UTC; no se convierten automáticamente a días hidrológicos locales.

## 6. Salidas, caché y autorización

CSV y sidecar se guardan en data/interim/external/gridded_silver/<source_type>/. El sidecar contiene hashes de todos los NetCDF y manifiestos, hash del AOI, variable, modo temporal, unidades, método espacial, cobertura, rango temporal y hash del resultado.

Una ejecución idéntica devuelve REUSED. Si la salida ya existe pero su hash o receta no coincide, falla sin sobrescribir. Los originales RAW nunca se modifican.

available_at queda vacío porque los manifiestos actuales no prueban cuándo estuvo disponible históricamente cada producto. Todos los registros llevan training_authorized=false. La compuerta Gold requiere, al menos, un crosswalk hidrográfico cuenca–central verificado, revisión de variable/unidad, cobertura/calidad y evidencia de vintage/availability compatible con cada origen del pronóstico.

ERA5-Land es reanálisis, no un archivo histórico de pronósticos meteorológicos. PISCOp es un producto grillado retrospectivo. Sus valores no deben introducirse como covariables futuras en una evaluación walk-forward sin vintages realmente disponibles en cada forecast origin.

## 7. Pruebas

Las pruebas usan NetCDF sintéticos de dos por dos celdas y polígonos de prueba. No descargan ni representan observaciones de cuencas reales:

    python -m pytest -q tests/test_gridded_hydromet_silver.py
