# P02 CUDA-only AutoGluon TimeSeries training

## Primary model path

The primary P02 forecasting path is **AutoGluon TimeSeries** (autogluon.timeseries==1.6.3) through TimeSeriesPredictor. The daily MWh profile uses Chronos-2 and TemporalFusionTransformer; the exploratory 15-minute MW profile uses a separate Chronos-2 predictor. These are independent targets and experiments.

The TimeSeries trainer is CUDA-only. It fails closed when PyTorch is unavailable, torch.cuda.is_available() is false, no CUDA device is visible, or the configured free-RAM/free-VRAM thresholds are not met. It does not fall back to CPU. Model candidates in the Chronos-2 and TFT profiles explicitly use CUDA; the TFT profiles set trainer_kwargs.accelerator=gpu and devices=1.

The primary route may compare named AutoGluon candidates and build a WeightedEnsemble. Prediction uses AutoGluon's selected predictor.model_best; the terminal evaluation holdout is not passed to fit.

## Separate auxiliary Tabular path

autogluon.tabular with the PyTorch NN_TORCH quantile estimator is an **auxiliary Tabular integration**, documented in AUTOGLUON_INTEGRATION.md. It is not the primary P02 daily MWh forecaster and does not replace TimeSeriesPredictor. Its historical local CUDA integration test must not be presented as a hydropower forecasting result.

## Supported local environment

- Windows 10/11 with a supported NVIDIA driver.
- NVIDIA CUDA-capable GPU.
- Python 3.13.
- AutoGluon-TimeSeries 1.6.3.
- PyTorch 2.10.0 with CUDA 12.8 runtime (2.10.0+cu128).
- Torchvision 0.25.0 (0.25.0+cu128).
- Existing project virtual environment at .venv.

Install the TimeSeries extra into the existing environment from the repository root:

```powershell
uv sync --locked --python .\.venv\Scripts\python.exe --extra dev --extra autogluon-timeseries
uv pip check
```

The repository's pyproject.toml pins the CUDA PyTorch packages through the explicit CUDA 12.8 index. The GitHub Actions AutoGluon-TimeSeries contract job has validated dependency resolution, package versions, imports, the Chronos-2/TFT contracts, temporal tests and orchestration syntax. Hosted CI does not expose the workstation GPU, so it does not prove a local GPU fit.

Verify the interpreter and GPU before running an experiment:

```powershell
.\.venv\Scripts\python.exe -c "import sys, torch, importlib.metadata as m; from autogluon.timeseries import TimeSeriesPredictor; print(sys.executable); print(m.version('autogluon.timeseries')); print(torch.__version__); print(torch.version.cuda); print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NO CUDA DEVICE')"
```

## Preflight and execution

Run the versioned runtime audit for the profile that will actually be trained:

```powershell
.\.venv\Scripts\python.exe scripts/audit_autogluon_runtime.py --config configs/experiment_daily_mwh_autogluon.yaml
```

For the exploratory 15-minute profile, pass configs/experiment_15min_multisource.yaml; for TFT, pass configs/experiment_daily_mwh_autogluon_tft.yaml. The daily MWh panel QC is run separately by scripts/audit_autogluon_daily_panel.py. The model runner repeats mandatory QC and scientific gates before fit.

The primary daily MWh target and the exploratory active-power MW target are different physical quantities and are never combined. Use the explicit config flag for the intended target:

```powershell
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py --config configs/experiment_daily_mwh_autogluon.yaml --all-horizons
.\.venv\Scripts\python.exe scripts/train_autogluon_timeseries.py --config configs/experiment_15min_multisource.yaml
```

The CLI default remains the exploratory 15-minute MW profile. A command that omits --config does not select the daily MWh target.

## Scientific authorization

CUDA availability does not approve a dataset, plant cohort or measurement target. Both model profiles remain blocked until source identity, measurement semantics, units, measurement boundary, target publication availability, licensing, data quality and plant/measurement-point or hydrological station crosswalks are approved. The repository's scientific gates are intentionally kept false while evidence is unresolved.

A HOLD or BLOCKED result is a governance/runtime outcome, not an empirical prediction. Do not report synthetic fixture metrics as SEIN performance.

## CI limitation

GitHub-hosted Linux and Windows runners validate imports, configuration contracts, tests and orchestration, but do not provide the project's local NVIDIA GPU. A GPU-backed self-hosted runner or the local CUDA workstation is required for an actual Chronos-2/TFT training fit and end-to-end CUDA evidence.
