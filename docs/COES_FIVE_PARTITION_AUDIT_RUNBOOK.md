# COES 2018–2026: auditoría reproducible de cinco particiones

## Objetivo y separación de decisiones

El pipeline produce tres decisiones independientes:

1. **Bronze / particiones:** integridad de cada CSV, orden, filas esperadas, timestamps inicial/final, cadencia y continuidad.
2. **Silver / lineage:** correspondencia exacta de cada posición física de columna del RAW con la columna candidata de Silver, incluyendo SHA-256 y bytes de cada archivo de origen.
3. **Identidad física:** cola de revisión que conecta cada serie candidata con Ptomedicodi, Equicodi, compañía, central y unidad. Todas las filas nacen en HOLD; un nombre coincidente nunca las promueve.

Un PASS técnico de Bronze/Silver no acredita unidades, estadístico de intervalo, zona horaria, frontera de medida, disponibilidad histórica ni autorización Gold.

## Entradas locales requeridas

Los cinco CSV originales no se versionan en Git. Deben estar disponibles, sin modificación, en:

- data/raw/coes/energy_daily/2018-2019.csv
- data/raw/coes/energy_daily/2020-2021.csv
- data/raw/coes/energy_daily/2022-2023.csv
- data/raw/coes/energy_daily/2024-2025.csv
- data/raw/coes/energy_daily/2026.csv

La auditoría no descarga datos, no reconstruye archivos ausentes y no sobrescribe RAW.

## Contrato de particiones

| Archivo | Filas esperadas | Primer timestamp | Último timestamp |
|---|---:|---|---|
| 2018-2019.csv | 70,080 | 2018-01-01 00:15:00 | 2020-01-01 00:00:00 |
| 2020-2021.csv | 70,176 | 2020-01-01 00:15:00 | 2022-01-01 00:00:00 |
| 2022-2023.csv | 70,080 | 2022-01-01 00:15:00 | 2024-01-01 00:00:00 |
| 2024-2025.csv | 70,176 | 2024-01-01 00:15:00 | 2026-01-01 00:00:00 |
| 2026.csv | 29,184 | 2026-01-01 00:15:00 | 2026-11-01 00:00:00 |

Total esperado: **309,696 intervalos** de 15 minutos desde 2018-01-01 00:15 hasta 2026-11-01 00:00, sin solapamientos ni huecos. Los límites son aserciones del conjunto adquirido; cualquier desviación produce HOLD y requiere revisión, no recorte automático.

## Ejecución única

Desde la raíz del repositorio, en PowerShell:

~~~powershell
uv run python scripts/audit_coes_partition_set.py
~~~

El ejecutor valida que las listas de entrada Bronze y Silver coincidan exactamente; ejecuta la auditoría Bronze; compara filas, extremos temporales y orden con el inventario esperado; construye Silver de intervalos sin derivar energía; reconcilia las posiciones del catálogo Bronze con los mapeos JSON de Silver; y genera una plantilla completa de identidad física.

Para reproducir por etapas:

~~~powershell
uv run python scripts/audit_coes_wide_exports.py --config configs/coes_wide_exports_2018_2026.yaml
uv run python scripts/build_coes_interval_silver.py --config configs/coes_interval_silver_2018_2026.yaml
uv run python scripts/audit_coes_partition_set.py
~~~

El último comando es el cierre integrado recomendado; las dos primeras llamadas por separado sirven para inspección técnica.

## Salidas

- data/interim/coes_wide/bronze_2018_2026/bronze_manifest.json
- data/interim/coes_wide/bronze_2018_2026/bronze_series_catalog.csv
- data/processed/coes_interval_silver_2018_2026/silver_manifest.json
- data/processed/coes_interval_silver_2018_2026/silver_coes_15min_panel.csv.gz
- outputs/coes_partition_set_audit_2018_2026/bronze_silver_lineage/coes_catalog_reconciliation_manifest.json
- outputs/coes_partition_set_audit_2018_2026/partition_set_audit.json
- data/interim/coes_meter_identity_crosswalk_2018_2026_unreviewed.csv

La plantilla conserva source_series_id, todos los archivos y posiciones de columna asociados, y el encabezado original de cada aparición. Sus campos de punto, equipo, compañía, central, unidad, frontera y evidencia quedan vacíos; status=HOLD. El generador rechaza sobrescribir un archivo de revisión ya existente.

## Cambios de encabezado entre años

El reporte compara, por partición, el conjunto de pares (encabezado normalizado, ocurrencia duplicada). Las columnas añadidas, retiradas o repetidas quedan explicitadas en schema_comparison. Este es un mecanismo de detección de drift, no un crosswalk: una serie candidata que mantiene el mismo encabezado en varios archivos no se considera automáticamente el mismo medidor físico.

Los valores cero se preservan; las celdas vacías continúan como missing; los valores negativos y no numéricos quedan señalados. No se interpola, no se rellena con cero, no se recorta ningún día parcial y no se calcula MWh.

## Reconciliación medidor–unidad–central

Para cada fila de la plantilla, el revisor debe documentar:

- measurement_point_id: Ptomedicodi exacto del catálogo/registro COES.
- equipment_unit_id: Equicodi exacto y su relación documentada con la unidad.
- coes_central_element_id y coes_unit_element_id: identificadores del árbol/ficha técnica COES.
- company_id, central, nombre de equipo, canonical plant/unit.
- Relación coes_point_to_generator_unit, método de identificador oficial, fuente y página/ID de evidencia.
- Vigencia, medición activa, frontera física, definiciones de parámetro y unidad.
- Revisor y fecha con zona horaria.

Un label como MANTARO MRO1 solo abre una revisión; no suministra el ID de unidad ni prueba el punto. El enlace de catálogo por Equicodi también es candidato de asociación y no demuestra por sí solo frontera de medición ni significado de señal. Las relaciones deben ser únicas y temporalmente coherentes; medidores duplicados o jerarquías padre/hijo que puedan duplicar energía permanecen en HOLD.

Validador de identidad:

~~~powershell
uv run python scripts/validate_coes_meter_identity_crosswalk.py --candidates data/processed/coes_interval_silver_2018_2026/silver_coes_series_catalog.csv --crosswalk data/interim/coes_meter_identity_crosswalk_2018_2026_unreviewed.csv --point-bridge data/processed/coes_measurement_point_bridge_2018_2026/P02_COES_series_unit_point_candidate_bridge.csv --output outputs/coes_partition_set_audit_2018_2026/identity_validation.json
~~~

El resultado esperado antes de la revisión documental es HOLD. Solo valida estructura, cobertura y coherencia de los IDs aportados; no concede autorización científica.

## Criterios para cerrar

- [ ] Las cinco particiones existen y sus SHA-256 locales han quedado registrados.
- [ ] 309,696 filas totales, límites exactos y continuidad de 15 minutos.
- [ ] Cero timestamps duplicados, inválidos o con cadencia diferente.
- [ ] Cada columna/posición Bronze aparece exactamente una vez en las asignaciones Silver; no existen mapeos adicionales.
- [ ] El diff de encabezados/columnas entre años está revisado.
- [ ] Cada serie candidata tiene una decisión de identidad documentada; ninguna promoción se basa solo en el nombre.
- [ ] Ptomedicodi, Equicodi, empresa, central, unidad COES y canonical plant/unit son coherentes en toda la vigencia.
- [ ] Se han revisado medidores agregados, padre/hijo, auxiliares y fronteras distintas para evitar doble conteo.
- [ ] La definición de MW, promedio de intervalo, calendario/zona horaria y available_at están corroboradas por fuente oficial.

Hasta entonces: Gold=HOLD, training_authorized=false.

## Candidate point bridge after Notebook 02 static reconciliation

After Notebook 02 produces the central/unit static bridge and the technical-sheet metadata, run:

~~~powershell
uv run python scripts/build_coes_measurement_point_bridge.py
~~~

This step requires the local COES point-catalogue JSON, the central and unit static bridge CSVs, and the ficha metadata CSV. It matches `Ptomedicodi` to `Equicodi` only by exact integer equality and emits separate central and unit candidates plus the series-to-unit-point candidate bridge. It never substitutes a central point for a missing unit point. The builder fingerprints all four data inputs, both builder source files, and all four outputs; it returns `REUSED_VALID_CACHE` only when they match. `--force` explicitly rebuilds.

Review `data/processed/coes_measurement_point_bridge_2018_2026/P02_COES_series_unit_point_candidate_bridge.csv` alongside the unreviewed source-column crosswalk. This is an equipment-code candidate bridge, not a validated measurement-point-to-time-series mapping. An exact match still leaves metering boundary, measurement quantity, engineering unit, interval statistic and historical validity unresolved.

When `--point-bridge` is supplied, a row marked `VALIDATED` must match the unique unit-level candidate produced from the COES `Ptomedicodi` / `Equicodi` catalogue and the central/unit ficha IDs. If the unit point is absent/ambiguous or any ID disagrees, validation is `INVALID`. This consistency check still does not certify the metering boundary or measurement quantity.


**Identificadores separados:** el catálogo COES describe `Ptomedicodi` como código del punto y `Equicodi` como código del equipo. El crosswalk conserva `equipment_unit_id` para Equicodi y `coes_unit_element_id` para el elemento de unidad de ficha. El puente emite `unit_equicodi_candidate` a partir del valor real del catálogo, y el validador compara cada campo contra su espacio de identificadores correspondiente. Véanse los esquemas oficiales: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones y https://appserver.coes.org.pe/waEquipamiento/Help/Api/GET-api-Equipo.


**Join de puntos:** el constructor usa `candidate_equicodi` del puente serie–unidad validado contra `ListaEquipo` como clave de consulta del catálogo de puntos. No toma `candidate_unit_element_id` como sustituto de Equicodi. La salida conserva `candidate_unit_element_id`, `candidate_equicodi_from_unit_bridge` y `unit_equicodi_candidate`; el validador exige la concordancia independiente de ambos Equicodi con `equipment_unit_id` y del ID de ficha con `coes_unit_element_id`.


## Auditoría de evolución de esquema y continuidad de series candidatas

Después del PASS Bronze/Silver, ejecuta la auditoría de esquema sobre los catálogos existentes:

~~~powershell
uv run python scripts/audit_coes_schema_evolution.py
~~~

El script no reconstruye Bronze/Silver ni modifica observaciones RAW. Lee los CSV originales únicamente para comparar, por posición física, las columnas que comparten encabezados duplicados; calcula coincidencias, faltantes y diferencias y conserva hasta 25 muestras por pareja. Esta lectura es solo auditoría y no modifica valores ni archivos RAW. Genera:

- `outputs/coes_schema_evolution_2018_2026/schema_partition_summary.csv`
- `outputs/coes_schema_evolution_2018_2026/schema_transition_events.csv`
- `outputs/coes_schema_evolution_2018_2026/duplicate_header_positions.csv`
- `outputs/coes_schema_evolution_2018_2026/header_encoding_suspects.csv`
- `outputs/coes_schema_evolution_2018_2026/candidate_series_partition_presence.csv`
- `outputs/coes_schema_evolution_2018_2026/duplicate_header_value_comparison.csv`
- `outputs/coes_schema_evolution_2018_2026/duplicate_header_value_difference_samples.csv`
- `outputs/coes_schema_evolution_2018_2026/schema_evolution_audit.json`

Los cambios ADDED/REMOVED significan presencia o ausencia de una clave de encabezado en particiones consecutivas; no prueban puesta en servicio, retiro, transferencia de empresa ni sustitución de medidor. Los duplicados incluyen posiciones físicas separadas. Los posibles mojibake llevan `repair_candidate_only`; el script nunca modifica el encabezado original. El diagnóstico vuelve a exigir mapeo uno-a-uno Bronze/Silver por archivo y posición. Si falta o sobra un mapping, el estado es `HOLD_BRONZE_SILVER_COLUMN_MAPPING_INCONSISTENCY`; si la trazabilidad pasa pero existen cambios/duplicados/codificación a revisar, el estado es `REVIEW_REQUIRED_SCHEMA_DRIFT_DUPLICATES_OR_ENCODING`.


## Reconciliación SICOES de noviembre de 2026 con el catálogo oficial de puntos

Después de ejecutar el perfil SICOES local, ejecuta:

~~~powershell
uv run python scripts/audit_coes_sicoes_point_reconciliation.py
~~~

El script consulta/reutiliza `GET https://appserver.coes.org.pe/waMediciones/api/Mediciones`, preserva el JSON de respuesta y su manifiesto SHA-256 en `data/raw/coes/measurement_point_catalogue/`. El join usa la igualdad entera exacta entre `measurement_point` de los perfiles SICOES y `Ptomedicodi` del catálogo. El catálogo oficial publica además `Equicodi`, nombre/descripción del punto y `Lastdate`.

Salidas:

- `outputs/coes_sicoes_point_reconciliation_2026_11/sicoes_point_catalogue_reconciliation.json`
- `outputs/coes_sicoes_point_reconciliation_2026_11/sicoes_point_current_catalog_reconciliation.csv`
- `outputs/coes_sicoes_point_reconciliation_2026_11/sicoes_point_profile_quality.csv`
- `outputs/coes_sicoes_point_reconciliation_2026_11/sicoes_wide_exact_label_alias_candidates.csv`
- `outputs/coes_sicoes_point_reconciliation_2026_11/sicoes_daily_total_vs_slot_sum.csv`

La tabla `sicoes_daily_total_vs_slot_sum.csv` compara, sin asignar unidades, el valor del campo total diario informado por el portal contra `0.25 × suma(source_slot_01 … source_slot_96)`. El resumen informa mediana, p95 y máxima discrepancia entre filas comparables. Los totales ausentes no se imputan. Esta es una comprobación aritmética del campo mostrado, no una prueba independiente de unidad, estadístico de intervalo, frontera de medición ni semántica MWh; el manifiesto mantiene ambas verificaciones en false.

Los alias de texto usan igualdad exacta de combinaciones empresa/central/unidad normalizadas; no hay similitud difusa ni promoción automática. El catálogo de puntos es una fotografía actual; `Lastdate` no acredita la vigencia de la relación en 2018–2026. Un PASS de esta etapa significa únicamente que la captura SICOES encuentra relaciones únicas actuales Ptomedicodi–Equicodi. No autoriza el crosswalk histórico, Gold ni entrenamiento.

Para actualizar explícitamente la fotografía del catálogo (conservando la anterior):

~~~powershell
uv run python scripts/audit_coes_sicoes_point_reconciliation.py --refresh-catalog
~~~


La comparación `duplicate_header_value_comparison.csv` identifica si las posiciones físicas con el mismo encabezado contienen exactamente los mismos textos RAW. Las diferencias se muestrean en `duplicate_header_value_difference_samples.csv`. Una pareja idéntica en todas las filas sigue siendo una hipótesis de redundancia, no autorización para eliminar una columna; una pareja con diferencias confirma que no se debe colapsar.
