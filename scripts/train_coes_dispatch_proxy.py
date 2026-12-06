"""Train a CUDA-only quantile model on the explicitly provisional COES dispatch proxy.

This experiment forecasts daily mean executed-dispatch MW-labelled values, not
plant-metered generation or MWh. It is a development experiment, not paper evidence.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Create strictly lagged predictors within each candidate measurement point."""
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    data = data.sort_values(["entity_id", "observed_at"]).reset_index(drop=True)
    data["day_of_week"] = data["observed_at"].dt.dayofweek.astype("int8")
    data["day_of_year"] = data["observed_at"].dt.dayofyear.astype("int16")
    data["month"] = data["observed_at"].dt.month.astype("int8")
    for lag in (1, 2, 3, 7, 14, 28):
        data[f"dispatch_lag_{lag}"] = data.groupby("entity_id")["dispatch_mean_mw"].shift(lag)
    for window in (7, 14, 28):
        data[f"dispatch_roll_mean_{window}"] = data.groupby("entity_id")["dispatch_mean_mw"].transform(
            lambda values: values.shift(1).rolling(window, min_periods=window).mean()
        )
    data = data.dropna(subset=[
        "dispatch_mean_mw", "dispatch_lag_1", "dispatch_lag_7",
        "dispatch_lag_14", "dispatch_lag_28", "dispatch_roll_mean_28",
    ]).reset_index(drop=True)
    return data


def pinball(actual: np.ndarray, predicted: np.ndarray, quantile: float) -> float:
    error = actual - predicted
    return float(np.mean(np.maximum(quantile * error, (quantile - 1) * error)))


def train(input_path: Path, output_dir: Path, test_days: int = 60) -> dict:
    import torch
    from autogluon.tabular import TabularPredictor

    if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
        raise RuntimeError("CUDA-only proxy training blocked: no visible NVIDIA CUDA device.")
    frame = pd.read_csv(input_path)
    required = {"entity_id", "observed_at", "dispatch_mean_mw", "target_semantics"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Proxy dataset missing columns: {sorted(required - set(frame.columns))}")
    if frame["target_semantics"].isna().any() or not frame["target_semantics"].str.contains(
        "executed-dispatch", case=False
    ).all():
        raise ValueError("Refusing data without explicit executed-dispatch target semantics.")
    data = build_features(frame)
    if data.empty:
        raise ValueError("No rows remain after causal lag feature construction.")
    unique_dates = np.array(sorted(data["observed_at"].drop_duplicates()))
    if len(unique_dates) <= test_days + 60:
        raise ValueError(f"Need more than {test_days + 60} distinct dates after lagging; found {len(unique_dates)}.")
    test_start = pd.Timestamp(unique_dates[-test_days])
    train_data = data[data["observed_at"] < test_start].copy()
    test_data = data[data["observed_at"] >= test_start].copy()
    features = [
        "day_of_week", "day_of_year", "month",
        "dispatch_lag_1", "dispatch_lag_2", "dispatch_lag_3",
        "dispatch_lag_7", "dispatch_lag_14", "dispatch_lag_28",
        "dispatch_roll_mean_7", "dispatch_roll_mean_14", "dispatch_roll_mean_28",
    ]
    train_data = train_data.sort_values("observed_at")
    tuning_size = max(1, int(math.ceil(len(train_data) * 0.15)))
    if len(train_data) - tuning_size < 50:
        raise ValueError("Insufficient chronological training rows for inner validation.")
    inner_train = train_data.iloc[:-tuning_size]
    tuning = train_data.iloc[-tuning_size:]
    output_dir.mkdir(parents=True, exist_ok=False)
    model_path = output_dir / "autogluon_model"
    levels = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
    torch.cuda.synchronize()
    before = int(torch.cuda.memory_allocated())
    torch.cuda.reset_peak_memory_stats()
    predictor = TabularPredictor(
        label="dispatch_mean_mw",
        problem_type="quantile",
        eval_metric="pinball_loss",
        quantile_levels=levels,
        path=str(model_path),
        verbosity=2,
    )
    predictor.fit(
        train_data=inner_train[features + ["dispatch_mean_mw"]],
        tuning_data=tuning[features + ["dispatch_mean_mw"]],
        presets="medium_quality",
        hyperparameters={"NN_TORCH": {"num_epochs": 100, "learning_rate": 0.001, "batch_size": 64}},
        time_limit=540,
        num_gpus=1,
        num_bag_folds=0,
        num_stack_levels=0,
        auto_stack=False,
        refit_full=True,
        set_best_to_refit_full=True,
        dynamic_stacking=False,
    )
    torch.cuda.synchronize()
    peak = int(torch.cuda.max_memory_allocated())
    models = predictor.model_names()
    if not predictor.is_fit or not any("NeuralNetTorch" in name for name in models):
        raise RuntimeError(f"Expected fitted NeuralNetTorch model; found {models}.")
    if peak <= before:
        raise RuntimeError("CUDA memory allocation did not increase; GPU fit not verified.")
    prediction = predictor.predict(test_data[features], as_pandas=True)
    if not isinstance(prediction, pd.DataFrame):
        raise RuntimeError("Quantile prediction output must be a DataFrame.")
    if not np.isfinite(prediction.to_numpy(dtype=float)).all():
        raise RuntimeError("Non-finite quantile predictions.")
    actual = test_data["dispatch_mean_mw"].to_numpy(dtype=float)
    metrics = {f"pinball_q{q:.2f}": pinball(actual, prediction[str(q)].to_numpy(dtype=float), q)
               for q in levels if str(q) in prediction.columns}
    metrics["mae_q50"] = float(np.mean(np.abs(actual - prediction["0.5"].to_numpy(dtype=float))))
    predictions = test_data[["entity_id", "entity_label", "observed_at", "dispatch_mean_mw"]].copy()
    for column in prediction.columns:
        predictions[f"prediction_q{column}"] = prediction[column].to_numpy()
    predictions.to_csv(output_dir / "test_predictions.csv", index=False)
    audit = {
        "status": "COMPLETED_PROVISIONAL_DISPATCH_PROXY",
        "experiment_scope": "COES executed dispatch proxy; not plant-metered generation",
        "target": "dispatch_mean_mw",
        "unit": "MW-labelled source-native daily mean",
        "test_start": str(test_start),
        "test_end": str(data["observed_at"].max()),
        "train_rows": len(train_data),
        "test_rows": len(test_data),
        "entities": sorted(data["entity_id"].unique().tolist()),
        "model_names": models,
        "metrics": metrics,
        "cuda": {
            "device": torch.cuda.get_device_name(0),
            "torch_version": torch.__version__,
            "cuda_version": torch.version.cuda,
            "allocated_before_bytes": before,
            "peak_allocated_bytes": peak,
            "verified": True,
        },
        "limitations": [
            "This is an executed-dispatch proxy, not measured plant generation.",
            "Daily mean of H1-H48 does not resolve slot statistic or interval semantics.",
            "No MWh conversion is performed.",
            "Do not report these metrics as SEIN hydroelectric generation forecast skill.",
        ],
        "created_at_utc": datetime.now(UTC).isoformat(),
    }
    (output_dir / "experiment_report.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/interim/coes_dispatch_proxy/coes_dispatch_daily_proxy.csv"))
    parser.add_argument("--output", type=Path, default=Path("outputs/coes_dispatch_proxy"))
    parser.add_argument("--test-days", type=int, default=60)
    args = parser.parse_args()
    result = train(args.input, args.output, args.test_days)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
