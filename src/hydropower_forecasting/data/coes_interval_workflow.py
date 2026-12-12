"""Run COES 15-minute Bronze audit and Silver build with SHA-256 cache reuse."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml


class COESIntervalWorkflowError(RuntimeError):
    """COES Bronze/Silver workflow failed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _outputs_valid(output_dir: Path, manifest: dict[str, Any]) -> bool:
    outputs = manifest.get("outputs") or []
    if not outputs:
        return False
    for record in outputs:
        name = str(record.get("path", ""))
        if not name or Path(name).name != name:
            return False
        path = output_dir / name
        if (
            not path.is_file()
            or path.stat().st_size != int(record.get("bytes", -1))
            or sha256_file(path) != record.get("sha256")
        ):
            return False
    return True


def _run_json(command: list[str], root: Path) -> dict[str, Any]:
    process = subprocess.run(
        command, cwd=root, text=True, capture_output=True,
        encoding="utf-8", errors="replace",
    )
    output = process.stdout.strip()
    if process.returncode not in (0, 2):
        raise COESIntervalWorkflowError(
            f"Command failed ({process.returncode}): {' '.join(command)}\n"
            f"stdout: {output[-3000:]}\nstderr: {process.stderr[-3000:]}"
        )
    try:
        payload = json.loads(output) if output else {}
    except json.JSONDecodeError as exc:
        raise COESIntervalWorkflowError(
            f"Command did not return JSON: {' '.join(command)}\n{output[-2000:]}"
        ) from exc
    if not isinstance(payload, dict):
        raise COESIntervalWorkflowError("COES interval command must return a JSON object.")
    payload["process_returncode"] = process.returncode
    return payload


def _cache_input_hashes(raw_files: list[Path]) -> dict[str, str]:
    return {path.name: sha256_file(path) for path in raw_files}


def _bronze_cache_valid(
    manifest_path: Path,
    output_dir: Path,
    raw_hashes: dict[str, str],
    config: dict[str, Any],
) -> bool:
    manifest = _manifest_json(manifest_path)
    recorded = {
        str(item.get("source_file")): item.get("sha256")
        for item in manifest.get("files", [])
    }
    return bool(
        manifest
        and recorded == raw_hashes
        and manifest.get("expected_interval_minutes") == int(config["expected_interval_minutes"])
        and manifest.get("expected_intervals_per_day") == int(config["expected_intervals_per_day"])
        and _outputs_valid(output_dir, manifest)
    )


def _silver_cache_valid(
    manifest_path: Path,
    output_dir: Path,
    raw_hashes: dict[str, str],
    config: dict[str, Any],
) -> bool:
    manifest = _manifest_json(manifest_path)
    recorded = {
        str(item.get("file")): item.get("sha256")
        for item in manifest.get("input_files", [])
    }
    expected_day_assignment = (
        f"date(timestamp - {int(config.get('diagnostic_shift_minutes', 15))} minutes)"
    )
    try:
        parameters_match = (
            manifest.get("zero_run_review_threshold_intervals") == int(config["zero_run_review_intervals"])
            and manifest.get("daily_zero_ratio_review_threshold") == float(
                config["daily_zero_ratio_review_threshold"]
            )
            and manifest.get("daily_date_assignment") == expected_day_assignment
        )
    except (KeyError, TypeError, ValueError):
        parameters_match = False
    return bool(
        manifest
        and recorded == raw_hashes
        and parameters_match
        and _outputs_valid(output_dir, manifest)
    )


def run_coes_interval_workflow(
    root: str | Path,
    *,
    bronze_config_path: str | Path = "configs/coes_wide_exports_2018_2026.yaml",
    silver_config_path: str | Path = "configs/coes_interval_silver_2018_2026.yaml",
    python_executable: str | None = None,
    run_bronze: bool = True,
    run_silver: bool = True,
    force_bronze: bool = False,
    force_silver: bool = False,
) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    python = python_executable or sys.executable

    def resolve(value: str | Path) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else root / path

    bronze_cfg_path = resolve(bronze_config_path)
    silver_cfg_path = resolve(silver_config_path)
    bronze_cfg = yaml.safe_load(bronze_cfg_path.read_text(encoding="utf-8"))
    silver_cfg = yaml.safe_load(silver_cfg_path.read_text(encoding="utf-8"))
    if not isinstance(bronze_cfg, dict) or not isinstance(silver_cfg, dict):
        raise COESIntervalWorkflowError("Bronze/Silver configs must be YAML mappings.")

    raw_files = [resolve(value) for value in silver_cfg["inputs"]]
    raw_inventory = [
        {
            "file": path.name,
            "exists": path.is_file(),
            "bytes": path.stat().st_size if path.is_file() else None,
            "sha256": sha256_file(path) if path.is_file() else None,
        }
        for path in raw_files
    ]
    missing = [item["file"] for item in raw_inventory if not item["exists"]]
    raw_ready = not missing
    bronze_dir = resolve(bronze_cfg["output_dir"])
    silver_dir = resolve(silver_cfg["output_dir"])
    bronze_manifest = bronze_dir / "bronze_manifest.json"
    silver_manifest = silver_dir / "silver_manifest.json"

    bronze_result: dict[str, Any] = {"status": "SKIPPED"}
    silver_result: dict[str, Any] = {"status": "SKIPPED"}
    cache_info = {"bronze_cache_valid": False, "silver_cache_valid": False}

    if raw_ready:
        raw_hashes = _cache_input_hashes(raw_files)
        cache_info["bronze_cache_valid"] = _bronze_cache_valid(
            bronze_manifest, bronze_dir, raw_hashes, bronze_cfg
        )
        cache_info["silver_cache_valid"] = _silver_cache_valid(
            silver_manifest, silver_dir, raw_hashes, silver_cfg
        )

        if run_bronze:
            if cache_info["bronze_cache_valid"] and not force_bronze:
                bronze_result = {
                    "status": "REUSED_VALID_CACHE",
                    "manifest": str(bronze_manifest),
                }
            else:
                bronze_result = _run_json([
                    python, "scripts/audit_coes_wide_exports.py",
                    "--config", str(bronze_config_path),
                    "--root", str(root),
                ], root)

        if run_silver:
            if cache_info["silver_cache_valid"] and not force_silver:
                silver_result = {
                    "status": "REUSED_VALID_CACHE",
                    "manifest": str(silver_manifest),
                }
            else:
                silver_result = _run_json([
                    python, "scripts/build_coes_interval_silver.py",
                    "--config", str(silver_config_path),
                    "--root", str(root),
                ], root)
                silver_result["status"] = (
                    "BUILT"
                    if int(silver_result.get("duplicate_timestamp_count", -1)) == 0
                    and int(silver_result.get("cadence_error_count", -1)) == 0
                    else "REVIEW"
                )
    else:
        raw_hashes = {}
        if run_bronze:
            bronze_result = {"status": "SKIPPED_MISSING_RAW", "missing_partitions": missing}
        if run_silver:
            silver_result = {"status": "SKIPPED_MISSING_RAW", "missing_partitions": missing}

    bronze_status = str(bronze_result.get("status", "SKIPPED"))
    silver_status = str(silver_result.get("status", "SKIPPED"))
    status = "HOLD" if not raw_ready else (
        "PASS" if bronze_status in {"PASS", "REUSED_VALID_CACHE"}
        and silver_status in {"BUILT", "REUSED_VALID_CACHE"}
        and int(_manifest_json(silver_manifest).get("duplicate_timestamp_count", 0)) == 0
        and int(_manifest_json(silver_manifest).get("cadence_error_count", 0)) == 0
        else "REVIEW"
    )
    report = {
        "workflow_version": "1.0.0",
        "status": status,
        "raw_ready": raw_ready,
        "missing_partitions": missing,
        "raw_inventory": raw_inventory,
        "cache": cache_info,
        "bronze": bronze_result,
        "silver": silver_result,
        "manifests": {
            "bronze": str(bronze_manifest),
            "silver": str(silver_manifest),
        },
        "parameters": {
            "run_bronze": run_bronze,
            "run_silver": run_silver,
            "force_bronze": force_bronze,
            "force_silver": force_silver,
        },
        "gold_authorized": False,
        "training_authorized": False,
        "raw_inputs_modified": False,
    }
    report_path = root / "outputs/coes_interval_workflow/run_manifest.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report["report_path"] = str(report_path)
    return report
