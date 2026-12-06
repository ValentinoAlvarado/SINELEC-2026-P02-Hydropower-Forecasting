# P02 — arquitectura multifuente a 15 minutos

## Decisión de modelado

El target principal pasa a ser `active_power_mw_15min`: potencia activa de generación, por punto de medición hidroeléctrico aprobado, en intervalos COES H1–H96 de 15 minutos. La fuente COES identifica el tipo de medición como `POTENCIA ACTIVA GEN`; su ayuda pública define H1=00:15 y H96=00:00 del día siguiente. La ayuda de GET no declara la unidad ni proporciona fecha por fila. Por tanto, la etiqueta MW y el uso como target requieren aprobación de la semántica de unidad y de la fecha efectiva de cada registro.

## Hallazgo crítico de la auditoría ya preservada

La adquisición anual GET de 2024/2025 contiene 954/973 filas, H1–H96 y descripciones de potencia activa/reactiva, pero no contiene `Medifecha`, ni identidad de planta en el GET. La respuesta POST de 2025 tiene 973 filas y campos adicionales, pero en la muestra auditada `Medifecha`, `Central`, `Equinomb` y empresa son nulos o cero; `FechaFila` y `DatePeriodo` contienen la fecha sentinel 0001-01-01. El parámetro `fechaInicio` no se usará como fecha observada. No existe aún una serie temporal utilizable demostrada por esos snapshots.

## Fuentes multifuente y papel

| Fuente | Variables candidatas | Resolución de origen | Uso permitido en el diseño |
|---|---|---:|---|
| COES MedidoresGeneracion | Potencia activa generada; metadatos de punto | 15 min (H1–H96) | Target después de validar fecha, unidad y punto |
| SENAMHI estaciones | Precipitación, temperatura, humedad, nivel de río | Horaria/diaria según estación | Covariables observadas rezagadas; asociar estación a cuenca |
| SENAMHI PISCO | Precipitación y temperatura grilladas | Diaria | Antecedentes hidrometeorológicos por cuenca/celda |
| ANA/SNIRH | Caudal, nivel, estación y cuenca | Según estación/portal | Covariables hidrológicas rezagadas |
| ERA5-Land | Precipitación, temperatura, escorrentía, humedad del suelo | Horaria | Reanálisis retrospectivo rezagado; no tratar como pronóstico disponible en tiempo real |
| COES operación | Despacho, indisponibilidades y contexto operativo | Según endpoint | Contexto operativo solo con semántica y disponibilidad verificadas |
| MINEM/OSINERGMIN | Capacidad, ubicación, salto, turbina, empresa | Estática/anual | Metadatos de entidad; no sustituye series temporales |

SENAMHI ofrece datos históricos y en tiempo real por estación; las variables y cadencias dependen del tipo de estación. Su portal de investigador también publica estaciones, datos y servicios de interoperabilidad WMS/WFS/API. El acceso histórico de algunas descargas requiere registro. Los datasets MINEM/OSINERGMIN ya inventariados son metadatos contextuales, no series de potencia.

## Reglas de integración

1. Preservar cada fuente raw con URL, parámetros, fecha de descarga, hash, licencia y esquema.
2. Normalizar todos los tiempos a `America/Lima`, conservando el timestamp original y la semántica de inicio/fin de intervalo.
3. Usar claves aprobadas: punto COES → unidad/central → empresa → estación/cuenca/celda. No hacer joins fuzzy por nombre como evidencia.
4. Para target de 15 minutos, expandir H1–H96 a 96 timestamps solo si `Medifecha` es una fecha real y su convención está confirmada.
5. Adjuntar covariables con `available_at <= forecast_origin` mediante backward as-of join y límite de antigüedad. No forward-fill ilimitado.
6. La precipitación diaria y los caudales horarios se conservan a su resolución nativa; se agregan o alinean solo con reglas físicas y temporales documentadas.
7. ERA5-Land/PISCO históricos son reanálisis/reconstrucciones: usar únicamente rezagos para experimentos retrospectivos y no presentarlos como pronóstico meteorológico disponible al origen.
8. Mantener faltantes como faltantes con indicadores de disponibilidad; no reemplazar cero, interpolar o extrapolar sin protocolo.
9. Separar evaluación por central/unidad y por horizonte 15 min, 1 h, 2 h, 6 h y 24 h. Validación y holdout estrictamente cronológicos.

## Estado actual y ejecución

El contrato y los builders se encuentran en:
- `configs/experiment_15min_multisource.yaml`
- `configs/multisource_feature_store.yaml`
- `scripts/build_coes_hydro_15min_dataset.py`
- `scripts/build_multisource_features.py`

Comandos:

```powershell
python scripts/probe_coes_generation_post_metadata.py --dates 2024-01-01,2025-01-01
python scripts/build_coes_hydro_15min_dataset.py --config configs/experiment_15min_multisource.yaml --unit-status UNVERIFIED
python scripts/build_multisource_features.py --config configs/multisource_feature_store.yaml
```

El segundo comando debe bloquearse hasta que exista un crosswalk aprobado y la unidad haya sido verificada. Esa es la conducta correcta con los snapshots actuales. El builder de covariables solo integra archivos existentes y exige `available_at`; no fabrica observaciones ni usa información futura.

## Fuentes oficiales

- COES MedidoresGeneracion: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
- COES Servicio Mediciones WebApi: https://appserver.coes.org.pe/waMediciones/Help
- SENAMHI Portal del investigador: https://tendhis.sispac.net.pe/investigadores/
- SENAMHI datos hidrometeorológicos: https://www.datosabiertos.gob.pe/dataset/datos-hidrometeorol%C3%B3gicos-de-libre-acceso
- MINEM Datos Abiertos: https://www.datosabiertos.gob.pe/
- OSINERGMIN GIS: https://gisem.osinergmin.gob.pe/serverch/rest/services/Electricidad/Electricidad/MapServer/3
