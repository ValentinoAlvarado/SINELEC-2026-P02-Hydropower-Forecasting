# P02 — runbook de integración multisource (Fase 2)

## 1. Principios

- Ejecutar desde la raíz del repositorio con el entorno instalado.
- No guardar cookies, contraseñas, tokens ni perfiles de sesión en Git.
- RAW se almacena localmente bajo data/raw/external; Git ignora RAW, Silver, Gold y temporales.
- Cada recurso exige manifiesto: URL/procedimiento, consulta, instante, estación/recurso, periodo pedido/recibido, variable, unidad, frecuencia, zona horaria, licencia, tamaño y SHA-256.
- ACQUIRED describe la copia original, no aprobación científica.
- No agregar columnas derivadas al original. Metadatos derivados en manifest o sidecar.

## 2. MINEM y OSINERGMIN: adaptadores existentes

Se conserva el ingestor existente:

~~~powershell
python scripts/ingest_official_sources.py --source osinergmin
python scripts/ingest_official_sources.py --source minem
python scripts/audit_multisource_inventory.py
~~~

MINEM resuelve recursos CSV/XLSX del catálogo para capacidad instalada y directorio empresarial. OSINERGMIN consulta la capa ArcGIS cuyo vintage declarado es 2014. No sobrescribe RAW. Revisar manifiesto y auditoría antes de interpretar campos.

No se añade automáticamente concesiones MINEM ni Anuario 2024: primero resolver recurso/hoja y verificar unidades/periodos.

## 3. ANA / SENAMHI: importación local autorizada

### ANA / SNIRH

1. Seleccionar unidad hidrográfica/cuenca y capa temática en Observatorio.
2. Exportar serie/tabla y ficha de estación por función oficial disponible.
3. Registrar estación, variable, unidad, datum, frecuencia, periodo, cuenca, coordenadas y condiciones.
4. No inferir endpoints internos ni automatizar login.

Portal: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx

### SENAMHI

1. Usar cuenta autorizada en servicio oficial de descarga.
2. Seleccionar estación y variable; conservar exportación original intacta.
3. Guardar ficha de estación y términos aplicables.
4. Registrar zona horaria publicada y cuándo estuvo disponible el dato. No copiar automáticamente la fecha de consulta a available_at.

Servicio: https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos

### Contrato de metadatos

Crear JSON junto a la exportación local. Sustituir todos los valores de ejemplo; no ejecutar con placeholders:

~~~json
{
  "station_id": "CODIGO_OFICIAL_ESTACION",
  "basin_id": "CODIGO_CUENCA_O_UNRESOLVED",
  "variable": "streamflow",
  "declared_unit": "UNIDAD_LITERAL_DE_LA_FICHA",
  "declared_frequency": "daily",
  "requested_start": "2018-01-01",
  "requested_end": "2026-11-30",
  "received_start": "2018-01-02",
  "received_end": "2026-11-29",
  "requested_at_utc": "2026-12-07T10:00:00-05:00",
  "retrieved_at_utc": "2026-12-07T10:05:00-05:00",
  "source_url": "URL_EXACTA_DE_DESCARGA_O_RECURSO",
  "access_method": "manual_authorized_export",
  "license_status": "LICENSE_NOT_SPECIFIED",
  "license_name": null,
  "license_url": null,
  "source_timezone": "America/Lima",
  "period_evidence": "Filtros y fechas inspeccionados en archivo y ficha",
  "available_at_field": null,
  "publication_policy_evidence": null,
  "latitude": null,
  "longitude": null,
  "crs": null,
  "retrieval_parameters": {
    "station": "CODIGO_OFICIAL_ESTACION",
    "variable": "VARIABLE_SELECCIONADA",
    "resolution": "daily"
  }
}
~~~

Las marcas requested_at_utc y retrieved_at_utc son obligatorias, deben incluir offset y deben reflejar la consulta y descarga reales. No copiar fechas de ejemplo. No copiar la unidad de ejemplo sin confirmación documental. Si la licencia no aparece, declarar LICENSE_NOT_SPECIFIED, no asumir licencia abierta.

Importar:

~~~powershell
python scripts/import_institutional_export.py --source ana --file "C:/ruta/export_ana.csv" --metadata "C:/ruta/ana_metadata.json"
python scripts/import_institutional_export.py --source senamhi --file "C:/ruta/export_senamhi.txt" --metadata "C:/ruta/senamhi_metadata.json"
~~~

El importador copia bytes y rehúsa sobrescritura. El manifiesto registra cobertura DECLARED_NOT_YET_VERIFIED; la copia no aprueba cobertura.

## 4. Bronze → Silver

El normalizador acepta CSV/TXT de una variable por ejecución. Requiere columna inequívoca de evento, disponibilidad y valor. Si la fuente no ofrece timestamp/política verificable de disponibilidad, Silver causal queda en HOLD; no sustituirlo por fecha de consulta.

~~~powershell
python scripts/normalize_institutional_export.py `
  --manifest "data/manifests/external/senamhi_hydrometeorology/RUTA_MANIFEST.json" `
  --observed-at-column "FECHA_OBSERVACION" `
  --available-at-column "FECHA_PUBLICACION" `
  --value-column "PRECIPITACION" `
  --source-timezone "America/Lima"
~~~

El normalizador:
- verifica SHA-256 Bronze;
- convierte timestamps a UTC con zona IANA explícita;
- rechaza fechas inválidas y observaciones duplicadas;
- conserva unidad, estación, cuenca, hash y número de fila;
- contabiliza brechas para frecuencias reconocidas;
- no convierte unidades ni imputa ausencias;
- conserva códigos de traza como nulos con quality flag TRACE_NOT_ZERO.

XLSX/NetCDF requieren parser específico. No renombrar extensiones para forzar CSV.

## 5. Crosswalk institucional

Usar templates/institutional_crosswalk_template.csv. Cada relación conserva ID de origen, entidad canónica, tipo de relación, evidencia, método, fechas de vigencia y revisor. Incluir coordenadas y distancia cuando existan.

Métodos admisibles para estaciones: official_basin_membership, river_network_connectivity, reservoir_intake_document, engineering_document. nearest_distance no valida un vínculo.

~~~powershell
python scripts/validate_institutional_crosswalk.py --input data/interim/institutional_crosswalk/institutional_crosswalk.csv
~~~

El validador mantiene HOLD si estación-central carece de basin_id, evidencia hidrográfica, coordenadas o método admisible. El punto COES no se valida sin ID de unidad generadora.

## 6. Covariables D+1, D+3 y D+7

Módulo hydropower_forecasting.sources.causality:
- build_daily_forecast_grid(origins, [1,3,7]) genera target_date con fecha local America/Lima del origen.
- validate_observation_covariates(frame) exige observed_at y available_at no posteriores al origen.
- validate_forecast_vintages(frame) exige forecast_issue_at y available_at no posteriores al origen; permite valid_time futuro sólo si corresponde a target_date.

Para pronóstico preservar corrida, emisión, miembro de ensamble, variable, unidad, tiempo válido, archivo y hash. No backfillear pronóstico actual dentro de origen histórico.

PISCO, ERA5-Land, SM2RAIN, GSMaP e IMERG son productos de observación/análisis/estimación según release; ERA5-Land es reanálisis, no pronóstico. SEAS5 es pronóstico estacional: usar sólo vintages disponibles al origen.

## 7. Silver → Gold y entrenamiento

Target canónico:
- entidad: canonical_plant_id;
- fecha: target_date en America/Lima;
- variable: generation_energy_mwh;
- unidad: MWh/día;
- soporte: [D 00:00,D+1 00:00).

Se conservan constructores COES existentes. No habilitar Gold por CSV presente, HTTP 200, capacidad instalada, precipitación o caudal. Se requiere aprobación del target diario COES, unidad/estadístico/frontera, identidad física, cobertura completa, disponibilidad, derechos y crosswalk.

~~~powershell
python scripts/audit_multisource_readiness.py --output outputs/multisource_readiness/phase2_readiness.json
~~~

El estado general es HOLD mientras falten compuertas. No ejecutar entrenamiento empírico.

## 8. Fuentes complementarias

- PISCO: fijar subproducto y versión (precipitación, temperatura o PET).
- PISCOt v1.2: Tmax/Tmin diaria; no precipitación.
- PISCO-ARNOVIC: caudal diario simulado por tramo COMID, no aforo observado.
- SM2RAIN-ASCAT: fijar release; no mezclar 12,5 km/2007–2018 con variantes 0,1°/2007–2022.
- GSMaP/IMERG: preservar colección, tasa versus acumulado, latencia y estatus.
- ERA5-Land: reanálisis horario; verificar publicación y disponibilidad.
- SEAS5: pronóstico estacional; preservar emisión, miembro y valid_time.

Ningún producto se marca adquirido hasta que existan bytes, manifiesto y SHA-256 revalidable.


## 9. Manifiesto obligatorio de aprobación del target COES

La auditoría sólo reconoce target aprobado si existe data/manifests/coes_daily_energy_approval.json, el archivo target referido existe y su SHA-256 coincide. Cada compuerta debe contener passed=true y una referencia verificable; no basta una lista de booleanos.

~~~json
{
  "reviewer": "NOMBRE_O_ID_DEL_REVISOR",
  "reviewed_at": "2026-12-07T12:00:00-05:00",
  "target_artifact": {
    "path": "data/silver/coes/daily_generation_energy.parquet",
    "sha256": "SHA256_REAL_DEL_ARCHIVO",
    "source": "COES",
    "variable": "generation_energy_mwh",
    "unit": "MWh/day",
    "timezone": "America/Lima",
    "temporal_support": "[D 00:00, D+1 00:00)"
  },
  "checks": {
    "physical_identity_verified": {
      "passed": true,
      "evidence_reference": "ID_MEDIDOR_UNIDAD_CENTRAL_Y_DOCUMENTO"
    },
    "measurement_quantity_verified": {
      "passed": true,
      "evidence_reference": "DICCIONARIO_O_DOCUMENTACION_DEL_PARAMETRO"
    },
    "unit_verified": {
      "passed": true,
      "evidence_reference": "FUENTE_QUE_DECLARA_MWH"
    },
    "boundary_verified": {
      "passed": true,
      "evidence_reference": "DOCUMENTO_DE_FRONTERA_DE_MEDICION"
    },
    "daily_coverage_verified": {
      "passed": true,
      "evidence_reference": "REPORTE_DE_COBERTURA_DIARIA_COMPLETA"
    },
    "availability_verified": {
      "passed": true,
      "evidence_reference": "POLITICA_O_HISTORICO_DE_PUBLICACION"
    },
    "rights_review_passed": {
      "passed": true,
      "evidence_reference": "TERMINOS_O_AUTORIZACION_DE_USO"
    }
  }
}
~~~

Este ejemplo es sólo el esquema. No lo copies como aprobación: cada valor, SHA y evidencia debe provenir de la extracción real y revisión responsable. El manifiesto y el crosswalk aprobado habilitan la compuerta técnica; no sustituyen aprobación metodológica del estudio.
