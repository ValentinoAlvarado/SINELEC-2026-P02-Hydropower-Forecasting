"""Pipeline entry point with explicit HOLD/FAIL states and run provenance."""
from __future__ import annotations

import hashlib
import json
import logging
import platform
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from hydropower_forecasting.validation.temporal import validate_observations

LOGGER = logging.getLogger(__name__)


def _git_commit(project_root: Path) -> str | None:
    """Return current Git commit when the project is a Git checkout."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=project_root, check=True,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_pipeline(config_path: str | Path) -> dict[str, Any]:
    """Audit source CSVs and persist a unique run manifest.

    Model training is intentionally blocked until a valid, real dataset is supplied.
    """
    config_path = Path(config_path).resolve()
    if not config_path.is_file():
        raise FileNotFoundError(f"Experiment config not found: {config_path}")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or "data" not in config:
        raise ValueError("Experiment YAML must contain a 'data' mapping.")

    project_root = config_path.parent.parent
    raw_dir = (project_root / config["data"]["raw_dir"]).resolve()
    files = sorted(raw_dir.glob("*.csv")) if raw_dir.exists() else []
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    result: dict[str, Any] = {
        "run_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "HOLD",
        "reason": "no_real_data_files",
        "raw_files": len(files),
        "config_sha256": _sha256(config_path),
        "git_commit": _git_commit(project_root),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "input_files": [],
    }

    if files:
        result["input_files"] = [
            {"name": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}
            for path in files
        ]
        try:
            frames = [pd.read_csv(path) for path in files]
        except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            result.update(status="FAIL", reason="csv_read_error", detail=str(exc))
        else:
            data = pd.concat(frames, ignore_index=True)
            errors = validate_observations(data)
            if errors:
                result.update(status="FAIL", reason="data_validation_failed", errors=errors)
            else:
                result.update(
                    status="HOLD",
                    reason="validated_observations_but_model_pipeline_not_enabled",
                    rows=len(data),
                    entities=int(data["entity_id"].nunique()),
                )

    runs_dir = (project_root / config.get("execution", {}).get("runs_dir", "outputs/runs")).resolve()
    runs_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = runs_dir / f"{run_id}.json"
    manifest_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    result["manifest_path"] = str(manifest_path)
    LOGGER.info("Pipeline audit completed: run_id=%s status=%s", run_id, result["status"])
    return result
