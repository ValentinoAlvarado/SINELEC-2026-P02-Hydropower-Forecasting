"""Expanding-window walk-forward evaluation."""
from __future__ import annotations
from typing import Any
import numpy as np
import pandas as pd
from hydropower_forecasting.metrics import normalized_errors, pinball_loss
from hydropower_forecasting.models.forecast import build_point_model, persistence_forecast, seasonal_naive_forecast

class EvaluationError(ValueError):
    """Evaluation protocol cannot be constructed safely."""

def walk_forward_evaluate(frame: pd.DataFrame, target: str, feature_columns: list[str],
                          min_train_days: int = 365, step_days: int = 1,
                          seed: int = 20261205,
                          model_names: tuple[str, ...] = ("persistence", "seasonal_naive", "ridge", "extra_trees"),
                          normalization_denominator: float | None = None) -> dict[str, Any]:
    """Evaluate a single entity with one-step-ahead expanding-window folds.

    Feature availability must be enforced upstream for each forecast origin.
    Model preprocessing is fitted independently inside each training fold.
    """
    required = {"observed_at", target, *feature_columns}
    missing = required - set(frame.columns)
    if missing:
        raise EvaluationError(f"Missing columns: {sorted(missing)}")
    if min_train_days < 2 or step_days < 1:
        raise EvaluationError("min_train_days and step_days must be positive (min train >= 2).")
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    data = data.sort_values("observed_at").reset_index(drop=True)
    if data["observed_at"].duplicated().any():
        raise EvaluationError("Duplicate timestamps are invalid for one entity.")
    if not data["observed_at"].diff().dropna().eq(pd.Timedelta(days=1)).all():
        raise EvaluationError("Input must be a complete daily series; resolve gaps before evaluation.")
    data = data.dropna(subset=[target, *feature_columns]).reset_index(drop=True)
    if len(data) <= min_train_days:
        raise EvaluationError("Insufficient complete observations for walk-forward evaluation.")
    unknown = set(model_names) - {"persistence", "seasonal_naive", "ridge", "extra_trees"}
    if unknown:
        raise EvaluationError(f"Unsupported models: {sorted(unknown)}")
    rows: list[dict[str, Any]] = []
    for origin in range(min_train_days, len(data), step_days):
        train, test = data.iloc[:origin], data.iloc[origin:origin + 1]
        if test.empty:
            continue
        x_train, y_train = train[feature_columns], train[target].to_numpy(dtype=float)
        x_test, y_test = test[feature_columns], test[target].to_numpy(dtype=float)
        for name in model_names:
            if name == "persistence":
                pred = persistence_forecast(y_train)
            else:
                estimator = build_point_model(name, seed)
                estimator.fit(x_train, y_train)
                pred = float(estimator.predict(x_test)[0])
            rows.append({"timestamp": test.iloc[0]["observed_at"], "model": name,
                         "actual": float(y_test[0]), "prediction": pred,
                         "train_rows": len(train), "origin_index": origin})
    predictions = pd.DataFrame(rows)
    metrics = {}
    for name, group in predictions.groupby("model"):
        metrics[name] = normalized_errors(group.actual.to_numpy(), group.prediction.to_numpy(),
                                          normalization_denominator)
    return {"predictions": predictions, "metrics": metrics}

def evaluate_quantiles(y_true: np.ndarray,
                       predictions: dict[float, np.ndarray]) -> dict[str, float]:
    """Compute pinball loss for each quantile over identical test timestamps."""
    return {f"pinball_q{q:g}": pinball_loss(y_true, pred, q)
            for q, pred in sorted(predictions.items())}
