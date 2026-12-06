# SINELEC 2026 — P02
## Pronóstico probabilístico de generación hidroeléctrica en centrales seleccionadas del SEIN, condicionado por variables hidrológicas y régimen de regulación

Paquete Python independiente. El repositorio se encuentra en fase de establecimiento de ingeniería y auditoría de datos; todavía no hay resultados predictivos reales.

## Entorno
Objetivo: **Python 3.13.2**. Crear un entorno virtual dentro del repositorio:
```bash
py -3.13 -m venv .venv
.venv\\Scripts\\activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m pip check
python -m pytest -q
```
Registra las versiones efectivas con `python --version` y `python -m pip freeze`. No se afirma compatibilidad de wheels hasta instalar y probar en el entorno objetivo.

PyTorch es opcional y no se instala por defecto. Solo si un modelo concreto lo requiere:
```bash
python -m pip install "torch==2.9.0" --index-url https://download.pytorch.org/whl/cu128
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```
No instalar torchvision sin dependencia concreta. La inferencia CPU debe seguir siendo posible.

## Ejecución
```bash
python scripts/run_pipeline.py --config configs/experiment.yaml
python scripts/run_experiment.py --config configs/experiment.yaml --plants configs/plants.yaml
```
El runner audita datos y genera manifiestos. Los módulos científicos incluyen adquisición segura, transformación causal, baselines, regresión y evaluación walk-forward; el entrenamiento integrado permanece bloqueado hasta verificar la cohorte, target, disponibilidad temporal y datos reales.

## Adquisición

El descargador solo procesa entradas en `download_sources` de `configs/data.yaml` con URL HTTPS explícita, host aprobado, licencia, unidades y metadatos. No infiere endpoints. En el estado actual no hay definiciones directas verificadas, por lo que el comando debe devolver HOLD:

```bash
python scripts/download_data.py --config configs/data.yaml
```

Para fuentes autenticadas, define la variable de entorno indicada por `auth_env`; nunca incluyas tokens en YAML ni en Git.

## Procesamiento y evaluación

Los módulos `data.processing`, `models.forecast`, `metrics` y `evaluation.walk_forward` son importables desde el paquete. La evaluación walk-forward disponible es de un paso y una entidad por llamada; no sustituye todavía un protocolo multi-central con features hidrológicas causalmente alineadas. Las métricas normalizadas quedan nulas si no se proporciona un denominador verificado y compatible con la unidad del target.


## AutoGluon Tabular (opcional)

La integración utiliza exclusivamente `autogluon.tabular==1.6.3`; no instala el bundle multimodal/series temporales ni PyTorch por defecto. La documentación oficial de AutoGluon 1.6.3 declara soporte para Python 3.10–3.13 y Windows, pero la compatibilidad efectiva de wheels debe verificarse en el equipo de destino.

Instalación opcional y ejecución:

```powershell
python -m pip install -e ".[dev,autogluon]"
python -m pip check
python -m pytest -q
python scripts/train_autogluon.py --config configs/autogluon.yaml
```

Sin el extra opcional o sin datos/cohorte validados, el comando termina en `BLOCKED`, conserva un manifiesto explicativo y no publica métricas. El modo inicial es cuantílico: `problem_type=quantile`, `eval_metric=pinball_loss`, niveles configurados explícitamente y predicciones verificadas como matriz de cuantiles. Un resultado puntual no se acepta como pronóstico probabilístico.

AutoGluon se entrena por origen dentro del expanding-window walk-forward existente. La validación interna es una cola cronológica del train externo; se deshabilitan bagging y stacking aleatorios (`num_bag_folds=0`, `num_stack_levels=0`). El predictor se refit en el train externo completo después de la selección interna. Las predicciones se comparan con los baselines únicamente en timestamps comunes. Véase [docs/AUTOGLUON_INTEGRATION.md](docs/AUTOGLUON_INTEGRATION.md).

## Arquitectura
- `src/`: lógica reusable.
- `scripts/`: puntos de entrada.
- `configs/`: configuración YAML.
- `notebooks/01_experimentation.ipynb`: único notebook, solo orquestación.
- `tests/`: pruebas.
- `data/raw/`: fuentes originales inmutables y excluidas de Git.
- `data/manifests/`: trazabilidad.
- `outputs/runs/`: manifiestos únicos por ejecución.
- `outputs/`: artefactos experimentales.

Consulte `docs/INITIAL_AUDIT.md`, `docs/DATA_CONTRACT.md`, `docs/EXPERIMENT_PROTOCOL.md` y `docs/SOFTWARE_STANDARD.md`.

## COES historical dispatch extraction and profiling

The annual COES extraction is kept separate from the model-training pipeline. It preserves the original API responses in `data/raw/coes/dispatch_year/`, queries inclusive windows of no more than seven days, and writes a SHA-256 digest for every raw chunk.

Run from the repository root after installing the project environment:

```powershell
python scripts/download_coes_dispatch_year.py 2025 6
python scripts/profile_coes_dispatch_year.py
```

The profiler verifies every chunk against the annual audit manifest before producing catalogue, candidate, coverage, interval-statistics, data-quality and source-manifest outputs under `data/interim/coes_dispatch_year/`. The raw and generated data directories are intentionally excluded from Git; commit code and metadata, not bulk source observations.

The candidate list is only a name-prefix screen (`C.H.` / `P.C.H.`) and is explicitly marked `UNVERIFIED`. The quality report remains `HOLD`: dispatch is not automatically plant-metered generation, interval timing is not established, and MW is not MWh. Do not train AutoGluon from these files until primary source documentation validates plant identity, interval semantics, units, licensing and target construction.
