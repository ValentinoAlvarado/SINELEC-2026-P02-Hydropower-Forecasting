"""Audit the local AutoGluon TimeSeries runtime without fitting any model.

The command is deliberately read-only with respect to source datasets. It records
Python/package/CUDA/system-memory availability and never launches training.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib.metadata
import json
import os
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def memory_status() -> dict[str, float | None]:
    """Return physical RAM totals in GiB using Windows API or POSIX sysconf."""
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            gib = float(1024**3)
            return {
                "ram_total_gib": status.ullTotalPhys / gib,
                "ram_available_gib": status.ullAvailPhys / gib,
                "ram_load_pct": float(status.dwMemoryLoad),
            }
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        available_pages = os.sysconf("SC_AVPHYS_PAGES")
        gib = float(1024**3)
        return {
            "ram_total_gib": pages * page_size / gib,
            "ram_available_gib": available_pages * page_size / gib,
            "ram_load_pct": None,
        }
    except (AttributeError, OSError, ValueError):
        return {
            "ram_total_gib": None,
            "ram_available_gib": None,
            "ram_load_pct": None,
        }


def package_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def experiment_metadata(config: dict[str, Any]) -> dict[str, Any]:
    """Return frequency-neutral target and horizon metadata for runtime reports."""
    project = config.get("project", {})
    declared_horizons = (
        project.get("forecast_horizon_steps")
        or project.get("sensitivity_horizons_steps")
        or []
    )
    optional_horizons = project.get("optional_forecast_horizon_steps", [])
    return {
        "frequency": project.get("target_frequency"),
        "forecast_horizon_steps": list(declared_horizons),
        "optional_forecast_horizon_steps": list(optional_horizons),
        "primary_prediction_length_steps": project.get("primary_prediction_length_steps"),
    }


def runtime_blockers(
    *,
    expected_autogluon: str,
    expected_python: str,
    expected_torch: str,
    expected_torchvision: str,
    expected_cuda_runtime: str,
    versions: dict[str, str | None],
    torch_info: dict[str, Any],
    ram: dict[str, float | None],
    minimum_ram: float,
    minimum_vram: float,
    require_cuda: bool,
    required_gpu_count: int,
    python_version: str,
) -> list[str]:
    """Return deterministic blockers for the pinned AutoGluon CUDA runtime."""
    blockers: list[str] = []
    if versions.get("autogluon.timeseries") is None:
        blockers.append("AUTOGLUON_TIMESERIES_NOT_INSTALLED")
    elif expected_autogluon and versions["autogluon.timeseries"] != expected_autogluon:
        blockers.append(
            f"AUTOGLUON_VERSION_MISMATCH_EXPECTED_{expected_autogluon}_"
            f"FOUND_{versions['autogluon.timeseries']}"
        )

    if not python_version.startswith(expected_python):
        blockers.append(
            f"PYTHON_VERSION_MISMATCH_EXPECTED_{expected_python}_FOUND_{python_version}"
        )

    torch_version = versions.get("torch")
    if torch_version is None:
        blockers.append("PYTORCH_NOT_INSTALLED")
    elif expected_torch and not torch_version.startswith(expected_torch):
        blockers.append(
            f"PYTORCH_VERSION_MISMATCH_EXPECTED_{expected_torch}_FOUND_{torch_version}"
        )

    torchvision_version = versions.get("torchvision")
    if torchvision_version is None:
        blockers.append("TORCHVISION_NOT_INSTALLED")
    elif expected_torchvision and not torchvision_version.startswith(expected_torchvision):
        blockers.append(
            f"TORCHVISION_VERSION_MISMATCH_EXPECTED_{expected_torchvision}_"
            f"FOUND_{torchvision_version}"
        )

    if require_cuda:
        if not torch_info.get("cuda_available"):
            blockers.append("CUDA_REQUIRED_BUT_NOT_AVAILABLE")
        devices = torch_info.get("devices", [])
        if len(devices) < required_gpu_count:
            blockers.append(
                f"CUDA_DEVICE_COUNT_{len(devices)}_BELOW_REQUIRED_{required_gpu_count}"
            )
        actual_cuda = torch_info.get("cuda_runtime_version")
        if actual_cuda is None:
            blockers.append("PYTORCH_CUDA_RUNTIME_NOT_AVAILABLE")
        elif expected_cuda_runtime and actual_cuda != expected_cuda_runtime:
            blockers.append(
                f"CUDA_RUNTIME_MISMATCH_EXPECTED_{expected_cuda_runtime}_FOUND_{actual_cuda}"
            )

        available_ram = ram.get("ram_available_gib")
        if available_ram is None:
            blockers.append("SYSTEM_RAM_AVAILABILITY_NOT_MEASURABLE")
        elif available_ram < minimum_ram:
            blockers.append(
                f"INSUFFICIENT_FREE_RAM_{available_ram:.2f}_GIB_BELOW_{minimum_ram:.2f}_GIB"
            )

        # The trainer selects cuda:0, so preflight must check that exact device.
        if devices:
            free_vram = devices[0].get("free_vram_gib")
            if free_vram is None:
                blockers.append("CUDA_ZERO_VRAM_AVAILABILITY_NOT_MEASURABLE")
            elif float(free_vram) < minimum_vram:
                blockers.append(
                    f"INSUFFICIENT_FREE_VRAM_{float(free_vram):.2f}_GIB_BELOW_{minimum_vram:.2f}_GIB"
                )
    else:
        available_ram = ram.get("ram_available_gib")
        if available_ram is None:
            blockers.append("SYSTEM_RAM_AVAILABILITY_NOT_MEASURABLE")
        elif available_ram < minimum_ram:
            blockers.append(
                f"INSUFFICIENT_FREE_RAM_{available_ram:.2f}_GIB_BELOW_{minimum_ram:.2f}_GIB"
            )
    return blockers


def audit(config_path: Path, output_dir: Path) -> dict[str, Any]:
    if not config_path.is_file():
        raise FileNotFoundError(config_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("Experiment YAML must contain a mapping.")

    model_cfg = config.get("model", {})
    runtime_cfg = config.get("runtime", {})
    expected_ag = str(model_cfg.get("version", ""))
    expected_python = str(config.get("environment", {}).get("python", "3.13"))
    minimum_ram = float(runtime_cfg.get("minimum_free_ram_gib", 2.5))
    minimum_vram = float(runtime_cfg.get("minimum_free_vram_gib", 1.5))
    require_cuda = bool(runtime_cfg.get("require_cuda", model_cfg.get("device") == "cuda"))
    expected_torch = str(runtime_cfg.get("expected_torch_version", "2.10.0"))
    expected_torchvision = str(runtime_cfg.get("expected_torchvision_version", "0.25.0"))
    expected_cuda = str(runtime_cfg.get("expected_cuda_runtime_version", "12.8"))
    required_gpu_count = int(model_cfg.get("num_gpus", 1))
    if required_gpu_count < 1:
        raise ValueError("model.num_gpus must be a positive integer.")

    versions = {
        "autogluon.timeseries": package_version("autogluon.timeseries"),
        "torch": package_version("torch"),
        "torchvision": package_version("torchvision"),
        "pandas": package_version("pandas"),
        "numpy": package_version("numpy"),
    }

    torch_info: dict[str, Any] = {
        "import_status": "NOT_AVAILABLE",
        "cuda_available": False,
        "cuda_device_count": 0,
        "devices": [],
    }
    autogluon_info: dict[str, Any] = {"import_status": "NOT_AVAILABLE"}
    try:
        import torch

        torch_info["import_status"] = "AVAILABLE"
        torch_info["torch_version_runtime"] = torch.__version__
        torch_info["cuda_runtime_version"] = torch.version.cuda
        torch_info["cuda_available"] = bool(torch.cuda.is_available())
        torch_info["cuda_device_count"] = int(torch.cuda.device_count())
        if torch.cuda.is_available():
            for index in range(torch.cuda.device_count()):
                properties = torch.cuda.get_device_properties(index)
                free_bytes, total_bytes = torch.cuda.mem_get_info(index)
                torch_info["devices"].append({
                    "index": index,
                    "name": properties.name,
                    "compute_capability": f"{properties.major}.{properties.minor}",
                    "total_vram_gib": total_bytes / 1024**3,
                    "free_vram_gib": free_bytes / 1024**3,
                })
    except (ImportError, OSError, RuntimeError) as exc:
        torch_info["import_error"] = f"{type(exc).__name__}: {exc}"

    try:
        from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor

        autogluon_info.update({
            "import_status": "AVAILABLE",
            "timeseries_dataframe": TimeSeriesDataFrame.__name__,
            "timeseries_predictor": TimeSeriesPredictor.__name__,
        })
    except (ImportError, OSError, RuntimeError) as exc:
        autogluon_info.update({
            "import_status": "FAILED",
            "import_error": f"{type(exc).__name__}: {exc}",
        })

    ram = memory_status()
    blockers = runtime_blockers(
        expected_autogluon=expected_ag,
        expected_python=expected_python,
        expected_torch=expected_torch,
        expected_torchvision=expected_torchvision,
        expected_cuda_runtime=expected_cuda,
        versions=versions,
        torch_info=torch_info,
        ram=ram,
        minimum_ram=minimum_ram,
        minimum_vram=minimum_vram,
        require_cuda=require_cuda,
        required_gpu_count=required_gpu_count,
        python_version=platform.python_version(),
    )
    if autogluon_info["import_status"] != "AVAILABLE":
        blockers.append("AUTOGLUON_TIMESERIES_IMPORT_FAILED")
    warnings: list[str] = []

    gates = config.get("scientific_gates", {})
    training_gates_pass = bool(gates) and all(value is True for value in gates.values())
    output_dir.mkdir(parents=True, exist_ok=True)
    config_sha = sha256_file(config_path)
    report = {
        "audit_version": "1.1.0",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "status": "READY" if not blockers else "BLOCKED",
        "training_authorized_by_scientific_gates": training_gates_pass,
        "scientific_gate_status": "PASS" if training_gates_pass else "HOLD",
        "config": {
            "path": str(config_path.resolve()),
            "sha256": config_sha,
            "expected_autogluon_version": expected_ag or None,
            "expected_python_prefix": expected_python,
            "expected_torch_version": expected_torch,
            "expected_torchvision_version": expected_torchvision,
            "expected_cuda_runtime_version": expected_cuda,
            "required_gpu_count": required_gpu_count,
            "model": model_cfg.get("model"),
            "target": config.get("target", {}).get("variable"),
            **experiment_metadata(config),
            "require_cuda": require_cuda,
        },
        "runtime": {
            "python": platform.python_version(),
            "executable": sys.executable,
            "platform": platform.platform(),
            "processor": platform.processor(),
            "logical_cpu_count": os.cpu_count(),
            "packages": versions,
            "torch": torch_info,
            "autogluon_timeseries_api": autogluon_info,
            **ram,
        },
        "thresholds": {
            "minimum_free_ram_gib": minimum_ram,
            "minimum_free_vram_gib": minimum_vram,
            "required_gpu_count": required_gpu_count,
        },
        "blockers": blockers,
        "warnings": warnings,
        "training_started": False,
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report_path = output_dir / f"autogluon_runtime_{stamp}_{config_sha[:8]}.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report["report_path"] = str(report_path)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/experiment_daily_mwh_autogluon.yaml")
    parser.add_argument("--output-dir", default="outputs/runtime_audits")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    config_path = Path(args.config).expanduser()
    if not config_path.is_absolute():
        config_path = root / config_path
    output_dir = Path(args.output_dir).expanduser()
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    try:
        result = audit(config_path, output_dir)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(json.dumps({
            "status": "FAIL",
            "reason": f"{type(exc).__name__}: {exc}",
            "training_started": False,
        }, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
