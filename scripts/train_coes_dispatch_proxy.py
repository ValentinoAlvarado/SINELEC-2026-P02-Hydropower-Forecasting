"""Train a CUDA-only quantile model for the COES executed-dispatch proxy target."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml


ROOT = Path(__file__).resolve().parents[1]
TARGET = "dispatch_mean_mw"
QUANTILES = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
LAGS = [1, 2, 3, 7, 14, 28]
ROLLING = [7, 14, 28]


def build_features(frame: pd.DataFrame, entity_column: str, timestamp_column: str) -> pd.DataFrame:
    required = {entity_column, timestamp_column, TARGET}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Dataset missing required columns: {sorted(missing)}")
    data = frame.copy()
    data[timestamp_column] = pd.to_datetime(data[timestamp_column], utc=True, errors="raise")
    data[TARGET] = pd.to_numeric(data[TARGET], errors="coerce")
    if data[list(required)].isna().any().any():
        raise ValueError("Entity, timestamp and target must be non-null.")
    if not np.isfinite(data[TARGET].to_numpy(dtype=float)).all():
        raise ValueError("Target contains non-finite values.")
    data = data.sort_values([entity_column, timestamp_column]).reset_index(drop=True)
    if data.duplicated([entity_column, timestamp_column]).any():
        raise ValueError("Duplicate entity/timestamp rows are not allowed.")
    group = data.groupby(entity_column, sort=False)[TARGET]
    for lag in LAGS:
        data[f"lag_{lag}"] = group.shift(lag)
    for window in ROLLING:
        data[f"rolling_mean_{window}"] = group.transform(
            lambda values: values.shift(1).rolling(window, min_periods=window).mean()
        )
    day = data[timestamp_column].dt.dayofyear
    dow = data[timestamp_column].dt.dayofweek
    data["day_of_year_sin"] = np.sin(2 * math.pi * day / 365.25)
    data["day_of_year_cos"] = np.cos(2 * math.pi * day / 365.25)
    data["day_of_week_sin"] = np.sin(2 * math.pi * dow / 7)
    data["day_of_week_cos"] = np.cos(2 * math.pi * dow / 7)
    data[entity_column] = data[entity_column].astype("category")
    return data


def pinball(actual: np.ndarray, predicted: np.ndarray, q: float) -> float:
    error = actual - predicted
    return float(np.mean(np.maximum(q * error, (q - 1) * error)))


def run_training(config_path: Path) -> dict:
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if config.get("target") != TARGET or config.get("target_unit") != "MW":
        raise ValueError("Proxy trainer requires target=dispatch_mean_mw and target_unit=MW.")
    if config.get("approved_for_official_paper_results") is not False:
        raise ValueError("Proxy experiment must remain explicitly unapproved for official paper results.")
    if config.get("device") != "cuda" or int(config.get("num_gpus", 0)) != 1:
        raise ValueError("This experiment is CUDA-only and requires exactly one GPU.")
    try:
        import torch
        from autogluon.tabular import TabularPredictor
    except (ImportError, OSError) as exc:
        raise RuntimeError("Install the project's AutoGluon and CUDA extras first.") from exc
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU unavailable; CPU fallback is forbidden.")
    dataset_path = (ROOT / config["dataset"]).resolve()
    frame = pd.read_csv(dataset_path)
    data = build_features(frame, config["entity_column"], config["timestamp_column"])
    feature_columns = [
        config["entity_column"],
        *[f"lag_{x}" for x in LAGS],
        *[f"rolling_mean_{x}" for x in ROLLING],
        "day_of_year_sin", "day_of_year_cos", "day_of_week_sin", "day_of_week_cos",
    ]
    data = data.dropna(subset=[TARGET, *feature_columns]).reset_index(drop=True)
    unique_dates = np.array(sorted(data[config["timestamp_column"]].unique()))
    holdout_days = int(config["holdout_days"])
    if len(unique_dates) <= holdout_days:
        raise ValueError(f"Need more than {holdout_days} usable dates; found {len(unique_dates)}.")
    cutoff = pd.Timestamp(unique_dates[-holdout_days])
    train = data.loc[data[config["timestamp_column"]] < cutoff].copy()
    test = data.loc[data[config["timestamp_column"]] >= cutoff].copy()
    if len(train) < int(config["minimum_training_rows"]) or test.empty:
        raise ValueError(f"Insufficient chronological split: train={len(train)}, test={len(test)}.")
    columns = [*feature_columns, TARGET]
    train_ordered = train.sort_values(config["timestamp_column"]).reset_index(drop=True)
    validation_rows = max(1, int(np.ceil(len(train_ordered) * 0.15)))
    if len(train_ordered) - validation_rows < int(config["minimum_training_rows"]):
        raise ValueError("Insufficient rows for chronological inner train/validation split.")
    train_core = train_ordered.iloc[:-validation_rows].copy()
    tuning_data = train_ordered.iloc[-validation_rows:][columns].copy()
    if train_core[config["timestamp_column"]].max() >= train_ordered.iloc[-validation_rows][config["timestamp_column"]]:
        raise ValueError("Inner validation must be strictly later than inner training.")
    train_data = train_core[columns].copy()
    test_data = test[columns].copy()
    torch.manual_seed(int(config["seed"]))
    torch.cuda.manual_seed_all(int(config["seed"]))
    torch.cuda.synchronize()
    allocated_before = int(torch.cuda.memory_allocated())
    torch.cuda.reset_peak_memory_stats()
    output = ROOT / "outputs" / "coes_dispatch_proxy" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output.mkdir(parents=True, exist_ok=False)
    predictor = TabularPredictor(
        label=TARGET, problem_type="quantile", eval_metric="pinball_loss",
        quantile_levels=QUANTILES, path=str(output / "predictor"), verbosity=2,
    )
    predictor.fit(
        train_data=train_data, tuning_data=tuning_data, presets="medium_quality",
        hyperparameters=config["hyperparameters"], time_limit=int(config["time_limit_seconds"]),
        num_bag_folds=0, num_stack_levels=0, auto_stack=False,
        num_gpus=1, fit_weighted_ensemble=False,
    )
    torch.cuda.synchronize()
    peak_allocated = int(torch.cuda.max_memory_allocated())
    fitted_models = list(predictor.model_names())
    if not predictor.is_fit or not any("NeuralNetTorch" in name for name in fitted_models):
        raise RuntimeError(f"CUDA NN_TORCH fit not evidenced; fitted models={fitted_models}")
    if peak_allocated <= allocated_before:
        raise RuntimeError("No CUDA allocation increase observed during fit.")
    x_test = test_data[feature_columns]
    raw_predictions = predictor.predict(x_test, as_pandas=False)
    prediction = np.asarray(raw_predictions, dtype=float)
    if prediction.shape != (len(test_data), len(QUANTILES)) or not np.isfinite(prediction).all():
        raise RuntimeError(f"Invalid quantile prediction matrix shape/content: {prediction.shape}")
    actual = test_data[TARGET].to_numpy(dtype=float)
    pred_frame = pd.DataFrame({f"q{q:g}": prediction[:, i] for i, q in enumerate(QUANTILES)})
    pred_frame.insert(0, "actual_mw", actual)
    pred_frame.insert(0, "observed_at", test[config["timestamp_column"]].astype(str).to_numpy())
    pred_frame.insert(0, "entity_id", test[config["entity_column"]].astype(str).to_numpy())
    pred_frame.to_csv(output / "holdout_predictions.csv", index=False)
    metrics = {f"pinball_q{q:g}": pinball(actual, prediction[:, i], q) for i, q in enumerate(QUANTILES)}
    metrics["mae_q0.5_mw"] = float(np.mean(np.abs(actual - prediction[:, QUANTILES.index(0.5)])))
    audit = {
        "status": "COMPLETED",
        "experiment_id": config["experiment_id"],
        "target": TARGET,
        "target_unit": "MW",
        "target_status": config["target_status"],
        "approved_for_official_paper_results": False,
        "interpretation": "COES executed-dispatch proxy only; not plant-metered hydroelectric generation.",
        "dataset": str(dataset_path.relative_to(ROOT)),
        "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest().upper(),
        "rows_total_after_lags": len(data),
        "train_rows": len(train_data),
        "inner_validation_rows": len(tuning_data),
        "holdout_rows": len(test_data),
        "train_end": str(train[config["timestamp_column"]].max()),
        "holdout_start": str(test[config["timestamp_column"]].min()),
        "holdout_end": str(test[config["timestamp_column"]].max()),
        "metrics": metrics,
        "cuda": {
            "verified": True, "device": torch.cuda.get_device_name(0),
            "torch_version": torch.__version__, "cuda_version": torch.version.cuda,
            "allocated_before_bytes": allocated_before, "peak_allocated_bytes": peak_allocated,
            "fitted_models": fitted_models,
        },
        "artifacts": ["predictor/", "holdout_predictions.csv"],
    }
    (output / "experiment_report.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_dispatch_proxy.yaml")
    args = parser.parse_args()
    try:
        result = run_training(ROOT / args.config)
    except Exception as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}, indent=2))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
