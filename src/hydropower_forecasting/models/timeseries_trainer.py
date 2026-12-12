"""Leakage-aware Chronos-2 forecasting for one explicit target profile per run."""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import sys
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


def _require_cuda(torch_module: Any, model_name: str) -> None:
    """Fail closed with a model-specific diagnostic when CUDA cannot be queried."""
    try:
        cuda = getattr(torch_module, "cuda", None)
        available = bool(cuda is not None and cuda.is_available())
        device_count = int(cuda.device_count()) if cuda is not None else 0
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
        raise TimeSeriesExperimentError(
            f"CUDA-only AutoGluon TimeSeries experiment ({model_name}) "
            f"blocked: CUDA device query failed ({type(exc).__name__}: {exc})."
        ) from exc
    if not available or device_count < 1:
        raise TimeSeriesExperimentError(
            f"CUDA-only AutoGluon TimeSeries experiment ({model_name}) "
            "blocked: no CUDA GPU is visible."
        )


def _available_physical_ram_bytes() -> int | None:
    """Return currently available physical RAM without requiring psutil."""
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullAvailPhys)
    try:
        available_pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(available_pages * page_size)
    except (AttributeError, OSError, ValueError):
        return None


def sha256_file(path: str | Path) -> str:
    """Compute a SHA-256 digest with bounded memory use."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _persist_run_failure(
    output_dir: Path,
    context: dict[str, Any],
    phase: str,
    error: BaseException,
) -> Path:
    """Persist a run failure manifest for an attempted AutoGluon stage."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        **context,
        "status": "FAILED",
        "failure_phase": phase,
        "error_type": type(error).__name__,
        "error_message": str(error)[:4000],
        "failed_at_utc": datetime.now(UTC).isoformat(),
        "metrics": None,
        "artifacts": [
            name for name in ("predictor/", "holdout_forecasts.csv", "autogluon_leaderboard.csv")
            if (output_dir / name.rstrip("/")).exists()
        ],
    }
    manifest_path = output_dir / "run_manifest.json"
    temporary_path = output_dir / "run_manifest.json.tmp"
    temporary_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(manifest_path)
    return manifest_path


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


def _resolve_model_hyperparameters(
    model_config: dict[str, Any],
    model_name: str,
) -> dict[str, list[dict[str, Any]]]:
    """Validate explicit AutoGluon candidate variants for one model family.

    AutoGluon accepts either one hyperparameter mapping or a list of mappings
    per model family. Candidate variants are intentionally explicit and named;
    uncontrolled search spaces are not enabled in this CUDA-only experiment.
    """
    raw = model_config.get("hyperparameters", {})
    if not isinstance(raw, dict):
        raise TimeSeriesExperimentError("model.hyperparameters must be a mapping.")
    if raw and set(raw) != {model_name}:
        raise TimeSeriesExperimentError(
            "Each P02 profile must configure exactly the model named in model.model."
        )

    candidate_spec = raw.get(model_name, {})
    if isinstance(candidate_spec, dict):
        candidates = [dict(candidate_spec)]
    elif (
        isinstance(candidate_spec, list)
        and candidate_spec
        and all(isinstance(item, dict) for item in candidate_spec)
    ):
        candidates = [dict(item) for item in candidate_spec]
    else:
        raise TimeSeriesExperimentError(
            f"Hyperparameters for {model_name} must be a mapping or a non-empty list "
            "of mappings."
        )

    suffixes: list[str] = []
    for index, candidate in enumerate(candidates, start=1):
        ag_args = candidate.get("ag_args", {})
        if not isinstance(ag_args, dict):
            raise TimeSeriesExperimentError(
                f"{model_name} candidate {index} ag_args must be a mapping."
            )
        suffix = str(ag_args.get("name_suffix", "")).strip()
        if len(candidates) > 1 and not suffix:
            raise TimeSeriesExperimentError(
                f"{model_name} candidate {index} requires a unique ag_args.name_suffix."
            )
        if suffix:
            suffixes.append(suffix.casefold())

        if model_name == "Chronos2":
            if candidate.get("device") != "cuda":
                raise TimeSeriesExperimentError(
                    f"Chronos2 candidate {index} must explicitly use device=cuda."
                )
            if candidate.get("fine_tune", False):
                mode = str(candidate.get("fine_tune_mode", "lora")).casefold()
                if mode not in {"lora", "full"}:
                    raise TimeSeriesExperimentError(
                        f"Chronos2 candidate {index} has unsupported fine_tune_mode={mode!r}."
                    )
                for parameter in ("fine_tune_steps", "fine_tune_batch_size"):
                    value = candidate.get(parameter, 1000 if parameter.endswith("steps") else 32)
                    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                        raise TimeSeriesExperimentError(
                            f"Chronos2 candidate {index} {parameter} must be a positive integer."
                        )
        elif model_name == "TemporalFusionTransformer":
            trainer_kwargs = candidate.get("trainer_kwargs")
            if not isinstance(trainer_kwargs, dict):
                raise TimeSeriesExperimentError(
                    f"TemporalFusionTransformer candidate {index} must configure "
                    "trainer_kwargs for CUDA."
                )
            if (
                trainer_kwargs.get("accelerator") != "gpu"
                or int(trainer_kwargs.get("devices", 0)) != 1
            ):
                raise TimeSeriesExperimentError(
                    f"TemporalFusionTransformer candidate {index} must use exactly one CUDA GPU."
                )
            for parameter in ("max_epochs", "batch_size", "num_heads", "hidden_dim"):
                if parameter in candidate:
                    value = candidate[parameter]
                    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                        raise TimeSeriesExperimentError(
                            f"TemporalFusionTransformer candidate {index} "
                            f"{parameter} must be a positive integer."
                        )

    if len(suffixes) != len(set(suffixes)):
        raise TimeSeriesExperimentError(
            f"{model_name} candidate ag_args.name_suffix values must be unique."
        )
    return {model_name: candidates}


def _apply_chronos_finetuning_eligibility(
    model_name: str,
    hyperparameters: dict[str, list[dict[str, Any]]],
    training_frame: pd.DataFrame,
    prediction_length: int,
    policy: dict[str, Any],
    *,
    entity_column: str = ID_COLUMN,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Skip Chronos-2 fine-tuning when the panel is too small for stable adaptation.

    AutoGluon recommends fine-tuning Chronos-2 only when there are more than
    100 series and the median history is longer than 3 * prediction_length.
    The zero-shot candidate remains active when either condition is unmet.
    """
    candidates = list(hyperparameters.get(model_name, []))
    fine_tuned = [
        candidate for candidate in candidates if bool(candidate.get("fine_tune", False))
    ]
    if model_name != "Chronos2" or not fine_tuned:
        return hyperparameters, {
            "status": "NOT_APPLICABLE",
            "configured_candidate_count": len(candidates),
            "active_candidate_count": len(candidates),
            "skipped_candidates": [],
        }
    if not isinstance(policy, dict):
        raise TimeSeriesExperimentError("model.fine_tuning_eligibility must be a mapping.")
    if not policy.get("enabled", True):
        return hyperparameters, {
            "status": "DISABLED_BY_CONFIGURATION",
            "configured_candidate_count": len(candidates),
            "active_candidate_count": len(candidates),
            "skipped_candidates": [],
        }
    if entity_column not in training_frame:
        raise TimeSeriesExperimentError(
            f"Fine-tuning eligibility requires the {entity_column!r} column."
        )

    minimum_items = policy.get("minimum_item_count_exclusive", 100)
    history_multiple = policy.get("minimum_median_history_multiple", 3)
    if (
        not isinstance(minimum_items, int)
        or isinstance(minimum_items, bool)
        or minimum_items < 1
    ):
        raise TimeSeriesExperimentError(
            "fine_tuning_eligibility.minimum_item_count_exclusive must be a positive integer."
        )
    try:
        history_multiple = float(history_multiple)
    except (TypeError, ValueError) as exc:
        raise TimeSeriesExperimentError(
            "fine_tuning_eligibility.minimum_median_history_multiple must be positive."
        ) from exc
    if not math.isfinite(history_multiple) or history_multiple <= 0:
        raise TimeSeriesExperimentError(
            "fine_tuning_eligibility.minimum_median_history_multiple must be positive."
        )

    counts = training_frame.groupby(entity_column, sort=False).size()
    series_count = int(counts.size)
    median_history = float(counts.median()) if not counts.empty else 0.0
    minimum_history_steps = history_multiple * prediction_length
    enough_series = series_count > minimum_items
    enough_history = median_history > minimum_history_steps
    reasons = []
    if not enough_series:
        reasons.append(f"series_count_not_above_{minimum_items}")
    if not enough_history:
        reasons.append(f"median_history_not_above_{minimum_history_steps:g}_steps")

    if enough_series and enough_history:
        return hyperparameters, {
            "status": "ELIGIBLE",
            "series_count": series_count,
            "median_history_steps": median_history,
            "minimum_item_count_exclusive": minimum_items,
            "minimum_median_history_steps_exclusive": minimum_history_steps,
            "configured_candidate_count": len(candidates),
            "active_candidate_count": len(candidates),
            "skipped_candidates": [],
        }

    skipped = []
    active = []
    for index, candidate in enumerate(candidates, start=1):
        if candidate.get("fine_tune", False):
            suffix = candidate.get("ag_args", {}).get("name_suffix")
            skipped.append({
                "candidate": str(suffix or f"{model_name}_{index}"),
                "reason": reasons,
            })
        else:
            active.append(candidate)
    if not active:
        raise TimeSeriesExperimentError(
            "Chronos-2 fine-tuning is ineligible and no zero-shot candidate remains."
        )
    return {**hyperparameters, model_name: active}, {
        "status": "FINE_TUNING_SKIPPED_INSUFFICIENT_DATA",
        "series_count": series_count,
        "median_history_steps": median_history,
        "minimum_item_count_exclusive": minimum_items,
        "minimum_median_history_steps_exclusive": minimum_history_steps,
        "configured_candidate_count": len(candidates),
        "active_candidate_count": len(active),
        "skipped_candidates": skipped,
    }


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




def _static_known_source_columns(static_spec: dict[str, Any]) -> list[str]:
    if not static_spec:
        return []
    columns = [
        str(static_spec.get("regulation_regime_column", "regulation_regime")),
        str(static_spec.get("regulation_regime_status_column", "regulation_regime_status")),
        str(static_spec.get("metadata_available_at_column", "metadata_available_at")),
        str(static_spec.get("metadata_valid_from_column", "metadata_valid_from")),
        str(static_spec.get("metadata_valid_to_column", "metadata_valid_to")),
        str(static_spec.get("metadata_status_column", "metadata_status")),
        str(static_spec.get("regulation_regime_source_ref_column", "regulation_regime_source_ref")),
        str(static_spec.get("regulation_regime_rationale_column", "regulation_regime_classification_rationale")),
        str(static_spec.get("metadata_source_ref_column", "metadata_source_ref")),
        *[str(value) for value in static_spec.get("numeric_columns", [])],
    ]
    return list(dict.fromkeys(columns))


def _past_covariate_provenance_columns(
    frame: pd.DataFrame,
    feature: str,
) -> tuple[str | None, str | None]:
    """Resolve provenance columns from either the legacy source or long-panel schema.

    daily_external_panel emits one observed_at/available_at pair per feature.
    Older panels carry one event_time/available_at pair per source prefix.
    """
    source_id = feature.split("__", 1)[0]
    event_candidates = (
        f"{feature}__observed_at",
        f"{feature}__event_time",
        f"{source_id}__event_time",
    )
    available_candidates = (
        f"{feature}__available_at",
        f"{source_id}__available_at",
    )
    event_column = next((name for name in event_candidates if name in frame.columns), None)
    available_column = next(
        (name for name in available_candidates if name in frame.columns), None
    )
    return event_column, available_column


def _static_known_feature_names(static_spec: dict[str, Any]) -> list[str]:
    if not static_spec:
        return []
    levels = [str(value) for value in static_spec.get("regulation_regime_levels", [])]
    numeric = [str(value) for value in static_spec.get("numeric_columns", [])]
    return (
        [f"plant_regulation_regime__{level}" for level in levels]
        + [f"plant_static__{column}" for column in numeric]
    )


def _expand_static_known_features(
    frame: pd.DataFrame,
    static_spec: dict[str, Any],
    entity_column: str = ID_COLUMN,
    timestamp_column: str = "interval_start",
    timezone: str = "America/Lima",
    *,
    emit_features: bool = True,
) -> tuple[pd.DataFrame, list[str]]:
    """Time-expand verified, vintage-valid plant metadata into known numeric covariates.

    Chronos-2 is not passed AutoGluon's native static_features argument here.
    Instead, the approved metadata is represented as explicitly time-expanded
    known covariates. Historical availability and metadata validity are checked
    at every historical/future timestamp.
    """
    if not static_spec:
        return frame.copy(), []
    result = frame.copy()
    source_columns = _static_known_source_columns(static_spec)
    missing = set(source_columns) - set(result.columns)
    if missing:
        raise TimeSeriesExperimentError(
            f"Static regulation metadata is missing columns: {sorted(missing)}"
        )
    if entity_column not in result or timestamp_column not in result:
        raise TimeSeriesExperimentError(
            f"Static metadata expansion requires {entity_column!r} and {timestamp_column!r}."
        )

    levels = [
        str(value).strip().casefold()
        for value in static_spec.get("regulation_regime_levels", [])
    ]
    if not levels or len(set(levels)) != len(levels) or any(not level for level in levels):
        raise TimeSeriesExperimentError(
            "regulation_regime_levels must be non-empty, unique and normalized."
        )
    regime_column = str(static_spec.get("regulation_regime_column", "regulation_regime"))
    regime = result[regime_column].astype("string").str.strip().str.casefold()
    if regime.isna().any() or not regime.isin(levels).all():
        invalid = sorted(regime.loc[~regime.isin(levels)].dropna().astype(str).unique())
        raise TimeSeriesExperimentError(
            f"Unclassified regulation_regime values: {invalid}"
        )
    status_column = str(
        static_spec.get("regulation_regime_status_column", "regulation_regime_status")
    )
    metadata_status_column = str(
        static_spec.get("metadata_status_column", "metadata_status")
    )
    evidence_columns = [
        str(static_spec.get("regulation_regime_source_ref_column", "regulation_regime_source_ref")),
        str(static_spec.get("regulation_regime_rationale_column", "regulation_regime_classification_rationale")),
        str(static_spec.get("metadata_source_ref_column", "metadata_source_ref")),
    ]
    for column in evidence_columns:
        if result[column].isna().any() or result[column].astype(str).str.strip().eq("").any():
            raise TimeSeriesExperimentError(
                f"Static regulation metadata evidence field {column!r} is missing."
            )
    if not result[status_column].astype(str).str.upper().eq("VERIFIED").all():
        raise TimeSeriesExperimentError("regulation_regime classification is not VERIFIED.")
    if not result[metadata_status_column].astype(str).str.upper().eq("VERIFIED").all():
        raise TimeSeriesExperimentError("Static plant metadata status is not VERIFIED.")
    if result[entity_column].isna().any():
        raise TimeSeriesExperimentError(f"{entity_column} contains null static metadata keys.")

    for column in [
        regime_column,
        *static_spec.get("numeric_columns", []),
        str(static_spec.get("metadata_available_at_column", "metadata_available_at")),
        str(static_spec.get("metadata_valid_from_column", "metadata_valid_from")),
        str(static_spec.get("metadata_valid_to_column", "metadata_valid_to")),
        *evidence_columns,
    ]:
        per_entity = result.groupby(entity_column, sort=False)[column].nunique(dropna=False)
        if per_entity.gt(1).any():
            raise TimeSeriesExperimentError(
                f"Static metadata {column!r} changes within an entity. "
                "Split the entity into separately verified metadata-validity epochs."
            )

    available_column = str(
        static_spec.get("metadata_available_at_column", "metadata_available_at")
    )
    _require_aware_timestamps(result, [available_column])
    metadata_available = pd.to_datetime(result[available_column], utc=True, errors="coerce")
    timestamps = pd.to_datetime(result[timestamp_column], utc=True, errors="coerce")
    if metadata_available.isna().any() or timestamps.isna().any():
        raise TimeSeriesExperimentError("Static metadata or valid-time timestamps are invalid.")
    if "forecast_origin" in result:
        cutoffs = pd.to_datetime(result["forecast_origin"], utc=True, errors="coerce")
    else:
        # AutoGluon future frames use the daily target interval-start timestamp.
        cutoffs = timestamps - pd.Timedelta(1, unit="ns")
    if cutoffs.isna().any() or metadata_available.gt(cutoffs).any():
        raise TimeSeriesExperimentError(
            "Plant metadata was published after a historical/future forecast origin."
        )

    local_dates = timestamps.dt.tz_convert(timezone).dt.date
    valid_from_column = str(
        static_spec.get("metadata_valid_from_column", "metadata_valid_from")
    )
    valid_to_column = str(static_spec.get("metadata_valid_to_column", "metadata_valid_to"))
    valid_from = pd.to_datetime(result[valid_from_column], errors="coerce").dt.date
    valid_to = pd.to_datetime(result[valid_to_column], errors="coerce").dt.date
    invalid_validity = (
        valid_from.isna()
        | valid_to.isna()
        | valid_from.gt(local_dates)
        | valid_to.lt(local_dates)
        | valid_from.gt(valid_to)
    )
    if invalid_validity.any():
        raise TimeSeriesExperimentError(
            "Plant metadata validity does not cover every historical/future timestamp."
        )

    if not emit_features:
        return result, []

    for level in levels:
        result[f"plant_regulation_regime__{level}"] = regime.eq(level).astype(float)
    for column in static_spec.get("numeric_columns", []):
        numeric = pd.to_numeric(result[column], errors="coerce")
        if numeric.isna().any() or not np.isfinite(numeric.to_numpy(dtype=float)).all():
            raise TimeSeriesExperimentError(
                f"Static numeric metadata {column!r} must be complete and finite."
            )
        if (numeric <= 0).any():
            raise TimeSeriesExperimentError(
                f"Static numeric metadata {column!r} must be strictly positive."
            )
        result[f"plant_static__{column}"] = numeric.astype(float)
    return result, _static_known_feature_names(static_spec)


def _build_native_static_feature_table(
    frame: pd.DataFrame,
    static_spec: dict[str, Any],
    *,
    entity_column: str = ID_COLUMN,
) -> pd.DataFrame:
    """Build AutoGluon native static_features, one verified row per item_id.

    Required technical attributes are never imputed. Optional attributes are
    included only when complete and constant within every entity.
    """
    regime_column = str(static_spec.get("regulation_regime_column", "regulation_regime"))
    required_numeric = [str(value) for value in static_spec.get("numeric_columns", [])]
    required_categories = [regime_column]
    declared_optional_numeric = [
        str(value) for value in static_spec.get("optional_numeric_columns", [])
    ]
    declared_optional_categories = [
        str(value) for value in static_spec.get("optional_categorical_columns", [])
    ]
    optional_numeric = [
        column for column in declared_optional_numeric if column in frame.columns
    ]
    optional_categories = [
        column for column in declared_optional_categories if column in frame.columns
    ]

    for column in [*required_categories, *required_numeric]:
        if column not in frame:
            raise TimeSeriesExperimentError(
                f"Native static feature source column is missing: {column!r}."
            )
        if frame[column].isna().any():
            raise TimeSeriesExperimentError(
                f"Required native static feature {column!r} contains missing values."
            )

    selected_categories = list(required_categories)
    selected_numeric = list(required_numeric)
    skipped_optional: dict[str, str] = {
        column: "NOT_PRESENT_IN_TRAINING_PANEL"
        for column in declared_optional_categories + declared_optional_numeric
        if column not in frame.columns
    }
    for column in optional_categories + optional_numeric:
        values = frame[column]
        if values.isna().any():
            skipped_optional[column] = "INCOMPLETE_OPTIONAL_STATIC_NOT_IMPUTED"
            continue
        if frame.groupby(entity_column, sort=False)[column].nunique(dropna=False).gt(1).any():
            skipped_optional[column] = "CHANGES_WITHIN_ENTITY_REQUIRES_VALIDITY_EPOCH"
            continue
        if column in optional_categories:
            selected_categories.append(column)
        else:
            selected_numeric.append(column)

    selected = list(dict.fromkeys([*selected_categories, *selected_numeric]))
    missing = set([entity_column, *selected]) - set(frame.columns)
    if missing:
        raise TimeSeriesExperimentError(
            f"Native static feature table is missing columns: {sorted(missing)}."
        )
    changing = [
        column for column in selected
        if frame.groupby(entity_column, sort=False)[column].nunique(dropna=False).gt(1).any()
    ]
    if changing:
        raise TimeSeriesExperimentError(
            "Native static features must be constant within each item_id; "
            f"split entities into validity epochs: {changing}."
        )

    static = (
        frame[[entity_column, *selected]]
        .drop_duplicates(subset=[entity_column])
        .rename(columns={entity_column: "item_id"})
        .sort_values("item_id")
        .reset_index(drop=True)
    )
    for column in selected_categories:
        static[f"static__{column}"] = (
            static.pop(column).astype("string").str.strip().astype("category")
        )
    for column in selected_numeric:
        numeric = pd.to_numeric(static.pop(column), errors="coerce")
        values = numeric.to_numpy(dtype=float)
        if numeric.isna().any() or not np.isfinite(values).all() or (values <= 0).any():
            raise TimeSeriesExperimentError(
                f"Native static numeric feature {column!r} must be finite and positive."
            )
        static[f"static__{column}"] = numeric.astype(float)

    static.attrs["skipped_optional_features"] = skipped_optional
    static.attrs["static_feature_columns"] = [
        column for column in static.columns if column != "item_id"
    ]
    return static


def quality_control_panel(
    frame: pd.DataFrame,
    config: dict[str, Any],
) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """Audit a canonical panel without dropping, sorting away, or imputing observations.

    Calendar rows must already exist for every entity/date. Missing measurements remain
    NaN and are reported; any missing target or selected past feature blocks model fitting.
    """
    project = config.get("project", {})
    target_cfg = config.get("target", {})
    covariates = config.get("covariates", {})
    target = str(target_cfg.get("variable", ""))
    timestamp = str(target_cfg.get("timestamp_column", "interval_start"))
    start_col = str(target_cfg.get("interval_start_column", "interval_start"))
    end_col = str(target_cfg.get("interval_end_column", "interval_end"))
    origin_col = str(target_cfg.get("forecast_origin_column", "forecast_origin"))
    available_col = str(target_cfg.get("target_available_at_column", "target_available_at"))
    frequency = str(project.get("target_frequency", "1D"))
    timezone = str(project.get("timezone", "America/Lima"))
    past_features = list(covariates.get("past", {}).get("selected", []))
    static_spec = covariates.get("known", {}).get("static_metadata", {})
    static_source_columns = _static_known_source_columns(static_spec)
    report: dict[str, Any] = {
        "status": "FAIL",
        "frequency": frequency,
        "timezone": timezone,
        "target": target,
        "input_rows": int(len(frame)),
        "entities": 0,
        "checks": {},
        "scientific_gates": config.get("scientific_gates", {}),
        "blocking_issues": [],
        "warnings": [],
        "policy": {
            "preserve_all_calendar_rows": True,
            "drop_rows": False,
            "impute_target": False,
            "impute_past_covariates": False,
            "missing_target_or_selected_past_covariate_blocks_training": True,
        },
    }
    diagnostics = pd.DataFrame()
    calendar_gaps = pd.DataFrame()
    required = {
        ID_COLUMN, timestamp, start_col, end_col, origin_col,
        available_col, target, *past_features, *static_source_columns,
    }
    if frequency == "1D":
        required.update({
            "operation_start_date",
            "operation_end_date",
            "operation_window_status",
            "operation_window_source_ref",
        })
    missing_columns = sorted(required - set(frame.columns))
    if missing_columns:
        report["blocking_issues"].append(
            f"missing_required_columns:{','.join(missing_columns)}"
        )
        report["checks"]["required_columns"] = {
            "status": "FAIL", "missing": missing_columns
        }
        return report, diagnostics, calendar_gaps

    data = frame.copy()
    data[ID_COLUMN] = data[ID_COLUMN].astype("string")
    if data[ID_COLUMN].isna().any() or data[ID_COLUMN].str.strip().eq("").any():
        report["blocking_issues"].append("null_or_empty_entity_id")
    base_time_columns = [timestamp, start_col, end_col, origin_col]
    try:
        _require_aware_timestamps(data, base_time_columns)
    except TimeSeriesExperimentError as exc:
        report["blocking_issues"].append(f"invalid_timestamp_timezone:{exc}")
    for column in base_time_columns:
        data[column] = pd.to_datetime(data[column], utc=True, errors="coerce")
    invalid_time_count = int(data[base_time_columns].isna().any(axis=1).sum())
    invalid_timezone = any(
        issue.startswith("invalid_timestamp_timezone:")
        for issue in report["blocking_issues"]
    )
    report["checks"]["timestamp_validity"] = {
        "status": "PASS" if invalid_time_count == 0 and not invalid_timezone else "FAIL",
        "rows_with_invalid_timestamps": invalid_time_count,
        "timezone_aware_offsets_verified": not invalid_timezone,
    }
    if invalid_time_count:
        report["blocking_issues"].append("null_or_invalid_panel_timestamps")

    if invalid_time_count == 0:
        interval = _frequency_delta(frequency)
        duration_bad = ~data[end_col].sub(data[start_col]).eq(interval)
        timestamp_bad = ~data[timestamp].eq(data[start_col if target_cfg.get(
            "timestamp_semantics"
        ) == "interval_start" else end_col])
        origin_bad = ~data[origin_col].eq(data[start_col] - pd.Timedelta(1, unit="ns"))
        report["checks"]["interval_contract"] = {
            "status": "PASS" if not (duration_bad | timestamp_bad | origin_bad).any() else "FAIL",
            "wrong_interval_duration_rows": int(duration_bad.sum()),
            "timestamp_semantics_mismatch_rows": int(timestamp_bad.sum()),
            "forecast_origin_mismatch_rows": int(origin_bad.sum()),
        }
        if (duration_bad | timestamp_bad | origin_bad).any():
            report["blocking_issues"].append("interval_or_forecast_origin_contract_violation")

        if frequency == "1D":
            local = data[start_col].dt.tz_convert(timezone)
            non_midnight = (
                local.dt.hour.ne(0) | local.dt.minute.ne(0)
                | local.dt.second.ne(0) | local.dt.microsecond.ne(0)
                | local.dt.nanosecond.ne(0)
            )
            report["checks"]["daily_local_midnight"] = {
                "status": "PASS" if not non_midnight.any() else "FAIL",
                "non_midnight_rows": int(non_midnight.sum()),
            }
            if non_midnight.any():
                report["blocking_issues"].append("daily_timestamps_not_local_midnight")

    if frequency == "1D":
        operation_status = data["operation_window_status"].astype(str).str.upper()
        operation_ref = data["operation_window_source_ref"].astype("string").str.strip()
        invalid_operation_source = (
            ~operation_status.eq("VERIFIED")
            | operation_ref.isna()
            | operation_ref.eq("")
        )
        changing_operation_source = any(
            data.groupby(ID_COLUMN, sort=False)[column].nunique(dropna=False).gt(1).any()
            for column in ("operation_window_status", "operation_window_source_ref")
        )
        if invalid_operation_source.any() or changing_operation_source:
            report["blocking_issues"].append("unverified_operating_window_source")
            report["checks"]["operating_window_source"] = {
                "status": "FAIL",
                "unverified_rows": int(invalid_operation_source.sum()),
                "source_or_status_changes_within_entity": bool(changing_operation_source),
            }
        else:
            report["checks"]["operating_window_source"] = {
                "status": "PASS",
                "unique_source_refs": sorted(operation_ref.unique().tolist()),
                "one_source_record_per_entity": True,
            }

    if static_spec:
        try:
            delivery_mode = str(
                static_spec.get("delivery_mode", "time_expanded_known")
            )
            if delivery_mode not in {"time_expanded_known", "native_static"}:
                raise TimeSeriesExperimentError(
                    "static_metadata.delivery_mode must be time_expanded_known or native_static."
                )
            _, static_feature_names = _expand_static_known_features(
                data,
                static_spec,
                entity_column=ID_COLUMN,
                timestamp_column=timestamp,
                timezone=timezone,
                emit_features=delivery_mode == "time_expanded_known",
            )
            if delivery_mode == "native_static":
                _build_native_static_feature_table(data, static_spec, entity_column=ID_COLUMN)
            report["checks"]["static_regulation_metadata"] = {
                "status": "PASS",
                "regulation_regime_levels": static_spec.get("regulation_regime_levels", []),
                "generated_known_covariates": static_feature_names,
                "numeric_static_columns": static_spec.get("numeric_columns", []),
                "vintage_checked_against_forecast_origin": True,
                "validity_period_checked_for_each_target_date": True,
            }
        except TimeSeriesExperimentError as exc:
            report["checks"]["static_regulation_metadata"] = {
                "status": "FAIL",
                "reason": str(exc),
            }
            report["blocking_issues"].append(
                f"invalid_static_regulation_metadata:{exc}"
            )

    duplicate_count = int(data.duplicated([ID_COLUMN, timestamp], keep=False).sum())
    report["checks"]["duplicate_entity_timestamp"] = {
        "status": "PASS" if duplicate_count == 0 else "FAIL",
        "duplicate_rows": duplicate_count,
    }
    if duplicate_count:
        report["blocking_issues"].append("duplicate_entity_timestamp")

    gap_rows: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    if invalid_time_count == 0:
        interval = _frequency_delta(frequency)
        for entity, group in data.groupby(ID_COLUMN, sort=True, dropna=False):
            observed = pd.DatetimeIndex(group[timestamp].dropna().sort_values().unique())
            if observed.empty:
                continue
            if frequency == "1D":
                starts = group["operation_start_date"].dropna().astype(str).unique()
                ends = group["operation_end_date"].dropna().astype(str).unique()
                if len(starts) != 1 or len(ends) != 1:
                    report["blocking_issues"].append(
                        f"invalid_operating_window_metadata:{entity}"
                    )
                    expected = pd.date_range(observed.min(), observed.max(), freq=interval)
                else:
                    start_date = pd.Timestamp(starts[0]).date()
                    end_date = pd.Timestamp(ends[0]).date()
                    if end_date < start_date:
                        report["blocking_issues"].append(
                            f"invalid_operating_window_metadata:{entity}"
                        )
                        expected = pd.date_range(observed.min(), observed.max(), freq=interval)
                    else:
                        expected_start = pd.Timestamp(start_date, tz=timezone).tz_convert("UTC")
                        expected_end = pd.Timestamp(end_date, tz=timezone).tz_convert("UTC")
                        expected = pd.date_range(expected_start, expected_end, freq=interval)
            else:
                expected = pd.date_range(observed.min(), observed.max(), freq=interval)
            missing_dates = expected.difference(observed)
            outside_dates = observed.difference(expected)
            for missing_timestamp in missing_dates:
                gap_rows.append({
                    "entity_id": str(entity),
                    timestamp: missing_timestamp.isoformat(),
                    "gap_type": "missing_calendar_row",
                })
            for outside_timestamp in outside_dates:
                gap_rows.append({
                    "entity_id": str(entity),
                    timestamp: outside_timestamp.isoformat(),
                    "gap_type": "timestamp_outside_operating_window",
                })
            coverage.append({
                "entity_id": str(entity),
                "first_timestamp": observed.min().isoformat(),
                "last_timestamp": observed.max().isoformat(),
                "operating_start_date": (
                    str(group["operation_start_date"].iloc[0])
                    if "operation_start_date" in group else None
                ),
                "operating_end_date": (
                    str(group["operation_end_date"].iloc[0])
                    if "operation_end_date" in group else None
                ),
                "observed_rows": int(len(observed)),
                "expected_rows": int(len(expected)),
                "missing_calendar_rows": int(len(missing_dates)),
                "outside_operating_window_rows": int(len(outside_dates)),
                "calendar_coverage_fraction": (
                    float(len(observed.intersection(expected)) / len(expected))
                    if len(expected) else 0.0
                ),
            })
    calendar_gaps = pd.DataFrame(gap_rows)
    missing_calendar_rows = int(
        calendar_gaps["gap_type"].eq("missing_calendar_row").sum()
    ) if not calendar_gaps.empty else 0
    outside_calendar_rows = int(
        calendar_gaps["gap_type"].eq("timestamp_outside_operating_window").sum()
    ) if not calendar_gaps.empty else 0
    report["entities"] = int(data[ID_COLUMN].nunique(dropna=True))
    report["calendar_coverage_by_entity"] = coverage
    report["checks"]["continuous_calendar_spine"] = {
        "status": "PASS" if missing_calendar_rows == 0 and outside_calendar_rows == 0 else "FAIL",
        "missing_calendar_rows": missing_calendar_rows,
        "outside_operating_window_rows": outside_calendar_rows,
        "calendar_rows_are_inserted_automatically": False,
        "operating_window_is_source_approved": frequency != "1D" or "operation_start_date" in data,
    }
    if missing_calendar_rows:
        report["blocking_issues"].append("calendar_spine_has_missing_timestamps")
    if outside_calendar_rows:
        report["blocking_issues"].append("calendar_rows_outside_operating_window")
    if any(
        issue.startswith("invalid_operating_window_metadata:")
        for issue in report["blocking_issues"]
    ):
        report["blocking_issues"].append("invalid_operating_window_metadata")

    # Target missingness is measured, not repaired. A missing target label is never zero.
    target_raw = data[target]
    target_numeric = pd.to_numeric(target_raw, errors="coerce")
    target_missing = target_raw.isna() | target_numeric.isna()
    target_nonfinite = (~target_missing) & ~np.isfinite(target_numeric.to_numpy(dtype=float))
    target_negative = (~target_missing) & target_numeric.lt(0)
    target_missing_count = int(target_missing.sum())
    report["target_quality"] = {
        "observed_values": int((~target_missing).sum()),
        "missing_or_non_numeric": target_missing_count,
        "missing_fraction": float(target_missing.mean()) if len(data) else 1.0,
        "non_finite_values": int(target_nonfinite.sum()),
        "negative_values": int(target_negative.sum()),
        "imputation_applied": False,
    }
    if target_nonfinite.any() or target_negative.any():
        report["blocking_issues"].append("target_has_nonfinite_or_negative_values")
    report["checks"]["target_numeric_and_physical"] = {
        "status": "PASS" if not (target_nonfinite.any() or target_negative.any()) else "FAIL",
        "non_finite_rows": int(target_nonfinite.sum()),
        "negative_rows": int(target_negative.sum()),
    }
    if target_missing_count:
        report["blocking_issues"].append("target_missingness_blocks_training")

    target_available = data[available_col]
    if target_available.notna().any():
        try:
            aware_values = target_available.dropna()
            if not all(pd.Timestamp(value).tzinfo is not None for value in aware_values):
                raise ValueError("target_available_at contains timezone-naive values")
            target_available = pd.to_datetime(target_available, utc=True, errors="coerce")
        except (TypeError, ValueError) as exc:
            report["blocking_issues"].append(f"invalid_target_availability_timestamp:{exc}")
            target_available = pd.Series(pd.NaT, index=data.index, dtype="datetime64[ns, UTC]")
    else:
        target_available = pd.Series(pd.NaT, index=data.index, dtype="datetime64[ns, UTC]")
    observed_target = ~target_missing
    missing_label_availability = observed_target & target_available.isna()
    early_label_availability = (
        observed_target & target_available.notna() & target_available.lt(data[end_col])
    )
    report["checks"]["target_availability"] = {
        "status": "PASS" if not (
            missing_label_availability | early_label_availability
        ).any() else "FAIL",
        "observed_targets_without_available_at": int(missing_label_availability.sum()),
        "available_at_before_interval_end": int(early_label_availability.sum()),
    }
    if (missing_label_availability | early_label_availability).any():
        report["blocking_issues"].append("target_availability_contract_violation")

    diagnostics = data[[ID_COLUMN, timestamp]].copy()
    diagnostics["target_missing"] = target_missing.to_numpy()
    selected_missing = pd.Series(False, index=data.index)
    feature_missing_counts: dict[str, int] = {}
    feature_nonfinite_counts: dict[str, int] = {}
    for feature in past_features:
        raw_values = data[feature]
        numeric = pd.to_numeric(raw_values, errors="coerce")
        missing = raw_values.isna() | numeric.isna()
        nonfinite = (~missing) & ~np.isfinite(numeric.to_numpy(dtype=float))
        feature_missing_counts[feature] = int(missing.sum())
        feature_nonfinite_counts[feature] = int(nonfinite.sum())
        selected_missing |= missing
        diagnostics[f"missing__{feature}"] = missing.to_numpy()
        if nonfinite.any():
            report["blocking_issues"].append(f"nonfinite_covariate:{feature}")
        lowered = feature.lower()
        if any(token in lowered for token in ("streamflow", "precipitation")):
            negative = (~missing) & numeric.lt(0)
            if negative.any():
                report["blocking_issues"].append(
                    f"negative_physically_invalid_covariate:{feature}"
                )
    report["checks"]["past_covariates_numeric_and_physical"] = {
        "status": "FAIL" if any(feature_nonfinite_counts.values()) or any(
            issue.startswith("negative_physically_invalid_covariate:")
            for issue in report["blocking_issues"]
        ) else "PASS",
        "nonfinite_by_feature": feature_nonfinite_counts,
    }
    per_entity_coverage = []
    for entity, group in data.groupby(ID_COLUMN, sort=True, dropna=False):
        entity_record: dict[str, Any] = {
            "entity_id": str(entity),
            "rows": int(len(group)),
            "target_missing_fraction": float(target_missing.loc[group.index].mean()),
        }
        for feature in past_features:
            numeric_values = pd.to_numeric(group[feature], errors="coerce")
            entity_record[f"missing_fraction__{feature}"] = float(numeric_values.isna().mean())
        per_entity_coverage.append(entity_record)
    report["past_covariate_quality"] = {
        "missing_by_feature": feature_missing_counts,
        "nonfinite_by_feature": feature_nonfinite_counts,
        "rows_with_any_selected_missing": int(selected_missing.sum()),
        "imputation_applied": False,
        "per_entity_coverage": per_entity_coverage,
    }
    if selected_missing.any():
        report["blocking_issues"].append("selected_past_covariate_missingness_blocks_training")

    source_quality: dict[str, Any] = {}
    for feature in past_features:
        event_column, available_column = _past_covariate_provenance_columns(data, feature)
        if event_column is None or available_column is None:
            report["blocking_issues"].append(
                f"missing_source_provenance_columns:{feature}"
            )
            continue
        has_value = data[feature].notna()
        if not has_value.any():
            source_quality[feature] = {
                "rows_with_values": 0,
                "missing_provenance_rows": 0,
                "future_event_time_rows": 0,
                "late_publication_rows": 0,
                "event_time_column": event_column,
                "available_at_column": available_column,
            }
            continue
        try:
            _require_aware_timestamps(
                data.loc[has_value], [event_column, available_column]
            )
            event_time = pd.to_datetime(data[event_column], utc=True, errors="coerce")
            available_at = pd.to_datetime(data[available_column], utc=True, errors="coerce")
        except (TypeError, ValueError, TimeSeriesExperimentError) as exc:
            report["blocking_issues"].append(
                f"invalid_source_provenance:{feature}:{exc}"
            )
            continue
        missing_provenance = has_value & (event_time.isna() | available_at.isna())
        future_event = has_value & event_time.notna() & event_time.gt(data[origin_col])
        late_publication = has_value & available_at.notna() & available_at.gt(data[origin_col])
        if missing_provenance.any():
            report["blocking_issues"].append(f"missing_source_provenance:{feature}")
        if future_event.any():
            report["blocking_issues"].append(f"future_event_time:{feature}")
        if late_publication.any():
            report["blocking_issues"].append(f"late_available_at:{feature}")
        source_quality[feature] = {
            "rows_with_values": int(has_value.sum()),
            "missing_provenance_rows": int(missing_provenance.sum()),
            "future_event_time_rows": int(future_event.sum()),
            "late_publication_rows": int(late_publication.sum()),
            "event_time_column": event_column,
            "available_at_column": available_column,
        }

    report["source_provenance_quality"] = source_quality
    report["checks"]["source_provenance_and_causality"] = {
        "status": "FAIL" if any(
            item.startswith((
                "missing_source_provenance", "invalid_source_provenance",
                "future_event_time", "late_available_at",
                "missing_source_provenance_columns",
            ))
            for item in report["blocking_issues"]
        ) else "PASS",
    }
    diagnostics["any_selected_past_covariate_missing"] = selected_missing.to_numpy()
    diagnostics["model_row_has_missing_required_value"] = (
        target_missing | selected_missing
    ).to_numpy()

    fatal_prefixes = (
        "missing_required_columns", "null_or_empty_entity_id",
        "invalid_timestamp_timezone", "null_or_invalid_panel_timestamps",
        "interval_or_forecast_origin_contract_violation",
        "daily_timestamps_not_local_midnight", "duplicate_entity_timestamp",
        "calendar_spine_has_missing_timestamps",
        "calendar_rows_outside_operating_window",
        "invalid_operating_window_metadata",
        "unverified_operating_window_source",
        "invalid_static_regulation_metadata",
        "target_has_nonfinite_or_negative_values",
        "invalid_target_availability_timestamp",
        "target_availability_contract_violation",
        "nonfinite_covariate", "negative_physically_invalid_covariate",
        "missing_source_provenance", "invalid_source_provenance",
        "future_event_time", "late_available_at",
    )
    fatal = any(issue.startswith(fatal_prefixes) for issue in report["blocking_issues"])
    report["status"] = "FAIL" if fatal else (
        "HOLD" if report["blocking_issues"] else "PASS"
    )
    report["model_ready"] = report["status"] == "PASS"
    report["rows_preserved"] = int(len(data))
    report["rows_dropped"] = 0
    report["blocking_issues"] = sorted(set(report["blocking_issues"]))
    return report, diagnostics, calendar_gaps


def _persist_quality_control(
    project_root: Path,
    report: dict[str, Any],
    diagnostics: pd.DataFrame,
    calendar_gaps: pd.DataFrame,
    report_root: str = "outputs/quality_control_daily",
) -> dict[str, str]:
    """Persist unique, non-overwriting QC artifacts for every attempted model run."""
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output = (project_root / report_root / run_id).resolve()
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "quality_control_report.json"
    diagnostics_path = output / "row_missingness.csv"
    gaps_path = output / "calendar_gaps.csv"
    diagnostics.to_csv(diagnostics_path, index=False)
    calendar_gaps.to_csv(gaps_path, index=False)
    report["artifacts"] = {
        "report": str(report_path),
        "row_missingness": str(diagnostics_path),
        "calendar_gaps": str(gaps_path),
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return report["artifacts"]


def predeclared_horizons(config: dict[str, Any]) -> tuple[list[int], list[int]]:
    """Return required and optional horizons after validating the profile contract."""
    project = config.get("project", {})
    required = list(
        project.get("forecast_horizon_steps")
        or project.get("sensitivity_horizons_steps")
        or [config.get("model", {}).get("prediction_length_steps", 1)]
    )
    optional = list(project.get("optional_forecast_horizon_steps", []))
    combined = required + optional
    if (
        not required
        or any(not isinstance(value, int) or isinstance(value, bool) or value < 1
               for value in combined)
        or len(set(combined)) != len(combined)
    ):
        raise TimeSeriesExperimentError(
            "Required and optional predeclared horizons must be positive, unique integers."
        )
    return required, optional


def resolve_anchor_horizon(
    config: dict[str, Any],
    prediction_length_steps: int,
    anchor_horizon_steps: int | None = None,
) -> int:
    """Resolve the shared holdout window for one prediction horizon."""
    required, optional = predeclared_horizons(config)
    allowed = required + optional
    configured = config.get("validation", {}).get("common_origin_horizon_steps")
    default = max([prediction_length_steps, *required])
    anchor = int(
        anchor_horizon_steps
        if anchor_horizon_steps is not None
        else max(default, int(configured)) if configured is not None
        else default
    )
    if anchor not in allowed and anchor != prediction_length_steps:
        raise TimeSeriesExperimentError(
            f"anchor_horizon_steps={anchor} is not in the preconfigured horizon set {allowed!r}."
        )
    if prediction_length_steps > anchor:
        raise TimeSeriesExperimentError(
            f"prediction_length_steps={prediction_length_steps} exceeds "
            f"common_origin_horizon_steps={anchor}."
        )
    return anchor


OPTIONAL_HORIZON_SUPPORT_ERROR_TOKENS = (
    "do not cover the common",
    "eligible training steps; minimum_training_steps=",
    "No causally available training history for test entities",
    "has no target label available at the common forecast origin",
    "has an incomplete training timeline after label-availability filtering",
)


def aggregate_required_horizon_statuses(results: list[dict[str, Any]]) -> str:
    """Aggregate required-horizon outcomes without hiding scientific or runtime blockers."""
    if not results:
        raise TimeSeriesExperimentError("At least one required horizon result is required.")
    statuses = [str(item.get("status", "BLOCKED")).upper() for item in results]
    if all(status == "COMPLETED" for status in statuses):
        return "COMPLETED"
    if any(status == "FAIL" for status in statuses):
        return "FAIL"
    if any(status == "BLOCKED" for status in statuses):
        return "BLOCKED"
    if any(status == "HOLD" for status in statuses):
        return "HOLD"
    return "BLOCKED"


def is_common_horizon_support_error(error: BaseException) -> bool:
    """Return whether a longer common evaluation window is unsupported by the panel."""
    message = str(error)
    return any(token.casefold() in message.casefold()
               for token in OPTIONAL_HORIZON_SUPPORT_ERROR_TOKENS)


def _select_common_origin_holdout(
    data: pd.DataFrame,
    horizon: int,
    anchor_horizon: int,
    timestamp_column: str,
) -> pd.DataFrame:
    """Select the first H days of one shared maximum-horizon evaluation window."""
    if horizon < 1 or anchor_horizon < horizon:
        raise TimeSeriesExperimentError(
            "Evaluation horizon must be positive and no longer than the common-origin anchor."
        )
    short_entities = [
        str(entity) for entity, group in data.groupby(ID_COLUMN, sort=False)
        if len(group) < anchor_horizon
    ]
    if short_entities:
        raise TimeSeriesExperimentError(
            f"Entities do not cover the common {anchor_horizon}-step evaluation window: "
            f"{short_entities}."
        )
    anchor_block = data.groupby(ID_COLUMN, sort=False).tail(anchor_horizon)
    test = (
        anchor_block.groupby(ID_COLUMN, sort=False)
        .head(horizon)
        .sort_values([ID_COLUMN, timestamp_column])
        .reset_index(drop=True)
    )
    first_times = test.groupby(ID_COLUMN, sort=False)[timestamp_column].first()
    full_windows = test.groupby(ID_COLUMN, sort=False)[timestamp_column].apply(
        lambda values: tuple(values)
    )
    if first_times.nunique() != 1 or full_windows.nunique() != 1:
        raise TimeSeriesExperimentError(
            "All entities must share the same aligned holdout timestamps and common origin."
        )
    return test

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
    model_name = str(model_config.get("model", "Chronos2"))
    supported_models = {"Chronos2", "TemporalFusionTransformer"}
    if model_name not in supported_models:
        raise TimeSeriesExperimentError(
            f"Unsupported model {model_name!r}; supported P02 model profiles are "
            f"{sorted(supported_models)}."
        )
    if str(model_config.get("frequency", "")) != frequency:
        raise TimeSeriesExperimentError("model.frequency must equal project.target_frequency.")
    horizon = int(model_config.get("prediction_length_steps", 0))
    if horizon < 1:
        raise TimeSeriesExperimentError("prediction_length_steps must be positive.")

    covariates = config.get("covariates", {})
    past_features = list(covariates.get("past", {}).get("selected", []))
    known_config = covariates.get("known", {})
    known_features = list(known_config.get("deterministic", []))
    static_spec = known_config.get("static_metadata", {})
    static_delivery_mode = str(
        static_spec.get("delivery_mode", "time_expanded_known")
    ) if static_spec else "none"
    if model_name == "Chronos2" and static_delivery_mode not in {"none", "time_expanded_known"}:
        raise TimeSeriesExperimentError(
            "Chronos2 P02 profile requires time_expanded_known static delivery; "
            "Chronos2 does not consume AutoGluon native static_features."
        )
    if model_name == "TemporalFusionTransformer" and static_delivery_mode not in {"none", "native_static"}:
        raise TimeSeriesExperimentError(
            "TemporalFusionTransformer P02 profile requires native_static delivery when "
            "technical-sheet static metadata is configured."
        )
    static_source_columns = _static_known_source_columns(static_spec)
    external_known = list(known_config.get("external_selected", []))
    # Target history is already part of the AutoGluon TimeSeries item series.
    # External past covariates are optional and are enabled only after their
    # source identity, unit, crosswalk and as-of availability have been approved.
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
        *static_source_columns,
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

    for feature in past_features:
        event_column, available_column = _past_covariate_provenance_columns(data, feature)
        if event_column is None or available_column is None:
            raise TimeSeriesExperimentError(
                f"{feature}: selected past covariate requires per-feature observed_at/"
                "available_at or legacy source event_time/available_at provenance."
            )
        source_values_present = data[feature].notna()
        if not source_values_present.any():
            continue
        subset = data.loc[source_values_present]
        _require_aware_timestamps(subset, [event_column, available_column])
        event_time = pd.to_datetime(data[event_column], utc=True, errors="coerce")
        available_at = pd.to_datetime(data[available_column], utc=True, errors="coerce")
        if event_time.loc[source_values_present].isna().any() or available_at.loc[
            source_values_present
        ].isna().any():
            raise TimeSeriesExperimentError(
                f"{feature}: a selected past value has no observed_at/available_at provenance."
            )
        if (
            available_at.loc[source_values_present]
            > data.loc[source_values_present, forecast_origin_column]
        ).any():
            raise TimeSeriesExperimentError(
                f"{feature}: a selected past covariate was published after its forecast_origin."
            )
        if (
            event_time.loc[source_values_present]
            > data.loc[source_values_present, forecast_origin_column]
        ).any():
            raise TimeSeriesExperimentError(
                f"{feature}: a selected past covariate has event_time after forecast_origin."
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
    data, static_feature_names = _expand_static_known_features(
        data,
        static_spec,
        entity_column=ID_COLUMN,
        timestamp_column=timestamp_column,
        timezone=str(config.get("project", {}).get("timezone", "America/Lima")),
        emit_features=static_delivery_mode == "time_expanded_known",
    )
    if static_delivery_mode == "native_static":
        _build_native_static_feature_table(data, static_spec, entity_column=ID_COLUMN)
    known_features.extend(static_feature_names)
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


def _annotate_and_select_horizon_lead(
    predictions: pd.DataFrame,
    horizon: int,
    *,
    entity_column: str = ID_COLUMN,
    timestamp_column: str = AG_TIME_COLUMN,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Annotate the full forecast path and isolate exactly the requested lead time.

    A D+H model predicts all H intermediate daily steps. Scientific metrics for D+H
    must score only step H, not average D+1 through D+H.
    """
    if not isinstance(horizon, int) or isinstance(horizon, bool) or horizon < 1:
        raise TimeSeriesExperimentError("Evaluation horizon must be a positive integer.")
    missing = {entity_column, timestamp_column} - set(predictions.columns)
    if missing:
        raise TimeSeriesExperimentError(
            f"Forecast table is missing horizon-selection columns: {sorted(missing)}"
        )
    ordered = predictions.sort_values(
        [entity_column, timestamp_column]
    ).reset_index(drop=True).copy()
    counts = ordered.groupby(entity_column, sort=False).size()
    if counts.empty or not counts.eq(horizon).all():
        raise TimeSeriesExperimentError(
            f"Every entity must have exactly {horizon} forecast rows to score D+{horizon}."
        )
    ordered["lead_time_step"] = (
        ordered.groupby(entity_column, sort=False).cumcount() + 1
    )
    ordered["is_evaluation_lead"] = ordered["lead_time_step"].eq(horizon)
    evaluated = ordered.loc[ordered["is_evaluation_lead"]].copy().reset_index(drop=True)
    if len(evaluated) != len(counts) or evaluated[entity_column].nunique() != len(counts):
        raise TimeSeriesExperimentError(
            f"Expected exactly one D+{horizon} evaluation row per entity."
        )
    return ordered, evaluated


def run_experiment(
    config_path: str | Path,
    prediction_length_steps: int | None = None,
    anchor_horizon_steps: int | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Fit one AutoGluon-TimeSeries profile with a common-origin chronological holdout."""
    started = time.monotonic()
    config_path = Path(config_path).resolve()
    config = load_config(config_path)
    if prediction_length_steps is not None:
        required_horizons, optional_horizons = predeclared_horizons(config)
        allowed_horizons = required_horizons + optional_horizons
        if prediction_length_steps not in allowed_horizons:
            raise TimeSeriesExperimentError(
                f"prediction_length_steps={prediction_length_steps} is not in the "
                f"preconfigured horizon set {allowed_horizons!r}."
            )
        config.setdefault("model", {})["prediction_length_steps"] = prediction_length_steps
    gates = config.get("scientific_gates", {})
    failed_gates = [name for name in REQUIRED_GATES if gates.get(name) is not True]
    project_root = config_path.parent.parent
    training_table = config.get("data", {}).get("training_table")
    if not training_table and failed_gates:
        return {
            "status": "HOLD",
            "reason": "scientific_authorization_unresolved",
            "unmet_gates": failed_gates,
            "target": config.get("target", {}).get("variable"),
            "quality_control": {"status": "NOT_RUN_NO_TRAINING_TABLE"},
            "metrics": None,
        }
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
    training_table = config.get("data", {}).get("training_table")
    dataset_path = (project_root / training_table).resolve() if training_table else None
    if dataset_path is None or not dataset_path.is_file():
        if failed_gates:
            return {
                "status": "HOLD",
                "reason": "scientific_authorization_unresolved",
                "unmet_gates": failed_gates,
                "target": target,
                "quality_control": {"status": "NOT_RUN_NO_TRAINING_TABLE"},
                "metrics": None,
            }
        raise TimeSeriesExperimentError(
            f"Training table not found or not configured: {dataset_path}"
        )

    raw = pd.read_csv(dataset_path)
    qc_config = config.get("quality_control", {})
    qc_report, qc_diagnostics, qc_gaps = quality_control_panel(raw, config)
    qc_artifacts = _persist_quality_control(
        project_root,
        qc_report,
        qc_diagnostics,
        qc_gaps,
        str(qc_config.get("report_root", "outputs/quality_control_daily")),
    )
    if qc_report["status"] != "PASS":
        return {
            "status": "FAIL" if qc_report["status"] == "FAIL" else "HOLD",
            "reason": "mandatory_quality_control_failed" if qc_report["status"] == "FAIL"
                else "mandatory_quality_control_found_unresolved_missingness",
            "target": target,
            "quality_control": {
                "status": qc_report["status"],
                "model_ready": False,
                "report_path": qc_artifacts["report"],
                "row_missingness_path": qc_artifacts["row_missingness"],
                "calendar_gaps_path": qc_artifacts["calendar_gaps"],
                "blocking_issues": qc_report["blocking_issues"],
            },
            "metrics": None,
        }

    if failed_gates:
        return {
            "status": "HOLD",
            "reason": "scientific_authorization_unresolved",
            "unmet_gates": failed_gates,
            "target": target,
            "quality_control": {
                "status": qc_report["status"],
                "model_ready": True,
                "report_path": qc_artifacts["report"],
                "row_missingness_path": qc_artifacts["row_missingness"],
                "calendar_gaps_path": qc_artifacts["calendar_gaps"],
            },
            "metrics": None,
        }

    data, past_features, known_features = validate_experiment_frame(raw, config)
    known_config = config.get("covariates", {}).get("known", {})
    static_spec = known_config.get("static_metadata", {})
    static_source_columns = _static_known_source_columns(static_spec)

    quantiles = [float(q) for q in config["model"]["quantiles"]]
    if tuple(sorted(set(quantiles))) != tuple(quantiles) or any(
        not 0 < q < 1 for q in quantiles
    ):
        raise TimeSeriesExperimentError("Quantiles must be unique, increasing and in (0, 1).")

    # Reserve the longest predeclared horizon so all horizon runs share one origin.
    allowed_horizons = (
        config.get("project", {}).get("sensitivity_horizons_steps")
        or config.get("project", {}).get("forecast_horizon_steps")
        or [horizon]
    )
    anchor_horizon = resolve_anchor_horizon(
        config,
        prediction_length_steps=horizon,
        anchor_horizon_steps=anchor_horizon_steps,
    )
    test = _select_common_origin_holdout(
        data, horizon, anchor_horizon, timestamp_column
    )
    first_timestamps = test.groupby(ID_COLUMN, sort=False)[timestamp_column].first()
    first_origins = test.groupby(ID_COLUMN, sort=False)[forecast_origin_column].first()
    if first_origins.nunique() != 1:
        raise TimeSeriesExperimentError(
            "All entities must share one common forecast origin."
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

    output_root = (
        project_root / config.get("output_dir", f"outputs/autogluon_{target}")
    ).resolve()
    config_sha256 = sha256_file(config_path)
    data_sha256 = sha256_file(dataset_path)
    model_name = str(config["model"].get("model", "Chronos2"))

    if not force and output_root.is_dir():
        reusable_manifests = sorted(
            output_root.glob("*/run_manifest.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for reusable_path in reusable_manifests:
            try:
                previous = json.loads(reusable_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            predictor_dir = reusable_path.parent / "predictor"
            if (
                previous.get("status") == "COMPLETED"
                and previous.get("model") == model_name
                and previous.get("prediction_length_steps") == horizon
                and previous.get("config_sha256") == config_sha256
                and previous.get("data_sha256") == data_sha256
                and predictor_dir.is_dir()
                and any(predictor_dir.iterdir())
                and (reusable_path.parent / "holdout_forecasts.csv").is_file()
            ):
                return {
                    **previous,
                    "status": "COMPLETED",
                    "reused_completed_run": True,
                    "training_performed": False,
                    "reused_manifest": str(reusable_path),
                }

    try:
        import torch
        from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    except (ImportError, OSError) as exc:
        raise TimeSeriesExperimentError(
            "AutoGluon-TimeSeries is missing. Install the autogluon-timeseries extra."
        ) from exc
    _require_cuda(torch, model_name)

    runtime_config = config.get("runtime", {})
    minimum_free_ram = float(runtime_config.get("minimum_free_ram_gib", 2.5))
    available_ram = _available_physical_ram_bytes()
    if available_ram is None:
        raise TimeSeriesExperimentError(
            "AutoGluon training blocked before fit: available system RAM could not be measured."
        )
    if available_ram < minimum_free_ram * 1024**3:
        raise TimeSeriesExperimentError(
            "AutoGluon training blocked before fit: only "
            f"{available_ram / 1024**3:.2f} GiB RAM is free; "
            f"minimum configured is {minimum_free_ram:.2f} GiB."
        )
    minimum_free_vram = float(runtime_config.get("minimum_free_vram_gib", 1.5))
    try:
        free_vram_bytes, total_vram_bytes = torch.cuda.mem_get_info(0)
    except (OSError, RuntimeError) as exc:
        raise TimeSeriesExperimentError(
            "AutoGluon training blocked before fit: CUDA VRAM availability query failed "
            f"({type(exc).__name__}: {exc})."
        ) from exc
    if free_vram_bytes < minimum_free_vram * 1024**3:
        raise TimeSeriesExperimentError(
            "AutoGluon training blocked before fit: only "
            f"{free_vram_bytes / 1024**3:.2f} GiB VRAM is free out of "
            f"{total_vram_bytes / 1024**3:.2f} GiB; minimum configured is "
            f"{minimum_free_vram:.2f} GiB."
        )

    train_model = train[
        [ID_COLUMN, timestamp_column, target, *past_features, *known_features]
    ].copy()
    train_model = train_model.rename(columns={timestamp_column: AG_TIME_COLUMN})
    train_model[AG_TIME_COLUMN] = _to_ag_timestamp(train_model[AG_TIME_COLUMN])
    native_static_features = None
    static_delivery_mode = str(static_spec.get("delivery_mode", "time_expanded_known")) if static_spec else "none"
    if static_spec and static_delivery_mode == "native_static":
        native_static_features = _build_native_static_feature_table(
            data, static_spec, entity_column=ID_COLUMN
        )
    train_ts = TimeSeriesDataFrame.from_data_frame(
        train_model,
        id_column=ID_COLUMN,
        timestamp_column=AG_TIME_COLUMN,
        static_features_df=native_static_features,
    )

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output = output_root / run_id
    model_path = output / "predictor"
    output.mkdir(parents=True, exist_ok=False)

    model_config = config["model"]
    hyperparameters = _resolve_model_hyperparameters(model_config, model_name)
    configured_variant_count = len(hyperparameters[model_name])
    hyperparameters, candidate_filter_report = _apply_chronos_finetuning_eligibility(
        model_name,
        hyperparameters,
        train,
        horizon,
        model_config.get("fine_tuning_eligibility", {}),
    )
    enable_ensemble = model_config.get("enable_ensemble", True)
    if not isinstance(enable_ensemble, bool):
        raise TimeSeriesExperimentError("model.enable_ensemble must be boolean.")
    num_val_windows = model_config.get("num_val_windows", 1)
    if (
        not isinstance(num_val_windows, int)
        or isinstance(num_val_windows, bool)
        or num_val_windows < 1
    ):
        raise TimeSeriesExperimentError("model.num_val_windows must be a positive integer.")
    prediction_model = str(model_config.get("prediction_model", "best")).casefold()
    if prediction_model != "best":
        raise TimeSeriesExperimentError(
            "P02 profiles must use prediction_model=best so AutoGluon can select "
            "the best candidate or WeightedEnsemble."
        )

    failure_context = {
        "run_id": run_id,
        "experiment_id": config["project"].get("experiment_id"),
        "target_profile": config["project"].get("target_profile"),
        "target": target,
        "target_unit": unit,
        "frequency": frequency,
        "prediction_length_steps": horizon,
        "evaluation_anchor_horizon_steps": anchor_horizon,
        "forecast_origin": common_origin.isoformat(),
        "holdout_start": str(test[timestamp_column].min()),
        "holdout_end": str(test[timestamp_column].max()),
        "entities": sorted(data[ID_COLUMN].astype(str).unique().tolist()),
        "training_rows": int(len(train)),
        "holdout_rows": int(len(test)),
        "model": model_name,
        "model_variants": [
            str(item.get("ag_args", {}).get("name_suffix", f"{model_name}_{index}"))
            for index, item in enumerate(hyperparameters[model_name], start=1)
        ],
        "model_hyperparameter_variant_count": configured_variant_count,
        "model_hyperparameter_active_variant_count": len(hyperparameters[model_name]),
        "model_candidate_filter": candidate_filter_report,
        "enable_ensemble": enable_ensemble,
        "num_val_windows": num_val_windows,
        "past_covariates": past_features,
        "known_covariates": known_features,
        "quantiles": quantiles,
        "config_sha256": config_sha256,
        "data_sha256": data_sha256,
        "scientific_gates": gates,
        "started_at_utc": datetime.now(UTC).isoformat(),
        "training_started": False,
        "training_completed": False,
        "metrics": None,
        "output_directory": str(output.relative_to(project_root)),
    }

    try:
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
        failure_context["training_started"] = True
        predictor.fit(
            train_data=train_ts,
            presets=config["model"].get("presets", "medium_quality"),
            time_limit=int(config["model"].get("time_limit_seconds", 1800)),
            hyperparameters=hyperparameters,
            enable_ensemble=enable_ensemble,
            num_val_windows=num_val_windows,
            random_seed=int(config.get("seed", 20261205)),
        )
        fitted_models = list(predictor.model_names())
        if not predictor.is_fit or not any(
            model_name.casefold() in name.casefold() for name in fitted_models
        ):
            raise TimeSeriesExperimentError(
                f"AutoGluon did not fit {model_name}; fitted_models={fitted_models!r}."
            )
    except Exception as exc:
        failure_path = _persist_run_failure(output, failure_context, "model_fit", exc)
        raise TimeSeriesExperimentError(
            f"AutoGluon {model_name} fit failed. Failure manifest: "
            f"{failure_path}. Cause: {type(exc).__name__}: {exc}"
        ) from exc

    failure_context["training_completed"] = True
    failure_context["fitted_models"] = fitted_models

    try:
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
        if static_spec and static_delivery_mode == "time_expanded_known":
            static_lookup = (
                data[[ID_COLUMN, *static_source_columns]]
                .drop_duplicates(subset=[ID_COLUMN])
                .rename(columns={ID_COLUMN: AG_ID_COLUMN})
            )
            static_lookup[AG_ID_COLUMN] = static_lookup[AG_ID_COLUMN].astype("string")
            future_frame[AG_ID_COLUMN] = future_frame[AG_ID_COLUMN].astype("string")
            future_frame = future_frame.merge(
                static_lookup,
                on=AG_ID_COLUMN,
                how="left",
                validate="many_to_one",
            )
            if future_frame[static_source_columns].isna().any().any():
                raise TimeSeriesExperimentError(
                    "Static regulation metadata is missing for at least one future entity."
                )
            future_frame, future_static_names = _expand_static_known_features(
                future_frame,
                static_spec,
                entity_column=AG_ID_COLUMN,
                timestamp_column=AG_TIME_COLUMN,
                timezone=str(config.get("project", {}).get("timezone", "America/Lima")),
                emit_features=True,
            )
            expected_static_names = _static_known_feature_names(static_spec)
            if future_static_names != expected_static_names or not set(
                future_static_names
            ).issubset(known_features):
                raise TimeSeriesExperimentError(
                    "Future regulation known-covariate schema does not match training."
                )
        elif static_spec and static_delivery_mode == "native_static":
            expected_items = set(train_ts.item_ids.astype(str))
            future_items = set(future_frame[AG_ID_COLUMN].astype(str))
            if expected_items != future_items or native_static_features is None:
                raise TimeSeriesExperimentError(
                    "Native AutoGluon static_features do not cover the forecast entities."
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
        # Omit the model argument intentionally: AutoGluon then uses predictor.model_best,
        # which may be a weighted ensemble or the best named candidate variant.
        best_model_name = str(predictor.model_best)
        forecasts = predictor.predict(
            train_ts,
            known_covariates=known_ts,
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
                f"{model_name} forecast rows do not align one-to-one with holdout targets."
            )
        predictions, evaluated_predictions = _annotate_and_select_horizon_lead(
            predictions,
            horizon,
            entity_column=ID_COLUMN,
            timestamp_column=timestamp_column,
        )

        actual_values = evaluated_predictions[target].to_numpy(dtype=float)
        quantile_frame = evaluated_predictions[[f"{q:g}" for q in quantiles]].copy()
        if not np.isfinite(quantile_frame.to_numpy(dtype=float)).all():
            raise TimeSeriesExperimentError(
                f"{model_name} returned non-finite quantile predictions."
            )
        metrics = _interval_metrics(actual_values, quantile_frame, quantiles, unit)
    except Exception as exc:
        failure_path = _persist_run_failure(
            output, failure_context, "forecast_and_evaluation", exc
        )
        raise TimeSeriesExperimentError(
            f"AutoGluon {model_name} prediction/evaluation failed. Failure manifest: "
            f"{failure_path}. Cause: {type(exc).__name__}: {exc}"
        ) from exc

    try:
        torch.cuda.synchronize()
        allocated_after = int(torch.cuda.memory_allocated())
        peak_allocated = int(torch.cuda.max_memory_allocated())
        if max(allocated_after, peak_allocated) <= allocated_before:
            raise TimeSeriesExperimentError(
                f"{model_name} CUDA execution was not evidenced by an increase in allocated GPU memory."
            )
    except Exception as exc:
        failure_path = _persist_run_failure(output, failure_context, "postfit_cuda_audit", exc)
        raise TimeSeriesExperimentError(
            f"AutoGluon CUDA audit failed after fitting. Failure manifest: "
            f"{failure_path}. Cause: {type(exc).__name__}: {exc}"
        ) from exc

    predictions_path = output / "holdout_forecasts.csv"
    predictions.to_csv(predictions_path, index=False)
    leaderboard_path = output / "autogluon_leaderboard.csv"
    try:
        leaderboard = predictor.leaderboard(silent=True)
        if isinstance(leaderboard, pd.DataFrame):
            leaderboard.to_csv(leaderboard_path, index=False)
        else:
            leaderboard_path = None
    except Exception:
        leaderboard_path = None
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
        "evaluation_anchor_horizon_steps": anchor_horizon,
        "forecast_origin_comparison_policy": "same_origin_across_all_predeclared_horizons",
        "forecast_horizon": str(interval * horizon),
        "forecast_origin": common_origin.isoformat(),
        "holdout_start": str(predictions[timestamp_column].min()),
        "holdout_end": str(predictions[timestamp_column].max()),
        "entities": sorted(data[ID_COLUMN].astype(str).unique().tolist()),
        "training_rows": int(len(train)),
        "holdout_rows": int(len(predictions)),
        "evaluation_rows": int(len(evaluated_predictions)),
        "evaluated_lead_time_step": horizon,
        "evaluated_lead_time_label": f"D+{horizon}",
        "metrics_scope": "one endpoint per entity at the requested forecast lead time",
        "past_covariates": past_features,
        "known_covariates": known_features,
        "future_observation_covariates_used": False,
        "model": model_name,
        "models": fitted_models,
        "best_model": best_model_name,
        "model_hyperparameter_variant_count": configured_variant_count,
        "model_hyperparameter_active_variant_count": len(hyperparameters[model_name]),
        "model_candidate_filter": candidate_filter_report,
        "enable_ensemble": enable_ensemble,
        "num_val_windows": num_val_windows,
        "weighted_ensemble_models": [
            name for name in fitted_models if "weightedensemble" in name.casefold()
        ],
        "static_feature_delivery": static_delivery_mode,
        "native_static_feature_columns": (
            list(native_static_features.attrs.get("static_feature_columns", []))
            if native_static_features is not None else []
        ),
        "skipped_optional_static_features": (
            native_static_features.attrs.get("skipped_optional_features", {})
            if native_static_features is not None else {}
        ),
        "quantiles": quantiles,
        "metrics": metrics,
        "quality_control": {
            "status": qc_report["status"],
            "model_ready": qc_report["model_ready"],
            "report_path": qc_artifacts["report"],
            "row_missingness_path": qc_artifacts["row_missingness"],
            "calendar_gaps_path": qc_artifacts["calendar_gaps"],
        },
        "data_sha256": data_sha256,
        "config_sha256": config_sha256,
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
        "artifacts": [
            "predictor/",
            "holdout_forecasts.csv",
            *([] if leaderboard_path is None else ["autogluon_leaderboard.csv"]),
        ],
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
