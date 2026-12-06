"""Leakage-aware AutoGluon Tabular quantile training for scientific walk-forward folds."""

from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import json
import logging
import platform
import re
import subprocess
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from hydropower_forecasting.evaluation.walk_forward import (
    _origin_time,
    _prepare_daily_frame,
)
from hydropower_forecasting.metrics import mae, pinball_loss, rmse

LOGGER = logging.getLogger(__name__)
TARGET = "generation_energy_mwh"
FORBIDDEN_PREDICTORS = {
    TARGET,
    "entity_id",
    "plant_id",
    "acquisition_id",
    "source_id",
    "observed_at",
    "available_at",
    "origin_time",
    "timestamp",
    "source_file",
    "file_name",
    "record_id",
    "measurement_id",
    "run_id",
    "fold_id",
    "split",
    "partition",
    "station_id",
    "station_code",
    "plant_name",
    "plant_code",
    "asset_id",
    "tenant_id",
    "site_id",
    "measurement_point_id",
    "source_manifest_id",
    "source_version",
    "license",
    "actual",
    "target",
}


class AutoGluonIntegrationError(ValueError):
    """AutoGluon configuration or data violates the scientific contract."""


def load_autogluon_config(path: str | Path) -> dict[str, Any]:
    """Load and validate the AutoGluon YAML configuration."""
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return load_autogluon_config_from_mapping(config)


def load_autogluon_config_from_mapping(config: dict[str, Any]) -> dict[str, Any]:
    """Validate a parsed AutoGluon configuration mapping."""
    if not isinstance(config, dict):
        raise AutoGluonIntegrationError("AutoGluon config must be a YAML mapping.")
    required = {
        "enabled",
        "problem_type",
        "eval_metric",
        "presets",
        "time_limit",
        "num_bag_folds",
        "num_stack_levels",
        "quantile_levels",
        "inner_validation_fraction",
        "models_dir",
        "feature_columns",
        "forbidden_columns",
        "target",
        "hyperparameters",
    }
    missing = required - set(config)
    if missing:
        raise AutoGluonIntegrationError(f"Missing AutoGluon config keys: {sorted(missing)}")
    if config["target"] != TARGET:
        raise AutoGluonIntegrationError(f"AutoGluon target must be {TARGET!r}.")
    if not isinstance(config["enabled"], bool):
        raise AutoGluonIntegrationError("enabled must be a boolean.")
    if not isinstance(config["forbidden_columns"], list):
        raise AutoGluonIntegrationError("forbidden_columns must be a list.")
    if config["feature_columns"] != "from_project" and not isinstance(
        config["feature_columns"], list
    ):
        raise AutoGluonIntegrationError(
            "feature_columns must be 'from_project' or an explicit list."
        )
    if not isinstance(config["hyperparameters"], dict) or not config["hyperparameters"]:
        raise AutoGluonIntegrationError("hyperparameters must be a non-empty model mapping.")
    if set(config["hyperparameters"]) != {"NN_TORCH"}:
        raise AutoGluonIntegrationError(
            "CUDA-only policy: configure NN_TORCH exclusively; CPU estimators are forbidden."
        )
    if config.get("device") != "cuda" or int(config.get("num_gpus", 0)) != 1:
        raise AutoGluonIntegrationError("CUDA-only policy requires device=cuda and num_gpus=1.")
    if config["problem_type"] != "quantile" or config["eval_metric"] != "pinball_loss":
        raise AutoGluonIntegrationError(
            "Hydropower probabilistic mode requires problem_type=quantile and eval_metric=pinball_loss."
        )
    levels = tuple(float(q) for q in config["quantile_levels"])
    if not levels or tuple(sorted(set(levels))) != levels or any(not 0 < q < 1 for q in levels):
        raise AutoGluonIntegrationError("quantile_levels must be unique, sorted values in (0, 1).")
    if 0.5 not in levels or not ({0.05, 0.95}.issubset(levels) or {0.10, 0.90}.issubset(levels)):
        raise AutoGluonIntegrationError(
            "Quantile levels must include q0.5 and at least one symmetric interval pair."
        )
    if not 0 < float(config["inner_validation_fraction"]) < 0.5:
        raise AutoGluonIntegrationError("inner_validation_fraction must be in (0, 0.5).")
    if float(config["time_limit"]) <= 0:
        raise AutoGluonIntegrationError("time_limit must be positive.")
    if int(config["num_bag_folds"]) != 0 or int(config["num_stack_levels"]) != 0:
        raise AutoGluonIntegrationError(
            "Temporal protocol requires num_bag_folds=0 and num_stack_levels=0; "
            "use chronological tuning_data and refit_full instead."
        )
    if config["presets"] not in {"medium_quality", "good_quality"}:
        raise AutoGluonIntegrationError("Only medium_quality or good_quality presets are approved.")
    return config


def validate_training_frame(
    frame: pd.DataFrame,
    target: str,
    feature_columns: Sequence[str],
    forbidden_columns: Sequence[str] = (),
) -> None:
    """Reject missing labels/features, forbidden identifiers and invalid predictors."""
    if target != TARGET:
        raise AutoGluonIntegrationError(f"Unexpected target: {target!r}; expected {TARGET!r}.")
    if not feature_columns:
        raise AutoGluonIntegrationError("At least one predictor feature is required.")
    forbidden = FORBIDDEN_PREDICTORS | set(forbidden_columns)
    unsafe = set(feature_columns) & forbidden
    if unsafe:
        raise AutoGluonIntegrationError(f"Forbidden predictors: {sorted(unsafe)}")
    missing = {target, *feature_columns} - set(frame.columns)
    if missing:
        raise AutoGluonIntegrationError(f"Missing target/features: {sorted(missing)}")
    if frame[target].isna().any() or not np.isfinite(pd.to_numeric(frame[target]).to_numpy()).all():
        raise AutoGluonIntegrationError("Training target must be finite and non-null.")
    if frame[list(feature_columns)].isna().all(axis=0).any():
        raise AutoGluonIntegrationError("At least one predictor is entirely missing.")
    for column in feature_columns:
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if (frame[column].notna() & numeric.isna()).any() or np.isinf(
            numeric.dropna().to_numpy()
        ).any():
            raise AutoGluonIntegrationError(
                f"Predictor {column!r} must be numeric and finite where present."
            )


def _safe_component(value: str) -> str:
    """Convert an external entity identifier into a safe single path component."""
    component = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._")
    if not component or component in {".", ".."}:
        raise AutoGluonIntegrationError(f"Unsafe or empty path component: {value!r}")
    return component[:120]


def _require_cuda() -> Any:
    """Fail closed unless the project interpreter exposes a working CUDA device."""
    try:
        import torch
    except (ImportError, OSError) as exc:
        raise AutoGluonIntegrationError("CUDA-only training requires PyTorch in the project environment.") from exc
    if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
        raise AutoGluonIntegrationError(
            "CUDA-only training blocked: torch.cuda.is_available() is false or no CUDA device is visible."
        )
    torch.manual_seed(int(torch.initial_seed()))
    torch.cuda.manual_seed_all(int(torch.initial_seed()))
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    return torch


def _predictor_class() -> Any:
    """Import the optional AutoGluon dependency only when requested."""
    _require_cuda()
    try:
        from autogluon.tabular import TabularPredictor
    except (ImportError, OSError) as exc:
        raise AutoGluonIntegrationError(
            "AutoGluon Tabular is not installed. Install the optional tabular extra."
        ) from exc
    return TabularPredictor


def train_quantile_predictor(
    train_frame: pd.DataFrame,
    feature_columns: Sequence[str],
    model_path: str | Path,
    config: dict[str, Any],
    seed: int,
) -> Any:
    """Fit a quantile TabularPredictor using a chronological inner validation tail.

    The tuning tail is strictly inside the outer training fold. The predictor
    is refit on the complete outer training fold after internal model selection.
    """
    _require_cuda()
    validate_training_frame(
        train_frame, TARGET, feature_columns, config.get("forbidden_columns", [])
    )
    ordered = train_frame.sort_values("observed_at").reset_index(drop=True)
    validation_size = max(1, int(np.ceil(len(ordered) * config["inner_validation_fraction"])))
    if len(ordered) - validation_size < 20:
        raise AutoGluonIntegrationError(
            "Insufficient rows for chronological inner train/validation."
        )
    inner_train = ordered.iloc[:-validation_size]
    tuning = ordered.iloc[-validation_size:]
    if inner_train["observed_at"].max() >= tuning["observed_at"].min():
        raise AutoGluonIntegrationError("Inner validation is not strictly later than inner train.")
    columns = [*feature_columns, TARGET]
    train_data = inner_train[columns].copy()
    tuning_data = tuning[columns].copy()
    predictor_path = Path(model_path).resolve()
    if predictor_path.exists() and any(predictor_path.iterdir()):
        raise AutoGluonIntegrationError(
            f"Model path already exists and is non-empty: {predictor_path}"
        )
    predictor_path.mkdir(parents=True, exist_ok=True)
    predictor = _predictor_class()(
        label=TARGET,
        problem_type="quantile",
        eval_metric="pinball_loss",
        path=str(predictor_path),
        quantile_levels=list(config["quantile_levels"]),
        verbosity=int(config.get("verbosity", 1)),
        log_to_file=True,
    )
    hyperparameters = copy.deepcopy(config["hyperparameters"])
    torch = _require_cuda()
    torch.manual_seed(int(seed))
    torch.cuda.manual_seed_all(int(seed))
    torch.cuda.synchronize()
    cuda_allocated_before = int(torch.cuda.memory_allocated())
    torch.cuda.reset_peak_memory_stats()
    predictor.fit(
        train_data=train_data,
        tuning_data=tuning_data,
        presets=config["presets"],
        hyperparameters=hyperparameters,
        time_limit=float(config["time_limit"]),
        num_bag_folds=0,
        num_stack_levels=0,
        auto_stack=False,
        refit_full=True,
        set_best_to_refit_full=True,
        dynamic_stacking=False,
        num_gpus=1,
    )
    torch.cuda.synchronize()
    cuda_peak_allocated = int(torch.cuda.max_memory_allocated())
    if not predictor.is_fit:
        raise AutoGluonIntegrationError("AutoGluon fit returned an unfitted predictor.")
    fitted_models = list(predictor.model_names())
    if not any("NeuralNetTorch" in name for name in fitted_models):
        raise AutoGluonIntegrationError(
            f"CUDA-only policy expected a fitted NeuralNetTorch model; got {fitted_models!r}."
        )
    if cuda_peak_allocated <= cuda_allocated_before:
        raise AutoGluonIntegrationError(
            "CUDA-only policy could not verify GPU memory allocation during NN_TORCH fitting."
        )
    if getattr(predictor, "problem_type", None) != "quantile":
        raise AutoGluonIntegrationError("Fitted AutoGluon predictor is not a quantile model.")
    fitted_levels = tuple(float(q) for q in predictor.quantile_levels)
    if fitted_levels != tuple(float(q) for q in config["quantile_levels"]):
        raise AutoGluonIntegrationError(
            f"Fitted quantile levels {fitted_levels} differ from configured levels."
        )
    if config.get("feature_importance", False):
        importance = predictor.feature_importance(data=tuning_data)
        importance.to_csv(predictor_path.with_name(predictor_path.name + "_feature_importance.csv"))

    # Persist positive evidence only after every post-fit contract check succeeds.
    predictor._p02_cuda_audit = {
        "verified": True,
        "verification_scope": "cuda_fit_and_quantile_predictor_contract",
        "fit_completed": True,
        "problem_type": "quantile",
        "quantile_levels": list(fitted_levels),
        "device": "cuda:0",
        "device_name": torch.cuda.get_device_name(0),
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "allocated_before_bytes": cuda_allocated_before,
        "peak_allocated_bytes": cuda_peak_allocated,
        "fitted_models": fitted_models,
    }
    (predictor_path / "cuda_training_audit.json").write_text(
        json.dumps(predictor._p02_cuda_audit, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return predictor


def _validate_quantile_output(frame: pd.DataFrame) -> pd.DataFrame:
    """Reject non-finite quantile predictions before scoring or export."""
    values = frame.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise AutoGluonIntegrationError("AutoGluon returned non-finite quantile predictions.")
    return frame


def _extract_quantile_predictions(
    predictor: Any, x_test: pd.DataFrame, quantiles: Sequence[float]
) -> pd.DataFrame:
    """Require actual quantile outputs; never reinterpret a point forecast."""
    if getattr(predictor, "problem_type", None) != "quantile":
        raise AutoGluonIntegrationError(
            "Prediction source is not configured as quantile regression."
        )
    if tuple(float(q) for q in predictor.quantile_levels) != tuple(float(q) for q in quantiles):
        raise AutoGluonIntegrationError("Predictor quantile levels do not match requested levels.")
    # For quantile regression, request the raw matrix; as_pandas=True may expose only a Series.
    result = predictor.predict(x_test, as_pandas=False)
    if isinstance(result, pd.Series):
        raise AutoGluonIntegrationError(
            "TabularPredictor returned a point Series, not quantile forecasts."
        )
    if isinstance(result, pd.DataFrame):
        frame = result.copy()
        expected = [str(float(q)) for q in quantiles]
        normalized = {str(column): column for column in frame.columns}
        if all(key in normalized for key in expected):
            return _validate_quantile_output(
                pd.DataFrame(
                    {f"q{q:g}": frame[normalized[str(float(q))]].to_numpy() for q in quantiles}
                )
            )
        if frame.shape == (len(x_test), len(quantiles)):
            return _validate_quantile_output(
                pd.DataFrame(
                    {
                        f"q{q:g}": frame.iloc[:, index].to_numpy()
                        for index, q in enumerate(quantiles)
                    }
                )
            )
        raise AutoGluonIntegrationError(
            f"Quantile DataFrame shape/columns {frame.shape}/{list(frame.columns)!r} "
            f"do not match {len(quantiles)} requested quantiles."
        )
    array = np.asarray(result)
    if array.ndim != 2 or array.shape != (len(x_test), len(quantiles)):
        raise AutoGluonIntegrationError(
            f"AutoGluon did not return a quantile matrix; got shape {array.shape}."
        )
    return _validate_quantile_output(
        pd.DataFrame({f"q{q:g}": array[:, index] for index, q in enumerate(quantiles)})
    )


def walk_forward_autogluon_evaluate(
    frame: pd.DataFrame,
    feature_columns: Sequence[str],
    config: dict[str, Any],
    output_dir: str | Path,
    entity_id: str,
    min_train_days: int,
    step_days: int = 1,
    horizon_days: int = 1,
    seed: int = 20261205,
    deadline_monotonic: float | None = None,
) -> dict[str, Any]:
    """Evaluate AutoGluon on existing expanding-window folds within a shared deadline."""
    feature_columns = list(feature_columns)
    validate_training_frame(frame, TARGET, feature_columns, config.get("forbidden_columns", []))
    data = _prepare_daily_frame(frame, TARGET, feature_columns)
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    leaderboard_rows: list[pd.DataFrame] = []
    quantiles = tuple(float(q) for q in config["quantile_levels"])
    budget_exhausted = False
    for origin_index in range(min_train_days, len(data), step_days):
        if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
            budget_exhausted = True
            break
        test = data.iloc[origin_index : origin_index + 1]
        if test.empty or test[[TARGET, *feature_columns]].isna().any().any():
            continue
        origin_time = _origin_time(test.iloc[0]["observed_at"], horizon_days)
        train = data.iloc[:origin_index].dropna(subset=[TARGET, *feature_columns])
        train = train.loc[train["available_at"] <= origin_time]
        if len(train) < min_train_days:
            continue
        if (train["available_at"] > origin_time).any():
            raise AutoGluonIntegrationError("Training labels/features violate available_at gate.")
        safe_entity = _safe_component(str(entity_id))
        fold_id = f"{safe_entity}_h{horizon_days}_{test.iloc[0]['observed_at'].strftime('%Y%m%d')}"
        model_dir_name = Path(config.get("models_dir", "models")).name or "models"
        fold_path = base / model_dir_name / safe_entity / fold_id
        fold_config = config
        if deadline_monotonic is not None:
            remaining = deadline_monotonic - time.monotonic()
            # Reserve time for prediction, artifact writes and manifest finalization.
            fit_budget = min(float(config["time_limit"]), remaining - 60.0)
            if fit_budget < 1.0:
                budget_exhausted = True
                break
            fold_config = copy.deepcopy(config)
            fold_config["time_limit"] = fit_budget
        predictor = train_quantile_predictor(
            train, feature_columns, fold_path, fold_config, seed + origin_index
        )
        x_test = test[feature_columns].copy()
        quantile_frame = _extract_quantile_predictions(predictor, x_test, quantiles)
        row: dict[str, Any] = {
            "entity_id": str(entity_id),
            "horizon_days": int(horizon_days),
            "timestamp": test.iloc[0]["observed_at"],
            "origin_time": origin_time,
            "actual": float(test.iloc[0][TARGET]),
            "train_rows": len(train),
            "origin_index": origin_index,
            "seed": int(seed + origin_index),
            "model": "autogluon_tabular_quantile",
            "cuda_audit_json": json.dumps(predictor._p02_cuda_audit, sort_keys=True),
        }
        for column in quantile_frame:
            row[column] = float(quantile_frame.iloc[0][column])
        records.append(row)
        board = predictor.leaderboard(silent=True).copy()
        board["entity_id"], board["timestamp"] = str(entity_id), test.iloc[0]["observed_at"]
        board["horizon_days"] = int(horizon_days)
        leaderboard_rows.append(board)
    predictions = pd.DataFrame(records)
    metrics: dict[str, float] = {}
    if not predictions.empty:
        y = predictions["actual"].to_numpy(dtype=float)
        median_key = f"q{0.5:g}"
        if median_key in predictions:
            metrics["mae"] = mae(y, predictions[median_key].to_numpy())
            metrics["rmse"] = rmse(y, predictions[median_key].to_numpy())
        pinballs = {
            f"pinball_q{q:g}": pinball_loss(y, predictions[f"q{q:g}"].to_numpy(), q)
            for q in quantiles
        }
        metrics.update(pinballs)
        denominator = float(np.mean(np.abs(y)))
        metrics["wql"] = (
            2.0 * sum(pinballs.values()) / denominator if denominator > 0 else float("nan")
        )
        matrix = predictions[[f"q{q:g}" for q in quantiles]].to_numpy()
        metrics["quantile_crossing_rate"] = (
            float(np.mean(np.any(np.diff(matrix, axis=1) < 0, axis=1)))
            if len(quantiles) > 1
            else 0.0
        )
        for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
            if lower in quantiles and upper in quantiles:
                lo, hi = (
                    predictions[f"q{lower:g}"].to_numpy(),
                    predictions[f"q{upper:g}"].to_numpy(),
                )
                valid = lo <= hi
                level = int((upper - lower) * 100)
                metrics[f"coverage_{level}"] = (
                    float(np.mean((y[valid] >= lo[valid]) & (y[valid] <= hi[valid])))
                    if valid.any()
                    else float("nan")
                )
                metrics[f"width_{level}"] = (
                    float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
                )
                metrics[f"valid_interval_fraction_{level}"] = float(np.mean(valid))
    if not predictions.empty and "q0.5" in predictions:
        predictions["error"] = predictions["actual"] - predictions["q0.5"]
        predictions["absolute_error"] = predictions["error"].abs()
        predictions["squared_error"] = predictions["error"] ** 2
        predictions.to_csv(base / f"predictions_{_safe_component(str(entity_id))}.csv", index=False)
        predictions[
            [
                "entity_id",
                "timestamp",
                "origin_time",
                "actual",
                "q0.5",
                "error",
                "absolute_error",
                "squared_error",
            ]
        ].to_csv(base / f"error_analysis_{_safe_component(str(entity_id))}.csv", index=False)
    else:
        predictions.to_csv(base / f"predictions_{_safe_component(str(entity_id))}.csv", index=False)
    if leaderboard_rows:
        pd.concat(leaderboard_rows, ignore_index=True).to_csv(
            base / f"leaderboard_{_safe_component(str(entity_id))}.csv", index=False
        )
    return {
        "predictions": predictions,
        "metrics": metrics,
        "leaderboard_rows": len(leaderboard_rows),
        "folds_completed": len(records),
        "budget_exhausted": budget_exhausted,
    }


def _hardware_metadata() -> dict[str, Any]:
    """Describe detected CUDA capability without claiming that training was verified."""
    metadata: dict[str, Any] = {
        "cpu_only": None,
        "cuda_available": None,
        "cuda_device_name": None,
        "torch_version": None,
        "cuda_runtime_version": None,
        "cuda_training_verified": False,
        "cuda_training_audits": [],
    }
    try:
        import torch
    except (ImportError, OSError):
        return metadata
    available = bool(torch.cuda.is_available() and torch.cuda.device_count() > 0)
    metadata.update(
        {
            "cpu_only": not available,
            "cuda_available": available,
            "cuda_device_name": torch.cuda.get_device_name(0) if available else None,
            "torch_version": torch.__version__,
            "cuda_runtime_version": torch.version.cuda,
        }
    )
    return metadata


def _dependency_versions() -> dict[str, str]:
    """Capture versions relevant to reproducibility without importing optional stacks."""
    versions: dict[str, str] = {}
    for package in ("numpy", "pandas", "scikit-learn", "PyYAML", "autogluon.tabular"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue
    return versions


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_commit(root: Path) -> str | None:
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


def run_autogluon_experiment(
    config_path: str | Path,
    baseline_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run AutoGluon on shared project features and outer folds.

    A precomputed baseline_result may be supplied by the notebook to avoid
    running the established ingestion/partition pipeline twice.
    """
    from hydropower_forecasting.pipeline.experiment import run_experiment

    config_path = Path(config_path).resolve()
    config = load_autogluon_config(config_path)
    run_started = time.monotonic()
    max_runtime_seconds = float(config.get("max_runtime_seconds", 540))
    if max_runtime_seconds <= 0 or max_runtime_seconds > 600:
        raise AutoGluonIntegrationError("max_runtime_seconds must be in (0, 600].")
    deadline_monotonic = run_started + max_runtime_seconds
    root = config_path.parent.parent
    experiment_path = (root / config.get("experiment_config", "configs/experiment.yaml")).resolve()
    plants_path = (root / config.get("plants_config", "configs/plants.yaml")).resolve()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    out = (root / config.get("runs_dir", "outputs/autogluon") / run_id).resolve()
    out.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "status": "BLOCKED",
        "reason": None,
        "git_commit": _git_commit(root),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "software_version": "0.1.0",
        "hardware": {
            **_hardware_metadata(),
            "processor": platform.processor(),
            "machine": platform.machine(),
        },
        "autogluon_version": None,
        "dependency_versions": _dependency_versions(),
        "config": config,
        "config_sha256": _sha256(config_path),
        "experiment_config_sha256": _sha256(experiment_path) if experiment_path.is_file() else None,
        "plants_config_sha256": _sha256(plants_path) if plants_path.is_file() else None,
        "target": TARGET,
        "problem_type": config["problem_type"],
        "eval_metric": config["eval_metric"],
        "seed": config.get("seed", 20261205),
        "data_hashes": [],
        "source_manifests": [],
        "models": [],
        "model_parameters": config.get("hyperparameters", {}),
        "metrics": {},
        "fold_protocol": {},
        "runtime_budget": {
            "max_runtime_seconds": max_runtime_seconds,
            "deadline_monotonic_enforced_between_folds": True,
        },
        "limitations": [
            "AutoGluon is trained independently at every outer forecast origin; runtime scales with folds.",
            "CUDA-only PyTorch NN_TORCH quantile estimator; execution fails closed without a CUDA device.",
            "Internal validation uses a chronological tail within the outer training fold.",
            "Feature importance is optional and based on inner tuning data, never outer test data.",
        ],
        "warnings": [],
    }

    def finish(status: str, reason: str) -> dict[str, Any]:
        manifest["status"], manifest["reason"] = status, reason
        manifest_path = out / "training_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )
        return {
            "status": status,
            "reason": reason,
            "run_id": run_id,
            "output_dir": str(out),
            "manifest_path": str(manifest_path),
            "metrics": manifest["metrics"],
        }

    if not config.get("enabled", True):
        return finish("BLOCKED", "disabled_by_configuration")
    try:
        manifest["autogluon_version"] = importlib.metadata.version("autogluon.tabular")
    except importlib.metadata.PackageNotFoundError:
        return finish("BLOCKED", "optional_dependency_not_installed")
    if not experiment_path.is_file() or not plants_path.is_file():
        return finish("BLOCKED", "project_or_plant_config_missing")
    project_config = yaml.safe_load(experiment_path.read_text(encoding="utf-8"))
    horizons = project_config.get("project", {}).get("forecast_horizon_days", [])
    if len(horizons) != 1:
        return finish("BLOCKED", "baseline_runner_currently_supports_one_horizon_per_run")
    horizon = int(horizons[0])

    # Reuse the established project runner as the sole ingestion, cohort,
    # validation, causal-feature and outer-partition implementation.
    if baseline_result is None:
        baseline_result = run_experiment(experiment_path, plants_path)
    if baseline_result["status"] != "COMPLETED_RAW_METRICS_ONLY":
        return finish("BLOCKED", f"baseline_pipeline_not_ready:{baseline_result['reason']}")
    baseline_manifest_path = Path(baseline_result["manifest_path"])
    baseline_manifest = json.loads(baseline_manifest_path.read_text(encoding="utf-8"))
    if baseline_manifest.get("config_sha256") != _sha256(experiment_path):
        return finish("BLOCKED", "experiment_config_changed_after_baseline_run")
    if baseline_manifest.get("plant_registry_sha256") != _sha256(plants_path):
        return finish("BLOCKED", "plant_registry_changed_after_baseline_run")
    source_manifests = baseline_manifest.get("source_manifests", [])
    input_files = baseline_manifest.get("input_files", [])
    for item in input_files:
        source_file = (root / item["path"]).resolve()
        if not source_file.is_file() or _sha256(source_file) != item["sha256"]:
            return finish("BLOCKED", f"input_file_changed_after_baseline_run:{item['path']}")
    source_ids = set(baseline_manifest.get("source_ids", []))
    if not source_manifests or not source_ids:
        return finish("BLOCKED", "source_provenance_manifest_missing")
    if not input_files:
        return finish("BLOCKED", "input_file_hash_manifest_missing")
    input_by_name = {Path(item["path"]).name: item for item in input_files}
    manifest_source_ids = set()
    required_provenance = (
        "source_id",
        "institution",
        "source_url",
        "retrieved_at_utc",
        "source_version",
        "license",
        "units",
        "filename",
        "bytes",
        "sha256",
    )
    for source_manifest in source_manifests:
        missing = [key for key in required_provenance if not source_manifest.get(key)]
        if missing:
            return finish(
                "BLOCKED",
                f"incomplete_source_provenance:{source_manifest.get('source_id')}:{missing}",
            )
        if str(source_manifest["license"]).strip().lower() in {
            "unknown",
            "not found",
            "not_found",
            "unspecified",
            "none",
            "hold",
        }:
            return finish("BLOCKED", f"unresolved_source_license:{source_manifest['source_id']}")
        if not isinstance(source_manifest["units"], dict) or not source_manifest["units"]:
            return finish("BLOCKED", f"source_units_missing:{source_manifest['source_id']}")
        if not str(source_manifest["source_url"]).startswith("https://"):
            return finish("BLOCKED", f"source_url_not_https:{source_manifest['source_id']}")
        file_record = input_by_name.get(str(source_manifest["filename"]))
        if not file_record or file_record["sha256"] != source_manifest["sha256"]:
            return finish("BLOCKED", f"source_file_hash_mismatch:{source_manifest['source_id']}")
        manifest_source_ids.add(str(source_manifest["source_id"]))
    manifest_filenames = {str(item["filename"]) for item in source_manifests}
    if set(input_by_name) != manifest_filenames:
        return finish("BLOCKED", "not_all_input_files_have_source_manifests")
    if not source_ids.issubset(manifest_source_ids):
        return finish("BLOCKED", "observation_source_ids_not_fully_provenanced")
    features_path = Path(baseline_result["output_dir"]) / "causal_features.csv"
    processed_metadata = baseline_manifest.get("processed_features")
    if not features_path.is_file() or not processed_metadata:
        return finish("BLOCKED", "shared_causal_feature_artifact_missing")
    if _sha256(features_path) != processed_metadata.get("sha256"):
        return finish("BLOCKED", "shared_causal_feature_hash_mismatch")
    features = pd.read_csv(features_path)
    manifest["data_hashes"] = [
        {"path": item["path"], "sha256": item["sha256"], "bytes": item["bytes"]}
        for item in baseline_manifest.get("input_files", [])
    ]
    manifest["source_manifests"] = source_manifests
    manifest["processed_features"] = baseline_manifest.get("processed_features")
    manifest["baseline_run_id"] = baseline_result["run_id"]
    manifest["baseline_manifest_path"] = str(baseline_manifest_path)

    feature_columns = (
        [f"{TARGET}_lag_{lag}" for lag in project_config["features"]["generation_lags_days"]]
        + [
            f"{TARGET}_rolling_mean_{window}"
            for window in project_config["features"]["rolling_windows_days"]
        ]
        + ["day_of_week", "month", "day_of_year"]
    )
    if config.get("feature_columns") not in (None, [], "from_project"):
        requested = list(config["feature_columns"])
        if requested != feature_columns:
            return finish("BLOCKED", "configured_features_do_not_match_project_feature_builder")

    point_path = Path(baseline_result["output_dir"]) / "point_predictions.csv"
    quantile_path = Path(baseline_result["output_dir"]) / "quantile_predictions.csv"
    point_baselines = pd.read_csv(point_path) if point_path.is_file() else pd.DataFrame()
    quantile_baseline = pd.read_csv(quantile_path) if quantile_path.is_file() else pd.DataFrame()
    manifest["fold_protocol"] = {
        "strategy": project_config["backtest"]["strategy"],
        "min_train_days": project_config["backtest"]["min_train_days"],
        "step_days": project_config["backtest"]["step_days"],
        "horizon_days": horizon,
        "label_and_feature_availability": "available_at <= origin_time",
        "test_used_for_selection": False,
        "autogluon_internal_validation": "chronological tail of outer training fold only",
        "num_bag_folds": 0,
        "num_stack_levels": 0,
    }
    all_predictions = []
    for entity_id, entity_frame in features.groupby("entity_id", sort=True):
        try:
            result = walk_forward_autogluon_evaluate(
                entity_frame,
                feature_columns,
                config,
                out,
                str(entity_id),
                min_train_days=project_config["backtest"]["min_train_days"],
                step_days=project_config["backtest"]["step_days"],
                horizon_days=horizon,
                seed=int(config.get("seed", project_config["project"]["random_seed"])),
                deadline_monotonic=deadline_monotonic,
            )
        except Exception as exc:
            LOGGER.exception("AutoGluon fold failed for entity %s", entity_id)
            manifest["warnings"].append(
                f"AutoGluon fold failed for {entity_id}: {type(exc).__name__}: {exc}"
            )
            return finish("FAILED", f"autogluon_training_failed:{entity_id}")
        manifest.setdefault("folds_completed", {})[str(entity_id)] = result["folds_completed"]
        if result["budget_exhausted"]:
            manifest["budget_exhausted"] = True
        if not result["predictions"].empty:
            all_predictions.append(result["predictions"])
            manifest["metrics"][str(entity_id)] = result["metrics"]
            audit_payloads = result["predictions"]["cuda_audit_json"].dropna().unique()
            for audit_payload in audit_payloads:
                audit = json.loads(audit_payload)
                manifest["hardware"]["cuda_training_audits"].append(audit)
            audits = manifest["hardware"]["cuda_training_audits"]
            manifest["hardware"]["cuda_training_verified"] = bool(audits) and all(
                audit.get("verified") is True for audit in audits
            )
    if not all_predictions:
        return finish("BLOCKED", "no_eligible_autogluon_walk_forward_folds")
    ag_predictions = pd.concat(all_predictions, ignore_index=True)
    ag_predictions.to_csv(out / "autogluon_predictions.csv", index=False)
    baseline_rows = []
    for entity_id, ag_group in ag_predictions.groupby("entity_id"):
        keys = ["timestamp", "origin_time", "actual"]
        ag_group = ag_group.copy()
        point_entity = (
            point_baselines.loc[point_baselines["entity_id"].astype(str) == str(entity_id)]
            if not point_baselines.empty
            else pd.DataFrame()
        )
        quantile_entity = (
            quantile_baseline.loc[quantile_baseline["entity_id"].astype(str) == str(entity_id)]
            if not quantile_baseline.empty
            else pd.DataFrame()
        )
        common = set(map(tuple, ag_group[keys].itertuples(index=False, name=None)))
        for candidate in (point_entity, quantile_entity):
            if not candidate.empty:
                common &= set(map(tuple, candidate[keys].itertuples(index=False, name=None)))
        if common:
            common_frame = pd.DataFrame(list(common), columns=keys)
            ag_common = ag_group.merge(common_frame, on=keys, how="inner").sort_values("timestamp")
            ag_y = ag_common["actual"].to_numpy(dtype=float)
            ag_row = {
                "entity_id": str(entity_id),
                "horizon_days": horizon,
                "model": "autogluon_tabular_quantile",
                "n_common": len(ag_common),
            }
            if "q0.5" in ag_common:
                ag_row.update(
                    {
                        "mae": mae(ag_y, ag_common["q0.5"].to_numpy()),
                        "rmse": rmse(ag_y, ag_common["q0.5"].to_numpy()),
                    }
                )
            qloss = {}
            for q in config["quantile_levels"]:
                key = f"q{float(q):g}"
                qloss[key] = pinball_loss(ag_y, ag_common[key].to_numpy(), float(q))
                ag_row[f"pinball_{key}"] = qloss[key]
            denom = float(np.mean(np.abs(ag_y)))
            ag_row["wql"] = 2 * sum(qloss.values()) / denom if denom > 0 else float("nan")
            matrix = ag_common[[f"q{float(q):g}" for q in config["quantile_levels"]]].to_numpy()
            ag_row["quantile_crossing_rate"] = (
                float(np.mean(np.any(np.diff(matrix, axis=1) < 0, axis=1)))
                if matrix.shape[1] > 1
                else 0.0
            )
            for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
                if lower in config["quantile_levels"] and upper in config["quantile_levels"]:
                    lo, hi = (
                        ag_common[f"q{lower:g}"].to_numpy(),
                        ag_common[f"q{upper:g}"].to_numpy(),
                    )
                    valid = lo <= hi
                    level = int((upper - lower) * 100)
                    ag_row[f"coverage_{level}"] = (
                        float(np.mean((ag_y[valid] >= lo[valid]) & (ag_y[valid] <= hi[valid])))
                        if valid.any()
                        else float("nan")
                    )
                    ag_row[f"width_{level}"] = (
                        float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
                    )
            baseline_rows.append(ag_row)
        if not point_entity.empty:
            for model_name, model_frame in point_entity.groupby("model"):
                aligned = ag_group.merge(model_frame, on=keys, suffixes=("_ag", "_base"))
                if not aligned.empty:
                    baseline_rows.append(
                        {
                            "entity_id": str(entity_id),
                            "horizon_days": horizon,
                            "model": model_name,
                            "n_common": len(aligned),
                            "mae": mae(
                                aligned["actual"].to_numpy(), aligned["prediction"].to_numpy()
                            ),
                            "rmse": rmse(
                                aligned["actual"].to_numpy(), aligned["prediction"].to_numpy()
                            ),
                        }
                    )
        if not quantile_entity.empty:
            alignedq = ag_group.merge(quantile_entity, on=keys, suffixes=("_ag", "_base"))
            if not alignedq.empty:
                yq = alignedq["actual"].to_numpy(dtype=float)
                rowq = {
                    "entity_id": str(entity_id),
                    "horizon_days": horizon,
                    "model": "hist_gradient_boosting_quantile",
                    "n_common": len(alignedq),
                }
                qloss_base = {}
                for q in config["quantile_levels"]:
                    key = f"q{float(q):g}"
                    if f"{key}_base" not in alignedq:
                        continue
                    qloss_base[key] = pinball_loss(yq, alignedq[f"{key}_base"].to_numpy(), float(q))
                    rowq[f"pinball_{key}"] = qloss_base[key]
                denomq = float(np.mean(np.abs(yq)))
                rowq["wql"] = 2 * sum(qloss_base.values()) / denomq if denomq > 0 else float("nan")
                if len(qloss_base) == len(config["quantile_levels"]):
                    base_matrix = alignedq[
                        [f"q{float(q):g}_base" for q in config["quantile_levels"]]
                    ].to_numpy()
                    rowq["quantile_crossing_rate"] = (
                        float(np.mean(np.any(np.diff(base_matrix, axis=1) < 0, axis=1)))
                        if base_matrix.shape[1] > 1
                        else 0.0
                    )
                    for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
                        if (
                            lower in config["quantile_levels"]
                            and upper in config["quantile_levels"]
                        ):
                            lo = alignedq[f"q{lower:g}_base"].to_numpy()
                            hi = alignedq[f"q{upper:g}_base"].to_numpy()
                            valid = lo <= hi
                            level = int((upper - lower) * 100)
                            rowq[f"coverage_{level}"] = (
                                float(np.mean((yq[valid] >= lo[valid]) & (yq[valid] <= hi[valid])))
                                if valid.any()
                                else float("nan")
                            )
                            rowq[f"width_{level}"] = (
                                float(np.mean(hi[valid] - lo[valid]))
                                if valid.any()
                                else float("nan")
                            )
                baseline_rows.append(rowq)
    if baseline_rows:
        pd.DataFrame(baseline_rows).to_csv(out / "baseline_comparison.csv", index=False)
    manifest["models"] = [
        {
            "engine": "AutoGluon Tabular",
            "model_types": sorted(config["hyperparameters"]),
            "problem_type": config["problem_type"],
            "eval_metric": config["eval_metric"],
            "quantile_levels": config["quantile_levels"],
            "presets": config["presets"],
            "time_limit_seconds_per_fold": config["time_limit"],
        }
    ]
    manifest["cuda_training_audits"] = (
        [json.loads(value) for value in sorted(set(ag_predictions["cuda_audit_json"]))]
        if not ag_predictions.empty
        else []
    )
    model_dir_name = Path(config.get("models_dir", "models")).name or "models"
    manifest["seed_application"] = "base_seed + outer_origin_index, applied to PyTorch CPU/CUDA RNG before NN_TORCH fitting"
    manifest["folds"] = [
        {
            "entity_id": str(entity_id),
            "fold_count": len(group),
            "seeds": sorted(group["seed"].astype(int).unique().tolist()),
            "model_directories": [
                str(
                    Path(model_dir_name)
                    / _safe_component(str(entity_id))
                    / f"{_safe_component(str(entity_id))}_h{horizon}_{timestamp.strftime('%Y%m%d')}"
                )
                for timestamp in group["timestamp"]
            ],
        }
        for entity_id, group in ag_predictions.groupby("entity_id", sort=True)
    ]
    manifest["prediction_rows"] = len(ag_predictions)
    manifest["comparison_rows"] = len(baseline_rows)
    elapsed_seconds = time.monotonic() - run_started
    manifest["elapsed_seconds"] = elapsed_seconds
    if manifest.get("budget_exhausted") or elapsed_seconds >= max_runtime_seconds:
        manifest["limitations"].append(
            "Runtime budget reached; reported folds are partial and must not be interpreted as a complete backtest."
        )
        return finish("PARTIAL", "global_runtime_budget_reached_before_all_outer_folds")
    return finish("COMPLETED", "walk_forward_quantile_evaluation_completed")
