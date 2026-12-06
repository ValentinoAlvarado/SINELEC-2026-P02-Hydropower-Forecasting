"""Leakage-aware AutoGluon-TimeSeries experiment with explicit past/known covariates."""
from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

ID_COLUMN = "entity_id"
TIME_COLUMN = "interval_end"
TARGET = "active_power_mw_15min"
TIMESTAMP_COLUMNS = (
    "interval_start",
    "interval_end",
    "forecast_origin",
    "target_available_at",
)
REQUIRED_GATES = (
    "target_unit_confirmed",
    "point_crosswalk_approved",
    "measurement_boundary_verified",
    "source_availability_audited",
    "hydrological_station_crosswalk_approved",
    "training_authorized",
)


class TimeSeriesExperimentError(ValueError):
    """Scientific or data contract violation."""


def load_config(path: str | Path) -> dict[str, Any]:
    """Load an experiment YAML mapping."""
    config_path = Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"Experiment config not found: {config_path}")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise TimeSeriesExperimentError("Experiment config must be a YAML mapping.")
    return config


def _require_aware_timestamps(frame: pd.DataFrame, columns: list[str]) -> None:
    for column in columns:
        if column not in frame:
            raise TimeSeriesExperimentError(f"Missing temporal contract column: {column}")
        values = frame[column].dropna()
        try:
            aware = all(pd.Timestamp(value).tzinfo is not None for value in values)
        except (TypeError, ValueError):
            aware = False
        if not aware or values.empty:
            raise TimeSeriesExperimentError(
                f"{column} must contain non-null timezone-aware timestamps with explicit offsets."
            )


def _calendar_features(
    frame: pd.DataFrame,
    timestamp_column: str,
    timezone: str,
) -> pd.DataFrame:
    """Add deterministic calendar values that are available throughout the horizon."""
    result = frame.copy()
    timestamps = pd.to_datetime(result[timestamp_column], utc=True, errors="raise")
    local = timestamps.dt.tz_convert(timezone)

    minute_of_day = (
        local.dt.hour * 60.0 + local.dt.minute + local.dt.second / 60.0
    )
    minute_fraction = minute_of_day / 1440.0
    day_of_week = local.dt.dayofweek.astype(float)
    day_of_year = (local.dt.dayofyear - 1).astype(float)

    result["calendar__minute_of_day_sin"] = np.sin(2.0 * math.pi * minute_fraction)
    result["calendar__minute_of_day_cos"] = np.cos(2.0 * math.pi * minute_fraction)
    result["calendar__day_of_week_sin"] = np.sin(2.0 * math.pi * day_of_week / 7.0)
    result["calendar__day_of_week_cos"] = np.cos(2.0 * math.pi * day_of_week / 7.0)
    result["calendar__day_of_year_sin"] = np.sin(2.0 * math.pi * day_of_year / 365.2425)
    result["calendar__day_of_year_cos"] = np.cos(2.0 * math.pi * day_of_year / 365.2425)
    result["calendar__is_weekend"] = local.dt.dayofweek.isin([5, 6]).astype(float)
    return result


def validate_experiment_frame(
    frame: pd.DataFrame,
    config: dict[str, Any],
) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Validate one target and explicit covariate roles before AutoGluon sees data.

    Every selected past covariate must have event_time and available_at metadata.
    Known covariates are generated deterministically here; source forecasts are not
    admitted unless a future-vintage loader is implemented and configured.
    """
    gates = config.get("scientific_gates", {})
    failed_gates = [name for name in REQUIRED_GATES if gates.get(name) is not True]
    if failed_gates:
        raise TimeSeriesExperimentError(
            "Scientific authorization is HOLD; unmet gates: " + ", ".join(failed_gates)
        )

    target_config = config.get("target", {})
    target = str(target_config.get("variable", TARGET))
    if target != TARGET or target_config.get("unit") != "MW":
        raise TimeSeriesExperimentError(
            "This trainer is restricted to active_power_mw_15min (MW). "
            "Daily generation_energy_mwh requires a separate predictor and dataset."
        )
    if config.get("project", {}).get("target_frequency") != "15min":
        raise TimeSeriesExperimentError("This trainer accepts only a 15-minute target.")

    model_config = config.get("model", {})
    horizon = int(model_config.get("prediction_length_steps", 0))
    if horizon < 1:
        raise TimeSeriesExperimentError("prediction_length_steps must be positive.")
    if model_config.get("model") != "Chronos2":
        raise TimeSeriesExperimentError(
            "Chronos2 is required for this configuration because it supports both "
            "past-only and known-future covariates."
        )

    covariates = config.get("covariates", {})
    past_features = list(covariates.get("past", {}).get("selected", []))
    known_features = list(covariates.get("known", {}).get("deterministic", []))
    external_known = list(covariates.get("known", {}).get("external_selected", []))
    if not past_features:
        raise TimeSeriesExperimentError("At least one selected past covariate is required.")
    if not known_features:
        raise TimeSeriesExperimentError("Deterministic known covariates must be configured.")
    if external_known:
        raise TimeSeriesExperimentError(
            "External known-future covariates are not enabled until a vintage-aware "
            "forecast/schedule loader is configured. Do not pass future observations."
        )

    required = {
        ID_COLUMN,
        TIME_COLUMN,
        TARGET,
        "interval_start",
        "forecast_origin",
        "target_available_at",
        *past_features,
    }
    missing = required - set(frame.columns)
    if missing:
        raise TimeSeriesExperimentError(
            f"Training table is missing required target/covariate columns: {sorted(missing)}"
        )

    data = frame.copy()
    data[ID_COLUMN] = data[ID_COLUMN].astype("string")
    if data[ID_COLUMN].isna().any() or data[ID_COLUMN].str.strip().eq("").any():
        raise TimeSeriesExperimentError("entity_id contains null or empty values.")

    temporal_columns = [
        "interval_start",
        TIME_COLUMN,
        "forecast_origin",
        "target_available_at",
    ]
    _require_aware_timestamps(data, temporal_columns)
    data[temporal_columns] = data[temporal_columns].apply(
        lambda column: pd.to_datetime(column, utc=True, errors="coerce")
    )
    if data[temporal_columns].isna().any().any():
        raise TimeSeriesExperimentError("Invalid timestamps in target temporal contract.")

    interval_minutes = int(target_config.get("interval_minutes", 15))
    expected_start = data[TIME_COLUMN] - pd.Timedelta(minutes=interval_minutes)
    if not data["interval_start"].eq(expected_start).all():
        raise TimeSeriesExperimentError(
            "interval_start must equal interval_end minus the configured interval length."
        )
    if not data["forecast_origin"].eq(data["interval_start"]).all():
        raise TimeSeriesExperimentError(
            "Per-row forecast_origin must be the start of the corresponding target interval."
        )

    data[TARGET] = pd.to_numeric(data[TARGET], errors="coerce")
    if data[TARGET].isna().any() or not np.isfinite(data[TARGET].to_numpy(dtype=float)).all():
        raise TimeSeriesExperimentError("Target contains null or non-finite values.")

    data = data.sort_values([ID_COLUMN, TIME_COLUMN]).reset_index(drop=True)
    if data.duplicated([ID_COLUMN, TIME_COLUMN]).any():
        raise TimeSeriesExperimentError("Duplicate entity_id/interval_end observations.")

    for entity, group in data.groupby(ID_COLUMN, sort=False):
        differences = group[TIME_COLUMN].diff().dropna()
        if not differences.eq(pd.Timedelta(minutes=interval_minutes)).all():
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} is not a complete regular {interval_minutes}-minute series."
            )
        if len(group) < 3 * horizon:
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has {len(group)} rows; at least {3*horizon} are required."
            )

    # Prevent accidental predictor leakage from raw time/availability fields.
    # Each selected feature's source must carry event_time and available_at.
    source_prefixes = sorted({feature.split("__", 1)[0] for feature in past_features})
    for source_id in source_prefixes:
        event_column = f"{source_id}__event_time"
        available_column = f"{source_id}__available_at"
        _require_aware_timestamps(data, [event_column, available_column])
        event_time = pd.to_datetime(data[event_column], utc=True, errors="coerce")
        available_at = pd.to_datetime(data[available_column], utc=True, errors="coerce")
        source_values_present = data[[c for c in past_features if c.startswith(source_id + "__")]].notna().any(axis=1)
        if event_time.loc[source_values_present].isna().any() or available_at.loc[source_values_present].isna().any():
            raise TimeSeriesExperimentError(
                f"{source_id}: covariate values have no event_time/available_at provenance."
            )
        if (available_at.loc[source_values_present] > data.loc[source_values_present, "forecast_origin"]).any():
            raise TimeSeriesExperimentError(
                f"{source_id}: a selected past covariate was published after its row forecast_origin."
            )
        if (event_time.loc[source_values_present] > data.loc[source_values_present, "forecast_origin"]).any():
            raise TimeSeriesExperimentError(
                f"{source_id}: a selected past covariate has event_time after its row forecast_origin."
            )

    # All selected past covariates are numeric in this first approved model contract.
    # Categorical outage/regime states must be explicitly encoded, not string-cast.
    for column in past_features:
        numeric = pd.to_numeric(data[column], errors="coerce")
        if numeric.isna().any() or not np.isfinite(numeric.to_numpy(dtype=float)).all():
            raise TimeSeriesExperimentError(
                f"Past covariate {column!r} must be complete, numeric and finite. "
                "Encode categorical operational states explicitly before selection."
            )
        data[column] = numeric.astype(float)

    data = _calendar_features(
        data,
        TIME_COLUMN,
        str(config["project"].get("timezone", "America/Lima")),
    )
    missing_known = set(known_features) - set(data.columns)
    if missing_known:
        raise TimeSeriesExperimentError(
            f"Calendar generator did not create configured known features: {sorted(missing_known)}"
        )
    for column in known_features:
        data[column] = pd.to_numeric(data[column], errors="raise").astype(float)

    return data, past_features, known_features


def _to_ag_timestamp(values: pd.Series) -> pd.Series:
    """Convert validated timestamps to UTC-naive values for AutoGluon internals."""
    return pd.to_datetime(values, utc=True, errors="raise").dt.tz_localize(None)


def _pinball(actual: np.ndarray, predicted: np.ndarray, quantile: float) -> float:
    error = actual - predicted
    return float(np.mean(np.maximum(quantile * error, (quantile - 1.0) * error)))


def _interval_metrics(
    actual: np.ndarray,
    predictions: pd.DataFrame,
    quantiles: list[float],
) -> dict[str, float]:
    metrics: dict[str, float] = {}
    for quantile in quantiles:
        column = f"{quantile:g}"
        if column not in predictions:
            raise TimeSeriesExperimentError(f"AutoGluon output is missing quantile {column}.")
        metrics[f"pinball_q{quantile:g}"] = _pinball(
            actual, predictions[column].to_numpy(dtype=float), quantile
        )

    if "0.5" not in predictions:
        raise TimeSeriesExperimentError("AutoGluon output is missing median quantile 0.5.")
    median = predictions["0.5"].to_numpy(dtype=float)
    error = actual - median
    metrics["mae_median_mw"] = float(np.mean(np.abs(error)))
    metrics["rmse_median_mw"] = float(np.sqrt(np.mean(np.square(error))))

    denominator = float(np.mean(np.abs(actual)))
    metrics["wql"] = (
        2.0 * sum(value for key, value in metrics.items() if key.startswith("pinball_")) / denominator
        if denominator > 0
        else float("nan")
    )

    matrix = predictions[[f"{q:g}" for q in quantiles]].to_numpy(dtype=float)
    crossings = np.any(np.diff(matrix, axis=1) < 0, axis=1) if len(quantiles) > 1 else np.zeros(len(actual), dtype=bool)
    metrics["quantile_crossing_rate"] = float(np.mean(crossings))

    for lower, upper, label in ((0.25, 0.75, 50), (0.10, 0.90, 80), (0.05, 0.95, 90)):
        if lower not in quantiles or upper not in quantiles:
            continue
        lo = predictions[f"{lower:g}"].to_numpy(dtype=float)
        hi = predictions[f"{upper:g}"].to_numpy(dtype=float)
        valid = lo <= hi
        metrics[f"interval_valid_fraction_{label}"] = float(np.mean(valid))
        metrics[f"coverage_{label}"] = (
            float(np.mean((actual[valid] >= lo[valid]) & (actual[valid] <= hi[valid])))
            if valid.any()
            else float("nan")
        )
        metrics[f"interval_width_{label}_mw"] = (
            float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
        )
    return metrics


def run_experiment(config_path: str | Path) -> dict[str, Any]:
    """Fit Chronos-2 and evaluate one fixed, chronological 24-hour holdout."""
    started = time.monotonic()
    config_path = Path(config_path).resolve()
    config = load_config(config_path)
    gates = config.get("scientific_gates", {})
    failed_gates = [name for name in REQUIRED_GATES if gates.get(name) is not True]
    if failed_gates:
        return {
            "status": "HOLD",
            "reason": "scientific_authorization_unresolved",
            "unmet_gates": failed_gates,
            "target": config.get("target", {}).get("variable"),
            "metrics": None,
        }

    project_root = config_path.parent.parent
    dataset_path = (project_root / config["data"]["training_table"]).resolve()
    if not dataset_path.is_file():
        raise TimeSeriesExperimentError(f"Training table not found: {dataset_path}")

    raw = pd.read_csv(dataset_path)
    data, past_features, known_features = validate_experiment_frame(raw, config)
    horizon = int(config["model"]["prediction_length_steps"])
    quantiles = [float(q) for q in config["model"]["quantiles"]]
    if tuple(sorted(set(quantiles))) != tuple(quantiles) or any(not 0 < q < 1 for q in quantiles):
        raise TimeSeriesExperimentError("Quantiles must be unique, increasing and in (0, 1).")

    # One common forecast origin across all entities. Test labels are reserved
    # exclusively for scoring; no test-row past covariates are sent to predict().
    test = (
        data.groupby(ID_COLUMN, sort=False)
        .tail(horizon)
        .sort_values([ID_COLUMN, TIME_COLUMN])
        .reset_index(drop=True)
    )
    test_start = test["interval_start"].min()
    test_origins = test.groupby(ID_COLUMN)["interval_start"].min()
    if test_origins.nunique() != 1 or test_origins.iloc[0] != test_start:
        raise TimeSeriesExperimentError("All entities must share one holdout forecast origin.")
    test_timestamps = test.groupby(ID_COLUMN)[TIME_COLUMN].apply(lambda values: tuple(values))
    if test_timestamps.nunique() != 1:
        raise TimeSeriesExperimentError("All entities must have the same complete holdout timestamps.")

    train = data.loc[data[TIME_COLUMN] <= test_start].copy()
    # The label is usable for training only if its actual publication time is no
    # later than the single forecast origin. No fill-forward or assumed latency.
    train = train.loc[train["target_available_at"] <= test_start].copy()
    for entity, group in train.groupby(ID_COLUMN, sort=False):
        if group[TIME_COLUMN].max() != test_start:
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has no target label available at the forecast origin; "
                "cannot create a contiguous 96-step forecast without changing the origin."
            )
        if not group[TIME_COLUMN].diff().dropna().eq(pd.Timedelta(minutes=15)).all():
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has a gap after target-availability filtering."
            )
    if train.groupby(ID_COLUMN).size().min() < 2 * horizon:
        raise TimeSeriesExperimentError(
            "After target-availability filtering, at least two forecast horizons of history are required per entity."
        )

    try:
        import torch
        from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    except (ImportError, OSError) as exc:
        raise TimeSeriesExperimentError(
            "AutoGluon-TimeSeries 1.6.3 is missing. Install the autogluon-timeseries extra."
        ) from exc

    if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
        raise TimeSeriesExperimentError("CUDA-only Chronos2 experiment blocked: no CUDA GPU is visible.")

    train_model = train[[ID_COLUMN, TIME_COLUMN, TARGET, *past_features, *known_features]].copy()
    train_model[TIME_COLUMN] = _to_ag_timestamp(train_model[TIME_COLUMN])
    train_ts = TimeSeriesDataFrame.from_data_frame(
        train_model,
        id_column=ID_COLUMN,
        timestamp_column=TIME_COLUMN,
    )

    output_root = (project_root / config.get("output_dir", "outputs/autogluon_timeseries_15min")).resolve()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output = output_root / run_id
    model_path = output / "predictor"
    output.mkdir(parents=True, exist_ok=False)

    hyperparameters = config["model"].get("hyperparameters", {})
    if set(hyperparameters) != {"Chronos2"}:
        raise TimeSeriesExperimentError("Exactly the configured Chronos2 model must be selected.")
    if hyperparameters["Chronos2"].get("device") != "cuda":
        raise TimeSeriesExperimentError("Chronos2 must be explicitly configured with device=cuda.")

    predictor = TimeSeriesPredictor(
        target=TARGET,
        prediction_length=horizon,
        freq="15min",
        path=str(model_path),
        eval_metric="WQL",
        quantile_levels=quantiles,
        known_covariates_names=known_features,
        verbosity=2,
    )

    torch.cuda.synchronize()
    allocated_before = int(torch.cuda.memory_allocated())
    torch.cuda.reset_peak_memory_stats()
    predictor.fit(
        train_data=train_ts,
        presets=config["model"].get("presets", "medium_quality"),
        time_limit=int(config["model"].get("time_limit_seconds", 1800)),
        hyperparameters=hyperparameters,
        enable_ensemble=False,
        random_seed=int(config.get("seed", 20261205)),
    )
    fitted_models = list(predictor.model_names())
    if not predictor.is_fit or not any("Chronos2" in name for name in fitted_models):
        raise TimeSeriesExperimentError(
            f"AutoGluon did not fit Chronos2; fitted models={fitted_models!r}."
        )

    # AutoGluon requires future values for every configured known covariate and
    # all prediction timestamps. Past covariates are deliberately absent here.
    future_template = predictor.make_future_data_frame(train_ts)
    future_frame = future_template.reset_index() if isinstance(future_template.index, pd.MultiIndex) else future_template.copy()
    if not {"item_id", "timestamp"}.issubset(future_frame.columns):
        raise TimeSeriesExperimentError("AutoGluon future template lacks item_id/timestamp.")
    future_frame = _calendar_features(
        future_frame,
        "timestamp",
        str(config["project"].get("timezone", "America/Lima")),
    )
    missing_future = set(known_features) - set(future_frame.columns)
    if missing_future:
        raise TimeSeriesExperimentError(
            f"Future known-covariate frame is incomplete: {sorted(missing_future)}"
        )

    expected_test = test[[ID_COLUMN, TIME_COLUMN]].rename(
        columns={ID_COLUMN: "item_id", TIME_COLUMN: "timestamp"}
    ).copy()
    expected_test["timestamp"] = _to_ag_timestamp(expected_test["timestamp"])
    expected_keys = set(map(tuple, expected_test[["item_id", "timestamp"]].to_numpy()))
    actual_keys = set(map(tuple, future_frame[["item_id", "timestamp"]].to_numpy()))
    if expected_keys != actual_keys:
        raise TimeSeriesExperimentError(
            "AutoGluon future timestamps do not exactly match the reserved test horizon."
        )

    known_ts = TimeSeriesDataFrame.from_data_frame(
        future_frame[["item_id", "timestamp", *known_features]],
        id_column="item_id",
        timestamp_column="timestamp",
    )
    forecasts = predictor.predict(train_ts, known_covariates=known_ts).reset_index()
    forecasts = forecasts.rename(columns={"item_id": ID_COLUMN, "timestamp": TIME_COLUMN})

    actual = test[[ID_COLUMN, TIME_COLUMN, TARGET]].copy()
    actual[TIME_COLUMN] = _to_ag_timestamp(actual[TIME_COLUMN])
    predictions = actual.merge(
        forecasts,
        on=[ID_COLUMN, TIME_COLUMN],
        how="inner",
        validate="one_to_one",
    )
    if len(predictions) != len(actual):
        raise TimeSeriesExperimentError("Forecast rows do not align one-to-one with holdout targets.")

    actual_values = predictions[TARGET].to_numpy(dtype=float)
    quantile_frame = predictions[[f"{q:g}" for q in quantiles]].copy()
    if not np.isfinite(quantile_frame.to_numpy(dtype=float)).all():
        raise TimeSeriesExperimentError("Chronos2 returned non-finite quantile predictions.")
    metrics = _interval_metrics(actual_values, quantile_frame, quantiles)

    torch.cuda.synchronize()
    peak_allocated = int(torch.cuda.max_memory_allocated())
    allocated_after = int(torch.cuda.memory_allocated())
    if max(peak_allocated, allocated_after) <= allocated_before:
        raise TimeSeriesExperimentError("Chronos2 CUDA allocation could not be evidenced.")

    predictions_path = output / "holdout_forecasts.csv"
    predictions.to_csv(predictions_path, index=False)
    manifest = {
        "status": "COMPLETED",
        "experiment_id": config["project"].get("experiment_id"),
        "target_profile": config["project"].get("target_profile"),
        "target": TARGET,
        "target_unit": "MW",
        "target_semantics": config["target"].get("interpretation"),
        "frequency": "15min",
        "prediction_length_steps": horizon,
        "horizon_hours": horizon * 0.25,
        "forecast_origin": test_start.isoformat(),
        "holdout_start": str(predictions[TIME_COLUMN].min()),
        "holdout_end": str(predictions[TIME_COLUMN].max()),
        "entities": sorted(data[ID_COLUMN].astype(str).unique().tolist()),
        "training_rows": int(len(train)),
        "holdout_rows": int(len(test)),
        "past_covariates": past_features,
        "known_covariates": known_features,
        "future_observation_covariates_used": False,
        "models": fitted_models,
        "quantiles": quantiles,
        "metrics": metrics,
        "data_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "cuda": {
            "verified": True,
            "device": torch.cuda.get_device_name(0),
            "torch_version": torch.__version__,
            "cuda_version": torch.version.cuda,
            "allocated_before_bytes": allocated_before,
            "allocated_after_bytes": allocated_after,
            "peak_allocated_bytes": peak_allocated,
        },
        "elapsed_seconds": time.monotonic() - started,
        "scientific_gates": gates,
        "artifacts": ["predictor/", "holdout_forecasts.csv"],
        "limitations": [
            "This is an exploratory 15-minute MW target, not daily MWh generation.",
            "The target unit, measurement boundary and point crosswalk must be approved before use.",
            "The model receives only the selected past covariates and explicit known covariates.",
            "Calendar covariates are deterministic; future operational/weather covariates remain disabled until vintage-audited.",
        ],
    }
    (output / "run_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return manifest
