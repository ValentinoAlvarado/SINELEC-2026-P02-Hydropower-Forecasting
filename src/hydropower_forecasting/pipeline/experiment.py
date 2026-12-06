"""End-to-end experiment orchestration for canonical, source-traceable observations."""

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

from hydropower_forecasting.data.processing import (
    ProcessingError,
    build_causal_generation_features,
    observations_to_wide,
)
from hydropower_forecasting.evaluation import (
    EvaluationError,
    walk_forward_evaluate,
    walk_forward_quantile_evaluate,
)
from hydropower_forecasting.validation.temporal import validate_observations

LOGGER = logging.getLogger(__name__)


def _hash(path: Path) -> str:
    """Return SHA-256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _commit(root: Path) -> str | None:
    """Read the Git commit when available."""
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


def _versions() -> dict[str, str]:
    """Capture installed versions of core packages."""
    result = {}
    for name in ("numpy", "pandas", "PyYAML", "scikit-learn", "torch"):
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    return result


def run_experiment(
    config_path: str | Path = "configs/experiment.yaml",
    plants_path: str | Path = "configs/plants.yaml",
) -> dict[str, Any]:
    """Run Scenario A for evidence-approved plants; persist immutable run artifacts.

    Inputs must already follow the canonical long-table contract. No raw source
    parser or endpoint is inferred. Scenario B remains out of scope for this runner.
    """
    config_path, plants_path = Path(config_path).resolve(), Path(plants_path).resolve()
    if not config_path.is_file() or not plants_path.is_file():
        raise FileNotFoundError("Experiment and plant-registry YAML files are required.")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    registry = yaml.safe_load(plants_path.read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict) or not isinstance(config.get("data"), dict):
        raise ValueError("Experiment config must contain a data mapping.")
    root = config_path.parent.parent
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output_dir = (
        root / config.get("execution", {}).get("runs_dir", "outputs/runs") / run_id
    ).resolve()
    output_dir.mkdir(parents=True, exist_ok=False)
    raw_dir = (root / config["data"]["raw_dir"]).resolve()
    files = sorted(raw_dir.rglob("*.csv")) if raw_dir.exists() else []
    manifest: dict[str, Any] = {
        "experiment_id": config.get("project", {}).get("id", "SINELEC-2026-P02"),
        "run_id": run_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "status": "HOLD",
        "reason": None,
        "git_commit": _commit(root),
        "software_version": "0.1.0",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "hardware": {"processor": platform.processor(), "machine": platform.machine()},
        "dependency_versions": _versions(),
        "random_seed": config.get("project", {}).get("random_seed"),
        "configuration": config,
        "config_sha256": _hash(config_path),
        "plant_registry_sha256": _hash(plants_path),
        "input_files": [
            {
                "path": str(path.relative_to(root)),
                "sha256": _hash(path),
                "bytes": path.stat().st_size,
            }
            for path in files
        ],
        "source_manifests": [],
        "models": config.get("models", {}),
        "metrics": {},
        "warnings": [],
        "limitations": [
            "Scenario A only; hydrological covariates and regulation features are not yet joined.",
            "One-step daily expanding-window evaluation per entity.",
            "Normalized metrics are withheld without a unit-compatible denominator.",
            "No empirical superiority or causal physical claim is made.",
        ],
    }
    source_manifest_dir = (root / config["data"].get("manifests_dir", "data/manifests")).resolve()
    if source_manifest_dir.exists():
        for path in sorted(source_manifest_dir.glob("*.json")):
            try:
                manifest["source_manifests"].append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                manifest["warnings"].append(f"Invalid source manifest: {path.name}")

    def finish(status: str, reason: str) -> dict[str, Any]:
        manifest["status"], manifest["reason"] = status, reason
        manifest_path = output_dir / "experiment.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )
        return {
            "status": status,
            "reason": reason,
            "run_id": run_id,
            "output_dir": str(output_dir),
            "manifest_path": str(manifest_path),
            "metrics": manifest["metrics"],
        }

    if not files:
        return finish("HOLD", "no_real_data_files")
    frames = []
    for path in files:
        try:
            frame = pd.read_csv(path)
        except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            return finish("FAIL", f"csv_read_error:{path.name}:{exc}")
        errors = validate_observations(frame)
        if errors:
            return finish("FAIL", f"invalid_observations:{path.name}:{errors}")
        frames.append(frame)
    observations = pd.concat(frames, ignore_index=True)
    manifest["source_ids"] = sorted(
        observations["source_id"].dropna().astype(str).unique().tolist()
    )
    observations["value"] = pd.to_numeric(observations["value"], errors="raise")
    project = config["project"]
    target, target_unit = project["target_variable"], project.get("target_unit")
    approved = {}
    for item in registry.get("plants", []):
        required_fields = (
            "entity_id",
            "plant_name",
            "primary_source",
            "target_unit",
            "source_refs",
        )
        complete = all(item.get(field) for field in required_fields)
        if (
            item.get("evidence_status") == "PASS"
            and complete
            and item["target_unit"] == target_unit
        ):
            approved[str(item["entity_id"])] = item
        elif item.get("evidence_status") == "PASS":
            manifest["warnings"].append(
                f"Plant registry entry is incomplete or unit-incompatible: {item.get('entity_id')}"
            )
    if not approved:
        return finish("HOLD", "no_complete_evidence_approved_plants")
    target_long = observations.loc[
        (observations["variable"] == target) & observations["entity_id"].astype(str).isin(approved)
    ].copy()
    if target_long.empty:
        return finish("HOLD", "target_missing_for_approved_plants")
    if target_long["unit"].nunique() != 1 or target_long["unit"].iloc[0] != target_unit:
        return finish("HOLD", "target_unit_mismatch_or_heterogeneous")
    target_long = target_long.rename(columns={"value": target})
    try:
        observations_to_wide(observations)
        features = build_causal_generation_features(
            target_long[["entity_id", "observed_at", "available_at", target]],
            target,
            config["features"]["generation_lags_days"],
            config["features"]["rolling_windows_days"],
            forecast_horizon_days=project["forecast_horizon_days"][0],
        )
    except ProcessingError as exc:
        return finish("FAIL", f"processing_error:{exc}")
    features_path = output_dir / "causal_features.csv"
    features.to_csv(features_path, index=False)
    manifest["processed_features"] = {
        "path": str(features_path.relative_to(root)),
        "sha256": _hash(features_path),
        "rows": len(features),
        "columns": list(features.columns),
    }
    feature_columns = (
        [f"{target}_lag_{lag}" for lag in config["features"]["generation_lags_days"]]
        + [
            f"{target}_rolling_mean_{window}"
            for window in config["features"]["rolling_windows_days"]
        ]
        + ["day_of_week", "month", "day_of_year"]
    )
    point_models = tuple(config["models"].get("baselines", []) + config["models"].get("point", []))
    quantiles = tuple(config["features"].get("quantiles", []))
    point_rows, quantile_rows = [], []
    for entity_id, entity_frame in features.groupby("entity_id", sort=True):
        try:
            point = walk_forward_evaluate(
                entity_frame,
                target,
                feature_columns,
                min_train_days=config["backtest"]["min_train_days"],
                step_days=config["backtest"]["step_days"],
                seed=project["random_seed"],
                model_names=point_models,
                normalization_denominator=None,
                forecast_horizon_days=project["forecast_horizon_days"][0],
            )
            if not point["predictions"].empty:
                predictions = point["predictions"].copy()
                predictions["entity_id"] = str(entity_id)
                point_rows.append(predictions)
                manifest["metrics"][str(entity_id)] = {"point": point["metrics"]}
        except (EvaluationError, ValueError) as exc:
            manifest["warnings"].append(f"Point evaluation HOLD for {entity_id}: {exc}")
        if "quantile_gradient_boosting" in config["models"].get("probabilistic", []):
            try:
                quantile = walk_forward_quantile_evaluate(
                    entity_frame,
                    target,
                    feature_columns,
                    quantiles=quantiles,
                    min_train_days=config["backtest"]["min_train_days"],
                    step_days=config["backtest"]["step_days"],
                    seed=project["random_seed"],
                    forecast_horizon_days=project["forecast_horizon_days"][0],
                )
                if not quantile["predictions"].empty:
                    predictions = quantile["predictions"].copy()
                    predictions["entity_id"] = str(entity_id)
                    quantile_rows.append(predictions)
                    manifest["metrics"].setdefault(str(entity_id), {})["quantile"] = quantile[
                        "metrics"
                    ]
            except (EvaluationError, ValueError) as exc:
                manifest["warnings"].append(f"Quantile evaluation HOLD for {entity_id}: {exc}")
    if point_rows:
        pd.concat(point_rows, ignore_index=True).to_csv(
            output_dir / "point_predictions.csv", index=False
        )
    if quantile_rows:
        pd.concat(quantile_rows, ignore_index=True).to_csv(
            output_dir / "quantile_predictions.csv", index=False
        )
    if not point_rows and not quantile_rows:
        return finish("HOLD", "no_eligible_walk_forward_folds")
    manifest["status"] = "COMPLETED_RAW_METRICS_ONLY"
    manifest["reason"] = "scenario_a_evaluated"
    return finish("COMPLETED_RAW_METRICS_ONLY", "scenario_a_evaluated")
