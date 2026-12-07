# Official source acquisition map — P02

**Purpose.** Record verified public entry points and documented query surfaces for acquiring source data for the P02 hydropower forecasting study. This is an acquisition/reconnaissance specification, not evidence that any series has already been downloaded or that its measurement semantics have been validated.

**Research date:** 2026-12-07  
**Repository status at preparation:** the daily MWh panel and QC workflow are merged; scientific data authorization remains gated.

## 1. COES — generation measurements

### Public portal

- [Medidores de Generación](https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion)
- The page exposes initial/final dates, company, generation type, parameter selectors, and export options for Excel horizontal, Excel vertical, and CSV.
- This is the primary acquisition surface to investigate for measured generation. The page alone does not establish whether a selected parameter is average active power, energy, or another quantity; capture the parameter label and export metadata with every acquisition.

### Documented Web API

- [COES Mediciones WebApi help](https://appserver.coes.org.pe/waMediciones/Help)
- Documented routes:
  - `GET /api/MedidoresGeneracion?fechaInicio={fechaInicio}`: list generation meters for a given year.
  - `POST /api/MedidoresGeneracion?fechaInicio={fechaInicio}`: listed but not documented.
  - `GET /api/Mediciones`: list measurement points.
  - `GET /api/Mediciones?lectcodi={lectcodi}&fechaIni={fechaIni}&fechaFin={fechaFin}`: historical CDispatch measurement (48).
  - `GET /api/Generacion?fecha={fecha}`: route listed without a description.
- API base documented by the help page: `https://appserver.coes.org.pe/waMediciones/`.
- **Important separation:** the help page explicitly describes `api/Mediciones` as CDispatch historical measurement. Do not treat it as equivalent to the public generation-meter export unless the meter identifier, parameter, units, timestamp convention and measurement boundary are independently matched.
- The `MedidoresGeneracion` route is the first candidate for enumerating meter IDs. Its response schema, pagination, authentication requirements, rate limits and historical coverage still require live probing.

### Other COES data surfaces

- [COES historical hydrology query](https://www.coes.org.pe/Portal/Operacion/HistoricoHidrologia/Index): exposes company, basin, installation, parameter, measurement point, information type, hourly/daily/weekly/monthly/yearly resolution and date filters.
- [COES SEIN database catalogue](https://sicoes.coes.org.pe/Portal/Operacion/CaractSEIN/BaseDatos): separately lists executed dispatch, generation meters, maintenance, unavailable average hourly power and historical hydrology.
- [COES generation indicators](https://www.coes.org.pe/Portal/portalinformacion/Generacion): a separate generation/medidores/SCADA interface. Its presence is not proof that all historical meter data are available for bulk download.

**Acquisition rule:** store each exported original unchanged. Record the exact portal/API route, request parameters, retrieval timestamp, selected company/type/parameter/meter, raw file checksum, file format and any metadata returned. Do not infer `generation_energy_mwh` from dispatch MW. Only integrate 15-minute values after confirming they are average MW for the intended electrical boundary and complete interval set.

## 2. COES — hydrological observations

The COES historical hydrology page explicitly offers hourly through annual resolution and filters for basin, installation, parameter and measurement point. This is a potentially valuable plant-/basin-linked source, and should be tested before relying exclusively on external station sources.

Required extraction inventory:
1. Enumerate available companies, basins, installations, parameters and measurement points.
2. Export hourly and daily records for candidate plants/basins.
3. Preserve source labels and units exactly.
4. Determine whether each variable is flow, level, reservoir volume, discharge or another quantity.
5. Record timestamps, time zone, aggregation semantics, missing-value codes and publication/availability evidence.

Do not assume the historical hydrology portal exposes reservoir storage for every plant or that all series are observed rather than operationally reported.

## 3. SENAMHI — meteorological observations and gridded products

### TENDHIS

- [TENDHIS user guide (SENAMHI, 2020)](https://cdn.www.gob.pe/uploads/document/file/1438907/GUIA_TECNICA_USUARIO_TENDHIS.pdf.pdf)
- The guide distinguishes **observed data** from conventional meteorological stations and **gridded PISCO data** combining station and satellite information.
- The documented variables include minimum temperature, maximum temperature and precipitation.
- The guide describes station/administrative filters for observed data and coordinate selection for gridded data.
- The guide is documentation for the TENDHIS trends interface; do not assume it is a bulk historical-series API. Investigate the current SENAMHI hydrometeorological download service for actual raw series.

### PISCO

- SENAMHI documentation describes PISCO gridded precipitation, air temperature and potential evapotranspiration products. One official technical document describes daily 0.1° products and a stable 1981–2016 period for specific PISCO subproducts; versions and coverage differ by product.
- [SENAMHI technical documentation on PISCO](https://www.senamhi.gob.pe/load/file/01401SENA-92.pdf)
- PISCO is a spatially gridded covariate source, not a substitute for in-situ discharge or plant generation.
- The exact product, version, temporal frequency, grid, units, period and release/vintage must be recorded. Do not combine PISCO versions silently.

### Phisis

- [SENAMHI Phisis information](https://www.gob.pe/21711-consultar-la-informacion-hidrologica-peruana-en-la-plataforma-phisis)
- SENAMHI describes Phisis as exposing river levels/flows, hydrological forecasts, reservoir storage and station information. The documented monitoring description includes a national monitoring map and daily/monthly analysis for representative stations.
- [National hydrological monitoring](https://www.senamhi.gob.pe/servicios/main.php?p=monitoreo-hidrologico)
- [Hydrological forecast service description](https://www.gob.pe/21713-consultar-la-informacion-hidrologica-peruana-en-la-plataforma-phisis-pronostico-hidrologico)
- Distinguish observed monitoring from forecast products. Forecast covariates may only be used if archived forecast vintages and issue/valid times can be retrieved; current forecast values cannot be backfilled as if they had been available historically.

## 4. ANA — water resources information

- [ANA / SNIRH access](https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos)
- ANA describes SNIRH as an institutional and technological integration network for official water-resources information, including the Observatorio del Agua, data analysis and statistical resources.
- The service description provides `snirh@ana.gob.pe` for additional information.
- This establishes an official discovery/access route, not a guarantee of a downloadable, machine-readable daily flow series for every candidate basin. Catalogue station/product availability, obtain original exports and record access conditions.

## 5. Spatial and operational crosswalk

Build an auditable crosswalk; do not assign stations to plants solely by nearest straight-line distance.

Minimum entities and fields:
- Plant and generating-unit identifiers, operator, coordinates and source references.
- River basin / sub-basin / hydrographic unit and upstream/downstream relation.
- Reservoir, intake, diversion, discharge point and relevant measurement point, where applicable.
- ANA/SENAMHI/COES station identifiers, coordinates, elevation, variable, units, record period and source.
- Spatial relationship method (official basin membership, documented network connectivity, catchment intersection, or expert-verified engineering relationship), distance and reviewer.
- Validity period and metadata publication/availability timestamp.

Candidate station-to-plant links remain **provisional** until hydrological connectivity and operational relevance are supported by official maps, technical reports or other primary evidence.

## 6. Licensing, access and provenance

Do not infer an open license from the fact that a portal is publicly viewable or allows export. For every source/product, record:
- Terms of use / license URL and retrieval date.
- Attribution requirements and redistribution restrictions.
- Whether registration, credentials or written authorization are required.
- Any API terms, rate limits and retention conditions.
- Original file URL or endpoint, request parameters, retrieval timestamp, SHA-256, media type, byte size and parser version.

If terms are not stated clearly, mark `license_status: review_required`; do not mark the data as openly licensed.

## 7. Immediate acquisition sequence

1. Probe COES `GET api/MedidoresGeneracion?fechaInicio={year}` for a small year range and preserve the raw response. Establish meter IDs and response schema.
2. Probe COES `GET api/Mediciones` and compare its measurement-point catalogue with the generation-meter catalogue. Do not equate the two without a verified identifier mapping.
3. Use the COES generation-meter portal to export a short known date interval in CSV. Compare the export with API output and record parameter labels, units, interval semantics and time zone.
4. Query COES historical hydrology for candidate basins/installations at hourly and daily resolution. Inventory actual variables and available periods.
5. Catalogue SENAMHI station observations and PISCO products for the selected basin polygons; obtain source originals and metadata.
6. Catalogue ANA/SNIRH and Phisis hydrometric/reservoir products; determine which offer historical downloadable observations versus current monitoring or forecast displays.
7. Build the provisional station/plant crosswalk and review each link.
8. Only then populate the approved plant cohort and enable target/covariate gates.

## 8. Acceptance criteria before modeling

- Generation target has a verified meter/point, plant/unit mapping, physical boundary, quantity, unit, sampling interval, aggregation statistic and timestamp convention.
- A daily MWh target is created only from a verified energy series or complete average-MW intervals integrated over time. Partial days remain missing; no silent prorating.
- Each hydrological/meteo feature has source, station/grid, unit, timestamp, event time, availability time, missing-value semantics and spatial linkage.
- Historical features satisfy `event_time <= forecast_origin` and `available_at <= forecast_origin`.
- Forecast features retain issue time/vintage and valid time; only forecasts actually available at the historical origin may be used.
- Every original source file is immutable and checksummed; all transformations are reproducible.
- Licensing/access status is recorded and reviewed.
- The cohort and source mapping are reviewed before training gates are enabled.

## 9. Evidence links

- COES generation meters portal: https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion
- COES WebApi help: https://appserver.coes.org.pe/waMediciones/Help
- COES historical hydrology: https://www.coes.org.pe/Portal/Operacion/HistoricoHidrologia/Index
- COES database catalogue: https://sicoes.coes.org.pe/Portal/Operacion/CaractSEIN/BaseDatos
- COES generation indicators: https://www.coes.org.pe/Portal/portalinformacion/Generacion
- SENAMHI TENDHIS guide: https://cdn.www.gob.pe/uploads/document/file/1438907/GUIA_TECNICA_USUARIO_TENDHIS.pdf.pdf
- SENAMHI PISCO technical document: https://www.senamhi.gob.pe/load/file/01401SENA-92.pdf
- SENAMHI Phisis: https://www.gob.pe/21711-consultar-la-informacion-hidrologica-peruana-en-la-plataforma-phisis
- SENAMHI hydrological monitoring: https://www.senamhi.gob.pe/servicios/main.php?p=monitoreo-hidrologico
- ANA SNIRH: https://www.gob.pe/86460-acceder-al-sistema-nacional-de-informacion-de-recursos-hidricos

---

**Status discipline:** this document records verified interfaces and a concrete acquisition plan. It does not claim that source data have been downloaded, that a particular plant's meter has been identified, that station mappings are validated, or that licensing has been cleared.
