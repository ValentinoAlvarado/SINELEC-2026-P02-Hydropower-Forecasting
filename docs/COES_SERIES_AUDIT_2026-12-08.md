# P02 — Auditoría secundaria de series COES

## Orden de ejecución

1. Ejecutar `notebooks/01_raw_bronze_silver.ipynb` para regenerar Silver.
2. Ejecutar `notebooks/02_silver_gold.ipynb`: sección 1 para el screening de series y sección 2 para cohortes, anomalías anuales y revisión con crosswalk; la compuerta Gold se ejecuta después y permanece en HOLD.

Comando CLI equivalente al paso 3:

```powershell
.\.venv\Scripts\python.exe scripts/build_coes_series_audit.py
```

## Entradas

Desde `data/processed/coes_series_screening_2018_2026/`:

- `coes_series_screening.csv`
- `coes_series_yearly_coverage.csv`
- `coes_series_review_queue.csv` (para hash/trazabilidad)
- `coes_series_screening_manifest.json` (para hash/trazabilidad)

Cruce documental preliminar: `data/reference/coes_official_crosswalk_sample_2026-12-08.csv`.

## Salidas

Se escriben en `data/processed/coes_series_audit_2018_2026/`:

- `P02_COES_series_prioritization.csv`
- `P02_COES_A1_full_span_candidates.csv`
- `P02_COES_annual_coverage_anomalies.csv`
- `P02_COES_annual_coverage_summary.csv"
- `P02_COES_duplicate_header_candidates.csv"
- `P02_COES_BESS_review.csv`
- `P02_COES_official_crosswalk_sample.csv"
- `P02_COES_series_review_report.md`
- `P02_COES_series_audit_manifest.json`

Las salidas de `data/processed/` son derivadas y permanecen fuera del control de versiones. El código, el notebook 02 consolidado, las pruebas y la evidencia documental de referencia sí quedan versionados.

## Cohortes de trabajo del snapshot 2026-12-08

| Cohorte | N | Tratamiento |
|---|---:|---|
| A1 — historial completo, días completos, sin negativos | 93 | Primera prioridad para identidad |
| A2 — mismo tramo calendario con días incompletos | 28 | Investigar huecos |
| Historial parcial | 103 | Explicar vigencia y continuidad |
| Colisiones de encabezado | 4 | Resolver ocurrencias, sin fusionar |
| BESS con señal firmada | 2 | Separar de hidro y validar semántica |

Las cohortes describen colas de trabajo, no autorizaciones de elegibilidad. La clasificación falla deliberadamente si el snapshot cambia de composición; en ese caso debe revisarse la lógica antes de promover una nueva versión.

## Restricciones científicas

- Ceros explícitos se preservan; las rachas largas son flags de revisión, no exclusiones.
- Los negativos se preservan; los dos candidatos BESS no se mezclan con el universo hidroeléctrico.
- Los días incompletos no se imputan ni se convierten en cero.
- Un encabezado candidato no prueba identidad de central, unidad o medidor.
- El cruce COES incluido es una muestra documental: no demuestra estadístico, unidad, timestamp ni frontera de medición.
- No se calcula `generation_energy_mwh`, no se habilita Gold y no se autoriza entrenamiento.
