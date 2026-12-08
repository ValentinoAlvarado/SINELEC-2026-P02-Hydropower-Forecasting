# P02 — auditoría inicial de integración multisource

**Corte:** 2026-12-07  
**Rama:** feature/coes-meter-export-ingestion-gate  
**HEAD auditado:** de17bdd52b1b9b54e39d8fdc75a66ab2e1f22745

## Resultado ejecutivo

El repositorio tiene componentes COES, un downloader MINEM/OSINERGMIN, registro de fuentes, plantillas ANA/SENAMHI y utilidades de causalidad. No es una integración completa. ANA y SENAMHI no tienen series originales registradas; MINEM y OSINERGMIN tienen manifiestos históricos, pero no bytes RAW en el árbol Git; no existe crosswalk físico validado que autorice Gold/entrenamiento.

## Componentes existentes al HEAD

| Componente | Estado | Límite |
|---|---|---|
| scripts/ingest_official_sources.py | Descarga OSINERGMIN ArcGIS y MINEM | No ANA/SENAMHI; no autoriza Gold |
| scripts/audit_multisource_inventory.py | Verifica integridad y estructura CSV/XLSX/GeoJSON | No prueba semántica ni crosswalk |
| configs/multisource_sources.yaml | Registro parcial | YAML no acredita adquisición |
| src/hydropower_forecasting/sources/base.py | Interfaz común | No es adaptador por fuente |
| src/hydropower_forecasting/sources/coes_sicoes.py | Adaptador COES | Identidad/unidad y acceso pendientes |
| templates/ana_hydrology_daily_template.csv | Plantilla | No es serie |
| templates/senamhi_station_daily_template.csv | Plantilla | No es serie |
| scripts/build_multisource_features.py | Unión temporal con available_at | Experimento 15-min; no garantiza datos disponibles |
| src/hydropower_forecasting/data/processing.py | Lags con control causal | No reemplaza vintages ni crosswalk |
| scripts/build_daily_mwh_panel.py / scripts/build_coes_gold_daily.py | Constructores COES existentes | No habilitar hasta aprobar target oficial |

## Matriz de fuentes

El periodo se declara comprobado sólo si existe evidencia de recurso o manifiesto. Los periodos estimados/no comprobados se indican expresamente.

| Fuente | Implementación / adquisición | Archivos y cobertura | Variables, unidades, frecuencia, resolución | Acceso / licencia | Pendientes / estado |
|---|---|---|---|---|---|
| COES generación | Adaptadores, portal, WebApi y pipeline existentes. Depende de sesión/exportación y rutas documentadas | RAW no está en árbol actual. Auditoría histórica: 177 IDs catálogo y 432 IDs de medidores, cero coincidencias exactas | Target: energía diaria oficial MWh/día, [D 00:00,D+1 00:00), America/Lima. H1-H96 sin semántica no se interpreta | SICOES/API COES; semántica, unidades y licencia por confirmar | Medidor→unidad→central y target diario: HOLD |
| ANA / SNIRH | Antes: consulta/runbook, no adaptador. Esta fase agrega importador local, no API/login | Sin CSV/JSON/NetCDF de estación en data/raw; sin periodo recibido | Nivel, caudal, embalse y metadatos según recurso; unidad/frecuencia de ficha. Punto/estación o capa | Visor SNIRH, exportación oficial; licencia por recurso | Seleccionar estación/cuenca, ficha, unidad, periodo, datum y términos; enlace hidrográfico: HOLD |
| SENAMHI estaciones | Antes: catálogo/runbook y plantilla, sin serie. Esta fase agrega importador local | Sin serie de estación en data/raw; cobertura no demostrada | Precipitación, Tmax, Tmin; usualmente diario en descarga histórica; unidad/frecuencia por producto. Punto/estación | Servicio de descarga; registro requerido para datos históricos diarios; licencia no asumida | Cuenta autorizada, ficha, variable, available_at y licencia: HOLD |
| OSINERGMIN GIS | Downloader ArcGIS REST ya existente | Manifiesto 2026-12-06: 125 features, 112 TIPO_SISTEMA=I, SHA-256 259c7ee0855bbcd0a024a4ce88c9751e8e3d16f93b6d47c664d551bd17cbba05. RAW ausente del árbol actual | Vintage 2014; EPSG:4326. POT_INST alias MW; POT_EFEC unidad sin confirmar; CAUDAL_M3 sin base temporal; SALTO string | ArcGIS público; licencia explícita no localizada | Vintage antiguo, semántica/unidad/derechos y vínculo COES: HOLD |
| MINEM capacidad instalada | Downloader DKAN/HTML existente | CSV/XLSX del mismo dataset; manifests presentes, RAW ausente. SHA CSV 769b44...; XLSX 312133... | Central/empresa/origen/sistema/capacidad; inventario, no serie. Unidad requiere confirmar | PNDA; ODC Attribution registrado | Recuperar RAW, unidad/fecha de corte, reconciliar; no es target: HOLD |
| MINEM directorio | Mismo downloader | CSV/XLSX del mismo dataset; manifests presentes, RAW ausente. SHA CSV 7312f0...; XLSX d02673... | RUC/razón social/contacto; no es serie ni inventario geográfico | ODC Attribution registrado | Normalización empresarial con identificador; HOLD |
| MINEM concesiones | URL catalogada, no adquirida | Sin raw; frecuencia mensual publicada | Geometría de concesión, no prueba de central operativa | PNDA ODC Attribution catalogada | Descargar y auditar geometría/periodo/titular: HOLD |
| PISCO P/TA/PET | Documentado, no descargado | SENAMHI documenta estables 1981-2016, Perú/cuencas transfronterizas | Precipitación, temperatura y PET diarios; 0,1° | Elegir versión/repositorio, licencia por producto | Fijar release y evaluar sesgo: HOLD |
| PISCOt v1.2 | Paper/catalogue, no descargado | 1981-2020 | Tmax/Tmin diarios; 0,01° (alternativas 0,05/0,10°); NetCDF | Repositorios del paper; términos por verificar | Sólo temperatura grillada; HOLD |
| PISCO-ARNOVIC v1.1 | HydroShare descrito, no descargado | 11 913 tramos; validación de modelo con 43 estaciones 1981-2020; periodo de cada archivo por verificar | Caudal medio diario simulado m³/s; NetCDF/GeoPackage; WGS84; forzantes PISCO 0,1° | HydroShare público; revisar términos/cita | Modelado, no aforo; crosswalk COMID: HOLD |
| ERA5-Land | CDS documentado, no descargado | Desde 1950; verificar último día entregado | Reanálisis horario; 0,1° (~9 km) | CDS cuenta/API; CC-BY 4.0 en catálogo | No equivale a forecast; available_at real: HOLD |
| SM2RAIN-ASCAT | Documentado, no descargado | Release científica 2007-2018 (12,5 km/día); variante 2007-2022 (0,1°/día) | Precipitación satelital estimada diaria | Zenodo/H SAF; licencia por release | Elegir versión/cobertura/unidad: HOLD |
| GSMaP v8 | Catálogo JAXA, no descargado | Global desde 1998; cutoff de colección | Tasa de precipitación horaria; 0,1° | JAXA/Earth Engine; atribución JAXA | Fijar producto y separar tasa/acumulación: HOLD |
| IMERG V07 | Directorio NASA GPM, no descargado | Desde 1998; Final ~3,5 meses de latencia | Precipitación/tasa 30 min; 0,1° | NASA GES DISC/GPM; términos por producto | Distinguir Early/Late/Final/vintage: HOLD |
| SEAS5 | ECMWF/C3S documentado, sin vintages | Inicialización mensual, hasta siete meses | Ensamble 51 miembros, ~36 km; muchos productos mensuales y campos diarios específicos | ECMWF MARS/CDS; términos por producto | Issue time, miembro y valid_time disponibles al origen: HOLD |

## Estado de los archivos

El árbol Git de HEAD contiene sólo data/raw/.gitkeep y data/raw/README.md. Cinco manifiestos individuales históricos MINEM/OSINERGMIN más el resumen del 6-dic-2026 registran una ejecución local, pero el hash no puede revalidarse contra bytes ausentes en el checkout. Los pares CSV/XLSX son dos datasets con dos formatos cada uno, no cuatro fuentes independientes.

## Compuertas físicas y causales

1. COES point/meter→unidad→central: sin crosswalk aprobado; histórico 432 puntos frente a 177 IDs catálogo con cero coincidencias exactas.
2. ANA/SENAMHI estación→cuenca→central: no hay enlaces validados; cercanía no basta.
3. MINEM/OSINERGMIN asset→central: identificador/documento y evidencia; nombre sólo genera candidatos.
4. Observaciones: observed_at <= forecast_origin y available_at <= forecast_origin.
5. Pronósticos: forecast_issue_at <= forecast_origin, available_at <= forecast_origin, valid_time enlazado con target_date.
6. Gold conserva generación oficial diaria COES MWh/día; no convierte despacho MW, caudal ni H1-H96 no verificado.

**Resultado general: HOLD.** No se ejecutó entrenamiento empírico en esta fase.
