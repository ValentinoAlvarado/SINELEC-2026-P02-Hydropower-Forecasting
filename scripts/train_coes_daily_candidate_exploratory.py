"""Train a clearly exploratory daily model on COES source-series energy candidates.

This benchmark uses candidate MWh values derived from the 15-minute source panel.
It is not canonical Gold, not plant-identity validation, and not operational
as-of-origin evaluation because historical target publication availability is
not established. Do not describe its results as the final P02 model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[1]
TARGET = "generation_energy_mwh_candidate"
ID = "source_series_id"
DATE = "date"
HORIZONS_DEFAULT = (1, 3, 7)
NUMERIC_FEATURES = [
    "lag_1d",
    "lag_7d",
    "lag_14d",
    "lag_28d",
    "rolling_mean_7d",
    "rolling_mean_14d",
    "rolling_mean_28d",
    "target_day_of_week_sin",
    "target_day_of_week_cos",
    "target_day_of_year_sin",
    "target_day_of_year_cos",
    "target_month_sin",
    "target_month_cos",
]
CATEGORICAL_FEATURES = [ID]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_candidate_input(
    candidates_path: Path, manifest_path: Path
) -> tuple[pd.DataFrame, dict]:
    if not candidates_path.is_file():
        raise FileNotFoundError(candidates_path)
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    candidate_hash = sha256_file(candidates_path)
    output_record = manifest.get("output") or {}
    if (
        output_record.get("sha256") != candidate_hash
        or int(output_record.get("bytes", -1)) != candidates_path.stat().st_size
    ):
        raise ValueError("Candidate CSV does not match its manifest SHA-256/byte count.")
    semantics_status = str(manifest.get("semantics_status", "")).upper()
    if semantics_status not in {"CORROBORATED_CANDIDATE", "VERIFIED"}:
        raise ValueError(
            "Exploratory training requires derived daily candidates from a "
            "CORROBORATED_CANDIDATE or VERIFIED semantics manifest. Rebuild candidates "
            "with configs/coes_interval_semantics.corroborated.yaml."
        )
    frame = pd.read_csv(candidates_path, low_memory=False)
    required = {ID, DATE, TARGET, "derivation_status"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"Candidate CSV is missing columns: {missing}")
    if frame.empty:
        raise ValueError("Candidate CSV is empty.")
    frame[ID] = frame[ID].astype("string").str.strip()
    if frame[ID].isna().any() or frame[ID].eq("").any():
        raise ValueError("Candidate series IDs must be non-empty.")
    frame[DATE] = pd.to_datetime(frame[DATE], errors="coerce").dt.normalize()
    if frame[DATE].isna().any():
        raise ValueError("Candidate dataset contains invalid daily dates.")
    frame[TARGET] = pd.to_numeric(frame[TARGET], errors="coerce")
    if frame.duplicated([ID, DATE]).any():
        raise ValueError("Candidate dataset contains duplicate source_series_id/date rows.")
    return frame, manifest


def build_direct_horizon_examples(
    candidates: pd.DataFrame,
    *,
    horizon_days: int,
    min_valid_days_per_series: int = 365,
) -> tuple[pd.DataFrame, dict]:
    """Build direct multi-horizon examples using values available before origin midnight.

    For a forecast origin at local midnight D, the last completed daily target is
    D-1. Features use only dates <= D-1; target date is D+horizon.
    """
    if horizon_days < 1:
        raise ValueError("horizon_days must be positive.")
    records: list[dict] = []
    series_seen = 0
    series_eligible = 0
    series_skipped_short = 0
    for series_id, raw_group in candidates.groupby(ID, sort=True):
        group = raw_group.sort_values(DATE).copy()
        if group[DATE].duplicated().any():
            raise ValueError(f"Duplicate dates for source series {series_id}.")
        numeric = pd.to_numeric(group[TARGET], errors="coerce")
        valid_count = int(numeric.notna().sum())
        series_seen += 1
        if valid_count < min_valid_days_per_series:
            series_skipped_short += 1
            continue
        series_eligible += 1

        indexed = pd.Series(
            numeric.to_numpy(dtype=float),
            index=pd.DatetimeIndex(group[DATE]),
            dtype=float,
        )
        calendar = pd.date_range(indexed.index.min(), indexed.index.max(), freq="D")
        values = indexed.reindex(calendar).to_numpy(dtype=float)

        for target_index in range(29 + horizon_days, len(calendar)):
            origin_index = target_index - horizon_days
            # Origin is at the start of origin_index's day. Do not use that day's
            # target because a complete daily value is not available at midnight.
            last_observed = origin_index - 1
            lag_1 = values[last_observed]
            lag_7 = values[last_observed - 6]
            lag_14 = values[last_observed - 13]
            lag_28 = values[last_observed - 27]
            rolling_7 = values[last_observed - 6:last_observed + 1]
            rolling_14 = values[last_observed - 13:last_observed + 1]
            rolling_28 = values[last_observed - 27:last_observed + 1]
            actual = values[target_index]
            required_values = np.concatenate([
                np.asarray([lag_1, lag_7, lag_14, lag_28, actual]),
                rolling_7,
                rolling_14,
                rolling_28,
            ])
            if not np.isfinite(required_values).all():
                continue

            target_date = calendar[target_index]
            origin_date = calendar[origin_index]
            day_of_week = float(target_date.dayofweek)
            day_of_year = float(target_date.dayofyear - 1)
            month_fraction = float(target_date.month - 1) / 12.0
            doy_fraction = day_of_year / 365.2425
            records.append({
                ID: str(series_id),
                "forecast_origin_date": origin_date,
                "target_date": target_date,
                "horizon_days": int(horizon_days),
                "lag_1d": float(lag_1),
                "lag_7d": float(lag_7),
                "lag_14d": float(lag_14),
                "lag_28d": float(lag_28),
                "rolling_mean_7d": float(np.mean(rolling_7)),
                "rolling_mean_14d": float(np.mean(rolling_14)),
                "rolling_mean_28d": float(np.mean(rolling_28)),
                "target_day_of_week_sin": float(np.sin(2 * np.pi * day_of_week / 7)),
                "target_day_of_week_cos": float(np.cos(2 * np.pi * day_of_week / 7)),
                "target_day_of_year_sin": float(np.sin(2 * np.pi * doy_fraction)),
                "target_day_of_year_cos": float(np.cos(2 * np.pi * doy_fraction)),
                "target_month_sin": float(np.sin(2 * np.pi * month_fraction)),
                "target_month_cos": float(np.cos(2 * np.pi * month_fraction)),
                "persistence_lag_1": float(lag_1),
                "seasonal_naive_lag_7": float(lag_7),
                TARGET: float(actual),
            })

    examples = pd.DataFrame.from_records(records)
    diagnostics = {
        "source_series_seen": series_seen,
        "source_series_meeting_minimum_valid_days": series_eligible,
        "source_series_skipped_short_history": series_skipped_short,
        "usable_examples": int(len(examples)),
        "unique_source_series_in_examples": int(examples[ID].nunique()) if not examples.empty else 0,
        "min_valid_days_per_series": int(min_valid_days_per_series),
    }
    return examples, diagnostics


def chronological_split(
    examples: pd.DataFrame, *, test_fraction: float = 0.2
) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    if not 0.05 <= test_fraction <= 0.4:
        raise ValueError("test_fraction must be between 0.05 and 0.40.")
    origins = pd.DatetimeIndex(
        sorted(examples["forecast_origin_date"].dropna().unique())
    )
    if len(origins) < 30:
        raise ValueError("At least 30 distinct forecast origins are required for temporal holdout.")
    split_index = max(1, int(np.floor(len(origins) * (1 - test_fraction))))
    cutoff = pd.Timestamp(origins[split_index])

    # At fit cutoff, only labels whose target dates are already before the
    # cutoff may enter training. Holdout forecasts are issued at or after it.
    train = examples.loc[
        (examples["forecast_origin_date"] < cutoff)
        & (examples["target_date"] < cutoff)
    ].copy()
    test = examples.loc[examples["forecast_origin_date"] >= cutoff].copy()
    if train.empty or test.empty:
        raise ValueError("Chronological split produced an empty train or test partition.")
    if train["target_date"].max() >= cutoff:
        raise ValueError("Training labels were not fully available before model-fit cutoff.")
    if test["forecast_origin_date"].min() < cutoff:
        raise ValueError("Test forecast origins precede the model-fit cutoff.")
    if (train["forecast_origin_date"] >= train["target_date"]).any():
        raise ValueError("Training examples contain an invalid forecast origin.")
    if (test["forecast_origin_date"] >= test["target_date"]).any():
        raise ValueError("Test examples contain an invalid forecast origin.")
    return train, test, cutoff.date().isoformat()


def build_model(seed: int) -> Pipeline:
    preprocessing = ColumnTransformer(
        transformers=[
            (
                "series_id",
                OneHotEncoder(handle_unknown="ignore"),
                CATEGORICAL_FEATURES,
            ),
            ("numeric", "passthrough", NUMERIC_FEATURES),
        ],
        remainder="drop",
    )
    estimator = ExtraTreesRegressor(
        n_estimators=160,
        min_samples_leaf=3,
        max_features=0.8,
        n_jobs=-1,
        random_state=int(seed),
    )
    return Pipeline([
        ("features", preprocessing),
        ("estimator", estimator),
    ])


def regression_metrics(actual: np.ndarray, predicted: np.ndarray) -> dict:
    error = actual - predicted
    denominator = float(np.abs(actual).sum())
    return {
        "mae_candidate_units": float(np.mean(np.abs(error))),
        "rmse_candidate_units": float(np.sqrt(np.mean(error**2))),
        "wape": float(np.abs(error).sum() / denominator) if denominator > 0 else None,
        "wape_status": "OK" if denominator > 0 else "UNDEFINED_ZERO_DENOMINATOR",
    }


def train_exploratory_benchmarks(
    candidates_path: Path,
    candidate_manifest_path: Path,
    output_root: Path,
    *,
    horizons: tuple[int, ...] = HORIZONS_DEFAULT,
    min_valid_days_per_series: int = 365,
    test_fraction: float = 0.2,
    seed: int = 20261210,
    force: bool = False,
) -> dict:
    frame, candidate_manifest = validate_candidate_input(
        candidates_path, candidate_manifest_path
    )
    output_root.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    run_dir = output_root / run_id
    if run_dir.exists() and not force:
        raise FileExistsError(f"Exploratory run already exists: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=force)

    horizon_results: dict[str, dict] = {}
    prediction_frames: list[pd.DataFrame] = []
    for horizon in horizons:
        examples, diagnostics = build_direct_horizon_examples(
            frame,
            horizon_days=int(horizon),
            min_valid_days_per_series=min_valid_days_per_series,
        )
        if examples.empty:
            horizon_results[str(horizon)] = {
                "status": "BLOCKED_NO_USABLE_EXAMPLES",
                **diagnostics,
            }
            continue
        train, test, cutoff = chronological_split(
            examples, test_fraction=test_fraction
        )
        if len(train) < 1000 or len(test) < 100:
            horizon_results[str(horizon)] = {
                "status": "BLOCKED_INSUFFICIENT_EXAMPLES",
                "rows_train": int(len(train)),
                "rows_test": int(len(test)),
                "cutoff_target_date": cutoff,
                **diagnostics,
            }
            continue

        model = build_model(seed + int(horizon))
        feature_columns = CATEGORICAL_FEATURES + NUMERIC_FEATURES
        model.fit(train[feature_columns], train[TARGET].to_numpy(dtype=float))
        predicted = model.predict(test[feature_columns]).astype(float)
        actual = test[TARGET].to_numpy(dtype=float)
        persistence = test["persistence_lag_1"].to_numpy(dtype=float)
        seasonal = test["seasonal_naive_lag_7"].to_numpy(dtype=float)

        model_path = run_dir / f"extra_trees_horizon_{horizon}d.joblib"
        joblib.dump(model, model_path)
        prediction = test[
            [ID, "forecast_origin_date", "target_date", "horizon_days", TARGET]
        ].copy()
        prediction["model_prediction"] = predicted
        prediction["persistence_lag_1"] = persistence
        prediction["seasonal_naive_lag_7"] = seasonal
        prediction_frames.append(prediction)

        model_metrics = regression_metrics(actual, predicted)
        persistence_metrics = regression_metrics(actual, persistence)
        seasonal_metrics = regression_metrics(actual, seasonal)
        horizon_results[str(horizon)] = {
            "status": "COMPLETED_EXPLORATORY",
            "cutoff_target_date": cutoff,
            "rows_train": int(len(train)),
            "rows_test": int(len(test)),
            "train_target_date_start": train["target_date"].min().date().isoformat(),
            "train_target_date_end": train["target_date"].max().date().isoformat(),
            "test_target_date_start": test["target_date"].min().date().isoformat(),
            "test_target_date_end": test["target_date"].max().date().isoformat(),
            "model": model_metrics,
            "persistence_baseline": persistence_metrics,
            "seasonal_naive_baseline": seasonal_metrics,
            "model_beats_persistence_mae": (
                model_metrics["mae_candidate_units"]
                < persistence_metrics["mae_candidate_units"]
            ),
            "model_beats_seasonal_naive_mae": (
                model_metrics["mae_candidate_units"]
                < seasonal_metrics["mae_candidate_units"]
            ),
            "model_file": model_path.name,
            **diagnostics,
        }

    if prediction_frames:
        pd.concat(prediction_frames, ignore_index=True).to_csv(
            run_dir / "holdout_predictions.csv", index=False
        )

    completed = sum(
        item.get("status") == "COMPLETED_EXPLORATORY"
        for item in horizon_results.values()
    )
    report = {
        "dataset_id": "P02_COES_DAILY_ENERGY_CANDIDATE_EXPLORATORY_BENCHMARK",
        "status": "COMPLETED_EXPLORATORY" if completed else "BLOCKED",
        "run_id": run_id,
        "candidate_csv": str(candidates_path),
        "candidate_csv_sha256": sha256_file(candidates_path),
        "candidate_manifest_sha256": sha256_file(candidate_manifest_path),
        "candidate_semantics_status": candidate_manifest.get("semantics_status"),
        "candidate_derivation_status": candidate_manifest.get("semantics_status", "UNVERIFIED"),
        "target_column": TARGET,
        "target_scale": "CANDIDATE_MWH_LABEL_NOT_METROLOGICALLY_VERIFIED",
        "entity_grain": "SOURCE_SERIES_ID_NOT_VERIFIED_PLANT_OR_UNIT",
        "forecasting_method": "DIRECT_HORIZON_EXTRA_TREES_WITH_LAG_AND_CALENDAR_FEATURES",
        "horizons_days": list(horizons),
        "test_fraction": float(test_fraction),
        "seed": int(seed),
        "sklearn_version": sklearn.__version__,
        "model_hyperparameters": {
            "estimator": "ExtraTreesRegressor",
            "n_estimators": 160,
            "min_samples_leaf": 3,
            "max_features": 0.8,
            "n_jobs": -1,
        },
        "horizon_results": horizon_results,
        "model_training_performed": bool(completed),
        "official_training_authorized": False,
        "gold_authorized": False,
        "operational_as_of_origin_validity": "NOT_ESTABLISHED_TARGET_AVAILABLE_AT_MISSING",
        "hydrological_covariates_used": [],
        "limitations": [
            "The candidate daily MWh values derive from the corroborated 15-minute active-power interpretation; measurement unit/statistic and boundary are not independently verified per point.",
            "Entity identity is source_series_id only; no plant/unit name is promoted or aggregated.",
            "The backtest is a retrospective chronological benchmark; target publication availability/vintages are not established.",
            "No ANA/SENAMHI hydrological covariates are used; this is not the final hydrology-conditioned P02 model.",
            "The benchmark must not be reported as canonical Gold training or operational forecast performance.",
        ],
    }
    (run_dir / "run_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "status": report["status"],
        "run_id": run_id,
        "completed_horizons": [
            key for key, value in horizon_results.items()
            if value.get("status") == "COMPLETED_EXPLORATORY"
        ],
        "blocked_horizons": [
            key for key, value in horizon_results.items()
            if value.get("status") != "COMPLETED_EXPLORATORY"
        ],
        "run_dir": str(run_dir),
        "manifest": str(run_dir / "run_manifest.json"),
        "official_training_authorized": False,
        "gold_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidates",
        type=Path,
        default=ROOT / "data/processed/coes_interval_silver_2018_2026/coes_daily_energy_candidates.csv",
    )
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        default=ROOT / "data/processed/coes_interval_silver_2018_2026/coes_daily_energy_candidates_manifest.json",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "outputs/exploratory_candidate_models",
    )
    parser.add_argument("--horizons", nargs="+", type=int, default=list(HORIZONS_DEFAULT))
    parser.add_argument("--min-valid-days-per-series", type=int, default=365)
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    candidates = args.candidates if args.candidates.is_absolute() else ROOT / args.candidates
    manifest = (
        args.candidate_manifest
        if args.candidate_manifest.is_absolute()
        else ROOT / args.candidate_manifest
    )
    output = args.output_root if args.output_root.is_absolute() else ROOT / args.output_root
    if not args.horizons or any(value not in (1, 3, 7, 14) for value in args.horizons):
        parser.error("--horizons values must be selected from 1, 3, 7, 14")
    result = train_exploratory_benchmarks(
        candidates,
        manifest,
        output,
        horizons=tuple(args.horizons),
        min_valid_days_per_series=args.min_valid_days_per_series,
        test_fraction=args.test_fraction,
        seed=args.seed,
        force=args.force,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "COMPLETED_EXPLORATORY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
