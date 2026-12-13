# P02 — automatización de fuentes externas y credenciales

**Fecha de corte:** 12 de diciembre de 2026  
**Rama:** `feature/phase3-external-observation-completion`

## Política de ejecución

La adquisición, validación de integridad, almacenamiento RAW, manifiestos, normalización Silver, auditorías y publicación de artefactos deben ejecutarse por código y workflows. No se utilizarán descargas manuales de CSV ni automatización de navegador/Turnstile.

La única intervención del operador es crear cuentas cuando el proveedor lo exige, aceptar los términos de uso y configurar los secretos requeridos. No se almacenan claves en Git, notebooks, manifests, archivos YAML o logs.

## Credenciales que sí están documentadas

### SENAMHI — API REST del Observatorio

La plataforma oficial de interoperabilidad indica:
- La API REST entrega respuestas JSON y requiere una cuenta aprobada y una API key.
- La cuenta requiere confirmación de correo y revisión/aprobación de SENAMHI.
- El formulario de registro solicita IP pública o rangos de IP públicos de origen. Las IP privadas/locales no se aceptan.
- La key se envía en cada solicitud HTTP mediante la cabecera `apikey`.
- La cuenta tiene cuotas de consultas por minuto y por día.

Referencias oficiales:
- Plataforma: https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/
- Manual: https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/guia/
- API: https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/apis/

**Secret requerido:** `SENAMHI_API_KEY`.

**Pendiente de ingeniería:** integrar el cliente contra las operaciones exactas de la especificación OpenAPI vigente. No inventar rutas, parámetros ni campos. El portal API renderiza su catálogo mediante JavaScript; la instantánea inspeccionada no expuso las operaciones OpenAPI. La key por sí sola no permite inferir la forma de las consultas.

**Restricción de red:** registrar la IP pública desde la que realmente saldrán las solicitudes. Para GitHub Actions usar un self-hosted runner o un servidor con IP de salida fija. No asumir que los runners hospedados por GitHub tienen una IP única estable.

Garúa y sus descargas interactivas quedan fuera del flujo de producción de P02. No se invocarán `garua`, Chrome ni Turnstile como pasos del pipeline.

### Copernicus Climate Data Store — ERA5-Land

La API CDS requiere:
- Cuenta de Copernicus Climate Data Store.
- Personal access token desde el perfil CDS.
- Aceptación de los términos del dataset ERA5-Land.

Referencias oficiales:
- Registro/portal: https://cds.climate.copernicus.eu/
- Configuración API: https://cds.climate.copernicus.eu/en/how-to-api
- Dataset: https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land

**Secret requerido:** `CDSAPI_KEY`.

El script existente `scripts/acquire_era5_land.py` consume `CDSAPI_KEY` y usa la URL CDS estándar por defecto. El workflow existente es `.github/workflows/era5-land-acquisition.yml`.

El workflow solicita fechas, pero **no solicita coordenadas manuales**. Lee `configs/era5_land_aoi.yaml`, selecciona las geometrías ANA Pfafstetter de nivel 8 cuyo código desciende del prefijo configurado (por defecto `4996`, Mantaro) y calcula el BBOX reproducible. Esa geometría es una **AOI candidata**, no una aprobación de vínculo estación-cuenca ni cuenca-central; los manifiestos mantienen `CANDIDATE_NOT_APPROVED` y los crosswalks de planta/estación en `NOT_VALIDATED`. La reanálisis no equivale a un pronóstico archivado y no se le asigna `available_at` histórico sin evidencia.

## ANA — no inventar una API key

El acceso oficial actualmente identificado en este repositorio y en el catálogo nacional de servicios georreferenciados permite adquirir automáticamente capas geoespaciales públicas WMS/WFS. Ya existen adquiridores ANA para catálogos y geometrías.

Referencias:
- SNIRH: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
- Catálogo nacional GeoIDEP: https://www.geoidep.gob.pe/catalogo-nacional-de-servicios-web?id_institucion=172
- Servicio ANA: https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos

**No se ha verificado una API pública documentada ni un esquema de autenticación por API key para descargar las series históricas de observaciones ANA Perú.** Los servicios WFS de inventario no contienen por sí mismos series temporales.

Por tanto:
- No crear `ANA_API_KEY` sin documentación oficial.
- No confundir la ANA de Perú con la ANA de Brasil ni reutilizar sus rutas, tokens o documentación.
- No usar endpoints privados inferidos del HTML de SNIRH.
- La automatización de series ANA queda bloqueada hasta identificar y validar el servicio de consulta oficial (OpenAPI/REST/WFS de datos temporales u otro mecanismo institucional autorizado). Una vez identificada la interfaz oficial, el conector deberá ejecutar las descargas en lotes, reintentos, checksum y manifiesto sin intervención manual.

## Dónde configurar los secretos

En GitHub:
`Repository → Settings → Secrets and variables → Actions → Repository secrets → New repository secret`

Crear:
- `SENAMHI_API_KEY` — API key personal emitida tras aprobar la cuenta SENAMHI.
- `CDSAPI_KEY` — personal access token de CDS.

No crear `ANA_API_KEY` hasta que ANA publique/proporcione una credencial oficial y una especificación de consulta.

Para procesos locales, suministrar los secretos mediante el almacén seguro del sistema o variables de entorno de la sesión; no escribirlos en el repositorio ni en un archivo versionado. Reiniciar PyCharm después de actualizar variables de entorno persistentes.

## Estado de cada fuente

| Fuente | Adquisición | Credencial | Estado actual |
|---|---|---|---|
| COES | Reutilizar activos adquiridos | Ninguna adicional | No volver a descargar |
| PISCOp v3.0 | Reutilizar NetCDF/manifest/Silver | Ninguna | Adquirido |
| PISCO-ARNOVIC v1.1 | Reutilizar NetCDF/manifest/Silver | Ninguna | Adquirido |
| ANA inventarios y AOI | WFS/ArcGIS público automatizado | Ninguna | Adquirido |
| ANA series históricas | Conector REST/servicio oficial por implementar tras validar interfaz | No confirmada | Bloqueado por interfaz/fuente |
| SENAMHI WFS inventario | WFS público automatizado | Ninguna | Adquirido |
| SENAMHI observaciones | REST JSON automatizado tras fijar OpenAPI y key | `SENAMHI_API_KEY` | Requiere cuenta aprobada y conector |
| ERA5-Land | CDS API mensual automatizada y BBOX desde AOI Pfafstetter | `CDSAPI_KEY` | Requiere token, aceptación de términos y AOI candidata configurada; crosswalk aún no aprobado |

## Reglas de calidad

- No fabricar observaciones ni inferir unidades, frecuencia, zona horaria, IDs de estación o timestamps de publicación.
- Conservar el payload fuente y SHA-256 por solicitud/archivo.
- Aplicar paginación y límites de consulta según OpenAPI y cuotas del proveedor.
- Respetar 429, `Retry-After`, backoff y timeouts.
- Mantener `available_at` nulo cuando el proveedor no lo publique o no exista evidencia de su política de disponibilidad.
- Mantener los crosswalks estación-cuenca-central como candidatos hasta validación hidrográfica/documental.
- La adquisición de una fuente nunca activa por sí sola Gold ni entrenamiento.


## Instrucciones exactas de activación — solo dos secretos

El proyecto requiere exactamente **dos valores secretos** actualmente identificados. La IP pública de SENAMHI es un dato de autorización de red, no una tercera clave.

### 1. Obtener `SENAMHI_API_KEY`

1. Consultar la IP pública desde el equipo Windows que ejecutará inicialmente las adquisiciones:

   ```powershell
   Invoke-RestMethod -Uri "https://api.ipify.org"
   ```

   Registrar el valor IPv4/IPv6 público devuelto. No usar direcciones privadas del tipo `192.168.x.x`, `10.x.x.x` o `127.x.x.x`.

2. Abrir el formulario oficial de cuenta:
   https://tendhis.sispac.net.pe/investigadores/interoperabilidad/cuenta/registro/

3. Completar nacionalidad, DNI, correo, institución, motivo e IP pública de origen. Para el propósito del proyecto puede utilizarse esta descripción:

   ```text
   Investigación universitaria para el pronóstico probabilístico de generación hidroeléctrica en centrales seleccionadas del SEIN. Se requiere consultar automáticamente series históricas meteorológicas e hidrológicas de estaciones, conservando atribución, procedencia y límites de consulta del SENAMHI.
   ```

   Institución: Universidad Nacional de Ingeniería (UNI).

4. En IP públicas de origen, introducir la IP pública obtenida en el paso 1. Si la ejecución se moverá a un servidor distinto, añadir también su IP pública fija. El formulario admite varias IP/rangos separados por comas; no admite IP privadas/locales.

5. Confirmar el enlace recibido por correo y esperar la revisión/aprobación del SENAMHI.

6. Iniciar sesión en la plataforma y abrir **Mi cuenta**. Copiar la API key personal.

7. Crear un único GitHub Repository Secret:
   - Name: `SENAMHI_API_KEY`
   - Value: la API key copiada de Mi cuenta.

La clave personal se envía al proveedor mediante la cabecera HTTP `apikey`. Nunca se copia al repositorio ni se pega en el chat.

**Límite de IP:** si el programa corre localmente en este Windows, SENAMHI verá la IP pública de esta conexión. Un GitHub-hosted runner no comparte una única IP de salida fija: no se debe autorizar una IP aleatoria. Para ejecutar el workflow desde GitHub Actions, usar un self-hosted runner conectado a una red cuya IP esté registrada o un runner/servidor con egress IP estática. Si cambia la IP dinámica del ISP, hay que actualizar la lista autorizada en SENAMHI.

**Estado de código:** el cliente SENAMHI todavía debe implementarse contra las operaciones concretas de la especificación OpenAPI del portal. Tener la API key no basta para inventar rutas o parámetros. La primera integración deberá importar el OpenAPI oficial y cubrir catálogo de estaciones, variables, observaciones históricas, paginación, límites y errores antes de ejecutar la descarga masiva.

### 2. Obtener `CDSAPI_KEY`

1. Crear/iniciar sesión en https://cds.climate.copernicus.eu/.
2. Abrir el perfil de usuario y copiar el **Personal Access Token** que proporciona CDS.
3. Abrir el producto ERA5-Land:
   https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land
4. Aceptar una sola vez los Terms of Use del dataset desde su página.
5. Crear el segundo GitHub Repository Secret:
   - Name: `CDSAPI_KEY`
   - Value: el Personal Access Token de CDS.

No crear `CDSAPI_URL`: el script existente usa la URL estándar por defecto. El input `accept_terms=yes` del workflow (o `CDS_TERMS_ACCEPTED=YES` en una ejecución local) es una confirmación del operador de que ya se aceptaron los términos; no es otra clave.

### 3. Crear exactamente los dos Repository Secrets

Abrir:
https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/settings/secrets/actions

Seleccionar **New repository secret** dos veces y crear estos dos nombres, respetando mayúsculas y guiones bajos:

| # | Secret name | Value |
|---:|---|---|
| 1 | `SENAMHI_API_KEY` | API key emitida por SENAMHI |
| 2 | `CDSAPI_KEY` | Personal Access Token de CDS |

No crear `ANA_API_KEY`, `SENAMHI_IP`, `CDSAPI_URL` ni un secreto adicional para la IP. La IP pública se registra en el formulario de autorización SENAMHI, no en GitHub Secrets.

## ANA — qué sigue y qué no debe hacer el operador

**ANA continúa en P02.** No se retira de la adquisición ni se sustituye por ERA5/PISCO.

Ya adquiridos y reutilizables, sin repetir descargas:
- Inventario geoespacial ANA de estaciones.
- Geometrías hidrográficas ANA Pfafstetter y AOI candidatos.
- Perfiles y cola de candidatos estación-cuenca generados en el pipeline.

La serie histórica que falta debe buscarse en los servicios oficiales ANA:
- Observatorio SNIRH por cuencas: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx
- Reportes ONRH (reporte hidrológico y embalses): https://snirh.ana.gob.pe/onrh/Reportes.aspx?R=PRIOS
- Portal SNIRH / servicio oficial: https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos
- ANDREA, herramienta ANA de análisis de series hidrológicas: https://www.gob.pe/institucion/ana/noticias/729394-ana-lanza-herramienta-para-analisis-de-datos-y-recursos-estadisticos-para-el-agua

Las páginas institucionales describen ONRH como fuente de información de niveles/caudales y embalses y ANDREA como herramienta que analiza series hidrológicas existentes en SNIRH. Sin embargo, no se ha verificado una especificación pública de API/credenciales para extraer en lote todo el histórico de ANA. Los WFS de estaciones y cuencas son inventarios/geometría; no equivalen a observaciones temporales.

Por tanto, no hay ningún trámite de descarga manual que el operador deba realizar ahora ni existe una tercera clave que deba crear. La tarea pendiente del repositorio es verificar los servicios de datos temporales oficiales de ONRH/ANDREA, localizar su API/OpenAPI o mecanismo institucional de acceso y construir un adquiridor automatizado autenticado solo si ANA documenta ese mecanismo. Si ANA exige autorización institucional, se solicitará acceso técnico al servicio, no que el usuario descargue y procese CSV manualmente.

## Reglas de ejecución del proyecto

1. No repetir la adquisición ya completada de COES, PISCOp v3, PISCO-ARNOVIC, ANA Pfafstetter ni SENAMHI WFS.
2. No ejecutar aún la adquisición SENAMHI desde GitHub-hosted runners hasta que exista egress IP autorizado y un cliente construido con el OpenAPI real.
3. ERA5-Land puede adquirirse sobre la AOI geográfica candidata configurada sin introducir coordenadas; no interpretar esa descarga como aprobación de la vinculación con una central ni habilitar Gold/training.
4. Mantener Gold y training desautorizados hasta completar las compuertas del proyecto.


## Reutilización de archivos descargados y contingencia de versiones

Los workflows `.github/workflows/p02-public-hydromet-acquisition.yml` y `.github/workflows/p02-public-hydromet-parallel.yml` restauran los artefactos de la última ejecución exitosa que conserva los cuatro grupos de fuentes (PISCOp, PISCO-ARNOVIC, ANA Pfafstetter y SENAMHI WFS). La caché persistente de GitHub Actions se guarda con una clave derivada de los SHA-256 de los manifiestos fuente. En ejecuciones posteriores se restaura esa caché antes de consultar artefactos antiguos; si cambia una edición o un manifiesto, se crea una clave nueva y se conserva la anterior.

La descarga de productos se encuentra **desactivada por defecto**: una ejecución de consulta/restauración no vuelve a adquirir los NetCDF, GeoJSON ni catálogos ya validados.

- `acquire_missing_sources=false`: restaura originales y manifiestos, verifica/reutiliza AOI y genera el resumen de estado. No inicia descargas nuevas.
- `acquire_missing_sources=true`: ejecuta los adquiridores. Los que tienen una pareja RAW/manifest válida deben devolver `REUSED_VALID_CACHE`; no vuelven a transferir los datos.
- `refresh_ana_station_catalogue=true`: crea un nuevo `run_id` y un manifiesto nuevo para los catálogos ANA. No sobrescribe los RAW ni manifiestos previos.
- `refresh_piscop_v3=true`: solo es necesario cuando Figshare anuncia una edición distinta. El adquiridor verifica primero que el RAW anterior coincide con su manifiesto; lo mueve a `data/raw/pisco/history/` y su manifiesto a `data/manifests/pisco/history/`, y luego adquiere la edición nueva al path canónico. Si el RAW anterior no coincide con su propio checksum, se detiene sin tocarlo.
- `refresh_ana_hydrographic_units=true`: descarga un nuevo run ANA IDEP; conserva los RAW por ejecución y mueve la geometría normalizada y su manifiesto anteriores a `data/interim/ana/hydrographic_units/history/` y `data/manifests/ana/history/`.
- `refresh_senamhi_station_catalogue=true`: crea un run WFS nuevo; conserva los GeoJSON/CSV anteriores y archiva el manifiesto apuntador anterior en `data/manifests/senamhi/history/`.
- Las cuatro opciones de refresh requieren `acquire_missing_sources=true`. Sin ese interruptor, el workflow solo restaura y verifica.

PISCO-ARNOVIC, ANA IDEP y SENAMHI WFS también conservan sus compuertas de checksum/manifiesto. Si hay una pareja incompleta o un checksum incorrecto, la política es fallar cerradamente y preservar los archivos existentes; no se reutiliza un archivo solo porque tenga el tamaño esperado.

Los manifiestos ANA/SENAMHI pueden contener rutas absolutas del runner que hizo la descarga. Los adquiridores y el auditor ahora reubican esos paths usando el sufijo relativo bajo `data/` después de restaurar un artifact en otro runner; validan bytes y SHA-256 antes de declarar `REUSED_VALID_CACHE`.

En ejecución local, si no se proporcionan `--north/--west/--south/--east` ni una AOI explícita, `scripts/acquire_era5_land.py` lee automáticamente `configs/era5_land_aoi.yaml`. Para cambiar la cuenca se modifica esa configuración (no se inventan coordenadas):
```powershell
python scripts/acquire_era5_land.py --date-from 2018-01-01 --date-to 2025-12-31
```

Los artefactos de GitHub Actions tienen retención limitada. Si ya no existe un artefacto restaurable, el workflow lo informa y requiere una ejecución explícita con `acquire_missing_sources=true` para reconstruir el conjunto. No se versionan los datos grandes dentro de Git.
