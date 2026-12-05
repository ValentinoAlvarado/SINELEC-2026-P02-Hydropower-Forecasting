# SINELEC 2026 — P02
## Pronóstico probabilístico de generación hidroeléctrica en centrales seleccionadas del SEIN, condicionado por variables hidrológicas y régimen de regulación

Repositorio experimental para evaluar pronósticos *day-ahead* de generación hidroeléctrica con validación temporal y cuantificación de incertidumbre.

**Estado:** scaffold inicial. No contiene todavía datasets hidroeléctricos verificados ni resultados empíricos. No interpretar las pruebas sintéticas como evidencia del SEIN.

## Principios
- Separar datos observados de datos disponibles al emitir el pronóstico.
- Comparar escenarios A (generación + calendario) y B (A + hidrología admisible) con idénticos folds.
- No asignar una estación a una central sin trazabilidad espacial/hidrológica.
- Mantener estados PASS / FAIL / HOLD para evidencias y metadatos.
- Nunca imputar, escalar o seleccionar variables usando información futura.

## Inicio
```bash
python -m pip install -e ".[dev]"
python scripts/validate_data.py
python scripts/run_pipeline.py --config configs/experiment.yaml
pytest
```

Consulte [docs/INITIAL_AUDIT.md](docs/INITIAL_AUDIT.md), [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md) y [docs/EXPERIMENT_PROTOCOL.md](docs/EXPERIMENT_PROTOCOL.md).

## Estructura
- `configs/`: configuración versionable de experimentos y centrales.
- `data/raw/`: datos originales, no versionados.
- `data/manifests/`: procedencia, hashes y disponibilidad.
- `src/hydropower_forecasting/`: código de dominio y pipeline.
- `notebooks/01_experiment.ipynb`: orquestador, sin algoritmos centrales.
- `outputs/`: métricas, figuras, tablas y modelos generados.

## Alcance
Pronóstico probabilístico de generación. No realiza despacho, optimización de embalses ni control de centrales.
