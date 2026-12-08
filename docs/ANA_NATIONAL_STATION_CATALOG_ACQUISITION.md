# P02 — adquisición automatizada de catálogos de estaciones ANA/SNIRH

## Objetivo y alcance

El script \`scripts/acquire_ana_station_catalogs.py\` descarga candidatos de estaciones desde dos capas ArcGIS REST públicas:

1. **ANA_WMS / Hidrometeorológica (ID 4)**, publicada en el Geoportal IDEP. La capa es de puntos y publica campos como \`TIP_EST\`, \`TIP_SUBEST\`, \`CODIGO\`, \`Nombre\`, \`RIO\`, \`ESTADO\`, \`ANO_INICIO\`, \`ANO_FINAL\` e \`INSTI_OPER\`. El renderer publicado distingue \`HIDROMETRICA\` y \`CLIMATICA\`. La extensión es de escala nacional, pero la completitud frente al padrón vigente de ANA no está certificada.
2. **SNIRH / Mantaro / Estaciones de Aforo (ID 0)**. Es una capa específica de cuenca cuyo servicio describe 37 estaciones hidrométricas. Se conserva separada porque puede aportar atributos del Mantaro y puede solaparse con el inventario amplio.

La clase \`CLIMATICA\` no se interpreta automáticamente como pluviométrica. El subtipo debe revisarse con la ficha de cada estación. Tampoco se presupone que una estación tenga una serie histórica descargable: este script adquiere inventarios geográficos, no series de observaciones.

## Ejecución

Desde la raíz del repositorio, con \`.venv\` activo:

\`\`\`powershell
python scripts/acquire_ana_station_catalogs.py
\`\`\`

El valor por defecto descarga ambas capas. Para ejecutar una sola:

\`\`\`powershell
python scripts/acquire_ana_station_catalogs.py --source national
python scripts/acquire_ana_station_catalogs.py --source mantaro
\`\`\`

El cliente consulta primero los ObjectIDs y luego solicita entidades en lotes (\`--batch-size\`, entre 1 y 1000). Pide geometrías en EPSG:4326, valida el tipo de geometría, la correspondencia de ObjectIDs y la cantidad de entidades por lote. Cada respuesta original de página se conserva sin reserializar.

## Salidas

Cada ejecución tiene un \`run_id\` UTC para no sobrescribir adquisiciones anteriores:

\`\`\`text
data/
├── raw/ana/station_catalogs/<run_id>/
│   ├── ana_idep_hydrometeorological_candidates/
│   │   ├── layer_metadata.json
│   │   ├── object_ids_response.json
│   │   └── page_*.geojson
│   └── ana_snirh_mantaro_hydrometric_candidates/
│       ├── layer_metadata.json
│       ├── object_ids_response.json
│       └── page_*.geojson
├── interim/ana/ana_station_candidates_<run_id>.csv
└── manifests/ana/ana_station_catalog_<run_id>.json
\`\`\`

Cada recurso tiene bytes, SHA-256, URL de consulta, cantidad de ObjectIDs, entidades, páginas y atributos de la capa. El CSV conserva un JSON con todos los atributos originales en \`source_properties_json\`, además de campos candidatos normalizados para código, nombre, clase, río, cuenca y coordenadas.

## Perfilado del catálogo ya descargado (sin repetir la descarga)

Si el CSV nacional ya existe, no vuelvas a ejecutar el descargador. Clasifica el archivo existente y genera un CSV derivado y un JSON de auditoría:

```powershell
python scripts/profile_ana_station_catalog.py \\
  --input data/interim/ana/ana_station_candidates_20261208T082255.334171Z.csv
```

El perfilador conserva el CSV original, añade `station_class_candidate_reviewed` y `classification_basis`, y resume clase, subtipo, estado, datos faltantes y códigos repetidos. No filtra automáticamente estaciones cerradas o paralizadas y no descarga series históricas. Los resultados se guardan en `data/interim/ana/catalog_audits/`.

## Interpretación y límites

- \`HYDROMETRIC_CANDIDATE\` identifica registros tipificados como hidrométricos; no confirma disponibilidad ni calidad de caudal diario.
- \`CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC\` no debe utilizarse como sinónimo de pluviómetro.
- Los duplicados entre la capa amplia y la capa Mantaro se conservan; no se fusionan por nombre o cercanía.
- La extensión nacional del servicio no demuestra que el inventario sea exhaustivo ni vigente. Comparar con el padrón/estaciones disponibles en ANA y documentar omisiones.
- Los términos de reutilización no son explícitos en los metadatos geográficos revisados; el manifiesto conserva \`HOLD_REUSE_TERMS_NOT_EXPLICITLY_VERIFIED\`.
- No se crean enlaces estación-central automáticamente. Se requiere pertenencia de cuenca, conectividad de red fluvial, relación aguas arriba/abajo o documentación de captación/embalse. La distancia euclídea por sí sola no valida una asociación.
- Este script no descarga series históricas. Su obtención debe hacerse mediante mecanismos autorizados de SNIRH/ANA o solicitud institucional, conservando variable, unidad, frecuencia, periodo, estación y términos de uso.

Por tanto, adquisición correcta = \`ACQUIRED_CANDIDATE_INVENTORY\`; la validez científica y el entrenamiento permanecen en \`HOLD\`.

## Fuentes revisadas

- ANA_WMS FeatureServer: https://www.idep.gob.pe/geoportal/rest/services/INSTITUCIONALES/ANA_WMS/FeatureServer
- ANA_WMS Hidrometeorológica (ID 4): https://www.idep.gob.pe/geoportal/rest/services/INSTITUCIONALES/ANA_WMS/FeatureServer/4
- SNIRH Mantaro Estaciones de Aforo: https://geosnirh.ana.gob.pe/server/rest/services/OA_Mantaro/SW_Estaciones_Aforo/FeatureServer/0
- Portal SNIRH: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
