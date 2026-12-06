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
python scripts/run_experiment.py --config configs/experiment.yaml --plants configs/plants.yaml
```
El runner audita datos y genera manifiestos. Los módulos científicos incluyen adquisición segura, transformación causal, baselines, regresión y evaluación walk-forward; el entrenamiento integrado permanece bloqueado hasta verificar la cohorte, target, disponibilidad temporal y datos reales.

## Adquisición

El descargador solo procesa entradas en `download_sources` de `configs/data.yaml` con URL HTTPS explícita, host aprobado, licencia, unidades y metadatos. No infiere endpoints. En el estado actual no hay definiciones directas verificadas, por lo que el comando debe devolver HOLD:

```bash
python scripts/download_data.py --config configs/data.yaml
```

Para fuentes autenticadas, define la variable de entorno indicada por `auth_env`; nunca incluyas tokens en YAML ni en Git.

## Fuentes oficiales multisource

Descarga reproducible de inventario hidroeléctrico OSINERGMIN y recursos MINEM:

```powershell
python scripts/ingest_official_sources.py --source all
```

Runbook: `docs/MULTISOURCE_DATA_INGESTION.md`. La adquisición de SENAMHI y ANA requiere seleccionar/exportar series y metadatos desde sus portales oficiales; el procedimiento y sus restricciones están documentados. Descargar no equivale a validar ni autoriza entrenamiento.

## Auditoría del inventario descargado

Tras descargar OSINERGMIN y MINEM, inspecciona integridad, estructura de archivos, encabezados, hojas y duplicados:

```powershell
python scripts/audit_multisource_inventory.py
```

Los informes quedan en `outputs/multisource_inventory_audit/`. La auditoría no valida todavía unidades ni autoriza entrenamiento.

## Procesamiento y evaluación

Los módulos `data.processing`, `models.forecast`, `metrics` y `evaluation.walk_forward` son importables desde el paquete. La evaluación walk-forward disponible es de un paso y una entidad por llamada; no sustituye todavía un protocolo multi-central con features hidrológicas causalmente alineadas. Las métricas normalizadas quedan nulas si no se proporciona un denominador verificado y compatible con la unidad del target.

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
