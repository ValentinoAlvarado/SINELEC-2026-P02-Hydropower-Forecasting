"""Point and probabilistic forecast metrics with explicit normalization."""
from __future__ import annotations
import numpy as np

def mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Mean absolute error."""
    return float(np.mean(np.abs(np.asarray(y_true) - np.asarray(y_pred))))

def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Root mean squared error."""
    return float(np.sqrt(np.mean((np.asarray(y_true) - np.asarray(y_pred)) ** 2)))

def normalized_errors(y_true: np.ndarray, y_pred: np.ndarray,
                      normalization_denominator: float | None = None) -> dict[str, float | None]:
    """Return point errors normalized by an explicit unit-compatible denominator.

    For daily energy in MWh/day, a verified effective capacity in MW is not
    dimensionally compatible by itself; use the documented daily-energy
    denominator (e.g. capacity_MW multiplied by 24 h/day, when justified).
    """
    absolute, squared = mae(y_true, y_pred), rmse(y_true, y_pred)
    valid = (normalization_denominator is not None and
             np.isfinite(normalization_denominator) and normalization_denominator > 0)
    return {"mae": absolute, "rmse": squared,
            "nmae": absolute / normalization_denominator if valid else None,
            "nrmse": squared / normalization_denominator if valid else None,
            "normalization_denominator": float(normalization_denominator) if valid else None}

def pinball_loss(y_true: np.ndarray, quantile_prediction: np.ndarray,
                 quantile: float) -> float:
    """Mean quantile (pinball) loss."""
    if not 0 < quantile < 1:
        raise ValueError("quantile must lie strictly between 0 and 1")
    residual = np.asarray(y_true) - np.asarray(quantile_prediction)
    return float(np.mean(np.maximum(quantile * residual, (quantile - 1) * residual)))

def interval_metrics(y_true: np.ndarray, lower: np.ndarray,
                     upper: np.ndarray) -> dict[str, float]:
    """Empirical interval coverage and mean width."""
    y, lo, hi = map(np.asarray, (y_true, lower, upper))
    if np.any(lo > hi):
        raise ValueError("Lower interval bound exceeds upper bound.")
    return {"coverage": float(np.mean((y >= lo) & (y <= hi))),
            "mean_width": float(np.mean(hi - lo))}
