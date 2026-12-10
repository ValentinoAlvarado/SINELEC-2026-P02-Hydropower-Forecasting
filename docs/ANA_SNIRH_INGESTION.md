# ANA SNIRH — adquisición de inventario de estaciones

## Fuente inicial reproducible

La ANA publica servicios geoespaciales SNIRH mediante ArcGIS/OGC. El servicio
identificado en la revisión del proyecto para el ámbito Mantaro es:

`https://geosnirh.ana.gob.pe/server/rest/services/OA_Mantaro/SW_Estaciones_Aforo/FeatureServer`

La documentación pública del servicio describe estaciones hidrométricas/aforo.
La página de GEOIDEP también identifica la IDE institucional SNIRH y servicios
WMS/WFS. Fuentes: [GEOIDEP catálogo ANA](https://www.geoidep.gob.pe/catalogo-nacional-de-servicios-web?id_institucion=172)
y [servicio ANA SNIRH](https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos).

## Ejecución

```powershell
python scripts/ingest_ana_snirh.py
```

El ingestor consulta primero los metadatos del FeatureServer, selecciona capas
cuyo nombre identifica estaciones hidrométricas/aforo, obtiene todos los
`objectIds`, descarga por lotes y rechaza respuestas incompletas. Escribe los
GeoJSON originales normalizados a EPSG:4326 en `data/raw/ana/stations/` y
manifiestos con URL, capa, fecha UTC, número de entidades, esquema, tamaño y
SHA-256 en `data/manifests/ana/`. No sobrescribe adquisiciones previas.

## Límite científico

Este módulo adquiere **inventario geográfico y metadatos de estaciones**, no
series temporales de caudal. No se debe confundir un FeatureServer de estaciones
con un servicio de observaciones. El vínculo estación → unidad hidrográfica →
central COES debe usar códigos oficiales, cuenca/red hidrográfica, ubicación y
evidencia temporal. La distancia geográfica solo genera candidatos, nunca PASS.
No se modifica `configs/plants.yaml`, no se autoriza entrenamiento y el estado
de crosswalk permanece HOLD.

La descarga de series ANA debe implementarse como adaptador independiente cuando
se identifique el endpoint/export oficial, sus parámetros, unidades, frecuencia,
periodo, calidad y condiciones de reutilización. No se automatiza autenticación
ni se eluden controles de acceso.
