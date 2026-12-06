"""Forecast estimators."""
from .forecast import build_point_model, build_quantile_model, persistence_forecast, seasonal_naive_forecast
__all__ = ["build_point_model", "build_quantile_model", "persistence_forecast", "seasonal_naive_forecast"]

# Optional AutoGluon integration; importing this module does not require AutoGluon.
from .autogluon_trainer import (
    AutoGluonIntegrationError,
    load_autogluon_config,
    run_autogluon_experiment,
    train_quantile_predictor,
    validate_training_frame,
    walk_forward_autogluon_evaluate,
)
__all__ += [
    "AutoGluonIntegrationError", "load_autogluon_config",
    "run_autogluon_experiment", "train_quantile_predictor",
    "validate_training_frame", "walk_forward_autogluon_evaluate",
]
