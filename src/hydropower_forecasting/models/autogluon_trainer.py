"""Leakage-aware AutoGluon Tabular quantile training for scientific walk-forward folds."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
import platform
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd
import yaml

from hydropower_forecasting.evaluation.walk_forward import (
    EvaluationError, _origin_time, _prepare_daily_frame,
)
from hydropower_forecasting.metrics import mae, rmse, pinball_loss

LOGGER = logging.getLogger(__name__)
TARGET = "generation_energy_mwh"
FORBIDDEN_PREDICTORS = {
    TARGET, "entity_id", "plant_id", "acquisition_id", "source_id",
    "observed_at", "available_at", "origin_time", "timestamp",
    "source_file", "file_name", "record_id", "measurement_id",
    "run_id", "fold_id", "split", "partition",
}


class AutoGluonIntegrationError(ValueError):
    """AutoGluon configuration or data violates the scientific contract."""


def load_autogluon_config(path: str | Path) -> dict[str, Any]:
    """Load and validate the AutoGluon YAML configuration."""
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise AutoGluonIntegrationError("AutoGluon config must be a YAML mapping.")
    required = {"enabled", "problem_type", "eval_metric", "presets", "time_limit",
                "num_bag_folds", "num_stack_levels", "quantile_levels", "inner_validation_fraction",
                "models_dir", "feature_columns", "forbidden_columns"}
    missing = required - set(config)
    if missing:
        raise AutoGluonIntegrationError(f"Missing AutoGluon config keys: {sorted(missing)}")
    if config["problem_type"] != "quantile" or config["eval_metric"] != "pinball_loss":
        raise AutoGluonIntegrationError(
            "Hydropower probabilistic mode requires problem_type=quantile and eval_metric=pinball_loss."
        )
    levels = tuple(float(q) for q in config["quantile_levels"])
    if not levels or tuple(sorted(set(levels))) != levels or any(not 0 < q < 1 for q in levels):
        raise AutoGluonIntegrationError("quantile_levels must be unique, sorted values in (0, 1).")
    if not 0 < float(config["inner_validation_fraction"]) < 0.5:
        raise AutoGluonIntegrationError("inner_validation_fraction must be in (0, 0.5).")
    if float(config["time_limit"]) <= 0:
        raise AutoGluonIntegrationError("time_limit must be positive.")
    # Random bagging/stacking splits rows internally and is not the approved
    # chronological model-selection protocol for this daily forecasting task.
    if int(config["num_bag_folds"]) != 0 or int(config["num_stack_levels"]) != 0:
        raise AutoGluonIntegrationError(
            "Temporal protocol requires num_bag_folds=0 and num_stack_levels=0; "
            "use chronological tuning_data and refit_full instead."
        )
    if not config["presets"] in {"medium_quality", "good_quality"}:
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
    missing = ({target, *feature_columns} - set(frame.columns))
    if missing:
        raise AutoGluonIntegrationError(f"Missing target/features: {sorted(missing)}")
    if frame[target].isna().any() or not np.isfinite(pd.to_numeric(frame[target]).to_numpy()).all():
        raise AutoGluonIntegrationError("Training target must be finite and non-null.")
    if frame[list(feature_columns)].isna().all(axis=0).any():
        raise AutoGluonIntegrationError("At least one predictor is entirely missing.")


def _predictor_class() -> Any:
    """Import the optional AutoGluon dependency only when requested."""
    try:
        from autogluon.tabular import TabularPredictor
    except ImportError as exc:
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
    validate_training_frame(
        train_frame, TARGET, feature_columns, config.get("forbidden_columns", [])
    )
    ordered = train_frame.sort_values("observed_at").reset_index(drop=True)
    validation_size = max(1, int(np.ceil(len(ordered) * config["inner_validation_fraction"])))
    if len(ordered) - validation_size < 20:
        raise AutoGluonIntegrationError("Insufficient rows for chronological inner train/validation.")
    inner_train = ordered.iloc[:-validation_size]
    tuning = ordered.iloc[-validation_size:]
    if inner_train["observed_at"].max() >= tuning["observed_at"].min():
        raise AutoGluonIntegrationError("Inner validation is not strictly later than inner train.")
    columns = [*feature_columns, TARGET]
    train_data = inner_train[columns].copy()
    tuning_data = tuning[columns].copy()
    predictor_path = Path(model_path).resolve()
    if predictor_path.exists() and any(predictor_path.iterdir()):
        raise AutoGluonIntegrationError(f"Model path already exists and is non-empty: {predictor_path}")
    predictor_path.parent.mkdir(parents=True, exist_ok=True)
    predictor = _predictor_class()(
        label=TARGET,
        problem_type="quantile",
        eval_metric="pinball_loss",
        path=str(predictor_path),
        quantile_levels=list(config["quantile_levels"]),
        verbosity=int(config.get("verbosity", 1)),
        log_to_file=True,
    )
    predictor.fit(
        train_data=train_data,
        tuning_data=tuning_data,
        presets=config["presets"],
        time_limit=float(config["time_limit"]),
        num_bag_folds=0,
        num_stack_levels=0,
        refit_full=True,
        set_best_to_refit_full=True,
        dynamic_stacking=False,
        num_gpus=0,
        random_seed=int(seed),
    )
    if not predictor.is_fit:
        raise AutoGluonIntegrationError("AutoGluon fit returned an unfitted predictor.")
    return predictor


def _extract_quantile_predictions(predictor: Any, x_test: pd.DataFrame,
                                  quantiles: Sequence[float]) -> pd.DataFrame:
    """Require actual quantile outputs; never reinterpret a point forecast."""
    result = predictor.predict(x_test)
    if isinstance(result, pd.Series):
        raise AutoGluonIntegrationError(
            "TabularPredictor returned a point Series, not quantile forecasts."
        )
    frame = pd.DataFrame(result)
    expected = [str(float(q)) for q in quantiles]
    normalized = {str(column): column for column in frame.columns}
    if not all(key in normalized for key in expected):
        raise AutoGluonIntegrationError(
            f"Quantile output columns {list(frame.columns)!r} do not match {expected!r}."
        )
    return pd.DataFrame({f"q{q:g}": frame[normalized[str(float(q))]].to_numpy()
                         for q in quantiles})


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
) -> dict[str, Any]:
    """Evaluate AutoGluon on exactly the existing expanding-window outer folds."""
    feature_columns = list(feature_columns)
    validate_training_frame(frame, TARGET, feature_columns, config.get("forbidden_columns", []))
    data = _prepare_daily_frame(frame, TARGET, feature_columns)
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    leaderboard_rows: list[pd.DataFrame] = []
    quantiles = tuple(float(q) for q in config["quantile_levels"])
    for origin_index in range(min_train_days, len(data), step_days):
        test = data.iloc[origin_index:origin_index + 1]
        if test.empty or test[[TARGET, *feature_columns]].isna().any().any():
            continue
        origin_time = _origin_time(test.iloc[0]["observed_at"], horizon_days)
        train = data.iloc[:origin_index].dropna(subset=[TARGET, *feature_columns])
        train = train.loc[train["available_at"] <= origin_time]
        if len(train) < min_train_days:
            continue
        if (train["available_at"] > origin_time).any():
            raise AutoGluonIntegrationError("Training labels/features violate available_at gate.")
        fold_id = f"{entity_id}_{test.iloc[0]['observed_at'].strftime('%Y%m%d')}"
        fold_path = base / "models" / str(entity_id) / fold_id
        predictor = train_quantile_predictor(
            train, feature_columns, fold_path, config, seed + origin_index
        )
        x_test = test[feature_columns].copy()
        quantile_frame = _extract_quantile_predictions(predictor, x_test, quantiles)
        row: dict[str, Any] = {
            "entity_id": str(entity_id), "timestamp": test.iloc[0]["observed_at"],
            "origin_time": origin_time, "actual": float(test.iloc[0][TARGET]),
            "train_rows": len(train), "origin_index": origin_index,
            "model": "autogluon_tabular_quantile",
        }
        for column in quantile_frame:
            row[column] = float(quantile_frame.iloc[0][column])
        records.append(row)
        board = predictor.leaderboard(silent=True).copy()
        board["entity_id"], board["timestamp"] = str(entity_id), test.iloc[0]["observed_at"]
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
        denominator = float(np.sum(np.abs(y)))
        metrics["wql"] = (2.0 * sum(pinballs.values()) / denominator
                          if denominator > 0 else float("nan"))
        matrix = predictions[[f"q{q:g}" for q in quantiles]].to_numpy()
        metrics["quantile_crossing_rate"] = float(
            np.mean(np.any(np.diff(matrix, axis=1) < 0, axis=1))
        ) if len(quantiles) > 1 else 0.0
        for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
            if lower in quantiles and upper in quantiles:
                lo, hi = predictions[f"q{lower:g}"].to_numpy(), predictions[f"q{upper:g}"].to_numpy()
                valid = lo <= hi
                level = int((upper - lower) * 100)
                metrics[f"coverage_{level}"] = float(
                    np.mean((y[valid] >= lo[valid]) & (y[valid] <= hi[valid]))
                ) if valid.any() else float("nan")
                metrics[f"width_{level}"] = float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
                metrics[f"valid_interval_fraction_{level}"] = float(np.mean(valid))
    predictions.to_csv(base / f"predictions_{entity_id}.csv", index=False)
    if leaderboard_rows:
        pd.concat(leaderboard_rows, ignore_index=True).to_csv(
            base / f"leaderboard_{entity_id}.csv", index=False
        )
    return {"predictions": predictions, "metrics": metrics,
            "leaderboard_rows": len(leaderboard_rows)}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_commit(root: Path) -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def run_autogluon_experiment(config_path: str | Path) -> dict[str, Any]:
    """Run the project's real-data gate and create BLOCKED manifest when unavailable.

    This entry point intentionally does not manufacture a dataset. It accepts
    only canonical processed folds supplied by a validated project pipeline.
    """
    config_path = Path(config_path).resolve()
    config = load_autogluon_config(config_path)
    root = config_path.parent.parent
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    out = (root / config.get("runs_dir", "outputs/autogluon") / run_id).resolve()
    out.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, Any] = {
        "run_id": run_id, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "BLOCKED", "reason": None, "git_commit": _git_commit(root),
        "python": platform.python_version(), "platform": platform.platform(),
        "autogluon_version": None, "config": config, "config_sha256": _sha256(config_path),
        "target": TARGET, "problem_type": config["problem_type"],
        "eval_metric": config["eval_metric"], "seed": config.get("seed", 20261205),
        "data_hashes": [], "models": [], "metrics": {},
        "warnings": ["Outer scientific partitions must be supplied by the existing walk-forward pipeline."],
    }
    try:
        manifest["autogluon_version"] = importlib.metadata.version("autogluon.tabular")
    except importlib.metadata.PackageNotFoundError:
        manifest["reason"] = "optional_dependency_not_installed"
    else:
        manifest["reason"] = "validated_scientific_partitions_not_available_to_cli"
    (out / "training_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return {"status": manifest["status"], "reason": manifest["reason"],
            "run_id": run_id, "output_dir": str(out),
            "manifest_path": str(out / "training_manifest.json")}
