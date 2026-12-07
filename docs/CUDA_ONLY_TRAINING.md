# P02 CUDA-only AutoGluon training

## Execution contract

P02 probabilistic AutoGluon training is CUDA-only. The approved estimator is AutoGluon's
PyTorch-backed `NN_TORCH` quantile regressor. CPU estimators (including LightGBM) are
not permitted in this training path.

The trainer must fail closed when PyTorch is missing, `torch.cuda.is_available()` is
false, or no CUDA device is visible. It passes `num_gpus=1` to AutoGluon and does not
allow CPU fallback.

## Supported local environment

- Windows 10/11 with a supported NVIDIA driver
- NVIDIA CUDA-capable GPU (the project workstation has an RTX 4060 Laptop GPU)
- PyTorch 2.10.0 with CUDA 12.8 runtime (`2.10.0+cu128`) and Torchvision 0.25.0 (`0.25.0+cu128`)
- Python 3.13
- Existing project virtual environment at `.venv`

Install into the existing environment:

```powershell
uv sync --python .\.venv\Scripts\python.exe --extra dev --extra autogluon --extra torch
```

Verify the active interpreter and CUDA device:

```powershell
.\.venv\Scripts\python.exe -c "import sys, torch; print(sys.executable); print(torch.__version__); print(torch.version.cuda); print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NO CUDA DEVICE')"
```

Run the real quantile fit/predict/reload integration test:

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -vv tests/test_autogluon.py -k real_autogluon_quantile_fit_predict_and_reload
```

The integration test uses a synthetic fixture only to validate the model engine. It is not
an empirical SEIN result.

## Scientific gate

CUDA availability does not approve a dataset or a plant cohort. The empirical runner remains
blocked until source identity, measurement semantics, units, time boundary, availability,
licensing, data quality, and plant/measurement-point crosswalk are approved. Do not report
synthetic-fixture metrics as hydropower forecasting performance.

## CI limitation

GitHub-hosted Linux and Windows runners do not provide the project's local NVIDIA GPU.
The real CUDA integration test is therefore skipped on those runners; unit tests verify the
fail-closed CUDA contract. A GPU-backed self-hosted runner is required for an actual CUDA
CI execution.
