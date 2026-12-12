# P02 — auditoría post-merge de software y disponibilidad de datos

Fecha de corte: 2026-12-06 (UTC y hora de Lima según los registros de GitHub).
Rama de referencia: `main`.
Commit de referencia: `15a4ba9f55ced3f8cc95721597272f52b2b5068c`.

## 1. Estado GitHub y CI

- El PR #5, `Integrate P02 multisource ingestion, temporal alignment and AutoGluon pipeline`, se fusionó el 2026-12-06. No está abierto ni debe reescribirse.
- El PR #6, `Implement multivariate 15-minute AutoGluon-TimeSeries experiment`, también se fusionó el 2026-12-06.
- El último workflow `quality` del commit de referencia terminó con éxito: ejecución [47708418476](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/47708418476).
- El job `tests` reportó **92 passed, 1 skipped**. Se completaron también la instalación, `pip check`, import smoke test, validación nbformat y contrato HOLD del runner.
- El job opcional `autogluon-quantile` fue omitido. El workflow no ejecutó un entrenamiento AutoGluon.
- El runner de calidad registró `HOLD / no_real_data_files`; no generó métricas.
- Los logs muestran 203 warnings, incluidos avisos de deprecación de NumPy/Pandas. CI verde valida software y contratos de bloqueo, no resultados científicos.

## 2. El objetivo diario MWh sigue siendo el experimento primario

`configs/experiment.yaml` conserva:
- objetivo `generation_energy_mwh`, unidad MWh y frecuencia diaria;
- horizonte de un día;
- timestamps de inicio de intervalo;
- walk-forward expansivo, entrenamiento mínimo de 365 días, un paso diario;
- métricas normalizadas deshabilitadas mientras no exista un denominador compatible verificado.

El PR #6 añadió un experimento distinto: potencia activa de 15 minutos en MW, horizonte de 96 intervalos, AutoGluon-TimeSeries/DeepAR. No equivale a energía diaria MWh. Sus cuatro compuertas científicas (`target_unit_confirmed`, `point_crosswalk_approved`, `source_availability_audited`, `training_authorized`) siguen en `false`. Debe mantenerse como línea exploratoria separada.

## 3. COES: payloads originales y límite de uso científico

Los payloads POST de MedidoresGeneracion se habían versionado originalmente en outputs/coes_generation_probe/, pero fueron retirados del árbol actual como datos RAW voluminosos. Las capturas exactas siguen siendo recuperables desde el commit histórico 7fb407a9aa8925b47a0492360cd8d74c4b1830a6; el resumen y sus hashes se conservan en docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md. Se han leído y contado sus registros:

| Año solicitado | Registros | `Medifecha` con valor | `DatePeriodo` centinela | `Equicodi` no nulo/cero | `Central` informado |
|---|---:|---:|---:|---:|---:|
| 2024 | 954 | 0 | 954 | 0 | 0 |
| 2025 | 973 | 0 | 973 | 0 | 0 |

SHA-256 de los bytes originales, registrados en las auditorías:
- 2024: `1d222df8f6e969c4bde9babadc13474e52d3850ee8864b5ca1f52874e2f9ec46`
- 2025: `42d8f17e7841ba99462bc49ebef92f88d0f67654d788d0afafa94f6f00032c48`

Los campos de fecha y de central/equipo existen en el esquema, pero los valores de estas capturas son vacíos o centinelas. No son una serie temporal observada ni identifican instalaciones. El catálogo COES recuperado contiene 177 puntos; los 432 puntos distintos de los payloads POST obtuvieron cero coincidencias exactas. El crosswalk registra 432 filas sin resolver y mantiene `plant_identity_verified=false`, `units_verified=false` y `training_authorized=false`.

El recurso CDispatch `api/Mediciones` tiene otra estructura (48 intervalos de media hora) distinta de `MedidoresGeneracion` (96 intervalos de 15 minutos). Ninguno debe convertirse a MWh ni atribuirse a generación neta de una central mientras no se documenten la variable, unidad, frontera, estadístico y disponibilidad de publicación.

Documentación oficial del servicio: [COES Mediciones Web API](https://appserver.coes.org.pe/waMediciones/swagger/ui/index).

## 4. OSINERGMIN y MINEM: inventario real, pero datos originales no desplegados en el repositorio

El manifiesto OSINERGMIN de la capa histórica 2014 registra 125 entidades (112 con sistema interconectado) y SHA-256 `259c7ee0855bbcd0a024a4ce88c9751e8e3d16f93b6d47c664d551bd17cbba05`. El servicio declara explícitamente una cosecha con vintage 2014: sirve como evidencia histórica, no como estado operativo actual.

Existe además un servicio oficial OSINERGMIN de instalaciones en operación, capa [C.H. SEIN, MapServer/6](https://gisem.osinergmin.gob.pe/serverch/rest/services/Electricidad/MapaSEIN_Operacion/MapServer/6), con campos de empresa, central, tipo de sistema, potencia instalada, potencia efectiva, represa, puesta en operación, estado, coordenadas e identificador de central. Es una fuente de metadatos prometedora para una siguiente actualización; su esquema no demuestra por sí solo equivalencia con identificadores COES ni aporta series de generación.

Los manifiestos MINEM contienen dos datasets (capacidad instalada y directorio de empresas) y cuatro representaciones descargadas declaradas (CSV/XLSX). La auditoría anterior identificó que el CSV del directorio tiene filas irregulares/codificación problemática; el XLSX es una representación alternativa, pero se requiere validar su contenido y el emparejamiento con instalaciones.

En el árbol Git remoto, `data/raw/` contiene solo marcadores y README; los bytes OSINERGMIN/MINEM se registraron con rutas locales del equipo y no están presentes para el runner remoto. Por ello no se afirma que esta sesión haya re-auditado esos bytes locales. El inventario y las auditorías versionadas son evidencia secundaria, no sustituyen los originales.

## 5. ANA y SENAMHI: endpoints/catálogos detectados, series puntuales aún no incorporadas

- ANA SNIRH publica el Observatorio Nacional de Recursos Hídricos. En Mantaro se identificó el servicio GIS [SW_Estaciones_Aforo](https://geosnirh.ana.gob.pe/server/rest/services/OA_Mantaro/SW_Estaciones_Aforo/FeatureServer), descrito con 37 estaciones hidrométricas. Este servicio es un inventario de estaciones; no se ha demostrado que el endpoint GIS entregue las series de caudal. ANA informa que sus observatorios sistematizan registros de recursos hídricos; cada exportación debe auditar estación, variable, unidad, periodo, frecuencia, calidad y disponibilidad.
- SENAMHI publica el dataset [Datos hidrometeorológicos de libre acceso](https://www.datosabiertos.gob.pe/dataset/datos-hidrometeorol%C3%B3gicos-de-libre-acceso). La página reporta licencia no especificada; conservar metadatos de licencia. La descarga histórica puntual de estaciones requiere verificar mecanismo y condiciones de acceso.
- El producto gridded PISCO de SENAMHI ofrece precipitación diaria y otros subproductos; la documentación oficial describe cobertura nacional y versión estable 1981–2016 para precipitación/temperatura/ETP. PISCO es covariable meteorológica grillada, no una observación hidrométrica ni sustituto de caudal medido. Se requiere seleccionar vintage, extraer por cuenca/celda y conservar fecha de publicación/disponibilidad.

A la fecha de corte no hay archivos originales ANA ni SENAMHI ni crosswalk estación-cuenca-central versionados en `data/raw/`.

## 6. Cohorte y experimento

`configs/plants.yaml` permanece con `plants: []`. Mantaro aparece solo como nota candidata con HOLD; Charcani III/IV/V no han sido aprobadas como entidades de generación medidas. Ninguna central satisface simultáneamente identidad oficial, target temporal, unidad, disponibilidad y derechos de uso.

Estado:
- **A — software:** el workflow de calidad actual pasa (92 pruebas, 1 omitida); el pipeline diario escribe un manifiesto HOLD sin datos reales. La prueba de CLI y de manifiestos anidados se incorpora en el cambio que acompaña esta auditoría y debe validarse en su PR.
- **B — datos:** COES raw snapshots adquiridos y auditados, pero no utilizables como series fechadas; inventario OSINERGMIN/MINEM documentado por manifiestos locales y auditorías, pero los originales no están en el árbol remoto; no hay series ANA/SENAMHI incorporadas.
- **C — experimento:** no ejecutado. No existen métricas empíricas diarias MWh, comparación de baselines ni evaluación AutoGluon sobre una cohorte aprobada.

## 7. Siguiente puerta científica

No rellenar `plants.yaml` ni entrenar hasta disponer de:
1. una tabla de central/unidad/meter point enlazada por identificadores oficiales y evidencia primaria;
2. observaciones fechadas del target con variable, unidad, agregación y frontera de medición verificadas;
3. timestamp de observación y timestamp de disponibilidad/publicación;
4. asociación de estaciones ANA/SENAMHI a cuenca y central basada en red hidrográfica/metadata, no proximidad simple;
5. autorización de uso y vintage de cada fuente.

Los payloads raw existentes se preservan. No se reemplazan ni se reinterpretan como energía.
