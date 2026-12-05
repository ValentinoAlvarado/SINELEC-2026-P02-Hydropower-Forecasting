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
```
El pipeline actual audita datos y genera manifiesto de ejecución. Si faltan datos o la etapa experimental no está habilitada, devuelve HOLD/FAIL y no entrena modelos.

## Arquitectura
- `src/`: lógica reusable.
- `scripts/`: puntos de entrada.
- `configs/`: configuración YAML.
- `notebooks/01_experiment.ipynb`: único notebook, solo orquestación.
- `tests/`: pruebas.
- `data/raw/`: fuentes originales inmutables y excluidas de Git.
- `data/manifests/`: trazabilidad.
- `outputs/runs/`: manifiestos únicos por ejecución.
- `outputs/`: artefactos experimentales.

Consulte `docs/INITIAL_AUDIT.md`, `docs/DATA_CONTRACT.md`, `docs/EXPERIMENT_PROTOCOL.md` y `docs/SOFTWARE_STANDARD.md`.
