"""Pipeline audit runner with unique, detailed execution manifests."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
import platform
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from hydropower_forecasting.validation.temporal import validate_observations

LOGGER = logging.getLogger(__name__)


def _git_commit(root: Path) -> str | None:
    """Return current Git commit when available."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _sha256(path: Path) -> str:
    """Hash a file using bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _versions() -> dict[str, str]:
    """Return versions of direct runtime dependencies when installed."""
    names = ("numpy", "pandas", "PyYAML", "scikit-learn", "torch", "pytest")
    result = {}
    for name in names:
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return result


def run_pipeline(config_path: str | Path) -> dict[str, Any]:
    """Audit configured raw CSV inputs and persist a non-overwriting manifest.

    This stage deliberately does not claim model training or empirical evaluation.
    """
    config_path = Path(config_path).resolve()
    if not config_path.is_file():
        raise FileNotFoundError(f"Experiment config not found: {config_path}")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not isinstance(config.get("data"), dict):
        raise ValueError("Experiment YAML must contain a data mapping.")
    root = config_path.parent.parent
    raw_dir = (root / config["data"]["raw_dir"]).resolve()
    files = sorted(raw_dir.rglob("*.csv")) if raw_dir.exists() else []
    now = datetime.now(UTC)
    run_id = now.strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    manifests_dir = (root / config["data"].get("manifests_dir", "data/manifests")).resolve()
    source_manifests = []
    if manifests_dir.exists():
        for path in sorted(manifests_dir.glob("*.json")):
            try:
                source_manifests.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                source_manifests.append({"filename": path.name, "status": "INVALID_MANIFEST"})
    result: dict[str, Any] = {
        "experiment_id": config.get("project", {}).get("id", "SINELEC-2026-P02"),
        "run_id": run_id,
        "created_at_utc": now.isoformat(),
        "status": "HOLD",
        "reason": "no_real_data_files",
        "git_commit": _git_commit(root),
        "software_version": "0.1.0",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "hardware": {"processor": platform.processor(), "machine": platform.machine()},
        "dependency_versions": _versions(),
        "random_seed": config.get("project", {}).get("random_seed"),
        "configuration": config,
        "config_sha256": _sha256(config_path),
        "source_manifests": source_manifests,
        "input_files": [],
        "models": config.get("models", {}),
        "metrics": None,
        "limitations": [
            "No model is trained by the audit runner.",
            "Empirical results require real, source-traceable hydropower observations.",
        ],
        "warnings": [],
    }
    if files:
        result["input_files"] = [
            {
                "relative_path": str(p.relative_to(root)),
                "sha256": _sha256(p),
                "bytes": p.stat().st_size,
            }
            for p in files
        ]
        try:
            frames = [pd.read_csv(path) for path in files]
            data = pd.concat(frames, ignore_index=True)
        except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            result.update(status="FAIL", reason="csv_read_error", warnings=[str(exc)])
        else:
            errors = validate_observations(data)
            if errors:
                result.update(status="FAIL", reason="data_validation_failed", warnings=errors)
            else:
                result.update(
                    status="HOLD",
                    reason="observations_validated_but_experiment_cohort_and_training_not_enabled",
                    rows=len(data),
                    entities=int(data["entity_id"].nunique()),
                )
                result["warnings"].append(
                    "Validated schema is not scientific validation of source semantics."
                )
    runs_dir = (root / config.get("execution", {}).get("runs_dir", "outputs/runs")).resolve()
    runs_dir.mkdir(parents=True, exist_ok=True)
    manifest = runs_dir / f"{run_id}.json"
    manifest.write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    result["manifest_path"] = str(manifest)
    LOGGER.info("Audit completed: run_id=%s status=%s", run_id, result["status"])
    return result
