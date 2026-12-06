# Estado de implementación P02

Última actualización: 2026-12-05 (hora de Lima).

## Implementado

| Capa | Implementación | Límite actual |
|---|---|---|
| Adquisición | HTTPS, host allowlist, reintentos, Bearer por variable de entorno, SHA-256, verificación incremental y manifiesto | Sin endpoints COES/ANA/SENAMHI autorizados y completos en YAML |
| Validación | Esquema largo, claves duplicadas, valores numéricos, timestamps con zona explícita | No valida aún diccionario de variables de cada exportación |
| Tiempo | Normalización con zona IANA explícita; disponibilidad por origen | Requiere verificar que timestamp represente inicio del intervalo |
| Procesamiento | Long-to-wide, rezagos, medias móviles; builder causal de target | No hay join hidrológico ni imputación científica |
| Modelos | Persistence, seasonal-naive, Ridge, ExtraTrees, HistGradientBoosting cuantílico | Sin tuning temporal ni comparación multi-central |
| Evaluación | Walk-forward expansivo de un paso por entidad; Pinball, cobertura, anchura, cruces cuantílicos y filtro de etiquetas por available_at | No se ha ejecutado con observaciones reales |
| Trazabilidad | Manifiesto de auditoría, configuración, hash, commit, versiones, hardware, fuentes, advertencias | Manifiesto del notebook no captura aún commit y versiones de todos los paquetes |
| Orquestación | pipeline.experiment.run_experiment compartido por CLI y notebook | Sin datos/cohorte aprobada, el estado correcto es HOLD |\n| Notebook | 01_experimentation.ipynb como interfaz de experimentación, sin algoritmos duplicados | Debe ejecutarse en el entorno local y revisarse la salida |

## Bloqueos científicos

1. `configs/plants.yaml` está vacío deliberadamente. Añadir una central requiere identificador, fuente primaria, unidad objetivo, correspondencia de datos y evidencia de régimen.
2. `configs/data.yaml` no contiene URLs de descarga directa porque la interfaz COES no equivale a un endpoint API ni determina por sí sola unidades/licencia.
3. El dataset debe estar en formato largo y conservar `observed_at`, `available_at`, `source_id`, unidad y semántica.
4. El notebook solo entrena escenario A. El escenario B requiere covariables hidrológicas causalmente disponibles y asociaciones estación-central justificadas.
5. nMAE/nRMSE quedan omitidos hasta definir un denominador unit-compatible para MWh/día.

## Comandos desde la raíz del repositorio

Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m pip check
python -m pytest -vv --tb=long
python scripts/ingest_official_sources.py --source all
python scripts/run_pipeline.py --config configs/experiment.yaml\npython scripts/audit_multisource_inventory.py --summary data/manifests/external/multisource_ingestion_summary.json --raw-dir data/raw/external\npython scripts/run_pipeline.py --config configs/experiment.yaml
python scripts/run_experiment.py --config configs/experiment.yaml --plants configs/plants.yaml
```

Abrir y ejecutar `notebooks/01_experimentation.ipynb` con el kernel de `.venv`.

## Evidencia de verificación

- Los cambios están en la rama `feature/p02-scientific-pipeline`, PR #1.
- El diff fue comparado contra `main`; el PR reportó estado mergeable.
- Una ejecución de Actions falló. No se pudieron recuperar logs ni artefactos.
- El workflow ahora solicita pytest verbose, validación nbformat, pip check y artefacto JUnit; todavía no hay una nueva ejecución confirmada.
- No se ejecutó pytest localmente en esta sesión.
- No se adquirieron datos ni se ejecutó un experimento empírico.

## Adquisición multisource — actualización 2026-12-06

- Ejecución local verificada: OSINERGMIN GeoJSON (125 features; 112 con tipo de sistema interconectado) y cuatro recursos MINEM (dos datasets en CSV/XLSX).
- Integridad inicial: cinco manifiestos individuales con tamaño y SHA-256; resumen global `PASS`.
- Auditor estructural implementado: `scripts/audit_multisource_inventory.py`; genera informe JSON/Markdown, inspecciona tablas/hojas y marca candidatos de campos sin inferir semántica.
- Estado científico: `HOLD`. No se ha demostrado aún identidad de unidades generadoras, equivalencia de unidades, disponibilidad temporal ni relación central-estación.
- No se ha promovido ninguna central a `configs/plants.yaml`; sigue vacío deliberadamente.
- No se ha ejecutado AutoGluon ni un experimento empírico con estos recursos.
- Los workflows de Actions asociados a la última actualización concluyeron `failure`; los logs no estuvieron disponibles a través de la API. La adquisición local sí está verificada por la salida y manifiestos proporcionados.
