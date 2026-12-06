"""Leakage-aware multivariate 15-minute AutoGluon-TimeSeries experiment."""
from __future__ import annotations
import json, time
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd
import yaml

TARGET = "active_power_mw_15min"
ID_COLUMN = "entity_id"
TIME_COLUMN = "interval_end"
REQUIRED_GATES = ("target_unit_confirmed", "point_crosswalk_approved", "source_availability_audited", "training_authorized")

class TimeSeriesExperimentError(ValueError):
    """Scientific or data contract violation."""

def load_config(path: str | Path) -> dict[str, Any]:
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise TimeSeriesExperimentError("Experiment config must be a YAML mapping.")
    return config

def validate_experiment_frame(frame: pd.DataFrame, config: dict[str, Any]) -> tuple[pd.DataFrame, list[str]]:
    gates = config.get("scientific_gates", {})
    failed = [name for name in REQUIRED_GATES if gates.get(name) is not True]
    if failed:
        raise TimeSeriesExperimentError("Scientific authorization is HOLD; unmet gates: " + ", ".join(failed))
    if config.get("project", {}).get("target_frequency") != "15min":
        raise TimeSeriesExperimentError("This trainer accepts only a 15-minute target.")
    horizon = int(config.get("model", {}).get("prediction_length_steps", 96))
    if horizon < 1:
        raise TimeSeriesExperimentError("prediction_length_steps must be positive.")
    missing = {ID_COLUMN, TIME_COLUMN, TARGET} - set(frame.columns)
    if missing:
        raise TimeSeriesExperimentError(f"Dataset is missing columns: {sorted(missing)}")
    data = frame.copy()
    data[ID_COLUMN] = data[ID_COLUMN].astype(str)
    data[TIME_COLUMN] = pd.to_datetime(data[TIME_COLUMN], errors="coerce")
    data[TARGET] = pd.to_numeric(data[TARGET], errors="coerce")
    if data[[ID_COLUMN, TIME_COLUMN, TARGET]].isna().any().any() or not np.isfinite(data[TARGET]).all():
        raise TimeSeriesExperimentError("IDs, timestamps and target must be non-null and finite.")
    if data.duplicated([ID_COLUMN, TIME_COLUMN]).any():
        raise TimeSeriesExperimentError("Duplicate entity_id/interval_end observations.")
    features = [c for c in data.columns if c not in {ID_COLUMN, TIME_COLUMN, TARGET, "interval_start", "forecast_origin", "observed_at"}]
    if not features:
        raise TimeSeriesExperimentError("No multivariate past covariates were supplied.")
    for col in features:
        numeric = pd.to_numeric(data[col], errors="coerce")
        if (data[col].notna() & numeric.isna()).any() or numeric.notna().sum() == 0:
            raise TimeSeriesExperimentError(f"Past covariate {col!r} must be numeric and non-empty.")
        data[col] = numeric.astype(float)
    data = data.sort_values([ID_COLUMN, TIME_COLUMN]).reset_index(drop=True)
    for entity, group in data.groupby(ID_COLUMN, sort=False):
        if not group[TIME_COLUMN].diff().dropna().eq(pd.Timedelta(minutes=15)).all():
            raise TimeSeriesExperimentError(f"Entity {entity!r} is not a complete regular 15-minute series.")
        if len(group) < 3 * horizon:
            raise TimeSeriesExperimentError(f"Entity {entity!r} has {len(group)} rows; at least {3*horizon} are required.")
    return data, features

def run_experiment(config_path: str | Path) -> dict[str, Any]:
    started = time.monotonic()
    config_path = Path(config_path).resolve()
    config = load_config(config_path)
    dataset = (config_path.parent.parent / config.get("data", {}).get("training_table", "data/processed/coes_hydro_15min/multisource_training_table.csv")).resolve()
    if not dataset.is_file():
        raise TimeSeriesExperimentError(f"Training table not found: {dataset}")
    data, covariates = validate_experiment_frame(pd.read_csv(dataset), config)
    horizon = int(config["model"]["prediction_length_steps"])
    train = pd.concat([g.iloc[:-horizon] for _, g in data.groupby(ID_COLUMN, sort=False)], ignore_index=True)
    test = pd.concat([g.iloc[-horizon:] for _, g in data.groupby(ID_COLUMN, sort=False)], ignore_index=True)
    try:
        import torch
        from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    except (ImportError, OSError) as exc:
        raise TimeSeriesExperimentError("Install AutoGluon-TimeSeries and CUDA PyTorch before training.") from exc
    if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
        raise TimeSeriesExperimentError("CUDA-only experiment blocked: no CUDA GPU is visible.")
    train_ts = TimeSeriesDataFrame.from_data_frame(train, id_column=ID_COLUMN, timestamp_column=TIME_COLUMN)
    test_ts = TimeSeriesDataFrame.from_data_frame(test, id_column=ID_COLUMN, timestamp_column=TIME_COLUMN)
    output = (config_path.parent.parent / config.get("output_dir", "outputs/autogluon_timeseries_15min")).resolve()
    model_path = output / "predictor"
    if model_path.exists() and any(model_path.iterdir()):
        raise TimeSeriesExperimentError(f"Refusing to overwrite existing model directory: {model_path}")
    output.mkdir(parents=True, exist_ok=True)
    quantiles = [float(q) for q in config["model"]["quantiles"]]
    predictor = TimeSeriesPredictor(target=TARGET, prediction_length=horizon, freq="15min", path=str(model_path), eval_metric="WQL", quantile_levels=quantiles, verbosity=2)
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    predictor.fit(train_data=train_ts, presets=config["model"].get("presets", "medium_quality"), time_limit=int(config["model"].get("time_limit_seconds", 1800)), hyperparameters={"DeepAR": {"ag_args_fit": {"num_gpus": 1}}}, enable_ensemble=False, random_seed=int(config.get("seed", 42)))
    torch.cuda.synchronize()
    peak = int(torch.cuda.max_memory_allocated())
    models = list(predictor.model_names())
    if not any("DeepAR" in name for name in models) or peak <= 0:
        raise TimeSeriesExperimentError(f"CUDA DeepAR fit not evidenced; models={models}, peak_cuda_bytes={peak}")
    forecasts = predictor.predict(train_ts).reset_index()
    actual = test_ts.reset_index()
    merged = actual.merge(forecasts, on=["item_id", "timestamp"], validate="one_to_one")
    if len(merged) != len(actual):
        raise TimeSeriesExperimentError("Forecast rows do not align with chronological holdout.")
    y = merged[TARGET].to_numpy(dtype=float)
    metrics = []
    for q in quantiles:
        col = f"{q:g}"
        if col not in merged:
            raise TimeSeriesExperimentError(f"Forecast output is missing quantile {col}.")
        error = y - merged[col].to_numpy(dtype=float)
        metrics.append({"quantile": q, "pinball_loss": float(np.mean(np.maximum(q*error, (q-1)*error)))})
    if "0.5" not in merged:
        raise TimeSeriesExperimentError("Forecast output is missing median quantile.")
    median_error = y - merged["0.5"].to_numpy(dtype=float)
    merged.to_csv(output / "holdout_forecasts.csv", index=False)
    pd.DataFrame(metrics).to_csv(output / "quantile_metrics.csv", index=False)
    manifest = {"status":"COMPLETED","target":TARGET,"frequency":"15min","prediction_length_steps":horizon,"entities":sorted(data[ID_COLUMN].unique().tolist()),"training_rows":len(train),"holdout_rows":len(test),"past_covariates":covariates,"known_future_covariates":[],"models":models,"quantiles":quantiles,"median_mae":float(np.mean(np.abs(median_error))),"median_rmse":float(np.sqrt(np.mean(median_error**2))),"cuda":{"available":True,"device":torch.cuda.get_device_name(0),"peak_memory_allocated_bytes":peak},"elapsed_seconds":time.monotonic()-started,"dataset":str(dataset),"scientific_gates":config["scientific_gates"]}
    (output / "run_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest
