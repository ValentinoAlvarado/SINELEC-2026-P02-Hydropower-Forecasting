"""Leakage-aware Chronos-2 forecasting for one explicit target profile per run."""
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
AG_ID_COLUMN = "item_id"
AG_TIME_COLUMN = "timestamp"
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


def _frequency_delta(frequency: str) -> pd.Timedelta:
    """Return a fixed interval duration supported by the canonical panel contract."""
    try:
        offset = pd.tseries.frequencies.to_offset(frequency)
        nanos = offset.nanos
    except (ValueError, TypeError) as exc:
        raise TimeSeriesExperimentError(
            f"Frequency {frequency!r} must be a fixed-duration pandas frequency."
        ) from exc
    if nanos <= 0:
        raise TimeSeriesExperimentError("Target frequency must be positive.")
    return pd.Timedelta(nanos, unit="ns")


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
    """Create deterministic calendar values known for every timestamp in a horizon."""
    result = frame.copy()
    timestamps = pd.to_datetime(result[timestamp_column], utc=True, errors="raise")
    local = timestamps.dt.tz_convert(timezone)
    minute_fraction = (
        local.dt.hour * 60.0 + local.dt.minute + local.dt.second / 60.0
    ) / 1440.0
    day_of_week = local.dt.dayofweek.astype(float)
    day_of_year = (local.dt.dayofyear - 1).astype(float)
    month_fraction = (local.dt.month.astype(float) - 1.0) / 12.0

    result["calendar__minute_of_day_sin"] = np.sin(2.0 * math.pi * minute_fraction)
    result["calendar__minute_of_day_cos"] = np.cos(2.0 * math.pi * minute_fraction)
    result["calendar__day_of_week_sin"] = np.sin(2.0 * math.pi * day_of_week / 7.0)
    result["calendar__day_of_week_cos"] = np.cos(2.0 * math.pi * day_of_week / 7.0)
    result["calendar__day_of_year_sin"] = np.sin(2.0 * math.pi * day_of_year / 365.2425)
    result["calendar__day_of_year_cos"] = np.cos(2.0 * math.pi * day_of_year / 365.2425)
    result["calendar__month_sin"] = np.sin(2.0 * math.pi * month_fraction)
    result["calendar__month_cos"] = np.cos(2.0 * math.pi * month_fraction)
    result["calendar__is_weekend"] = local.dt.dayofweek.isin([5, 6]).astype(float)
    return result


def validate_experiment_frame(
    frame: pd.DataFrame,
    config: dict[str, Any],
) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Validate one target plus explicit past/known roles before AutoGluon sees data.

    A predictor has one target column. All selected past covariates must carry
    event_time and available_at metadata and satisfy both cutoffs. Known features
    must be deterministic or supplied by a separately vintage-audited future table.
    """
    gates = config.get("scientific_gates", {})
    failed_gates = [name for name in REQUIRED_GATES if gates.get(name) is not True]
    if failed_gates:
        raise TimeSeriesExperimentError(
            "Scientific authorization is HOLD; unmet gates: " + ", ".join(failed_gates)
        )

    target_config = config.get("target", {})
    target = str(target_config.get("variable", "")).strip()
    unit = str(target_config.get("unit", "")).strip()
    if not target or not unit:
        raise TimeSeriesExperimentError("target.variable and target.unit are mandatory.")

    frequency = str(config.get("project", {}).get("target_frequency", "")).strip()
    interval = _frequency_delta(frequency)
    timestamp_column = str(target_config.get("timestamp_column", "")).strip()
    interval_start_column = str(target_config.get("interval_start_column", "interval_start"))
    interval_end_column = str(target_config.get("interval_end_column", "interval_end"))
    forecast_origin_column = str(target_config.get("forecast_origin_column", "forecast_origin"))
    target_available_column = str(
        target_config.get("target_available_at_column", "target_available_at")
    )
    timestamp_semantics = str(target_config.get("timestamp_semantics", "")).strip()
    expected_timestamp_column = {
        "interval_start": interval_start_column,
        "interval_end": interval_end_column,
    }.get(timestamp_semantics)
    if expected_timestamp_column != timestamp_column:
        raise TimeSeriesExperimentError(
            "target.timestamp_column must match timestamp_semantics "
            "('interval_start' or 'interval_end')."
        )

    model_config = config.get("model", {})
    if model_config.get("engine") != "AutoGluon-TimeSeries":
        raise TimeSeriesExperimentError("This runner supports AutoGluon-TimeSeries only.")
    if model_config.get("model") != "Chronos2":
        raise TimeSeriesExperimentError(
            "Chronos2 is required because this experiment uses past-only and known-future covariates."
        )
    if str(model_config.get("frequency", "")) != frequency:
        raise TimeSeriesExperimentError("model.frequency must equal project.target_frequency.")
    horizon = int(model_config.get("prediction_length_steps", 0))
    if horizon < 1:
        raise TimeSeriesExperimentError("prediction_length_steps must be positive.")

    covariates = config.get("covariates", {})
    past_features = list(covariates.get("past", {}).get("selected", []))
    known_features = list(covariates.get("known", {}).get("deterministic", []))
    external_known = list(covariates.get("known", {}).get("external_selected", []))
    if not past_features:
        raise TimeSeriesExperimentError("At least one selected past covariate is required.")
    if not known_features:
        raise TimeSeriesExperimentError("At least one deterministic known covariate is required.")
    if external_known:
        raise TimeSeriesExperimentError(
            "External known-future covariates are disabled until a vintage-aware loader "
            "proves issue_time/available_at <= forecast_origin and valid_time alignment."
        )

    required = {
        ID_COLUMN,
        timestamp_column,
        interval_start_column,
        interval_end_column,
        forecast_origin_column,
        target_available_column,
        target,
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

    time_columns = list(dict.fromkeys([
        timestamp_column,
        interval_start_column,
        interval_end_column,
        forecast_origin_column,
        target_available_column,
    ]))
    _require_aware_timestamps(data, time_columns)
    for column in time_columns:
        data[column] = pd.to_datetime(data[column], utc=True, errors="coerce")
    if data[time_columns].isna().any().any():
        raise TimeSeriesExperimentError("Invalid timestamp in target temporal contract.")

    if not data[interval_end_column].sub(data[interval_start_column]).eq(interval).all():
        raise TimeSeriesExperimentError(
            "interval_end - interval_start must equal the configured target frequency."
        )
    if not data[timestamp_column].eq(data[expected_timestamp_column]).all():
        raise TimeSeriesExperimentError(
            "The configured target timestamp column is not aligned with its interval semantics."
        )
    expected_origin = data[interval_start_column] - pd.Timedelta(1, unit="ns")
    if not data[forecast_origin_column].eq(expected_origin).all():
        raise TimeSeriesExperimentError(
            "forecast_origin must be strictly before interval_start; the canonical rule is interval_start - 1 ns."
        )
    if (data[target_available_column] < data[interval_end_column]).any():
        raise TimeSeriesExperimentError(
            "target_available_at cannot precede the end of its target interval."
        )

    data[target] = pd.to_numeric(data[target], errors="coerce")
    if data[target].isna().any() or not np.isfinite(data[target].to_numpy(dtype=float)).all():
        raise TimeSeriesExperimentError("Target contains null or non-finite values.")

    data = data.sort_values([ID_COLUMN, timestamp_column]).reset_index(drop=True)
    if data.duplicated([ID_COLUMN, timestamp_column]).any():
        raise TimeSeriesExperimentError(
            f"Duplicate entity_id/{timestamp_column} observations."
        )

    for entity, group in data.groupby(ID_COLUMN, sort=False):
        differences = group[timestamp_column].diff().dropna()
        if not differences.eq(interval).all():
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} is not a complete regular {frequency} series."
            )
        if len(group) < 3 * horizon:
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has {len(group)} rows; at least {3*horizon} are required."
            )

    source_prefixes = sorted({feature.split("__", 1)[0] for feature in past_features})
    for source_id in source_prefixes:
        event_column = f"{source_id}__event_time"
        available_column = f"{source_id}__available_at"
        _require_aware_timestamps(data, [event_column, available_column])
        event_time = pd.to_datetime(data[event_column], utc=True, errors="coerce")
        available_at = pd.to_datetime(data[available_column], utc=True, errors="coerce")
        source_features = [c for c in past_features if c.startswith(source_id + "__")]
        source_values_present = data[source_features].notna().any(axis=1)
        if event_time.loc[source_values_present].isna().any() or available_at.loc[
            source_values_present
        ].isna().any():
            raise TimeSeriesExperimentError(
                f"{source_id}: a selected past value has no event_time/available_at provenance."
            )
        if (
            available_at.loc[source_values_present]
            > data.loc[source_values_present, forecast_origin_column]
        ).any():
            raise TimeSeriesExperimentError(
                f"{source_id}: a selected past covariate was published after its forecast_origin."
            )
        if (
            event_time.loc[source_values_present]
            > data.loc[source_values_present, forecast_origin_column]
        ).any():
            raise TimeSeriesExperimentError(
                f"{source_id}: a selected past covariate has event_time after forecast_origin."
            )

    for column in past_features:
        numeric = pd.to_numeric(data[column], errors="coerce")
        if numeric.isna().any() or not np.isfinite(numeric.to_numpy(dtype=float)).all():
            raise TimeSeriesExperimentError(
                f"Past covariate {column!r} must be complete, numeric and finite. "
                "Encode categorical states explicitly before selecting them."
            )
        data[column] = numeric.astype(float)

    data = _calendar_features(
        data,
        timestamp_column,
        str(config.get("project", {}).get("timezone", "America/Lima")),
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
    unit: str,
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
    unit_label = unit.lower().replace("/", "_")
    metrics[f"mae_median_{unit_label}"] = float(np.mean(np.abs(error)))
    metrics[f"rmse_median_{unit_label}"] = float(np.sqrt(np.mean(np.square(error))))

    denominator = float(np.mean(np.abs(actual)))
    metrics["wql"] = (
        2.0 * sum(value for key, value in metrics.items() if key.startswith("pinball_")) / denominator
        if denominator > 0
        else float("nan")
    )
    matrix = predictions[[f"{q:g}" for q in quantiles]].to_numpy(dtype=float)
    crossings = (
        np.any(np.diff(matrix, axis=1) < 0, axis=1)
        if len(quantiles) > 1
        else np.zeros(len(actual), dtype=bool)
    )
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
        metrics[f"interval_width_{label}_{unit_label}"] = (
            float(np.mean(hi[valid] - lo[valid])) if valid.any() else float("nan")
        )
    return metrics


def run_experiment(
    config_path: str | Path,
    prediction_length_steps: int | None = None,
) -> dict[str, Any]:
    """Fit one Chronos-2 target profile with a common-origin chronological holdout."""
    started = time.monotonic()
    config_path = Path(config_path).resolve()
    config = load_config(config_path)
    if prediction_length_steps is not None:
        allowed_horizons = (
            config.get("project", {}).get("sensitivity_horizons_steps")
            or config.get("project", {}).get("forecast_horizon_steps")
            or [config.get("model", {}).get("prediction_length_steps")]
        )
        if prediction_length_steps not in allowed_horizons:
            raise TimeSeriesExperimentError(
                f"prediction_length_steps={prediction_length_steps} is not in the "
                f"preconfigured horizon set {allowed_horizons!r}."
            )
        config.setdefault("model", {})["prediction_length_steps"] = prediction_length_steps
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
    target_config = config["target"]
    target = str(target_config["variable"])
    unit = str(target_config["unit"])
    timestamp_column = str(target_config["timestamp_column"])
    interval_start_column = str(target_config.get("interval_start_column", "interval_start"))
    forecast_origin_column = str(target_config.get("forecast_origin_column", "forecast_origin"))
    target_available_column = str(
        target_config.get("target_available_at_column", "target_available_at")
    )
    frequency = str(config["project"]["target_frequency"])
    interval = _frequency_delta(frequency)
    horizon = int(config["model"]["prediction_length_steps"])
    quantiles = [float(q) for q in config["model"]["quantiles"]]
    if tuple(sorted(set(quantiles))) != tuple(quantiles) or any(
        not 0 < q < 1 for q in quantiles
    ):
        raise TimeSeriesExperimentError("Quantiles must be unique, increasing and in (0, 1).")

    dataset_path = (project_root / config["data"]["training_table"]).resolve()
    if not dataset_path.is_file():
        raise TimeSeriesExperimentError(f"Training table not found: {dataset_path}")
    raw = pd.read_csv(dataset_path)
    data, past_features, known_features = validate_experiment_frame(raw, config)

    # Every entity must share the same first target timestamp and forecast origin.
    test = (
        data.groupby(ID_COLUMN, sort=False)
        .tail(horizon)
        .sort_values([ID_COLUMN, timestamp_column])
        .reset_index(drop=True)
    )
    first_timestamps = test.groupby(ID_COLUMN, sort=False)[timestamp_column].first()
    first_origins = test.groupby(ID_COLUMN, sort=False)[forecast_origin_column].first()
    if first_timestamps.nunique() != 1 or first_origins.nunique() != 1:
        raise TimeSeriesExperimentError(
            "All entities must share one common forecast origin and one aligned holdout start."
        )
    common_origin = first_origins.iloc[0]
    first_target_timestamp = first_timestamps.iloc[0]
    expected_holdout_times = test.groupby(ID_COLUMN, sort=False)[timestamp_column].apply(
        lambda values: tuple(values)
    )
    if expected_holdout_times.nunique() != 1:
        raise TimeSeriesExperimentError(
            "All entities must have identical complete timestamps across the holdout horizon."
        )

    last_train_timestamp = first_target_timestamp - interval
    train = data.loc[data[timestamp_column] <= last_train_timestamp].copy()
    # Historical target labels are admitted only after actual publication.
    train = train.loc[train[target_available_column] <= common_origin].copy()
    missing_training_entities = (
        set(test[ID_COLUMN].astype(str)) - set(train[ID_COLUMN].astype(str))
    )
    if missing_training_entities:
        raise TimeSeriesExperimentError(
            "No causally available training history for test entities: "
            f"{sorted(missing_training_entities)}."
        )
    minimum_history = int(config.get("validation", {}).get(
        "minimum_training_steps", max(2 * horizon, 2)
    ))
    for entity, group in train.groupby(ID_COLUMN, sort=False):
        if group[timestamp_column].max() != last_train_timestamp:
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has no target label available at the common forecast origin "
                "or has a gap at the end of training history."
            )
        if not group[timestamp_column].diff().dropna().eq(interval).all():
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has an incomplete training timeline after label-availability filtering."
            )
        if len(group) < minimum_history:
            raise TimeSeriesExperimentError(
                f"Entity {entity!r} has {len(group)} eligible training steps; "
                f"minimum_training_steps={minimum_history}."
            )

    try:
        import torch
        from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    except (ImportError, OSError) as exc:
        raise TimeSeriesExperimentError(
            "AutoGluon-TimeSeries is missing. Install the autogluon-timeseries extra."
        ) from exc
    if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
        raise TimeSeriesExperimentError(
            "CUDA-only Chronos2 experiment blocked: no CUDA GPU is visible."
        )

    train_model = train[
        [ID_COLUMN, timestamp_column, target, *past_features, *known_features]
    ].copy()
    train_model = train_model.rename(columns={timestamp_column: AG_TIME_COLUMN})
    train_model[AG_TIME_COLUMN] = _to_ag_timestamp(train_model[AG_TIME_COLUMN])
    train_ts = TimeSeriesDataFrame.from_data_frame(
        train_model,
        id_column=ID_COLUMN,
        timestamp_column=AG_TIME_COLUMN,
    )

    output_root = (
        project_root / config.get("output_dir", f"outputs/autogluon_{target}")
    ).resolve()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output = output_root / run_id
    model_path = output / "predictor"
    output.mkdir(parents=True, exist_ok=False)

    hyperparameters = config["model"].get("hyperparameters", {})
    if set(hyperparameters) != {"Chronos2"}:
        raise TimeSeriesExperimentError("Exactly one Chronos2 model must be selected.")
    if hyperparameters["Chronos2"].get("device") != "cuda":
        raise TimeSeriesExperimentError("Chronos2 must be explicitly configured with device=cuda.")

    predictor = TimeSeriesPredictor(
        target=target,
        prediction_length=horizon,
        freq=frequency,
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
            f"AutoGluon did not fit Chronos2; fitted_models={fitted_models!r}."
        )

    future_template = predictor.make_future_data_frame(train_ts)
    future_frame = (
        future_template.reset_index()
        if isinstance(future_template.index, pd.MultiIndex)
        else future_template.copy()
    )
    if not {AG_ID_COLUMN, AG_TIME_COLUMN}.issubset(future_frame.columns):
        raise TimeSeriesExperimentError(
            "AutoGluon future template lacks item_id/timestamp columns."
        )
    future_frame = _calendar_features(
        future_frame,
        AG_TIME_COLUMN,
        str(config.get("project", {}).get("timezone", "America/Lima")),
    )
    missing_future = set(known_features) - set(future_frame.columns)
    if missing_future:
        raise TimeSeriesExperimentError(
            f"Future known-covariate frame is incomplete: {sorted(missing_future)}"
        )

    expected_test = test[[ID_COLUMN, timestamp_column]].rename(
        columns={ID_COLUMN: AG_ID_COLUMN, timestamp_column: AG_TIME_COLUMN}
    ).copy()
    expected_test[AG_TIME_COLUMN] = _to_ag_timestamp(expected_test[AG_TIME_COLUMN])
    expected_keys = {
        (str(item_id), pd.Timestamp(timestamp))
        for item_id, timestamp in expected_test[
            [AG_ID_COLUMN, AG_TIME_COLUMN]
        ].itertuples(index=False, name=None)
    }
    actual_keys = {
        (str(item_id), pd.Timestamp(timestamp))
        for item_id, timestamp in future_frame[
            [AG_ID_COLUMN, AG_TIME_COLUMN]
        ].itertuples(index=False, name=None)
    }
    if expected_keys != actual_keys:
        raise TimeSeriesExperimentError(
            "AutoGluon future timestamps do not exactly match the reserved test horizon."
        )

    known_ts = TimeSeriesDataFrame.from_data_frame(
        future_frame[[AG_ID_COLUMN, AG_TIME_COLUMN, *known_features]],
        id_column=AG_ID_COLUMN,
        timestamp_column=AG_TIME_COLUMN,
    )
    forecasts = predictor.predict(
        train_ts,
        known_covariates=known_ts,
        model="Chronos2",
    ).reset_index()
    forecasts = forecasts.rename(columns={
        AG_ID_COLUMN: ID_COLUMN,
        AG_TIME_COLUMN: timestamp_column,
    })

    actual = test[[ID_COLUMN, timestamp_column, target]].copy()
    actual[timestamp_column] = _to_ag_timestamp(actual[timestamp_column])
    predictions = actual.merge(
        forecasts,
        on=[ID_COLUMN, timestamp_column],
        how="inner",
        validate="one_to_one",
    )
    if len(predictions) != len(actual):
        raise TimeSeriesExperimentError(
            "Chronos2 forecast rows do not align one-to-one with holdout targets."
        )

    actual_values = predictions[target].to_numpy(dtype=float)
    quantile_frame = predictions[[f"{q:g}" for q in quantiles]].copy()
    if not np.isfinite(quantile_frame.to_numpy(dtype=float)).all():
        raise TimeSeriesExperimentError("Chronos2 returned non-finite quantile predictions.")
    metrics = _interval_metrics(actual_values, quantile_frame, quantiles, unit)

    torch.cuda.synchronize()
    allocated_after = int(torch.cuda.memory_allocated())
    peak_allocated = int(torch.cuda.max_memory_allocated())
    if max(allocated_after, peak_allocated) <= allocated_before:
        raise TimeSeriesExperimentError(
            "Chronos2 CUDA execution was not evidenced by an increase in allocated GPU memory."
        )

    predictions_path = output / "holdout_forecasts.csv"
    predictions.to_csv(predictions_path, index=False)
    manifest = {
        "status": "COMPLETED",
        "experiment_id": config["project"].get("experiment_id"),
        "target_profile": config["project"].get("target_profile"),
        "target": target,
        "target_unit": unit,
        "target_semantics": target_config.get("interpretation"),
        "frequency": frequency,
        "timestamp_column": timestamp_column,
        "timestamp_semantics": target_config.get("timestamp_semantics"),
        "prediction_length_steps": horizon,
        "forecast_horizon": str(interval * horizon),
        "forecast_origin": common_origin.isoformat(),
        "holdout_start": str(predictions[timestamp_column].min()),
        "holdout_end": str(predictions[timestamp_column].max()),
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
            "One TimeSeriesPredictor contains exactly one target column and one prediction_length.",
            "The primary daily MWh target and exploratory 15-minute MW target require separate runs.",
            "External future NWP/operational covariates remain disabled until vintages are audited.",
            "The target availability timestamp must be a verified source publication time, never a synthetic interval-end timestamp.",
        ],
    }
    (output / "run_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return manifest
