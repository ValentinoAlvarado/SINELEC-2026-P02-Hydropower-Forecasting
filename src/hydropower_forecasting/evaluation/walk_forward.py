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
            elif name == "seasonal_naive":
                pred = seasonal_naive_forecast(y_train, season_length=7)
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

def walk_forward_quantile_evaluate(
    frame: pd.DataFrame, target: str, feature_columns: list[str],
    quantiles: tuple[float, ...] = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95),
    min_train_days: int = 365, step_days: int = 1, seed: int = 20261205,
) -> dict[str, Any]:
    """Train quantile estimators at each origin and return OOS forecasts and scores.

    Quantile crossing is measured, not silently rearranged. Every preprocessing
    step is fitted within its expanding training fold.
    """
    from hydropower_forecasting.models.forecast import build_quantile_model
    if not quantiles or any(not 0 < q < 1 for q in quantiles):
        raise EvaluationError("All quantiles must lie strictly between zero and one.")
    if tuple(sorted(set(quantiles))) != tuple(quantiles):
        raise EvaluationError("Quantiles must be unique and strictly increasing.")
    required = {"observed_at", target, *feature_columns}
    missing = required - set(frame.columns)
    if missing:
        raise EvaluationError(f"Missing columns: {sorted(missing)}")
    data = frame.copy()
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True)
    data = data.sort_values("observed_at").reset_index(drop=True)
    if data["observed_at"].duplicated().any():
        raise EvaluationError("Duplicate timestamps are invalid for one entity.")
    if not data["observed_at"].diff().dropna().eq(pd.Timedelta(days=1)).all():
        raise EvaluationError("Input must be a complete daily series.")
    data = data.dropna(subset=[target, *feature_columns]).reset_index(drop=True)
    if min_train_days < 20 or step_days < 1 or len(data) <= min_train_days:
        raise EvaluationError("Insufficient rows or invalid quantile backtest parameters.")
    records: list[dict[str, Any]] = []
    for origin in range(min_train_days, len(data), step_days):
        train, test = data.iloc[:origin], data.iloc[origin:origin + 1]
        x_train, y_train = train[feature_columns], train[target].to_numpy(dtype=float)
        row: dict[str, Any] = {"timestamp": test.iloc[0]["observed_at"],
                               "actual": float(test.iloc[0][target]),
                               "train_rows": len(train), "origin_index": origin}
        for quantile in quantiles:
            estimator = build_quantile_model(quantile, seed)
            estimator.fit(x_train, y_train)
            row[f"q{quantile:g}"] = float(estimator.predict(test[feature_columns])[0])
        records.append(row)
    predictions = pd.DataFrame(records)
    y = predictions["actual"].to_numpy()
    scores = {f"pinball_q{q:g}": pinball_loss(y, predictions[f"q{q:g}"].to_numpy(), q)
              for q in quantiles}
    crossings = np.zeros(len(predictions), dtype=bool)
    matrix = predictions[[f"q{q:g}" for q in quantiles]].to_numpy()
    if len(quantiles) > 1:
        crossings = np.any(np.diff(matrix, axis=1) < 0, axis=1)
    scores["quantile_crossing_rate"] = float(np.mean(crossings))
    for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
        if lower in quantiles and upper in quantiles:
            lo = predictions[f"q{lower:g}"].to_numpy()
            hi = predictions[f"q{upper:g}"].to_numpy()
            valid_interval = lo <= hi
            label = int((upper - lower) * 100)
            scores[f"interval_valid_fraction_{label}"] = float(np.mean(valid_interval))
            scores[f"coverage_{label}"] = (
                float(np.mean((y[valid_interval] >= lo[valid_interval]) &
                              (y[valid_interval] <= hi[valid_interval])))
                if valid_interval.any() else float("nan"))
            scores[f"width_{label}"] = (
                float(np.mean(hi[valid_interval] - lo[valid_interval]))
                if valid_interval.any() else float("nan"))
    return {"predictions": predictions, "metrics": scores}
