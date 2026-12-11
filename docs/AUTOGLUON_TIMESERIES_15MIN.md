# P02 — AutoGluon-TimeSeries multivariable a 15 minutos

El perfil operativo exploratorio usa **AutoGluon TimeSeries 1.6.3** con `TimeSeriesPredictor`. El target es `active_power_mw_15min` (MW), frecuencia `15min` y horizonte de 96 pasos (24 horas). No sustituye el objetivo científico primario de energía diaria `generation_energy_mwh` (MWh/día).

Las covariables numéricas seleccionadas son *past covariates*: solo se admiten cuando su `event_time` y `available_at` respetan el origen del pronóstico. No se fabrican meteorología futura ni se usa reanálisis retrospectivo como pronóstico.

## Contrato de entrada

La tabla CSV debe contener `entity_id`, `interval_start`, `interval_end`, `forecast_origin`, `target_available_at`, `active_power_mw_15min` y las covariables observadas seleccionadas, junto con sus columnas de evento y disponibilidad. Cada entidad debe ser una serie regular de 15 minutos; el entrenador reserva las últimas 96 observaciones por entidad como holdout cronológico. No se completa el target ni se interpolan huecos.

## Modelo AutoGluon

El perfil compara dos variantes de la misma familia:

| Variante | Configuración | Uso |
|---|---|---|
| Chronos-2 ZeroShot | Preentrenado, sin fine-tuning | Referencia transferida |
| Chronos-2 LoRA | Fine-tuning LoRA de 300 pasos, batch 8 | Adaptación al perfil del SEIN |

AutoGluon usa los resultados de validación interna para seleccionar el mejor candidato y habilita `WeightedEnsemble`. El candidato LoRA se omite automáticamente salvo que el panel de entrenamiento contenga más de 100 series y una mediana histórica superior a 288 intervalos (tres horizontes de 96 pasos); de lo contrario se conserva Chronos-2 ZeroShot. El runner predice con `predictor.model_best`, sin forzar el nombre de una variante. El perfil registra el candidato ganador, las variantes y cualquier modelo de ensemble. Se usa una ventana interna de validación para contener el coste; el holdout terminal permanece externo y nunca entra en `fit`.

La ejecución es CUDA-only: ambos candidatos deben declarar `device: cuda`. CPU fallback no está permitido.

## Compuertas científicas

El entrenador mantiene seis compuertas obligatorias: `target_unit_confirmed`, `point_crosswalk_approved`, `measurement_boundary_verified`, `source_availability_audited`, `hydrological_station_crosswalk_approved` y `training_authorized`. Permanecen en `false` hasta que la evidencia COES/ANA/SENAMHI correspondiente sea verificada. Un `HOLD` es el resultado esperado mientras no se aprueben.

## Entorno reproducible

El proyecto declara AutoGluon-TimeSeries 1.6.3, PyTorch 2.10.0 y Torchvision 0.25.0 mediante el extra `autogluon-timeseries` de `pyproject.toml`, con PyTorch del índice CUDA 12.8. Instala desde la raíz del repositorio:

```powershell
uv sync --python .\\.venv\\Scripts\\python.exe --extra dev --extra autogluon-timeseries
uv pip check
.\\.venv\\Scripts\\python.exe -c "import torch; from autogluon.timeseries import TimeSeriesPredictor; print(torch.__version__, torch.version.cuda, torch.cuda.is_available())"
```

La auditoría del runtime debe aprobar Python, AutoGluon, PyTorch, CUDA, RAM y VRAM antes de intentar entrenar. En CI sin GPU se validan contratos e imports; no se declara un entrenamiento CUDA exitoso.

## Ejecución

Desde PowerShell:

```powershell
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_runtime.py --config configs/experiment_15min_multisource.yaml
.\\.venv\\Scripts\\python.exe scripts/audit_autogluon_daily_panel.py --config configs/experiment_15min_multisource.yaml
.\\.venv\\Scripts\\python.exe scripts/train_autogluon_timeseries.py --config configs/experiment_15min_multisource.yaml
```

El runner crea un directorio único bajo `outputs/` con `predictor/`, `holdout_forecasts.csv`, `autogluon_leaderboard.csv` (cuando AutoGluon lo devuelve) y `run_manifest.json`. El leaderboard incluye candidatos y, si se creó, WeightedEnsemble. Las métricas del holdout son diagnósticos predictivos, no demuestran valor hidrológico incremental sin comparación con baselines ni autorizan trasladar resultados del perfil MW al target diario MWh.


La compuerta de elegibilidad de fine-tuning se basa en la recomendación del proveedor de disponer de un número razonable de series (por ejemplo, más de 100) y una mediana histórica mayor que tres veces el horizonte. Véase la [guía oficial de Chronos-2](https://auto.gluon.ai/stable/tutorials/timeseries/forecasting-chronos.html). La omisión de LoRA no bloquea el modelo zero-shot.
