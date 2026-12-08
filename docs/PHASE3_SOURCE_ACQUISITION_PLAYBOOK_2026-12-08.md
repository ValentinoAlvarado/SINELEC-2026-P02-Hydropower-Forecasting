# P02 Phase 3 — practical source-acquisition playbook

**Scope:** instructions for obtaining the ANA, SENAMHI and PISCOp datasets already listed in the repository. Acquiring a file does not approve its units, crosswalk, licence, causal availability or use in Gold.

## First gate: define the plant cohort and basins

Before downloading many station or gridded files, choose the hydroelectric plants to study and document each plant's basin/sub-basin. The approved cohort in `configs/plants.yaml` is currently empty. Do not download a nationwide station archive and then assign stations to plants by nearest distance.

For every selected plant, prepare:
- source-verified company, plant and generating-unit IDs;
- basin and sub-basin identifiers and a documentary/hydrographic basis;
- coordinates and coordinate reference system;
- intended target period and forecast horizons.

## 1. ANA — SNIRH / ONRH / ANDREA

### Station catalogue (metadata only)

The Mantaro SNIRH ArcGIS service describes **37 hydrometric stations**, including eight on the main Mantaro river axis. It is a catalogue of station locations/attributes, not a historical time-series download.

**Route A — SNIRH map**
1. Open the [SNIRH Visor por Cuencas](https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx).
2. Search/select the relevant Unidad Hidrográfica (U.H.) for the approved plant basin.
3. Open the thematic/layer catalogue and find hydrometric stations / estaciones de aforo.
4. Use **Datos → Exportar** (the viewer exposes this control) to export the visible station records, where available.
5. Preserve station code, station name, coordinates, river, basin, altitude, source metadata, export date and all original fields. Do not silently rename or complete missing fields.

**Route B — direct Mantaro layer query**
The public service is [OA_Mantaro/SW_Estaciones_Aforo](https://geosnirh.ana.gob.pe/server/rest/services/OA_Mantaro/SW_Estaciones_Aforo/FeatureServer). Layer 0 is `Estaciones de Aforo`. The layer's description reports 37 stations. If the portal is responsive, query layer 0 with `where=1=1`, `outFields=*`, `returnGeometry=true`, `outSR=4326`, `f=geojson`. The previous automated GitHub Actions attempt timed out, so use the visor/browser fallback or request the export directly from ANA rather than treating the timeout as proof that no data exist.

### Historical flow/level series (the actual hydrology data)

The point catalogue alone does not provide the daily/hourly river-discharge series needed for modelling. Use ONRH/ANDREA where the station series are available, or request the export from ANA. Official SNIRH contact: **snirh@ana.gob.pe**.

Request, per station:
- station code and official name;
- variable (discharge/caudal, stage/level, reservoir level);
- declared unit (for discharge, typically m³/s, but use the source declaration);
- native frequency and timestamps/timezone;
- complete historical period and missing-data/QC codes;
- source measurement method and station metadata;
- publication/availability time or release schedule, if archived;
- explicit licence/reuse terms for the catalogue and the time series.

Template request:

> Asunto: Solicitud de series hidrológicas históricas y metadatos — estudio de generación hidroeléctrica en cuencas del SEIN
>
> Estimados/as de la ANA:
>
> Solicito orientación para acceder a las series históricas de caudal y nivel de las estaciones hidrométricas ubicadas en las unidades hidrográficas asociadas a las centrales hidroeléctricas seleccionadas para un estudio académico de pronóstico de generación hidroeléctrica.
>
> Agradeceré indicar el procedimiento de exportación mediante SNIRH/ONRH/ANDREA y, de ser posible, facilitar para cada estación el código y nombre oficial, coordenadas, río/cuenca, variable, unidad, frecuencia, periodo disponible, control de calidad y códigos de dato faltante. También agradeceré precisar las condiciones de uso, redistribución y cita de los datos.
>
> Podemos remitir la relación de estaciones o el polígono/cuencas de interés para acotar la solicitud.
>
> Atentamente,  
> Equipo de investigación — SINELEC 2026, P02

Do not infer station-to-plant mapping from proximity alone. Verify upstream/downstream position, river network, basin membership, diversions/reservoirs and documentary evidence.

## 2. SENAMHI — conventional/automatic station observations

This source is for **meteorological station observations** in the present project registry: daily precipitation, maximum temperature and minimum temperature. Do not confuse it with ANA streamflow observations.

1. Open [SENAMHI — Registro](https://www.senamhi.gob.pe/?p=registro).
2. Register through the official form (it requests identity/contact fields such as DNI, email and telephone). Do not send those credentials or identity values to the project chat.
3. Confirm the account and receive the password by email.
4. Open [Descarga de datos hidrometeorológicos](https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos) and sign in.
5. Select the station from the map/list. Prefer stations in the same basin or a defensible nearby climatic zone; record the station code, coordinates, elevation, type and network.
6. Select the required historical period and download the native TXT/table. The official service describes daily values by year, month, day, precipitation, Tmax and Tmin. Availability varies by station; do not assume all stations have a complete daily record.
7. Save the original file unchanged in `data/raw/senamhi/stations/<station_id>/`. Create one manifest per file with retrieval time, page/URL, station ID, period, bytes, SHA-256, original headers, declared units, missing-value codes, QC metadata and licence/terms evidence.

The public service requires registration and a password delivered by email. The public data catalogue's licence field is not sufficient by itself to infer unrestricted reuse: retain the applicable terms for the downloaded product. If the study needs observed river flow rather than weather variables, use the relevant hydrological station export and verify its variable/unit; do not substitute precipitation for discharge.

## 3. PISCOp v3.0 — gridded daily precipitation

Public record: [PISCOp v3.0, Figshare DOI 10.6084/m9.figshare.32411886.v2](https://doi.org/10.6084/m9.figshare.32411886.v2). The record describes a daily gridded precipitation product for 1981–2025 at 0.1° resolution and displays a GPL 3.0+ licence. Expected NetCDF file: `PISCOp_d.nc`, approximately 1.52 GB.

**Manual route**
1. Open the Figshare DOI above.
2. Inspect the version 2 record's file-level metadata and licence; retain a screenshot/PDF or metadata JSON as rights evidence.
3. Download the `PISCOp_d.nc` file (not the source-code repository) to a temporary download folder.
4. Verify the downloaded file is exactly 1,527,191,910 bytes and MD5 `01a7259f4a4fa38158496e3670bb1794` as listed for the record. Do not rename or overwrite an existing RAW file until the checks pass.
5. Move the verified original to `data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc`; write a SHA-256 manifest and retain the DOI/version and licence record.

**Repository automation**
The repository script `scripts/acquire_piscop_v3.py` now accepts the GPL 3.0+ URL declared by the public record, in addition to its existing CC BY 4.0 / CC0 allowlist. The GitHub Actions workflow is intentionally `workflow_dispatch` only because this is a 1.5-GB download. It has not been run as part of this update. After verifying the exact version/file metadata, run **Actions → p02-pisco-v3-acquisition → Run workflow**. If the public API integration fails during Figshare's platform/API transition, use the manual route and record the resulting API error; never bypass the file checksum or licence gate.

PISCOp is a **gridded precipitation product, not a point-station time series**. Its acquisition does not complete Silver. You must first define the approved basin/AOI, mask/extract the grid cells, choose a physically justified basin aggregation method, inspect spatial/temporal missingness and retain the grid metadata. Its retrospective product availability date for historical forecast origins is not yet established; do not leak a dataset published later into a causal backtest.

## File layout and commands

RAW originals are excluded by `.gitignore`; do not commit the NetCDF, station data or large exports.

```text
data/raw/
  ana/
    station_catalogue_mantaro.geojson
    series/<station_id>/...
  senamhi/
    stations/<station_id>/...
  pisco/
    PISCOp_d_v3.0_1981-2025.nc
data/manifests/
  ana/
  senamhi/
  pisco/
```

Use the existing acquisition scripts where they match the export:
- ANA candidate catalogue: `python scripts/acquire_ana_mantaro_station_catalog.py` (the hosted endpoint timed out previously; use the browser/export fallback).
- PISCOp: manual workflow dispatch or the manual verified download procedure above.
- SENAMHI: authorized user export; no automated scraper should bypass the login/captcha or site terms.

After download, inspect structure and metadata first; do not merge to Gold or train until units, event time, availability, station/plant linkage, rights and quality gates pass.
