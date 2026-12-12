# P02 — Adquisición e integración de información hidrológica

## Prioridad de fuentes

### 1. COES SICOES — Histórico de Hidrología

Portal oficial: https://sicoes.coes.org.pe/Portal/Operacion/HistoricoHidrologia/Index

La interfaz consultada permite filtrar por empresa, cuenca, instalación, parámetros, punto de medición, tipo de información, resolución (hora, día, semana, mes o año) y periodo. Es la primera fuente a consultar para variables operativas relacionadas con las centrales del SEIN.

Procedimiento:
1. Seleccionar empresa, cuenca, instalación, parámetro y punto de medición. No elegir solo por el nombre de la central.
2. Empezar con resolución diaria y descargar resolución horaria cuando importe la dinámica intradiaria.
3. Guardar archivo original sin editar, URL, filtros, hora de descarga, formato, periodo, unidades, punto de medición y SHA-256.
4. Registrar si la serie es observada, estimada, reportada por el generador o pronosticada.
5. No combinar puntos distintos ni sumar caudales de afluentes sin topología y regla hidrológica documentadas.

El PR-41 fue aprobado por Resolución 196-2016-OS/CD y modificado por Resolución 020-2026-OS/CD (10-feb-2026). La modificación 2026 exige que el rango de tiempo de desplazamiento del agua desde cada embalse hasta la central se determine para cada rango de caudal y considerando avenida/estiaje. Por tanto, P02 no debe usar un retardo único fijo para todas las condiciones. La modificación también incorpora sólidos en suspensión del agua turbinada (frecuencia mensual, según información del generador) y precisa el caudal ecológico aprobado por ANA o autoridad competente.

Fuentes:
- PR-41 modificado en 2026: https://www.osinergmin.gob.pe/Resoluciones/pdf/2026/Osinergmin-020-2026-OS-CD.pdf
- Resolución original PR-41: https://www.osinergmin.gob.pe/seccion/centro_documental/PlantillaMarcoLegalBusqueda/Osinergmin-196-2016-OS-CD.pdf

### 2. ANA — SNIRH

Portal institucional: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx

Los catálogos SIG ANA ya descargados son inventarios de estaciones candidatas, no series históricas. No deben incorporarse como caudal, nivel ni precipitación. Para cada estación seleccionada se requiere un export de observaciones con estación, variable, unidad, frecuencia, periodo, zona horaria, flags, disponibilidad/publicación y condiciones de reutilización.

El importador y normalizador existentes se usan así:

    python scripts/import_institutional_export.py --source ana --file <RUTA_EXPORT_ANA> --metadata <RUTA_METADATA_JSON>

    python scripts/normalize_institutional_export.py --manifest <RUTA_MANIFEST> --observed-at-column <COLUMNA_EVENTO> --value-column <COLUMNA_VALOR> --source-timezone <ZONA_IANA>

Para habilitar unión con cuenca se requiere crosswalk estación→cuenca validado, evidencia hidrográfica/documental, vigencia temporal y revisor. Proximidad o semejanza de nombres no es evidencia suficiente.

### 3. SENAMHI — estaciones convencionales y automáticas

Portal oficial de investigación: https://observatorio.senamhi.gob.pe/investigadores/

El portal actual del Observatorio Nacional del Tiempo, Agua y Clima (2026) ofrece búsqueda de estaciones y consulta/descarga de series históricas y en tiempo real en CSV/Excel. La plataforma de interoperabilidad separa dos vías:

- **WMS/WFS espacial:** acceso libre, sin cuenta ni API key. Sirve para descargar la red de estaciones, sus ubicaciones y atributos; no sustituye las observaciones históricas.
- **API REST de datos:** requiere cuenta gratuita aprobada por SENAMHI, API key en la cabecera `apikey` y registro de la IP pública de origen. La aprobación se comunica por correo; la API aplica cuotas por día/minuto.

Manual oficial, versión 1.0 (octubre de 2026):
https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/guia/

La ruta de API no se debe marcar como descargada hasta disponer de una cuenta aprobada y un endpoint concreto del catálogo OpenAPI. No se incorpora una API key personal a Git ni a los logs. Los servicios WFS se pueden descargar sin autenticación con las direcciones de capa que publica cada ficha:

```text
WMS: https://idesep.senamhi.gob.pe/geoserver/{workspace}/wms
WFS: https://idesep.senamhi.gob.pe/geoserver/{workspace}/ows
```

La adquisición del inventario geoespacial público del SENAMHI se ejecuta con:

```powershell
python scripts/acquire_senamhi_station_catalogue.py --max-layers 20 --page-size 1000 --max-features 10000
```

El adaptador consulta `GetCapabilities` en los servicios WFS oficiales, selecciona capas anunciadas cuyo nombre/título identifique estaciones o información hidrometeorológica, descarga GeoJSON paginado, exige IDs de feature únicos y puntos dentro de EPSG:4326 y conserva los payloads originales. Genera `data/interim/senamhi/senamhi_station_candidates_<run_id>.csv` y `data/manifests/senamhi/senamhi_station_catalogue_wfs.json`.

El catálogo es únicamente geometría y metadata de estaciones. El adaptador no lo convierte en lluvia, caudal, nivel ni temperatura. La capa puede ser usada para priorizar estaciones y construir un crosswalk hidrográfico documentado, pero no para entrenar. Derechos de reutilización del servicio y relación estación→cuenca/central siguen pendientes.

El importador de exports oficiales de series ya está disponible:

```powershell
python scripts/import_institutional_export.py --source senamhi --file <RUTA_EXPORT> --metadata <RUTA_METADATA_JSON>
python scripts/normalize_institutional_export.py --manifest <RUTA_MANIFEST> --observed-at-column <COLUMNA_EVENTO> --available-at-column <COLUMNA_DISPONIBILIDAD> --value-column <COLUMNA_VALOR> --source-timezone <ZONA_IANA>
```

La metadata debe fijar station_id, parameter/variable, unidad, frecuencia, periodo, fuente de dato, flags, zona horaria, disponibilidad/publicación y términos de uso. Si `available_at` no está probado, no se retrodata a `observed_at` ni se utiliza como covariable causal.

La ruta antigua de descarga histórica de SENAMHI también indica registro y contraseña remitida por correo:
https://www.gob.pe/9312-conocer-los-datos-hidrometeorologicos-del-peru-descargar-los-datos-meteorologicos

**Estado de P02:** no se confunde el catálogo WFS ni la demostración TENDHIS con una serie meteorológica observada adquirida. La adquisición histórica de estaciones permanece pendiente de aprobación del API/credencial y descarga de los registros originales.

### 4. SENAMHI PISCOp v3.0 — precipitación gridded

SENAMHI anunció públicamente PISCOp v3.0 el 28 de mayo de 2026; el artículo científico posterior declara el dataset públicamente disponible en NetCDF, escala diaria/mensual, cobertura 1981–2025 y resolución espacial 0.1°. Repositorio indicado por los autores: https://doi.org/10.6084/m9.figshare.32411886.v2.

Artículo y declaración de disponibilidad:
Anuncio oficial SENAMHI (28-may-2026): https://www.gob.pe/institucion/senamhi/noticias/1398654-piscop-v3-0-la-nueva-referencia-de-datos-de-precipitacion-para-la-gestion-hidrica-y-el-monitoreo-climatico-en-el-peru
Artículo científico/data availability: https://www.mdpi.com/2306-5338/13/11/306

El proyecto ya contiene un adquiridor con controles de identidad, versión, licencia declarada por el registro, checksum y cobertura:

    python scripts/acquire_piscop_v3.py

    python scripts/build_gridded_hydromet_silver.py --source-type piscop_v3 --manifest data/manifests/pisco/piscop_v3_daily.json --inspect

Para la agregación espacial se necesita AOI oficial de cuenca WGS84 y crosswalk cuenca↔AOI aprobado. No se inventan polígonos ni se asigna una cuenca por cercanía. El constructor preserva los IDs de las celdas contribuyentes.

Limitación crítica: la primera comunicación pública oficial de SENAMHI localizada para PISCOp v3.0 es del 28 de mayo de 2026. Cobertura 1981–2025 no demuestra que cada valor estuviera disponible en los orígenes de pronóstico de 2018–2025. No se retrodata available_at = observed_at. Para backtests anteriores a la publicación, PISCOp v3.0 es diagnóstico retrospectivo/ablación no causal, salvo evidencia de una versión realmente disponible en ese momento.

### 5. SENAMHI PISCO-ARNOVIC v1.1 — caudal diario simulado

Registro público HydroShare:
https://www.hydroshare.org/resource/f723d6c762ca45b6936dd9489bc44842/

La versión 1.1 actualizada publica un producto diario de descarga fluvial para 11 913 tramos identificados por `COMID`, con variable `flow` en m³/s y geometrías de la red fluvial/cuencas en GeoPackage. El encabezado NetCDF actual disponible en THREDDS declara 16 436 pasos diarios y título `The PISCO_ARNOVIC product (update 2025)`, lo que corresponde al intervalo 1981-01-01 a 2025-12-31. El README heredado del recurso todavía indica 1981–2020; esa cobertura está obsoleta para el NetCDF actualizado. El periodo de calibración documentado sigue siendo 1981–2020, con 43 estaciones. El recurso declara licencia CC BY 4.0.

Archivos originales:
- `PISCO_ARNOVIC_v1.1.nc`: matriz diaria tiempo×COMID;
- `PISCO_ARNOVIC_v1.1_header_info.txt`: encabezado de fuente que acredita dimensiones, unidad, periodo y update 2025;
- `riv_pisco_arnovic_v1.1.gpkg`: red fluvial;
- `cat_pisco_arnovic_v1.1.gpkg`: cuencas.

El caudal es una **simulación hidrológica** obtenida mediante ARNO/VIC y ruteada con RAPID; el modelo fue calibrado con 43 estaciones de aforo, pero el paquete no contiene las observaciones brutas de esas estaciones. No se etiqueta como caudal observado.

**Alerta de calidad confirmada en la adquisición #21 (09-dic-2026):** el barrido completo registró **13 993 valores negativos de 195 802 068 finitos (0.0071465 %)**, cero valores faltantes/no finitos, mínimo **−905.796875 m³/s** y máximo **401 510.59375 m³/s**. El manifiesto marca `NEGATIVE_VALUES_REVIEW_REQUIRED`. Se preservan los valores originales: no se recortan, no se convierten a cero ni se interpreta su signo sin revisar la metodología de ARNO/VIC, la parametrización de pérdidas/ganancias y el postprocesamiento RAPID. El producto permanece `panel_eligible=false` hasta resolver la anomalía.

Adquisición reproducible:
```powershell
python scripts/acquire_pisco_arnovic.py --timeout 900
```

El adaptador valida:
- byte count de cada archivo contra el recurso;
- SHA-256 local registrado en el manifiesto;
- coherencia del encabezado THREDDS `header_info.txt` con 16 436 pasos, 11 913 COMID, `flow` en m³/s y release update 2025;
- continuidad diaria 1981-01-01 a 2025-12-31, 11 913 COMID únicos y unidad m³/s;
- lectura completa de la matriz de caudal por bloques y recuento de valores finitos/faltantes y negativos;
- integridad SQLite de los GeoPackages, geometría lineal/poligonal y CRS EPSG:4326;
- coherencia de la caché con un manifiesto previo; no reutiliza RAW sin checksum previo.

GitHub Actions ejecuta este descargador y publica los cuatro componentes originales (encabezado, NetCDF y dos GeoPackages) y sus manifiestos como artifact:
`p02-senamhi-pisco-arnovic-v1-1-<run_id>`.

**Límite científico:** COMID no es un identificador de cuenca COES ni de central. La asociación tramo/cuenca→central requiere conectividad aguas arriba, topología y evidencia hidráulica; ni el nombre parecido ni la estación más cercana son suficientes. `available_at` de la versión histórica no está establecido. Por eso el producto se admite como covariable retrospectiva candidata, no como observación ni como feature causal hasta validar vintage y crosswalk.

### 3B. ANA — Unidades Hidrográficas Pfafstetter (alternativa IDEP)

El ZIP histórico alojado en `geosnirh.ana.gob.pe/Repositorio/Shape/UnidadesHidrograficas.zip` expiró por timeout de conexión desde GitHub Actions. La adquisición de P02 usa como alternativa pública los servicios ArcGIS de IDEP/GeoIDEP que publican datos de la Autoridad Nacional del Agua:

- Servicio: https://www.idep.gob.pe/geoportal/rest/services/INSTITUCIONALES/ANA_WMS/FeatureServer
- Capa 7: Unidades Hidrográficas — jerarquía Pfafstetter.
- Capa 8: Unidades Hidrográficas — cuencas.
- Catálogo nacional de metadatos: https://catalogo.geoidep.gob.pe/metadatos/srv/api/records/7479fd98-28a4-4a33-8ee8-01b55dfc1108

El catálogo de metadatos identifica ANA como publicador, método Pfafstetter, aprobación R.M. N.° 033-2008-AG, escala 1:100 000 y restricción de uso “Sin restricciones de uso”. Las capas ArcGIS son geometría poligonal, admiten paginación de hasta 1 000 entidades por consulta, y ofrecen los atributos `CODIGO`, `NOMBRE`, `NIVEL1`–`NIVEL7`, `NOMB_UH_N1`–`NOMB_UH_N7`, `ORDEN` y `AREA_KM2`.

Adquisición:

```powershell
python scripts/acquire_ana_hydrographic_units_idep.py --page-size 1000 --timeout 120
```

El adaptador conserva metadatos y cada página GeoJSON original con SHA-256, consulta conteos por capa, comprueba IDs estables, geometría Polygon/MultiPolygon, anillos cerrados y coordenadas EPSG:4326, y construye GeoJSON/CSV de AOI candidatos. Mantiene separados los IDs de capa 7 y 8: no disuelve ni suma polígonos jerárquicos/nested.

Los AOI de ANA no se asignan a centrales COES por nombre ni proximidad. La vinculación cuenca→central requiere evidencia de divisoria/topología y drenaje aguas arriba, validada con red hidrográfica y documentación de ingeniería. `crosswalk_status` permanece `NOT_LINKED_TO_COES_CENTRALS_OR_UNITS`; no hay autorización Gold/entrenamiento por adquirir polígonos.

### 6. ERA5-Land — reanálisis

ERA5-Land es reanálisis, no pronóstico ni observación de estación. La descarga requiere credenciales CDS y AOI; mantener versión, variables, unidades, celdas y checksum.

No se deben mezclar los acumulados a 00 UTC con el día civil peruano por truncamiento. Los acumulados a 00 UTC corresponden al periodo de acumulación anterior; Perú está en UTC−5. La agregación diaria local debe implementar la partición temporal correcta. Mientras no se valide, ERA5-Land permanece fuera del panel causal.

## Contrato mínimo de cada serie hidrológica

Cada observación Silver debe preservar:
- identidad de dataset/producto y versión;
- identificador nativo de estación o punto;
- variable y definición;
- valor y unidad declarada;
- observed_at y available_at cuando ambas tengan evidencia;
- zona horaria de la fuente;
- checksum y manifest RAW;
- clasificación (aforo observado, estimación reportada, gridded analysis, reanalysis o forecast);
- crosswalk estación/punto→cuenca con método, versión, evidencia, vigencia y revisor;
- flags originales y control de calidad.

Mantener panel_eligible: false en configs/daily_external_sources.yaml hasta satisfacer dichos contratos. Un catálogo o un NetCDF descargable no demuestra disponibilidad histórica causal.

## Diseño de variables y retardos

- Separar caudal natural, caudal turbinado y caudal estimado.
- Separar nivel de embalse (msnm) y volumen (hm³).
- Mantener precipitación observada y gridded en datasets distintos.
- No sumar estaciones, afluentes, celdas o embalses sin agregación hidrológica aprobada.
- Los retardos físicos embalse→central deben depender del caudal y de la estación climática según el PR-41 modificado. Almacenar rangos documentados por tramo/régimen; no usar un shift global de 1, 2 o 3 días.
- En cada origen de pronóstico, una observación solo se utiliza cuando observed_at y available_at no son posteriores al origen. Sin disponibilidad histórica probada, se conserva para análisis retrospectivo y no como covariable causal.

## Evidencia de adquisición pública verificada — workflow run #21

**GitHub Actions run:** https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/48423494447  
**Estado:** `success`; los cuatro descargadores, los cuatro uploads y la compuerta final terminaron correctamente.  
**Fecha de ejecución:** 2026-12-09 UTC.  
**Retención de artifacts:** hasta 2026-12-23 (14 días desde la carga).

| Fuente / artifact | Resultado validado | Tamaño del ZIP de artifact | SHA-256 del artifact |
|---|---|---:|---|
| `p02-piscop-v3-48423494447` | NetCDF PISCOp, 16 436 capas diarias, 1981–2025; eje por catálogo porque el archivo carece de coordenada CF `time` | 1 568 826 016 bytes | `b01dae8a93b02cbfb475c5496583f596063edc02ed8e52fdbabae064b001f8fc` |
| `p02-pisco-arnovic-v1-1-48423494447` | Encabezado 2025 + NetCDF + red fluvial GPKG + cuencas GPKG; 11 913 COMID | 904 711 758 bytes | `bd5670ef8f617051b760ee95b3afe59aba1cea3baa6cc168bff368254339a959` |
| `p02-ana-pfafstetter-48423494447` | Capas Pfafstetter 7 y 8; 231 entidades por capa, 462 registros; 231 códigos únicos | 202 145 926 bytes | `5094d2df3cc74fb24d443648c7d202804a19373d7cb1a012f3084ee2f618530b` |
| `p02-senamhi-station-inventory-48423494447` | 5 343 puntos candidatos de estaciones, ocho capas WFS | 11 171 274 bytes | `70757567f546b9bec16d4c96c1ffe9245e96797f8d6b45c5a3d91aabf0687389` |

Los SHA-256 anteriores corresponden al ZIP de cada artifact de GitHub Actions. Dentro de cada ZIP se encuentran los archivos RAW originales, metadata y manifiestos con sus propios hashes de archivo.

### Calidad del NetCDF PISCO-ARNOVIC

El escaneo completo por bloques registró:
- 195 802 068 valores finitos;
- 0 valores faltantes/no finitos;
- 13 993 valores negativos (0.0071465 %);
- mínimo −905.796875 m³/s;
- máximo 401 510.59375 m³/s.

El manifiesto marca `NEGATIVE_VALUES_REVIEW_REQUIRED`. El recuento y la fracción quedan registrados sin modificar los datos. No se recortan, reemplazan por cero ni se descartan los valores negativos. Este producto permanece fuera de Silver, de agregaciones espaciales de P02 y del panel de entrenamiento hasta revisar la metodología ARNO/VIC, el ruteo RAPID y el significado de los valores no físicos. La adquisición Bronze está completa; la admisión científica no.

### Alcance que aún no se adquirió

Los dos inventarios de estaciones (ANA y SENAMHI WFS) y los polígonos ANA no son observaciones hidrométricas. En esta ejecución no se descargaron series históricas observadas de ANA/SENAMHI ni ERA5-Land. Para SENAMHI observacional permanece disponible la ruta local Garúa/API; para ANA hace falta exportación por estación/parámetro desde ONRH/SADHO; ERA5 requiere token CDS, aceptación manual y AOI. Tampoco existe todavía un crosswalk validado COMID/estación/ANA-Pfafstetter → central/unidad COES.

## Estado de adquisición y acceso (2026-12-09)

| Fuente | Datos originales / vía | Estado y restricción |
|---|---|---|
| ANA estaciones | Catálogos ArcGIS nacionales y Mantaro | Inventarios candidatos; no son observaciones. Rights/crosswalk en HOLD. |
| ANA unidades hidrográficas | FeatureServer IDEP/GeoIDEP capas 7 y 8; polígonos Pfafstetter y jerarquía | Adquisición automatizada; AOIs candidatos sin asignación a centrales COES. El ZIP geosnirh tuvo timeout. |
| ANA observaciones históricas | ONRH / SADHO y reportes hidrológicos | Export de aforo/embalse por estación y parámetro todavía requerido; los catálogos no son series. |
| SENAMHI estaciones | API REST del Observatorio | Cuenta aprobada + API key + IP pública allowlist; las capas WFS públicas son solo inventario. |
| PISCOp v3.0 | NetCDF diario 1981–2025, grilla 0.1° | Descarga automatizada y artefacto GitHub; vintage causal no establecido. |
| PISCO-ARNOVIC v1.1 | NetCDF diario simulado 1981–2025 (encabezado THREDDS update 2025; README heredado 1981–2020) + red y catchments GPKG | Descarga automatizada y artefacto GitHub; simulación, no aforo observado. Calibración 1981–2020. |
| ERA5-Land | CDS API, NetCDF mensual por variable/AOI | Workflow existente requiere `CDSAPI_KEY`, aceptación manual de términos y AOI aprobado. |

### Workflow de adquisición pública

`.github/workflows/p02-public-hydromet-acquisition.yml` se ejecuta en push a la rama técnica y mediante `workflow_dispatch`. Descarga las capas/catálogos ANA, el Shapefile Pfafstetter, PISCOp v3.0 y los tres componentes PISCO-ARNOVIC. Cada original se conserva en el runner, se valida y se publica como artifact separado durante 7 días; los manifiestos de procedencia contienen bytes, SHA-256, cobertura/licencia y límites científicos.

Artifacts de cada ejecución:
- `p02-ana-pfafstetter-<run_id>`
- `p02-senamhi-piscop-v3-<run_id>`
- `p02-senamhi-pisco-arnovic-v1-1-<run_id>`
- `p02-hydromet-acquisition-summary-<run_id>`

El archivo local de resumen se genera en:
`data/manifests/external/hydromet_acquisition_summary.json`.

Las series observadas de ANA y SENAMHI, y ERA5-Land, no se marcarán como descargadas mientras no se obtengan los datos originales con el acceso necesario y sus manifiestos de publicación/licencia/unidad. Ningún workflow activa Gold o entrenamiento por el mero hecho de descargar un producto.

No se declara una serie hidrológica adquirida cuando solo se dispone de catálogo de estaciones.


### COES SICOES — exportación diaria de caudal y volumen adquirida localmente

La exportación manual del portal Histórico de Hidrología se conserva como cinco libros Excel originales y sus hojas DIARIO convertidas a CSV. Los archivos se distribuyen en dos familias independientes: caudal y volumen. No se mezclan unidades ni puntos de medición y no se agregan series.

El conversor y su manifiesto registran tamaños y SHA-256 de cada XLSX/CSV. El script scripts/build_coes_hydrology_daily_long.py interpreta el encabezado multinivel del reporte COES (punto de medición, código, cuenca, empresa, recurso, equipo, tipo y unidad), construye dos tablas largas candidatas y mantiene ceros, blancos y valores no numéricos diferenciados. No suma mediciones, no deduplica particiones y no deriva disponibilidad histórica.

Los periodos se leen desde el propio reporte y desde las filas de fecha. El nombre del archivo se considera solo una etiqueta de partición. La auditoría inicial detectó que 2019-2020_Volumen declara dentro del reporte y en sus filas de datos cobertura desde 2018-01-01 hasta 2020-12-31; el prefijo de nombre no debe usarse para reescribir el periodo.

Outputs locales:
- data/interim/coes/hydrology_daily/coes_hydrology_caudal_daily_long.csv.gz
- data/interim/coes/hydrology_daily/coes_hydrology_volumen_daily_long.csv.gz
- data/interim/coes/hydrology_daily/coes_hydrology_daily_build_manifest.json

La adquisición de estos reportes fue manual en el portal COES. El código procesa los exports locales; no automatiza la sesión autenticada del portal.
