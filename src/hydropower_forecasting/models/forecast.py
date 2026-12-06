"""Classical baseline, point and quantile estimators."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def build_point_model(name: str, seed: int = 20261205) -> Any:
    """Build a supported point estimator with train-only preprocessing."""
    if name == "ridge":
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=1.0))
    if name == "extra_trees":
        return make_pipeline(
            SimpleImputer(strategy="median"),
            ExtraTreesRegressor(n_estimators=300, min_samples_leaf=2, random_state=seed, n_jobs=-1),
        )
    raise ValueError(f"Unknown point model: {name}")


def build_quantile_model(quantile: float, seed: int = 20261205) -> Any:
    """Build a histogram gradient boosting quantile estimator."""
    if not 0 < quantile < 1:
        raise ValueError("quantile must lie strictly between 0 and 1")
    return make_pipeline(
        SimpleImputer(strategy="median"),
        HistGradientBoostingRegressor(
            loss="quantile",
            quantile=quantile,
            max_iter=200,
            l2_regularization=1.0,
            random_state=seed,
        ),
    )


def persistence_forecast(history: np.ndarray) -> float:
    """Last-observation baseline."""
    values = np.asarray(history, dtype=float)
    if values.size == 0:
        raise ValueError("Persistence requires at least one historical value.")
    return float(values[-1])


def seasonal_naive_forecast(history: np.ndarray, season_length: int = 7) -> float:
    """Seasonal-naive baseline using the last matching seasonal lag."""
    values = np.asarray(history, dtype=float)
    if season_length < 1 or values.size < season_length:
        raise ValueError("Insufficient history for seasonal-naive baseline.")
    return float(values[-season_length])
