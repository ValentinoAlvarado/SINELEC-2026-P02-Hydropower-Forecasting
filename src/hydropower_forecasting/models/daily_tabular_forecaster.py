"""Leakage-aware daily AutoGluon Tabular training gate and horizon evaluation."""
from __future__ import annotations

import json
import math
from typing import Iterable

import numpy as np
import pandas as pd

TARGET = "generation_energy_mwh"
TIMEZONE = "America/Lima"


class DailyTabularForecastError(ValueError):
    """Invalid daily training contract."""


def _utc(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize(TIMEZONE)
    return stamp.tz_convert("UTC")


def point_metrics(actual: Iterable[float], predicted: Iterable[float]) -> dict:
    y = np.asarray(list(actual), dtype=float)
    p = np.asarray(list(predicted), dtype=float)
    if y.shape != p.shape or not len(y):
        raise DailyTabularForecastError("Actual and predicted arrays must be non-empty and aligned.")
    error = y - p
    denominator = float(np.abs(y).sum())
    return {
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
        "wape": float(np.abs(error).sum() / denominator) if denominator > 0 else None,
        "wape_status": "OK" if denominator > 0 else "UNDEFINED_ZERO_DENOMINATOR",
    }


def build_horizon_examples(
    frame: pd.DataFrame,
    *,
    horizon_days: int,
    entity_columns: tuple[str, ...] = ("company_id", "plant_id", "unit_id"),
) -> pd.DataFrame:
    """Build lag-only examples; labels may occur after their example origin."""
    if horizon_days not in (1, 3, 7, 14):
        raise DailyTabularForecastError("Only D+1, D+3, D+7 and D+14 are configured.")
    required = set(entity_columns) | {
        "date", TARGET, "available_at", "quality_flag", "target_source",
        "energy_unit", "measurement_boundary", "identity_crosswalk_ref", "source_sha256",
    }
    missing = required - set(frame.columns)
    if missing:
        raise DailyTabularForecastError(f"Gold columns missing: {sorted(missing)}")
    if not frame["quality_flag"].astype(str).str.upper().eq("VERIFIED").all():
        raise DailyTabularForecastError("Gold contains non-verified target rows.")
    if not frame["target_source"].astype(str).eq("COES_OFFICIAL_DAILY_ENERGY").all():
        raise DailyTabularForecastError("Gold target source is not official daily COES energy.")
    if not frame["energy_unit"].astype(str).str.upper().eq("MWH/DAY").all():
        raise DailyTabularForecastError("Gold target unit must be MWh/day.")
    for column in ["measurement_boundary", "identity_crosswalk_ref", "source_sha256"]:
        if frame[column].isna().any() or frame[column].astype(str).str.strip().eq("").any():
            raise DailyTabularForecastError(f"Gold provenance field {column!r} is missing.")
    data = frame.copy()
    data["date"] = pd.to_datetime(data["date"], errors="raise").dt.normalize()
    data["available_at"] = pd.to_datetime(data["available_at"], utc=True, errors="coerce")
    if data["available_at"].isna().any():
        raise DailyTabularForecastError("Gold contains unknown label publication availability.")
    data = data.sort_values([*entity_columns, "date"])
    output = []
    for _, group in data.groupby(list(entity_columns), dropna=False, sort=False):
        group = group.sort_values("date").reset_index(drop=True)
        if group["date"].diff().dropna().ne(pd.Timedelta(days=1)).any():
            continue
        target = pd.to_numeric(group[TARGET], errors="coerce")
        for origin_index in range(7, len(group) - horizon_days):
            target_index = origin_index + horizon_days
            origin_row = group.iloc[origin_index]
            target_row = group.iloc[target_index]
            origin_local = origin_row["date"] + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            lag_indices = [origin_index - 1, origin_index - 7]
            lag_rows = group.iloc[lag_indices]
            feature_cutoff = _utc(origin_local)
            if (lag_rows["available_at"] > feature_cutoff).any():
                continue
            static_features = {}
            static_available = []
            raw_static = origin_row.get("static_attributes_json", "{}")
            if isinstance(raw_static, str) and raw_static.strip():
                try:
                    metadata = json.loads(raw_static)
                except json.JSONDecodeError as exc:
                    raise DailyTabularForecastError("Malformed static_attributes_json in Gold.") from exc
                for attribute, details in metadata.items():
                    available = _utc(details["available_at"])
                    valid_from = pd.Timestamp(details["valid_from"]).normalize()
                    valid_to = pd.Timestamp(details["valid_to"]).normalize()
                    if available <= feature_cutoff and valid_from <= origin_row["date"] <= valid_to:
                        static_features[f"static__{attribute}"] = details["value"]
                        static_available.append(available)
            lag1 = target.iloc[origin_index - 1]
            lag7 = target.iloc[origin_index - 7]
            window = target.iloc[origin_index - 7:origin_index]
            if not np.isfinite([lag1, lag7]).all() or not np.isfinite(window).all():
                continue
            row = {column: origin_row[column] for column in entity_columns}
            row.update({
                "forecast_origin": feature_cutoff,
                "target_date": target_row["date"],
                "horizon_days": horizon_days,
                "lag_1d_mwh": float(lag1),
                "lag_7d_mwh": float(lag7),
                "rolling_mean_7d_mwh": float(window.mean()),
                TARGET: float(target.iloc[target_index]),
                "target_available_at": target_row["available_at"],
                "feature_available_at": max([lag_rows["available_at"].max(), *static_available]),
                **static_features,
            })
            output.append(row)
    return pd.DataFrame(output)


def chronological_train_test(
    examples: pd.DataFrame, *, test_fraction: float = 0.2
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if examples.empty:
        raise DailyTabularForecastError("No real horizon examples are available.")
    origins = sorted(examples["forecast_origin"].unique())
    if len(origins) < 5:
        raise DailyTabularForecastError("Insufficient distinct forecast origins for temporal evaluation.")
    split_index = max(1, int(math.floor(len(origins) * (1 - test_fraction))))
    cutoff = pd.Timestamp(origins[split_index])
    if cutoff.tzinfo is None:
        cutoff = cutoff.tz_localize("UTC")
    else:
        cutoff = cutoff.tz_convert("UTC")
    train = examples.loc[
        (examples["forecast_origin"] < cutoff)
        & (examples["target_available_at"] <= cutoff)
    ].copy()
    test = examples.loc[examples["forecast_origin"] >= cutoff].copy()
    if train.empty or test.empty or train["forecast_origin"].max() >= test["forecast_origin"].min():
        raise DailyTabularForecastError("Chronological train/test separation failed.")
    if (train["target_available_at"] > cutoff).any():
        raise DailyTabularForecastError("Training labels were not available at model fit origin.")
    if (train["feature_available_at"] > train["forecast_origin"]).any():
        raise DailyTabularForecastError("Training predictors contain future information.")
    if (test["feature_available_at"] > test["forecast_origin"]).any():
        raise DailyTabularForecastError("Test predictors contain future information.")
    return train, test


def train_autogluon_horizon(
    train: pd.DataFrame,
    test: pd.DataFrame,
    *,
    output_dir: str,
    time_limit: int = 1200,
    seed: int = 20261207,
    presets: str = "medium_quality",
    eval_metric: str = "mean_absolute_error",
) -> dict:
    """Fit one horizon. Test rows are never passed to fit or tuning_data."""
    if time_limit < 1 or time_limit > 1200:
        raise DailyTabularForecastError("time_limit must be in [1, 1200] seconds.")
    if train.empty or test.empty:
        raise DailyTabularForecastError("Training and test partitions must be non-empty.")
    predictors = ["lag_1d_mwh", "lag_7d_mwh", "rolling_mean_7d_mwh"]
    predictors.extend(sorted(
        column for column in set(train.columns).intersection(test.columns)
        if column.startswith("static__")
    ))
    outer_fit = train.sort_values("forecast_origin")
    valid_n = max(1, int(np.ceil(len(outer_fit) * 0.15)))
    if len(outer_fit) - valid_n < 20:
        raise DailyTabularForecastError("Not enough rows for chronological inner validation.")
    inner_train = outer_fit.iloc[:-valid_n]
    tuning = outer_fit.iloc[-valid_n:]
    if inner_train["forecast_origin"].max() >= tuning["forecast_origin"].min():
        raise DailyTabularForecastError("Inner validation is not chronological.")
    fit_cutoff = test["forecast_origin"].min()
    if (outer_fit["target_available_at"] > fit_cutoff).any():
        raise DailyTabularForecastError("Outer training labels were not available at test origin.")
    try:
        from autogluon.tabular import TabularPredictor
    except (ImportError, OSError) as exc:
        raise DailyTabularForecastError("Install the optional AutoGluon Tabular dependency.") from exc
    horizon = int(train["horizon_days"].iloc[0])
    predictor = TabularPredictor(
        label=TARGET, problem_type="regression", eval_metric=eval_metric,
        path=f"{output_dir}/horizon_{horizon}d", verbosity=1,
    )
    predictor.fit(
        train_data=inner_train[predictors + [TARGET]],
        tuning_data=tuning[predictors + [TARGET]],
        time_limit=int(time_limit),
        presets=presets,
        num_bag_folds=0,
        num_stack_levels=0,
        ag_args_fit={"random_seed": int(seed)},
    )
    actual = test[TARGET].to_numpy(dtype=float)
    prediction = np.asarray(predictor.predict(test[predictors]), dtype=float)
    baseline = test["lag_1d_mwh"].to_numpy(dtype=float)
    return {
        "model": point_metrics(actual, prediction),
        "persistence_baseline": point_metrics(actual, baseline),
        "rows_train": len(train),
        "rows_test": len(test),
        "horizon_days": horizon,
        "time_limit_seconds": int(time_limit),
        "test_rows_passed_to_fit": False,
    }


def training_readiness(gold_csv: str, *, minimum_days_per_entity: int = 365) -> dict:
    frame = pd.read_csv(gold_csv)
    if frame.empty:
        return {
            "status": "BLOCKED",
            "reason": "gold_dataset_has_no_verified_daily_targets",
            "rows": 0,
            "horizons": [1, 3, 7, 14],
            "time_limit_seconds_per_training": 1200,
            "training_performed": False,
        }
    entity_cols = ["company_id", "plant_id", "unit_id"]
    counts = frame.groupby(entity_cols, dropna=False)["date"].nunique()
    enough = bool((counts >= minimum_days_per_entity).any())
    return {
        "status": "READY" if enough else "BLOCKED",
        "reason": None if enough else "insufficient_history_for_daily_lag_baselines",
        "rows": len(frame),
        "entities_with_minimum_history": int((counts >= minimum_days_per_entity).sum()),
        "minimum_days_per_entity": int(minimum_days_per_entity),
        "horizons": [1, 3, 7],
        "time_limit_seconds_per_training": 1200,
        "training_performed": False,
    }
