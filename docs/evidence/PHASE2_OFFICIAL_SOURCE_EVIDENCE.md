# P02 — evidencia externa de catálogo y productos (Fase 2)

Consulta documental: 2026-12-07. Este registro técnico no acredita que los datasets se hayan descargado.

| Fuente/producto | Catálogo/documento | Hechos técnicos usados | Límite |
|---|---|---|---|
| ANA SNIRH | https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos | Portal oficial de consulta e integración de información hídrica | No especifica API masiva ni cobertura de serie por estación |
| SENAMHI descarga | https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos | Servicio de descarga hidrometeorológica; para descarga histórica diaria se exige registro | Registrar acceso, variable, ficha, licencia y disponibilidad |
| PISCO | https://www.senamhi.gob.pe/load/file/01401SENA-92.pdf | P, TA y PET diarios a 0,1°; subproductos estables descritos 1981–2016; PISCO-HyM GR2M representa caudal simulado mensual | No es aforo observado; fijar release |
| PISCOt v1.2 | https://www.nature.com/articles/s41597-023-02777-w | Tmax/Tmin diarias 1981–2020, 0,01° y alternativas 0,05°/0,10°, NetCDF | Verificar términos del repositorio que sirve el archivo |
| PISCO-ARNOVIC v1.1 | https://www.hydroshare.org/resource/f723d6c762ca45b6936dd9489bc44842/ | Caudal medio diario simulado en 11 913 tramos; forcing PISCO 0,1°; ARNO/VIC y routing RAPID; 43 estaciones de calibración/validación 1981–2020 | Periodo exacto del archivo debe leerse en NetCDF; verificar COMID |
| ERA5-Land | https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land | Reanálisis horario 0,1°, desde 1950; condiciones CDS/CC-BY 4.0 | No sustituye pronóstico disponible en el origen |
| SM2RAIN-ASCAT | https://essd.copernicus.org/articles/11/1583/2019/ | Dataset de lluvia global diaria 2007–2018, muestreo espacial 12,5 km | Hay otras releases; fijar versión y términos |
| GSMaP | https://developers.google.com/earth-engine/datasets/catalog/JAXA_GPM_L3_GSMaP_v8_operational | Tasa de precipitación global, horario, 0,1° | Confirmar colección/vintage y atribución JAXA |
| IMERG V07 | https://gpm.nasa.gov/data/directory | Desde enero 1998, 0,1°, ~10 km, 30 min; Final ~3,5 meses de latencia | Distinguir Final de Early/Late y preservar vintage |
| SEAS5 | https://confluence.ecmwf.int/pages/viewpage.action?pageId=212459706 | Ensamble 51 miembros, ciclo mensual, hasta 7 meses, resolución modelo ~36 km | Pronóstico estacional: emisión/miembro/valid_time obligatorios |

## Tipos de producto

- Observación de estación: valor reportado por ANA/SENAMHI; exige estación, variable, control de calidad, unidad y fecha real de publicación.
- Grilla de análisis/reanálisis: producto espacial (PISCO, ERA5-Land o satélite); no es medición en central ni necesariamente estuvo disponible en valid_time.
- Caudal simulado: PISCO-ARNOVIC es modelado por tramo, no observación de aforador.
- Pronóstico archivado: SEAS5 o pronósticos hidrológicos. Sólo es covariable causal si la corrida estaba disponible en el origen.

Términos no expresos en la ficha del release se mantienen review_required. No se hereda automáticamente licencia de un artículo ni de la mera visibilidad pública de un portal.
