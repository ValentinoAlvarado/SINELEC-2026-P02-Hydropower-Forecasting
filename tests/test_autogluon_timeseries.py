from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import json
import pytest
import yaml

from scripts.audit_autogluon_runtime import experiment_metadata, runtime_blockers

from hydropower_forecasting.models.timeseries_trainer import (
    TimeSeriesExperimentError,
    _annotate_and_select_horizon_lead,
    _build_native_static_feature_table,
    _select_common_origin_holdout,
    _require_cuda,
    _persist_run_failure,
    _resolve_model_hyperparameters,
    aggregate_required_horizon_statuses,
    _apply_chronos_finetuning_eligibility,
    is_common_horizon_support_error,
    predeclared_horizons,
    quality_control_panel,
    resolve_anchor_horizon,
    run_experiment,
    validate_experiment_frame,
)


GATES = {
    "target_unit_confirmed": True,
    "point_crosswalk_approved": True,
    "measurement_boundary_verified": True,
    "source_availability_audited": True,
    "hydrological_station_crosswalk_approved": True,
    "training_authorized": True,
}
MW_PAST = ["ana_hydrology__streamflow_m3_s"]
MW_KNOWN = [
    "calendar__minute_of_day_sin",
    "calendar__minute_of_day_cos",
    "calendar__day_of_week_sin",
    "calendar__day_of_week_cos",
    "calendar__day_of_year_sin",
    "calendar__day_of_year_cos",
    "calendar__is_weekend",
]
DAILY_PAST = ["ana_hydrology_daily__streamflow_m3_s"]
DAILY_REGULATION_LEVELS = [
    "run_of_river",
    "intraday_pondage",
    "short_term_reservoir",
    "seasonal_reservoir",
    "multiannual_reservoir",
]
DAILY_STATIC_FEATURES = [
    *(f"plant_regulation_regime__{level}" for level in DAILY_REGULATION_LEVELS),
    "plant_static__effective_capacity_mw",
    "plant_static__gross_head_m",
]
DAILY_KNOWN = [
    "calendar__day_of_week_sin",
    "calendar__day_of_week_cos",
    "calendar__day_of_year_sin",
    "calendar__day_of_year_cos",
    "calendar__month_sin",
    "calendar__month_cos",
    "calendar__is_weekend",
    *DAILY_STATIC_FEATURES,
]


def config_15min() -> dict:
    return {
        "project": {"target_frequency": "15min", "timezone": "America/Lima"},
        "target": {
            "variable": "active_power_mw_15min",
            "unit": "MW",
            "timestamp_column": "interval_end",
            "timestamp_semantics": "interval_end",
            "interval_start_column": "interval_start",
            "interval_end_column": "interval_end",
            "forecast_origin_column": "forecast_origin",
            "target_available_at_column": "target_available_at",
        },
        "model": {
            "engine": "AutoGluon-TimeSeries",
            "frequency": "15min",
            "prediction_length_steps": 4,
            "model": "Chronos2",
        },
        "covariates": {
            "past": {"selected": MW_PAST},
            "known": {"deterministic": MW_KNOWN, "external_selected": []},
        },
        "scientific_gates": GATES.copy(),
    }


def frame_15min() -> pd.DataFrame:
    interval_end = pd.date_range(
        "2025-01-01 00:15", periods=12, freq="15min", tz="UTC"
    )
    interval_start = interval_end - pd.Timedelta(minutes=15)
    return pd.DataFrame(
        {
            "entity_id": ["plant_A"] * 12,
            "interval_start": interval_start,
            "interval_end": interval_end,
            "forecast_origin": interval_start - pd.Timedelta(1, unit="ns"),
            "target_available_at": interval_end + pd.Timedelta(minutes=2),
            "active_power_mw_15min": np.arange(12, dtype=float) + 10.0,
            MW_PAST[0]: np.arange(12, dtype=float) + 2.0,
            "ana_hydrology__event_time": interval_start - pd.Timedelta(hours=1),
            "ana_hydrology__available_at": interval_start - pd.Timedelta(minutes=30),
        }
    )


def config_daily() -> dict:
    return {
        "project": {"target_frequency": "1D", "timezone": "America/Lima"},
        "target": {
            "variable": "generation_energy_mwh",
            "unit": "MWh",
            "timestamp_column": "interval_start",
            "timestamp_semantics": "interval_start",
            "interval_start_column": "interval_start",
            "interval_end_column": "interval_end",
            "forecast_origin_column": "forecast_origin",
            "target_available_at_column": "target_available_at",
        },
        "model": {
            "engine": "AutoGluon-TimeSeries",
            "frequency": "1D",
            "prediction_length_steps": 1,
            "model": "Chronos2",
        },
        "covariates": {
            "past": {"selected": DAILY_PAST},
            "known": {
                "deterministic": DAILY_KNOWN[:7],
                "external_selected": [],
                "static_metadata": {
                    "regulation_regime_column": "regulation_regime",
                    "regulation_regime_status_column": "regulation_regime_status",
                    "metadata_available_at_column": "metadata_available_at",
                    "metadata_valid_from_column": "metadata_valid_from",
                    "metadata_valid_to_column": "metadata_valid_to",
                    "metadata_status_column": "metadata_status",
                    "regulation_regime_levels": DAILY_REGULATION_LEVELS,
                    "numeric_columns": ["effective_capacity_mw", "gross_head_m"],
                },
            },
        },
        "scientific_gates": GATES.copy(),
    }


def frame_daily() -> pd.DataFrame:
    interval_start = pd.date_range(
        "2025-01-01", periods=6, freq="1D", tz="America/Lima"
    ).tz_convert("UTC")
    interval_end = interval_start + pd.Timedelta(days=1)
    return pd.DataFrame(
        {
            "entity_id": ["plant_A"] * 6,
            "plant_name": ["Plant A"] * 6,
            "operation_start_date": ["2025-01-01"] * 6,
            "operation_end_date": ["2025-01-06"] * 6,
            "operation_window_status": ["VERIFIED"] * 6,
            "operation_window_source_ref": ["official_operating_record"] * 6,
            "regulation_regime": ["seasonal_reservoir"] * 6,
            "regulation_regime_status": ["VERIFIED"] * 6,
            "regulation_regime_source_ref": ["official_plant_technical_file"] * 6,
            "regulation_regime_classification_rationale": [
                "Reservoir operation provides seasonal carryover"
            ] * 6,
            "effective_capacity_mw": [50.0] * 6,
            "gross_head_m": [100.0] * 6,
            "metadata_available_at": [
                interval_start[0] - pd.Timedelta(days=1)
            ] * len(interval_start),
            "metadata_source_ref": ["official_plant_registry"] * 6,
            "metadata_valid_from": ["2020-01-01"] * 6,
            "metadata_valid_to": ["2030-12-31"] * 6,
            "metadata_status": ["VERIFIED"] * 6,
            "interval_start": interval_start,
            "interval_end": interval_end,
            "forecast_origin": interval_start - pd.Timedelta(1, unit="ns"),
            "target_available_at": interval_end + pd.Timedelta(hours=1),
            "generation_energy_mwh": np.arange(6, dtype=float) * 10.0 + 100.0,
            DAILY_PAST[0]: np.arange(6, dtype=float) + 50.0,
            "ana_hydrology_daily__event_time": interval_start - pd.Timedelta(hours=6),
            "ana_hydrology_daily__available_at": interval_start - pd.Timedelta(hours=1),
        }
    )


class _CudaUnavailable:
    @staticmethod
    def is_available() -> bool:
        return False

    @staticmethod
    def device_count() -> int:
        return 0


class _CudaQueryRaises:
    @staticmethod
    def is_available() -> bool:
        raise RuntimeError("driver query failed")

    @staticmethod
    def device_count() -> int:
        return 0


class _CudaDeviceNotEnumerated:
    @staticmethod
    def is_available() -> bool:
        return True

    @staticmethod
    def device_count() -> int:
        return 0


class _TorchRuntime:
    def __init__(self, cuda) -> None:
        self.cuda = cuda


def test_failed_autogluon_stage_persists_run_manifest(tmp_path):
    manifest_path = _persist_run_failure(
        tmp_path,
        {
            "run_id": "test-run",
            "target": "generation_energy_mwh",
            "data_sha256": "data-hash",
            "config_sha256": "config-hash",
            "training_started": True,
            "training_completed": False,
        },
        "model_fit",
        RuntimeError("CUDA out of memory"),
    )
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["status"] == "FAILED"
    assert manifest["failure_phase"] == "model_fit"
    assert manifest["error_type"] == "RuntimeError"
    assert manifest["error_message"] == "CUDA out of memory"
    assert manifest["data_sha256"] == "data-hash"
    assert manifest["metrics"] is None


@pytest.mark.parametrize("cuda_runtime", [_CudaUnavailable(), _CudaDeviceNotEnumerated()])
def test_cuda_preflight_fails_closed_with_model_specific_diagnostic(cuda_runtime):
    with pytest.raises(
        TimeSeriesExperimentError,
        match=r"CUDA-only AutoGluon TimeSeries experiment \(TemporalFusionTransformer\)",
    ):
        _require_cuda(_TorchRuntime(cuda_runtime), "TemporalFusionTransformer")


def test_cuda_preflight_converts_driver_query_errors_to_controlled_block():
    with pytest.raises(
        TimeSeriesExperimentError,
        match=r"CUDA device query failed \(RuntimeError: driver query failed\)",
    ):
        _require_cuda(_TorchRuntime(_CudaQueryRaises()), "Chronos2")


def test_cuda_preflight_accepts_one_visible_cuda_device():
    class _CudaReady:
        @staticmethod
        def is_available() -> bool:
            return True

        @staticmethod
        def device_count() -> int:
            return 1

    _require_cuda(_TorchRuntime(_CudaReady()), "Chronos2")


def _eligibility_frame(series_count: int, history_steps: int) -> pd.DataFrame:
    return pd.DataFrame({
        "entity_id": [
            f"plant_{entity:03d}"
            for entity in range(series_count)
            for _ in range(history_steps)
        ]
    })


def _chronos_candidate_parameters() -> dict:
    return {
        "Chronos2": [
            {"device": "cuda", "fine_tune": False, "ag_args": {"name_suffix": "ZeroShot"}},
            {
                "device": "cuda",
                "fine_tune": True,
                "fine_tune_mode": "lora",
                "ag_args": {"name_suffix": "LoRA"},
            },
        ]
    }


def test_chronos_lora_is_skipped_when_series_count_is_not_above_100():
    candidates = _chronos_candidate_parameters()
    filtered, report = _apply_chronos_finetuning_eligibility(
        "Chronos2", candidates,
        _eligibility_frame(series_count=100, history_steps=400),
        prediction_length=96,
        policy={"enabled": True, "minimum_item_count_exclusive": 100,
                "minimum_median_history_multiple": 3},
    )
    assert report["status"] == "FINE_TUNING_SKIPPED_INSUFFICIENT_DATA"
    assert len(filtered["Chronos2"]) == 1
    assert filtered["Chronos2"][0]["ag_args"]["name_suffix"] == "ZeroShot"
    assert report["skipped_candidates"][0]["candidate"] == "LoRA"
    assert "series_count_not_above_100" in report["skipped_candidates"][0]["reason"]


def test_chronos_lora_is_skipped_when_median_history_is_not_above_three_horizons():
    candidates = _chronos_candidate_parameters()
    filtered, report = _apply_chronos_finetuning_eligibility(
        "Chronos2", candidates,
        _eligibility_frame(series_count=101, history_steps=288),
        prediction_length=96,
        policy={"enabled": True, "minimum_item_count_exclusive": 100,
                "minimum_median_history_multiple": 3},
    )
    assert report["status"] == "FINE_TUNING_SKIPPED_INSUFFICIENT_DATA"
    assert len(filtered["Chronos2"]) == 1
    assert "median_history_not_above_288_steps" in report["skipped_candidates"][0]["reason"]


def test_chronos_lora_is_retained_when_series_and_history_thresholds_pass():
    candidates = _chronos_candidate_parameters()
    filtered, report = _apply_chronos_finetuning_eligibility(
        "Chronos2", candidates,
        _eligibility_frame(series_count=101, history_steps=289),
        prediction_length=96,
        policy={"enabled": True, "minimum_item_count_exclusive": 100,
                "minimum_median_history_multiple": 3},
    )
    assert report["status"] == "ELIGIBLE"
    assert len(filtered["Chronos2"]) == 2
    assert report["active_candidate_count"] == 2


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["COMPLETED", "COMPLETED"], "COMPLETED"),
        (["HOLD", "HOLD"], "HOLD"),
        (["BLOCKED", "BLOCKED"], "BLOCKED"),
        (["COMPLETED", "BLOCKED"], "BLOCKED"),
        (["FAIL", "BLOCKED"], "FAIL"),
    ],
)
def test_required_horizon_status_aggregation_preserves_hold_blocked_and_fail(
    statuses, expected
):
    results = [{"status": status} for status in statuses]
    assert aggregate_required_horizon_statuses(results) == expected


def test_required_horizon_status_aggregation_rejects_empty_results():
    with pytest.raises(TimeSeriesExperimentError, match="At least one required horizon"):
        aggregate_required_horizon_statuses([])


def test_15min_autogluon_profile_uses_chronos_candidates_and_weighted_ensemble():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_15min_multisource.yaml").read_text(
            encoding="utf-8"
        )
    )
    model = config["model"]
    candidates = _resolve_model_hyperparameters(model, "Chronos2")["Chronos2"]

    assert model["prediction_length_steps"] == 96
    assert model["frequency"] == "15min"
    assert model["enable_ensemble"] is True
    assert model["prediction_model"] == "best"
    assert [item["ag_args"]["name_suffix"] for item in candidates] == [
        "ZeroShot", "LoRA"
    ]
    assert candidates[1]["fine_tune_mode"] == "lora"
    assert candidates[1]["fine_tune_steps"] == 300


def _runtime_contract_fixture():
    return {
        "expected_autogluon": "1.6.3",
        "expected_python": "3.13",
        "expected_torch": "2.10.0",
        "expected_torchvision": "0.25.0",
        "expected_cuda_runtime": "12.8",
        "versions": {
            "autogluon.timeseries": "1.6.3",
            "torch": "2.10.0+cu128",
            "torchvision": "0.25.0+cu128",
            "pandas": "2.3.3",
            "numpy": "2.5.5",
        },
        "torch_info": {
            "cuda_available": True,
            "cuda_runtime_version": "12.8",
            "devices": [{"index": 0, "free_vram_gib": 4.0}],
        },
        "ram": {"ram_available_gib": 8.0},
        "minimum_ram": 2.5,
        "minimum_vram": 1.5,
        "require_cuda": True,
        "required_gpu_count": 1,
        "python_version": "3.13.2",
    }


def test_runtime_report_horizons_are_frequency_neutral_for_15min_profile():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_15min_multisource.yaml").read_text(
            encoding="utf-8"
        )
    )
    metadata = experiment_metadata(config)
    assert metadata["frequency"] == "15min"
    assert metadata["forecast_horizon_steps"] == [1, 4, 8, 24, 96]
    assert metadata["optional_forecast_horizon_steps"] == []
    assert metadata["primary_prediction_length_steps"] == 96


def test_runtime_preflight_accepts_exact_pinned_cuda_stack():
    assert runtime_blockers(**_runtime_contract_fixture()) == []


@pytest.mark.parametrize(
    ("field", "value", "expected_blocker"),
    [
        ("expected_torch", "2.9.0", "PYTORCH_VERSION_MISMATCH"),
        ("expected_torchvision", "0.24.0", "TORCHVISION_VERSION_MISMATCH"),
        ("expected_cuda_runtime", "12.4", "CUDA_RUNTIME_MISMATCH"),
        ("required_gpu_count", 2, "CUDA_DEVICE_COUNT_1_BELOW_REQUIRED_2"),
    ],
)
def test_runtime_preflight_blocks_mismatched_cuda_stack(field, value, expected_blocker):
    contract = _runtime_contract_fixture()
    contract[field] = value
    blockers = runtime_blockers(**contract)
    assert any(expected_blocker in item for item in blockers)


def test_runtime_preflight_blocks_when_ram_cannot_be_measured():
    contract = _runtime_contract_fixture()
    contract["ram"] = {"ram_available_gib": None}
    blockers = runtime_blockers(**contract)
    assert "SYSTEM_RAM_AVAILABILITY_NOT_MEASURABLE" in blockers


def test_runtime_preflight_blocks_when_cuda_zero_vram_cannot_be_measured():
    contract = _runtime_contract_fixture()
    contract["torch_info"]["devices"][0]["free_vram_gib"] = None
    blockers = runtime_blockers(**contract)
    assert "CUDA_ZERO_VRAM_AVAILABILITY_NOT_MEASURABLE" in blockers


def test_runtime_preflight_checks_cuda_zero_vram_not_other_devices():
    contract = _runtime_contract_fixture()
    contract["torch_info"]["devices"] = [
        {"index": 0, "free_vram_gib": 1.0},
        {"index": 1, "free_vram_gib": 12.0},
    ]
    blockers = runtime_blockers(**contract)
    assert any("INSUFFICIENT_FREE_VRAM_1.00_GIB" in item for item in blockers)


def test_accepts_explicit_past_and_generated_known_covariates_for_15min_mw():
    result, past, known = validate_experiment_frame(frame_15min(), config_15min())
    assert len(result) == 12
    assert past == MW_PAST
    assert known == MW_KNOWN
    assert set(known).issubset(result.columns)
    assert np.isfinite(result[known].to_numpy(dtype=float)).all()


def test_accepts_daily_energy_target_as_separate_predictor_profile():
    result, past, known = validate_experiment_frame(frame_daily(), config_daily())
    assert len(result) == 6
    assert past == DAILY_PAST
    assert known == DAILY_KNOWN
    assert result["generation_energy_mwh"].dtype.kind in "fi"
    assert known == DAILY_KNOWN
    assert result["plant_regulation_regime__seasonal_reservoir"].eq(1.0).all()
    assert result["plant_static__effective_capacity_mw"].eq(50.0).all()
    assert result["plant_static__gross_head_m"].eq(100.0).all()


def test_blocks_unapproved_scientific_gates():
    cfg = config_15min()
    cfg["scientific_gates"]["point_crosswalk_approved"] = False
    with pytest.raises(TimeSeriesExperimentError, match="Scientific authorization"):
        validate_experiment_frame(frame_15min(), cfg)


def test_blocks_missing_selected_past_covariate():
    with pytest.raises(TimeSeriesExperimentError, match="missing required"):
        validate_experiment_frame(frame_15min().drop(columns=MW_PAST[0]), config_15min())


def test_blocks_irregular_series():
    data = frame_15min()
    data.loc[5:, "interval_end"] += pd.Timedelta(minutes=15)
    data.loc[5:, "interval_start"] += pd.Timedelta(minutes=15)
    data.loc[5:, "forecast_origin"] = (
        data.loc[5:, "interval_start"] - pd.Timedelta(1, unit="ns")
    )
    data.loc[5:, "target_available_at"] += pd.Timedelta(minutes=15)
    with pytest.raises(TimeSeriesExperimentError, match="regular 15min"):
        validate_experiment_frame(data, config_15min())


def test_blocks_short_series_relative_to_prediction_length():
    with pytest.raises(TimeSeriesExperimentError, match="at least 12"):
        validate_experiment_frame(frame_15min().iloc[:8], config_15min())


def test_blocks_past_covariate_published_after_row_origin():
    data = frame_15min()
    data.loc[4, "ana_hydrology__available_at"] = (
        data.loc[4, "forecast_origin"] + pd.Timedelta(minutes=1)
    )
    with pytest.raises(TimeSeriesExperimentError, match="published after"):
        validate_experiment_frame(data, config_15min())


def test_blocks_past_covariate_with_future_event_time():
    data = frame_15min()
    data.loc[4, "ana_hydrology__event_time"] = (
        data.loc[4, "forecast_origin"] + pd.Timedelta(minutes=1)
    )
    with pytest.raises(TimeSeriesExperimentError, match="event_time after"):
        validate_experiment_frame(data, config_15min())


def test_blocks_naive_source_availability_timestamps():
    data = frame_15min()
    data["ana_hydrology__available_at"] = (
        data["ana_hydrology__available_at"].dt.tz_localize(None)
    )
    with pytest.raises(TimeSeriesExperimentError, match="timezone-aware"):
        validate_experiment_frame(data, config_15min())


def test_blocks_forecast_origin_equal_to_interval_start():
    data = frame_15min()
    data["forecast_origin"] = data["interval_start"]
    with pytest.raises(TimeSeriesExperimentError, match="strictly before"):
        validate_experiment_frame(data, config_15min())


def test_blocks_external_known_covariates_without_vintage_loader():
    cfg = config_15min()
    cfg["covariates"]["known"]["external_selected"] = ["senamhi_nwp__precipitation_forecast_mm"]
    with pytest.raises(TimeSeriesExperimentError, match="vintage-aware"):
        validate_experiment_frame(frame_15min(), cfg)


def test_holds_before_loading_data_when_scientific_gates_are_false(tmp_path: Path):
    cfg = config_daily()
    cfg["scientific_gates"]["training_authorized"] = False
    config_path = tmp_path / "experiment.yaml"
    config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    result = run_experiment(config_path)

    assert result["status"] == "HOLD"
    assert result["reason"] == "scientific_authorization_unresolved"
    assert "training_authorized" in result["unmet_gates"]


def test_allows_only_preconfigured_prediction_horizons(tmp_path: Path):
    cfg = config_15min()
    cfg["project"]["sensitivity_horizons_steps"] = [1, 4, 8, 24, 96]
    cfg["scientific_gates"]["training_authorized"] = False
    config_path = tmp_path / "experiment.yaml"
    config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    allowed = run_experiment(config_path, prediction_length_steps=96)
    assert allowed["status"] == "HOLD"
    assert allowed["reason"] == "scientific_authorization_unresolved"

    with pytest.raises(TimeSeriesExperimentError, match="not in the preconfigured horizon set"):
        run_experiment(config_path, prediction_length_steps=32)


def test_quality_control_preserves_calendar_rows_and_holds_on_missing_target():
    data = frame_daily()
    data.loc[2, "generation_energy_mwh"] = np.nan
    data.loc[2, "target_available_at"] = pd.NaT

    report, diagnostics, gaps = quality_control_panel(data, config_daily())

    assert report["status"] == "HOLD"
    assert report["model_ready"] is False
    assert report["target_quality"]["missing_or_non_numeric"] == 1
    assert report["rows_preserved"] == len(data)
    assert report["rows_dropped"] == 0
    assert len(diagnostics) == len(data)
    assert diagnostics["target_missing"].sum() == 1
    assert gaps.empty


def test_quality_control_fails_when_calendar_timestamp_was_dropped():
    data = frame_daily().drop(index=2).reset_index(drop=True)

    report, diagnostics, gaps = quality_control_panel(data, config_daily())

    assert report["status"] == "FAIL"
    assert report["checks"]["continuous_calendar_spine"]["missing_calendar_rows"] == 1
    assert len(gaps) == 1
    assert len(diagnostics) == len(data)


def test_quality_control_fails_future_published_or_future_event_covariate():
    data = frame_daily()
    data.loc[3, "ana_hydrology_daily__event_time"] = (
        data.loc[3, "forecast_origin"] + pd.Timedelta(minutes=1)
    )

    report, _, _ = quality_control_panel(data, config_daily())

    assert report["status"] == "FAIL"
    assert any(issue.startswith("future_event_time:") for issue in report["blocking_issues"])


def test_quality_control_reports_missing_selected_past_covariate_without_imputation():
    data = frame_daily()
    data.loc[4, DAILY_PAST[0]] = np.nan

    report, diagnostics, _ = quality_control_panel(data, config_daily())

    assert report["status"] == "HOLD"
    assert report["past_covariate_quality"]["imputation_applied"] is False
    assert diagnostics["any_selected_past_covariate_missing"].sum() == 1
    assert len(data) == len(diagnostics)


@pytest.mark.parametrize("horizon", [1, 3, 7])
def test_forecast_metrics_select_exact_requested_lead_time(horizon: int):
    origin = pd.Timestamp("2025-03-01T00:00:00")
    records = []
    for entity_index, entity in enumerate(("plant_A", "plant_B")):
        for step in range(1, horizon + 1):
            records.append({
                "entity_id": entity,
                "timestamp": origin + pd.Timedelta(days=step),
                "generation_energy_mwh": float(entity_index * 100 + step),
                "0.05": float(entity_index * 100 + step - 2),
                "0.5": float(entity_index * 100 + step),
                "0.95": float(entity_index * 100 + step + 2),
            })

    full_path, evaluated = _annotate_and_select_horizon_lead(
        pd.DataFrame(records),
        horizon,
        entity_column="entity_id",
        timestamp_column="timestamp",
    )

    assert len(full_path) == horizon * 2
    assert full_path.groupby("entity_id")["lead_time_step"].apply(
        lambda values: values.tolist()
    ).tolist() == [list(range(1, horizon + 1))] * 2
    assert len(evaluated) == 2
    assert evaluated["lead_time_step"].eq(horizon).all()
    assert evaluated["is_evaluation_lead"].all()
    assert evaluated["timestamp"].eq(
        origin + pd.Timedelta(days=horizon)
    ).all()
    assert evaluated["generation_energy_mwh"].tolist() == [
        float(horizon), float(100 + horizon)
    ]


def test_forecast_metrics_reject_short_or_incomplete_horizon_paths():
    incomplete = pd.DataFrame({
        "entity_id": ["plant_A", "plant_A", "plant_B"],
        "timestamp": pd.to_datetime([
            "2025-03-02", "2025-03-03", "2025-03-02"
        ]),
    })

    with pytest.raises(TimeSeriesExperimentError, match="exactly 2 forecast rows"):
        _annotate_and_select_horizon_lead(
            incomplete,
            2,
            entity_column="entity_id",
            timestamp_column="timestamp",
        )


def test_daily_horizons_share_the_same_forecast_origin_anchor():
    data = frame_daily()
    second = data.assign(entity_id="plant_B")
    data = pd.concat([data, second], ignore_index=True)
    one_day = _select_common_origin_holdout(data, 1, 4, "interval_start")
    three_days = _select_common_origin_holdout(data, 3, 4, "interval_start")

    assert one_day.groupby("entity_id")["interval_start"].first().nunique() == 1
    assert three_days.groupby("entity_id")["interval_start"].first().nunique() == 1
    assert one_day["interval_start"].min() == three_days["interval_start"].min()
    assert one_day.groupby("entity_id").size().eq(1).all()
    assert three_days.groupby("entity_id").size().eq(3).all()


def test_daily_profile_declares_all_primary_horizons_and_mandatory_qc():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon.yaml").read_text(
            encoding="utf-8"
        )
    )

    assert config["project"]["forecast_horizon_steps"] == [1, 3, 7]
    assert config["project"]["optional_forecast_horizon_steps"] == [14]
    assert config["validation"]["common_origin_horizon_steps"] == 7
    assert config["quality_control"]["required_before_every_model_run"] is True
    assert config["quality_control"]["target_imputation"] == "disabled"
    assert config["quality_control"]["drop_rows_to_hide_missingness"] is False


def test_quality_control_detects_missing_leading_or_trailing_operating_dates():
    data = frame_daily().iloc[1:].reset_index(drop=True)

    report, _, gaps = quality_control_panel(data, config_daily())

    assert report["status"] == "FAIL"
    assert report["checks"]["continuous_calendar_spine"]["missing_calendar_rows"] == 1
    assert gaps.iloc[0]["gap_type"] == "missing_calendar_row"
    assert gaps.iloc[0]["interval_start"].startswith("2025-01-01")


def test_static_regulation_metadata_published_after_origin_is_rejected():
    data = frame_daily()
    data["metadata_available_at"] = (
        data.loc[3, "forecast_origin"] + pd.Timedelta(minutes=1)
    )

    with pytest.raises(TimeSeriesExperimentError, match="published after"):
        validate_experiment_frame(data, config_daily())


def test_static_metadata_validity_must_cover_every_target_date():
    data = frame_daily()
    data["metadata_valid_to"] = "2025-01-05"

    with pytest.raises(TimeSeriesExperimentError, match="validity does not cover"):
        validate_experiment_frame(data, config_daily())


def test_static_regulation_class_must_be_in_predeclared_levels():
    data = frame_daily()
    data["regulation_regime"] = "unknown_class"

    with pytest.raises(TimeSeriesExperimentError, match="Unclassified regulation_regime"):
        validate_experiment_frame(data, config_daily())


def test_qc_blocks_static_metadata_published_after_daily_forecast_origin():
    data = frame_daily()
    data["metadata_available_at"] = (
        data.loc[0, "forecast_origin"] + pd.Timedelta(minutes=1)
    )

    report, _, _ = quality_control_panel(data, config_daily())

    assert report["status"] == "FAIL"
    assert any(
        issue.startswith("invalid_static_regulation_metadata:")
        for issue in report["blocking_issues"]
    )


def test_d14_support_blockers_are_distinguished_from_unrelated_model_failures():
    assert is_common_horizon_support_error(
        TimeSeriesExperimentError("Entities do not cover the common 14-step evaluation window.")
    )
    assert is_common_horizon_support_error(
        TimeSeriesExperimentError("Entity plant_A has 360 eligible training steps; minimum_training_steps=365.")
    )
    assert is_common_horizon_support_error(
        TimeSeriesExperimentError("No causally available training history for test entities: ['plant_A'].")
    )
    assert not is_common_horizon_support_error(
        TimeSeriesExperimentError("CUDA-only Chronos2 experiment blocked: no CUDA GPU is visible.")
    )


def test_daily_optional_d14_is_not_required_to_run_core_horizons():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon.yaml").read_text(
            encoding="utf-8"
        )
    )

    required = config["project"]["forecast_horizon_steps"]
    optional = config["project"]["optional_forecast_horizon_steps"]

    assert required == [1, 3, 7]
    assert optional == [14]
    assert max(required) == config["validation"]["common_origin_horizon_steps"]
    assert max(optional) > max(required)


def test_resolve_daily_anchor_uses_seven_days_by_default_and_fourteen_only_when_requested():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon.yaml").read_text(
            encoding="utf-8"
        )
    )

    required, optional = predeclared_horizons(config)

    assert required == [1, 3, 7]
    assert optional == [14]
    assert resolve_anchor_horizon(config, prediction_length_steps=1) == 7
    assert resolve_anchor_horizon(config, prediction_length_steps=7) == 7
    assert resolve_anchor_horizon(config, prediction_length_steps=14) == 14
    assert resolve_anchor_horizon(
        config, prediction_length_steps=1, anchor_horizon_steps=14
    ) == 14


def test_optional_horizon_does_not_become_a_required_horizon():
    config = {
        "project": {
            "forecast_horizon_steps": [1, 3, 7],
            "optional_forecast_horizon_steps": [14],
        },
        "validation": {"common_origin_horizon_steps": 7},
        "model": {"prediction_length_steps": 1},
    }

    required, optional = predeclared_horizons(config)

    assert required == [1, 3, 7]
    assert optional == [14]
    with pytest.raises(TimeSeriesExperimentError, match="not in the preconfigured horizon set"):
        resolve_anchor_horizon(config, prediction_length_steps=7, anchor_horizon_steps=14 + 1)


def test_tft_profile_uses_native_static_features_not_time_expanded_columns():
    config = config_daily()
    config["model"]["model"] = "TemporalFusionTransformer"
    config["covariates"]["known"]["static_metadata"]["delivery_mode"] = "native_static"
    data, past, known = validate_experiment_frame(frame_daily(), config)

    assert past == DAILY_PAST
    assert known == DAILY_KNOWN[:7]
    assert not any(column.startswith("plant_static__") for column in data.columns)
    assert not any(column.startswith("plant_regulation_regime__") for column in data.columns)

    static = _build_native_static_feature_table(
        data, config["covariates"]["known"]["static_metadata"]
    )
    assert list(static["item_id"]) == ["plant_A"]
    assert static["static__regulation_regime"].dtype.name == "category"
    assert static.loc[0, "static__effective_capacity_mw"] == 50.0
    assert static.loc[0, "static__gross_head_m"] == 100.0


def test_native_static_optional_fields_are_skipped_not_imputed():
    config = config_daily()
    spec = config["covariates"]["known"]["static_metadata"]
    spec["optional_numeric_columns"] = [
        "installed_capacity_mw", "useful_reservoir_capacity_m3"
    ]
    spec["optional_categorical_columns"] = ["turbine_type", "technology"]
    static = _build_native_static_feature_table(frame_daily(), spec)

    skipped = static.attrs["skipped_optional_features"]
    assert skipped == {
        "turbine_type": "NOT_PRESENT_IN_TRAINING_PANEL",
        "technology": "NOT_PRESENT_IN_TRAINING_PANEL",
        "installed_capacity_mw": "NOT_PRESENT_IN_TRAINING_PANEL",
        "useful_reservoir_capacity_m3": "NOT_PRESENT_IN_TRAINING_PANEL",
    }
    assert not any(
        column in static.columns
        for column in (
            "static__installed_capacity_mw",
            "static__useful_reservoir_capacity_m3",
            "static__turbine_type",
            "static__technology",
        )
    )


def test_tft_profile_is_rejected_when_native_static_delivery_is_not_selected():
    config = config_daily()
    config["model"]["model"] = "TemporalFusionTransformer"
    with pytest.raises(TimeSeriesExperimentError, match="native_static delivery"):
        validate_experiment_frame(frame_daily(), config)


def test_chronos_profile_rejects_native_static_delivery():
    config = config_daily()
    config["covariates"]["known"]["static_metadata"]["delivery_mode"] = "native_static"
    with pytest.raises(TimeSeriesExperimentError, match="time_expanded_known"):
        validate_experiment_frame(frame_daily(), config)


def test_tft_profile_yaml_matches_autogluon_16_model_contract():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon_tft.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert config["model"]["model"] == "TemporalFusionTransformer"
    assert config["covariates"]["known"]["static_metadata"]["delivery_mode"] == "native_static"
    variants = config["model"]["hyperparameters"]["TemporalFusionTransformer"]
    assert len(variants) == 2
    assert variants[0]["max_epochs"] == 30
    assert variants[0]["lr"] == pytest.approx(0.0005)
    assert variants[1]["max_epochs"] == 40
    assert variants[1]["trainer_kwargs"] == {"accelerator": "gpu", "devices": 1}
    assert config["model"]["enable_ensemble"] is True
    assert config["model"]["num_val_windows"] == 1
    assert config["model"]["prediction_model"] == "best"
    assert all("epochs" not in params for params in variants)
    assert all("learning_rate" not in params for params in variants)



def test_autogluon_accepts_named_chronos_variants_and_enforces_cuda_per_candidate():
    config = {
        "hyperparameters": {
            "Chronos2": [
                {
                    "device": "cuda",
                    "fine_tune": False,
                    "ag_args": {"name_suffix": "ZeroShot"},
                },
                {
                    "device": "cuda",
                    "fine_tune": True,
                    "fine_tune_mode": "lora",
                    "fine_tune_steps": 300,
                    "fine_tune_batch_size": 8,
                    "ag_args": {"name_suffix": "LoRA"},
                },
            ]
        }
    }
    resolved = _resolve_model_hyperparameters(config, "Chronos2")
    assert len(resolved["Chronos2"]) == 2
    assert resolved["Chronos2"][1]["fine_tune_mode"] == "lora"

    config["hyperparameters"]["Chronos2"][1]["device"] = "cpu"
    with pytest.raises(TimeSeriesExperimentError, match="device=cuda"):
        _resolve_model_hyperparameters(config, "Chronos2")


def test_autogluon_requires_unique_variant_names():
    config = {
        "hyperparameters": {
            "Chronos2": [
                {"device": "cuda", "ag_args": {"name_suffix": "Variant"}},
                {"device": "cuda", "ag_args": {"name_suffix": "variant"}},
            ]
        }
    }
    with pytest.raises(TimeSeriesExperimentError, match="must be unique"):
        _resolve_model_hyperparameters(config, "Chronos2")


def test_autogluon_tft_candidates_must_explicitly_use_one_cuda_gpu():
    config = {
        "hyperparameters": {
            "TemporalFusionTransformer": [
                {
                    "trainer_kwargs": {"accelerator": "gpu", "devices": 1},
                    "max_epochs": 10,
                    "ag_args": {"name_suffix": "GPU"},
                },
                {
                    "trainer_kwargs": {"accelerator": "cpu", "devices": 1},
                    "max_epochs": 10,
                    "ag_args": {"name_suffix": "CPU"},
                },
            ]
        }
    }
    with pytest.raises(TimeSeriesExperimentError, match="exactly one CUDA GPU"):
        _resolve_model_hyperparameters(config, "TemporalFusionTransformer")


def test_native_static_quality_control_validates_but_does_not_expand_static_columns():
    config = config_daily()
    config["covariates"]["known"]["static_metadata"]["delivery_mode"] = "native_static"
    report, _, _ = quality_control_panel(frame_daily(), config)

    assert report["checks"]["static_regulation_metadata"]["status"] == "PASS"
    assert report["checks"]["static_regulation_metadata"]["generated_known_covariates"] == []
    assert report["model_ready"] is True


def test_native_static_registry_rejects_metadata_that_changes_within_entity():
    config = config_daily()
    spec = config["covariates"]["known"]["static_metadata"]
    spec["delivery_mode"] = "native_static"
    data = frame_daily()
    data.loc[3:, "effective_capacity_mw"] = 55.0

    with pytest.raises(TimeSeriesExperimentError, match="constant within each item_id"):
        _build_native_static_feature_table(data, spec)


def test_native_static_registry_rejects_missing_required_features():
    config = config_daily()
    spec = config["covariates"]["known"]["static_metadata"]
    spec["delivery_mode"] = "native_static"
    data = frame_daily()
    data.loc[2, "gross_head_m"] = np.nan

    with pytest.raises(TimeSeriesExperimentError, match="contains missing values"):
        _build_native_static_feature_table(data, spec)


def _daily_external_per_feature_provenance(frame: pd.DataFrame) -> pd.DataFrame:
    """Adapt the source-prefix fixture to daily_external_panel's per-feature output."""
    result = frame.copy()
    feature = DAILY_PAST[0]
    result[f"{feature}__observed_at"] = result["ana_hydrology_daily__event_time"]
    result[f"{feature}__available_at"] = result["ana_hydrology_daily__available_at"]
    return result.drop(columns=[
        "ana_hydrology_daily__event_time",
        "ana_hydrology_daily__available_at",
    ])


def test_accepts_daily_external_panel_per_feature_observed_and_available_at():
    data = _daily_external_per_feature_provenance(frame_daily())
    result, past, _ = validate_experiment_frame(data, config_daily())

    assert past == DAILY_PAST
    assert len(result) == len(data)
    assert result[f"{DAILY_PAST[0]}__observed_at"].notna().all()
    assert result[f"{DAILY_PAST[0]}__available_at"].notna().all()


def test_blocks_daily_external_feature_published_after_its_row_origin():
    data = _daily_external_per_feature_provenance(frame_daily())
    feature_available = f"{DAILY_PAST[0]}__available_at"
    data.loc[2, feature_available] = data.loc[2, "forecast_origin"] + pd.Timedelta(minutes=1)

    with pytest.raises(TimeSeriesExperimentError, match="published after"):
        validate_experiment_frame(data, config_daily())


def test_quality_control_audits_daily_external_per_feature_provenance():
    data = _daily_external_per_feature_provenance(frame_daily())
    report, _, _ = quality_control_panel(data, config_daily())

    feature = DAILY_PAST[0]
    assert report["checks"]["source_provenance_and_causality"]["status"] == "PASS"
    assert report["source_provenance_quality"][feature]["rows_with_values"] == len(data)
    assert report["source_provenance_quality"][feature]["event_time_column"] == (
        f"{feature}__observed_at"
    )
    assert report["status"] == "PASS"


def test_quality_control_fails_when_daily_external_feature_provenance_is_missing():
    data = _daily_external_per_feature_provenance(frame_daily())
    data = data.drop(columns=[f"{DAILY_PAST[0]}__available_at"])
    report, _, _ = quality_control_panel(data, config_daily())

    assert report["status"] == "FAIL"
    assert any(
        issue.startswith(f"missing_source_provenance_columns:{DAILY_PAST[0]}")
        for issue in report["blocking_issues"]
    )


def test_daily_autoregressive_profile_allows_no_external_past_covariates():
    config = config_daily()
    config["covariates"]["past"]["selected"] = []
    result, past, known = validate_experiment_frame(frame_daily(), config)

    assert len(result) == 6
    assert past == []
    assert known == DAILY_KNOWN
    assert result["generation_energy_mwh"].notna().all()


def test_daily_profile_yaml_does_not_activate_unverified_or_mismatched_exogenous_features():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon.yaml").read_text(
            encoding="utf-8"
        )
    )

    assert config["covariates"]["past"]["selected"] == []
    assert config["covariates"]["known"]["deterministic"] == [
        "calendar__day_of_week_sin",
        "calendar__day_of_week_cos",
        "calendar__day_of_year_sin",
        "calendar__day_of_year_cos",
    ]


def test_both_daily_profiles_keep_minimal_calendar_and_no_unverified_external_predictors():
    project_root = Path(__file__).resolve().parents[1]
    expected_calendar = [
        "calendar__day_of_week_sin",
        "calendar__day_of_week_cos",
        "calendar__day_of_year_sin",
        "calendar__day_of_year_cos",
    ]
    for filename in (
        "experiment_daily_mwh_autogluon.yaml",
        "experiment_daily_mwh_autogluon_tft.yaml",
    ):
        config = yaml.safe_load(
            (project_root / "configs" / filename).read_text(encoding="utf-8")
        )
        assert config["covariates"]["past"]["selected"] == []
        assert config["covariates"]["known"]["deterministic"] == expected_calendar


def test_tft_profile_does_not_add_redundant_capacity_or_technology_static_fields():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon_tft.yaml").read_text(
            encoding="utf-8"
        )
    )
    static = config["covariates"]["known"]["static_metadata"]

    assert static["numeric_columns"] == ["effective_capacity_mw", "gross_head_m"]
    assert static["optional_numeric_columns"] == [
        "useful_reservoir_capacity_m3", "basin_area_km2"
    ]
    assert static["optional_categorical_columns"] == ["turbine_type"]


def test_feature_selection_contract_excludes_formula_derived_and_redundant_variables():
    project_root = Path(__file__).resolve().parents[1]
    selection = yaml.safe_load(
        (project_root / "configs" / "daily_hydro_feature_selection.yaml").read_text(
            encoding="utf-8"
        )
    )
    rows = pd.read_csv(
        project_root / "data" / "reference" / "daily_hydro_feature_selection.csv"
    )

    assert selection["baseline"]["model_input"]["external_past_covariates"] == []
    assert selection["baseline"]["model_input"]["explicit_target_lag_covariates"] == []
    assert rows["variable_id"].is_unique
    assert rows.loc[rows["variable_id"] == "capacity_factor", "selection_decision"].iloc[0] == "EXCLUDE"
    assert rows.loc[rows["variable_id"] == "hydraulic_efficiency", "selection_decision"].iloc[0] == "EXCLUDE_FROM_FIRST_MODEL"
    assert rows.loc[rows["variable_id"] == "specific_generation", "selection_decision"].iloc[0] == "EXCLUDE"


def test_chronos_daily_profile_is_not_blocked_by_unverified_static_ficha_metadata():
    project_root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load(
        (project_root / "configs" / "experiment_daily_mwh_autogluon.yaml").read_text(
            encoding="utf-8"
        )
    )

    assert config["model"]["model"] == "Chronos2"
    assert config["covariates"]["past"]["selected"] == []
    assert config["covariates"]["known"]["static_metadata"] == {}
