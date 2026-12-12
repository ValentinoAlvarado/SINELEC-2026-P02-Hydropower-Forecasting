# P02 — ejecución integrada de identidad de medidores COES

## Propósito

Ejecutar en una sola entrada la cadena de evidencia que ya existe en el repositorio:
Silver → screening → priorización documental → central ficha → unidad ficha →
Equicodi → catálogo de puntos Ptomedicodi → comparación opcional con el punto
publicado por SICOES.

No descarga los cinco CSV de 15 minutos, no altera RAW, no completa identidades
por similitud de nombres y no promueve Gold ni entrenamiento.

## Ejecución

Desde la raíz del repositorio:

```powershell
.\.venv\Scripts\python.exe scripts\run_coes_generation_identity_pipeline.py
```

El comando reutiliza Bronze/Silver si sus manifiestos ya están disponibles. Si
falta la capa, ejecuta el workflow COES existente. Después construye o refresca
los puentes documentales que consumen las fichas técnicas ya adquiridas.

El catálogo de puntos se busca en este orden:
1. `data/raw/coes/measurement_points/coes_measurement_points.json`
2. `data/raw/coes/medidores_generacion/measurement_points.json`
3. `data/raw/coes/measurement_point_catalogue/coes_measurement_points.json`

Solo cuando no existe ninguno, se ejecuta el adaptador oficial de catálogo, que
guarda la respuesta y su manifiesto bajo `data/raw/coes/measurement_points/`.

El puente SICOES se ejecuta si encuentra un perfil local en una de las rutas
configuradas por el runner. También puede indicarse explícitamente:

```powershell
.\.venv\Scripts\python.exe scripts\run_coes_generation_identity_pipeline.py `
  --sicoes-profiles data\p02-coes-sicoes-meter-list\interim\coes\sicoes_probe\coes_sicoes_daily_source_profiles.csv
```

## Salidas

- `data/processed/coes_identity_review_2018_2026/`: cola documental de 230 series.
- `data/processed/coes_series_static_bridge_2018_2026/`: candidatos de central.
- `data/processed/coes_series_static_bridge_2018_2026/`: candidatos de unidad.
- `data/processed/coes_measurement_point_bridge_2018_2026/`: relación exacta actual Equicodi→Ptomedicodi.
- `outputs/coes_generation_identity_pipeline/identity_pipeline_report.json`: resumen y logs por etapa.
- `outputs/coes_generation_identity_pipeline/point_id_reconciliation/`: comparación SICOES↔catálogo, incluida la consulta directa del código SICOES como Ptomedicodi y la comparación de su Equicodi con la ficha de unidad.

## Recuperar la semántica del encabezado desde HTML preservado

Los perfiles recuperados antiguos no guardaban el encabezado original de la columna
`measurement_point`. Para reconstruirlo sin descargas, reprocesa los HTML ya
preservados y verificados por SHA-256:

```powershell
.\.venv\Scripts\python.exe scripts\rebuild_sicoes_profiles_from_preserved_html.py --force
```

El comando actualiza solo los artefactos derivados dentro de
`data/interim/coes/sicoes_probe/recovered_from_html/`; no modifica el HTML RAW
ni el perfil de origen usado para la auditoría de linaje. Después ejecuta el
pipeline de identidad descrito arriba.

## Interpretación

El parser conserva `measurement_point_source_header` y `measurement_point_identifier_type`. Solo se consulta el catálogo como `Ptomedicodi` cuando el encabezado original es explícitamente `Ptomedicodi`; `Punto de Medición`, `Medidor` y `Punto` quedan como identificadores del portal no verificados. La columna `direct_point_catalogue_status` ejecuta la búsqueda directa y compara el `Equicodi` devuelto con el `Equicodi` del puente de unidad únicamente para ese caso explícito.

El estado `CANDIDATE_POINT_ID_AGREEMENT_BOUNDARY_AND_VALIDITY_UNVERIFIED`
significa que dos rutas independientes concuerdan en el código: el perfil SICOES
para la tupla empresa/central/unidad y el catálogo oficial para el Equicodi de la
ficha de unidad. No es una identidad física aprobada. Si el mismo Ptomedicodi
aparece asociado a varias series, todas quedan en HOLD para evitar doble conteo
o mezcla de fronteras.

Los 208 candidatos sin regla documental de unidad permanecen sin asignación;
BESS permanece separado. La ausencia de un match no se corrige con fuzzy
matching ni se resuelve inventando códigos. Los campos de frontera, vigencia
histórica y available_at quedan sin verificar.

`gold_authorized=false` y `training_authorized=false` se mantienen siempre.
