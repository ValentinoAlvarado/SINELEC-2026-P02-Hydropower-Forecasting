[CmdletBinding()]
param(
    [switch]$SkipHydrometExtras
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Label,
        [Parameter(Mandatory = $true)]
        [scriptblock]$Command
    )
    Write-Host "`n=== $Label ===" -ForegroundColor Cyan
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE."
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is not installed or not on PATH. Install uv before running this setup script."
}

$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if (-not $pyLauncher) {
        throw "Python launcher 'py' was not found. Install Python 3.13 and its launcher first."
    }
    Invoke-Checked -Label "Create Python 3.13 virtual environment" -Command {
        & $pyLauncher.Source -3.13 -m venv ".venv"
    }
}

if (-not (Test-Path $venvPython)) {
    throw "The expected virtual environment interpreter is missing: $venvPython"
}

$pythonVersion = (& $venvPython --version 2>&1 | Out-String).Trim()
if ($pythonVersion -notmatch "^Python 3\.13\.") {
    throw "P02 requires Python 3.13; found '$pythonVersion'."
}

$extras = @("--extra", "dev", "--extra", "autogluon-timeseries", "--extra", "acquisition", "--extra", "excel-ingestion")
if (-not $SkipHydrometExtras) {
    $extras += @("--extra", "hydromet")
}

Invoke-Checked -Label "Resolve uv.lock from every declared dependency group" -Command {
    & uv lock
}

Invoke-Checked -Label "Synchronize the P02 environment from the resolved lockfile" -Command {
    & uv sync --locked --python $venvPython @extras
}

Invoke-Checked -Label "Check installed dependency consistency" -Command {
    & $venvPython -m pip check
}

Invoke-Checked -Label "Verify AutoGluon TimeSeries, PyTorch and CUDA visibility" -Command {
    & $venvPython -c "import importlib.metadata as m, torch; from autogluon.timeseries import TimeSeriesPredictor, TimeSeriesDataFrame; print({'autogluon.timeseries':m.version('autogluon.timeseries'),'torch':torch.__version__,'cuda_runtime':torch.version.cuda,'cuda_available':torch.cuda.is_available(),'cuda_devices':torch.cuda.device_count()})"
}

Write-Host "`nEnvironment installed and lockfile synchronized." -ForegroundColor Green
Write-Host "Next: run scripts/audit_autogluon_runtime.py for both daily profiles, then open notebooks/03_gold_model_evaluation.ipynb."
