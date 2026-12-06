"""Expanding-window walk-forward evaluation with label-availability control."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from hydropower_forecasting.metrics import normalized_errors, pinball_loss
from hydropower_forecasting.models.forecast import (
    build_point_model,
    build_quantile_model,
    persistence_forecast,
)


class EvaluationError(ValueError):
    """Evaluation protocol cannot be constructed safely."""


def _prepare_daily_frame(
    frame: pd.DataFrame, target: str, feature_columns: list[str]
) -> pd.DataFrame:
    """Validate required timestamps and a complete daily target timeline."""
    required = {"observed_at", "available_at", target, *feature_columns}
    missing = required - set(frame.columns)
    if missing:
        raise EvaluationError(f"Missing columns: {sorted(missing)}")
    data = frame.copy()
    for column in ("observed_at", "available_at"):
        try:
            aware = all(pd.Timestamp(value).tzinfo is not None for value in data[column].dropna())
        except (TypeError, ValueError):
            aware = False
        if not aware:
            raise EvaluationError(f"{column} must contain timezone-aware timestamps.")
    data["observed_at"] = pd.to_datetime(data["observed_at"], utc=True, errors="coerce")
    data["available_at"] = pd.to_datetime(data["available_at"], utc=True, errors="coerce")
    if data[["observed_at", "available_at"]].isna().any().any():
        raise EvaluationError("Invalid observed_at or available_at timestamp.")
    data = data.sort_values("observed_at").reset_index(drop=True)
    if data["observed_at"].duplicated().any():
        raise EvaluationError("Duplicate timestamps are invalid for one entity.")
    if not data["observed_at"].diff().dropna().eq(pd.Timedelta(1, unit="D")).all():
        raise EvaluationError("Input must be a complete daily series.")
    return data


def _origin_time(target_timestamp: pd.Timestamp, forecast_horizon_days: int) -> pd.Timestamp:
    """Origin immediately before target interval start, for a daily interval."""
    if forecast_horizon_days < 1:
        raise EvaluationError("forecast_horizon_days must be positive.")
    return (
        target_timestamp
        - pd.Timedelta(forecast_horizon_days - 1, unit="D")
        - pd.Timedelta(1, unit="ns")
    )


def walk_forward_evaluate(
    frame: pd.DataFrame,
    target: str,
    feature_columns: list[str],
    min_train_days: int = 365,
    step_days: int = 1,
    seed: int = 20261205,
    model_names: tuple[str, ...] = ("persistence", "seasonal_naive", "ridge", "extra_trees"),
    normalization_denominator: float | None = None,
    forecast_horizon_days: int = 1,
) -> dict[str, Any]:
    """Evaluate one entity with expanding folds and labels available at each origin.

    Both features and historical training labels must have been available by
    the test forecast origin. The test target is used only for OOS scoring.
    """
    if min_train_days < 2 or step_days < 1:
        raise EvaluationError("min_train_days must be >=2 and step_days must be positive.")
    unknown = set(model_names) - {"persistence", "seasonal_naive", "ridge", "extra_trees"}
    if unknown:
        raise EvaluationError(f"Unsupported models: {sorted(unknown)}")
    data = _prepare_daily_frame(frame, target, feature_columns)
    rows: list[dict[str, Any]] = []
    for origin in range(min_train_days, len(data), step_days):
        test = data.iloc[origin : origin + 1]
        if test.empty or test[[target, *feature_columns]].isna().any().any():
            continue
        origin_time = _origin_time(test.iloc[0]["observed_at"], forecast_horizon_days)
        train = data.iloc[:origin].dropna(subset=[target, *feature_columns])
        train = train.loc[train["available_at"] <= origin_time]
        if len(train) < min_train_days:
            continue
        x_train, y_train = train[feature_columns], train[target].to_numpy(dtype=float)
        x_test, y_test = test[feature_columns], test[target].to_numpy(dtype=float)
        for name in model_names:
            if name == "persistence":
                prediction = persistence_forecast(y_train)
            elif name == "seasonal_naive":
                seasonal_time = test.iloc[0]["observed_at"] - pd.Timedelta(7, unit="D")
                seasonal_value = train.loc[train["observed_at"] == seasonal_time, target]
                if seasonal_value.empty:
                    continue
                prediction = float(seasonal_value.iloc[-1])
            else:
                estimator = build_point_model(name, seed)
                estimator.fit(x_train, y_train)
                prediction = float(estimator.predict(x_test)[0])
            rows.append(
                {
                    "timestamp": test.iloc[0]["observed_at"],
                    "origin_time": origin_time,
                    "model": name,
                    "actual": float(y_test[0]),
                    "prediction": prediction,
                    "train_rows": len(train),
                    "origin_index": origin,
                }
            )
    predictions = pd.DataFrame(rows)
    metrics: dict[str, Any] = {}
    if not predictions.empty:
        for name, group in predictions.groupby("model"):
            metrics[name] = normalized_errors(
                group.actual.to_numpy(), group.prediction.to_numpy(), normalization_denominator
            )
    return {"predictions": predictions, "metrics": metrics}


def evaluate_quantiles(
    y_true: np.ndarray, predictions: dict[float, np.ndarray]
) -> dict[str, float]:
    """Compute pinball loss for each quantile over identical test timestamps."""
    return {
        f"pinball_q{q:g}": pinball_loss(y_true, pred, q) for q, pred in sorted(predictions.items())
    }


def walk_forward_quantile_evaluate(
    frame: pd.DataFrame,
    target: str,
    feature_columns: list[str],
    quantiles: tuple[float, ...] = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95),
    min_train_days: int = 365,
    step_days: int = 1,
    seed: int = 20261205,
    forecast_horizon_days: int = 1,
) -> dict[str, Any]:
    """Train quantile estimators at each origin with label-availability control.

    Quantile crossing is measured, not silently rearranged. Historical labels
    and all features must be available by the current forecast origin.
    """
    if not quantiles or any(not 0 < q < 1 for q in quantiles):
        raise EvaluationError("All quantiles must lie strictly between zero and one.")
    if tuple(sorted(set(quantiles))) != tuple(quantiles):
        raise EvaluationError("Quantiles must be unique and strictly increasing.")
    if min_train_days < 20 or step_days < 1:
        raise EvaluationError("min_train_days must be >=20 and step_days positive.")
    data = _prepare_daily_frame(frame, target, feature_columns)
    records: list[dict[str, Any]] = []
    for origin in range(min_train_days, len(data), step_days):
        test = data.iloc[origin : origin + 1]
        if test.empty or test[[target, *feature_columns]].isna().any().any():
            continue
        origin_time = _origin_time(test.iloc[0]["observed_at"], forecast_horizon_days)
        train = data.iloc[:origin].dropna(subset=[target, *feature_columns])
        train = train.loc[train["available_at"] <= origin_time]
        if len(train) < min_train_days:
            continue
        x_train, y_train = train[feature_columns], train[target].to_numpy(dtype=float)
        row: dict[str, Any] = {
            "timestamp": test.iloc[0]["observed_at"],
            "origin_time": origin_time,
            "actual": float(test.iloc[0][target]),
            "train_rows": len(train),
            "origin_index": origin,
        }
        for quantile in quantiles:
            estimator = build_quantile_model(quantile, seed)
            estimator.fit(x_train, y_train)
            row[f"q{quantile:g}"] = float(estimator.predict(test[feature_columns])[0])
        records.append(row)
    predictions = pd.DataFrame(records)
    if predictions.empty:
        return {"predictions": predictions, "metrics": {}}
    y = predictions["actual"].to_numpy()
    scores = {
        f"pinball_q{q:g}": pinball_loss(y, predictions[f"q{q:g}"].to_numpy(), q) for q in quantiles
    }
    denominator = float(np.mean(np.abs(y)))
    scores["wql"] = 2.0 * sum(scores.values()) / denominator if denominator > 0 else float("nan")
    matrix = predictions[[f"q{q:g}" for q in quantiles]].to_numpy()
    crossings = (
        np.any(np.diff(matrix, axis=1) < 0, axis=1)
        if len(quantiles) > 1
        else np.zeros(len(matrix), dtype=bool)
    )
    scores["quantile_crossing_rate"] = float(np.mean(crossings))
    for lower, upper in ((0.05, 0.95), (0.10, 0.90), (0.25, 0.75)):
        if lower in quantiles and upper in quantiles:
            lo, hi = predictions[f"q{lower:g}"].to_numpy(), predictions[f"q{upper:g}"].to_numpy()
            valid = lo <= hi
            label = int((upper - lower) * 100)
            scores[f"interval_valid_fraction_{label}"] = float(np.mean(valid))
            scores[f"coverage_{label}"] = (
                float(np.mean((y[valid] >= lo[valid]) & (y[valid] <= hi[valid])))
                if valid.any()
                else float("nan")
            )
            scores[f"width_{label}"] = (
                float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
            )
    return {"predictions": predictions, "metrics": scores}
