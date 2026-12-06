"""Tests for optional AutoGluon integration; no empirical data are used."""

import json
import time
from pathlib import Path
from typing import ClassVar

import numpy as np
import pandas as pd
import pytest
import yaml

from hydropower_forecasting.models import autogluon_trainer as ag


def config():
    return {
        "enabled": True,
        "target": "generation_energy_mwh",
        "problem_type": "quantile",
        "eval_metric": "pinball_loss",
        "presets": "medium_quality",
        "time_limit": 1,
        "num_bag_folds": 0,
        "num_stack_levels": 0,
        "quantile_levels": [0.1, 0.5, 0.9],
        "inner_validation_fraction": 0.15,
        "models_dir": "outputs/autogluon/models",
        "feature_columns": "from_project",
        "forbidden_columns": [],
        "device": "cuda",
        "num_gpus": 1,
        "hyperparameters": {"NN_TORCH": {}},
    }


def mock_cuda(monkeypatch):
    class Cuda:
        @staticmethod
        def manual_seed_all(seed):
            return None

        @staticmethod
        def synchronize():
            return None

        @staticmethod
        def memory_allocated():
            return 0

        @staticmethod
        def reset_peak_memory_stats():
            return None

        @staticmethod
        def max_memory_allocated():
            return 1024

        @staticmethod
        def get_device_name(index):
            return "Test CUDA GPU"

    class Torch:
        cuda = Cuda()
        __version__ = "test"
        class version:
            cuda = "12.8"

        @staticmethod
        def manual_seed(seed):
            return None

    monkeypatch.setattr(ag, "_require_cuda", lambda: Torch())


def make_frame(n=30):
    dates = pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "observed_at": dates,
            "available_at": dates + pd.Timedelta(1, unit="h"),
            ag.TARGET: np.arange(n, dtype=float) + 5,
            "lag_1": np.arange(n, dtype=float) + 4,
            "day_of_week": dates.dayofweek,
        }
    )


def test_config_validation_rejects_random_bagging():
    cfg = config()
    cfg["num_bag_folds"] = 5
    with pytest.raises(ag.AutoGluonIntegrationError, match="num_bag_folds=0"):
        ag.load_autogluon_config_from_mapping(cfg)


def test_target_and_forbidden_predictor_validation():
    frame = make_frame()
    with pytest.raises(ag.AutoGluonIntegrationError, match="Forbidden predictors"):
        ag.validate_training_frame(frame, ag.TARGET, ["lag_1", "entity_id"])
    with pytest.raises(ag.AutoGluonIntegrationError, match="Forbidden predictors"):
        ag.validate_training_frame(frame, ag.TARGET, ["lag_1", "acquisition_id"])
    with pytest.raises(ag.AutoGluonIntegrationError, match="Unexpected target"):
        ag.validate_training_frame(frame, "wrong_target", ["lag_1"])


class FakePredictor:
    instances: ClassVar[list] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.is_fit = False
        self.problem_type = "quantile"
        self.quantile_levels = [0.1, 0.5, 0.9]
        self.fit_args = None
        FakePredictor.instances.append(self)

    def fit(self, **kwargs):
        self.fit_args = kwargs
        self.is_fit = True
        train = kwargs["train_data"]
        tuning = kwargs["tuning_data"]
        # The split is made by timestamp before timestamps are removed from predictors.
        assert train[ag.TARGET].max() < tuning[ag.TARGET].min()
        assert "observed_at" not in train.columns
        assert "available_at" not in train.columns
        return self

    def predict(self, frame, as_pandas=True):
        # Fixture relation: target = lag_1 + 1; the outer test label was never fitted.
        assert self.fit_args["tuning_data"][ag.TARGET].max() < frame["lag_1"].iloc[0] + 1
        return pd.DataFrame({"0.1": [1.0], "0.5": [2.0], "0.9": [3.0]})

    def leaderboard(self, silent=True):
        return pd.DataFrame({"model": ["NeuralNetTorch"], "score_val": [-0.1]})

    def model_names(self):
        return ["NeuralNetTorch"]


def test_quantile_training_uses_chronological_inner_validation(monkeypatch, tmp_path):
    mock_cuda(monkeypatch)
    FakePredictor.instances.clear()
    monkeypatch.setattr(ag, "_predictor_class", lambda: FakePredictor)
    frame = make_frame(25)
    predictor = ag.train_quantile_predictor(
        frame, ["lag_1", "day_of_week"], tmp_path / "fold-model", config(), seed=9
    )
    assert predictor.is_fit
    assert predictor.kwargs["problem_type"] == "quantile"
    assert predictor.kwargs["eval_metric"] == "pinball_loss"
    assert predictor.fit_args["num_bag_folds"] == 0
    assert predictor.fit_args["num_stack_levels"] == 0
    assert predictor.fit_args["auto_stack"] is False
    assert predictor.fit_args["refit_full"] is True
    assert predictor.fit_args["num_gpus"] == 1
    assert "NN_TORCH" in predictor.fit_args["hyperparameters"]
    assert "random_seed" not in predictor.fit_args
    assert predictor._p02_cuda_audit["verified"] is True
    assert predictor._p02_cuda_audit["peak_allocated_bytes"] > 0
    assert predictor._p02_cuda_audit["fitted_models"] == ["NeuralNetTorch"]
    audit_path = tmp_path / "fold-model" / "cuda_training_audit.json"
    assert json.loads(audit_path.read_text(encoding="utf-8"))["verified"] is True


def test_walk_forward_autogluon_preserves_outer_origins_and_quantiles(monkeypatch, tmp_path):
    mock_cuda(monkeypatch)
    FakePredictor.instances.clear()
    monkeypatch.setattr(ag, "_predictor_class", lambda: FakePredictor)
    result = ag.walk_forward_autogluon_evaluate(
        make_frame(30),
        ["lag_1", "day_of_week"],
        config(),
        tmp_path,
        entity_id="PLANT-A",
        min_train_days=25,
        step_days=1,
        horizon_days=1,
        seed=12,
    )
    predictions = result["predictions"]
    assert len(predictions) == 5
    assert predictions["timestamp"].is_monotonic_increasing
    assert {"q0.1", "q0.5", "q0.9"}.issubset(predictions.columns)
    assert result["metrics"]["pinball_q0.5"] >= 0
    expected_pinballs = [
        ag.pinball_loss(predictions["actual"].to_numpy(), predictions[f"q{q:g}"].to_numpy(), q)
        for q in config()["quantile_levels"]
    ]
    expected_wql = 2 * sum(expected_pinballs) / np.mean(np.abs(predictions["actual"]))
    assert np.isclose(result["metrics"]["wql"], expected_wql)
    assert (predictions["origin_time"] < predictions["timestamp"]).all()
    assert all(
        instance.kwargs["problem_type"] == "quantile" for instance in FakePredictor.instances
    )
    assert (tmp_path / "predictions_PLANT-A.csv").is_file()
    assert (tmp_path / "leaderboard_PLANT-A.csv").is_file()
    assert (tmp_path / "error_analysis_PLANT-A.csv").is_file()


def test_point_prediction_is_not_accepted_as_quantile_output():
    class PointOnly:
        problem_type = "quantile"
        quantile_levels: ClassVar[list[float]] = [0.1, 0.5, 0.9]

        def predict(self, frame, as_pandas=True):
            return pd.Series([2.0])

    with pytest.raises(ag.AutoGluonIntegrationError, match="point Series"):
        ag._extract_quantile_predictions(PointOnly(), pd.DataFrame({"x": [1]}), [0.1, 0.5, 0.9])


def test_autogluon_cli_runner_returns_blocked_manifest_without_optional_dependency(
    tmp_path, monkeypatch
):
    cfg_path = tmp_path / "configs" / "autogluon.yaml"
    cfg_path.parent.mkdir()
    cfg_path.write_text(yaml.safe_dump(config()), encoding="utf-8")
    monkeypatch.setattr(
        ag.importlib.metadata,
        "version",
        lambda name: (_ for _ in ()).throw(ag.importlib.metadata.PackageNotFoundError(name)),
    )
    result = ag.run_autogluon_experiment(cfg_path)
    assert result["status"] == "BLOCKED"
    manifest = yaml.safe_load(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["status"] == "BLOCKED"
    assert manifest["metrics"] == {}


def test_real_autogluon_quantile_fit_predict_and_reload(tmp_path):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("CUDA GPU required by the P02 training policy.")
    pytest.importorskip("autogluon.tabular")
    cfg = config()
    cfg["time_limit"] = 45
    cfg["hyperparameters"] = {"NN_TORCH": {"num_epochs": 20, "learning_rate": 1e-3, "batch_size": 32}}
    frame = make_frame(80)
    predictor_path = tmp_path / "real-autogluon"
    predictor = ag.train_quantile_predictor(
        frame, ["lag_1", "day_of_week"], predictor_path, cfg, seed=19
    )
    result = ag._extract_quantile_predictions(
        predictor, frame[["lag_1", "day_of_week"]].tail(2), cfg["quantile_levels"]
    )
    assert result.shape == (2, 3)
    assert predictor.is_fit
    assert predictor._p02_cuda_audit["verified"] is True
    assert predictor._p02_cuda_audit["device"] == "cuda:0"
    assert predictor._p02_cuda_audit["peak_allocated_bytes"] > predictor._p02_cuda_audit["allocated_before_bytes"]
    assert any("NeuralNetTorch" in name for name in predictor._p02_cuda_audit["fitted_models"])
    assert predictor_path.is_dir()
    assert list(predictor.quantile_levels) == cfg["quantile_levels"]
    from autogluon.tabular import TabularPredictor

    restored = TabularPredictor.load(str(predictor_path))
    assert restored.is_fit
    restored_predictions = ag._extract_quantile_predictions(
        restored, frame[["lag_1", "day_of_week"]].tail(2), cfg["quantile_levels"]
    )
    assert restored_predictions.shape == (2, 3)
    audit_path = predictor_path / "cuda_training_audit.json"
    persisted_audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert persisted_audit["verified"] is True
    assert persisted_audit["fit_completed"] is True
    assert persisted_audit["problem_type"] == "quantile"
    assert persisted_audit["verification_scope"] == "cuda_fit_and_quantile_predictor_contract"
    assert persisted_audit["peak_allocated_bytes"] > persisted_audit["allocated_before_bytes"]
    assert any("NeuralNetTorch" in name for name in persisted_audit["fitted_models"])


def test_repository_autogluon_yaml_is_valid():
    project_root = Path(__file__).resolve().parents[1]
    parsed = ag.load_autogluon_config(project_root / "configs" / "autogluon.yaml")
    assert parsed["target"] == ag.TARGET
    assert parsed["num_bag_folds"] == 0
    assert parsed["num_stack_levels"] == 0
    assert parsed["problem_type"] == "quantile"


def test_walk_forward_excludes_labels_not_available_at_origin(monkeypatch, tmp_path):
    mock_cuda(monkeypatch)
    FakePredictor.instances.clear()
    monkeypatch.setattr(ag, "_predictor_class", lambda: FakePredictor)
    frame = make_frame(30)
    frame.loc[24, "available_at"] = frame.loc[28, "observed_at"] + pd.Timedelta(1, unit="h")
    result = ag.walk_forward_autogluon_evaluate(
        frame,
        ["lag_1", "day_of_week"],
        config(),
        tmp_path,
        entity_id="PLANT-LATE",
        min_train_days=25,
        step_days=1,
        horizon_days=1,
        seed=13,
    )
    predictions = result["predictions"]
    assert predictions.iloc[0]["timestamp"] == frame.loc[26, "observed_at"]
    assert predictions.iloc[0]["train_rows"] == 25


def test_quantile_numpy_matrix_is_mapped_to_configured_levels():
    class MatrixPredictor:
        problem_type = "quantile"
        quantile_levels: ClassVar[list[float]] = [0.1, 0.5, 0.9]

        def predict(self, frame, as_pandas=False):
            return np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])

    result = ag._extract_quantile_predictions(
        MatrixPredictor(), pd.DataFrame({"x": [1, 2]}), [0.1, 0.5, 0.9]
    )
    assert result.to_dict(orient="list") == {
        "q0.1": [1.0, 4.0],
        "q0.5": [2.0, 5.0],
        "q0.9": [3.0, 6.0],
    }


def test_config_requires_median_and_interval_quantiles():
    cfg = config()
    cfg["quantile_levels"] = [0.1, 0.9]
    with pytest.raises(ag.AutoGluonIntegrationError, match="q0.5"):
        ag.load_autogluon_config_from_mapping(cfg)


def test_predictor_features_must_be_numeric_and_finite():
    frame = make_frame()
    frame.loc[5, "lag_1"] = np.inf
    with pytest.raises(ag.AutoGluonIntegrationError, match="numeric and finite"):
        ag.validate_training_frame(frame, ag.TARGET, ["lag_1"])
    frame = make_frame()
    frame["lag_1"] = frame["lag_1"].astype(object)
    frame.loc[5, "lag_1"] = "identifier-like"
    with pytest.raises(ag.AutoGluonIntegrationError, match="numeric and finite"):
        ag.validate_training_frame(frame, ag.TARGET, ["lag_1"])


def test_non_finite_quantile_matrix_is_rejected():
    class InvalidMatrixPredictor:
        problem_type = "quantile"
        quantile_levels: ClassVar[list[float]] = [0.1, 0.5, 0.9]

        def predict(self, frame, as_pandas=False):
            return np.array([[1.0, np.nan, 3.0]])

    with pytest.raises(ag.AutoGluonIntegrationError, match="non-finite"):
        ag._extract_quantile_predictions(
            InvalidMatrixPredictor(), pd.DataFrame({"x": [1]}), [0.1, 0.5, 0.9]
        )


def test_autogluon_walk_forward_stops_before_starting_fold_after_deadline(monkeypatch, tmp_path):
    mock_cuda(monkeypatch)
    FakePredictor.instances.clear()
    monkeypatch.setattr(ag, "_predictor_class", lambda: FakePredictor)
    result = ag.walk_forward_autogluon_evaluate(
        make_frame(30),
        ["lag_1", "day_of_week"],
        config(),
        tmp_path,
        entity_id="PLANT-BUDGET",
        min_train_days=25,
        step_days=1,
        horizon_days=1,
        seed=21,
        deadline_monotonic=time.monotonic() - 1,
    )
    assert result["predictions"].empty
    assert result["folds_completed"] == 0
    assert result["budget_exhausted"] is True
    assert FakePredictor.instances == []


def test_config_rejects_cpu_estimator():
    cfg = config()
    cfg["hyperparameters"] = {"GBM": {}}
    with pytest.raises(ag.AutoGluonIntegrationError, match="CUDA-only policy"):
        ag.load_autogluon_config_from_mapping(cfg)


def test_config_requires_cuda_device_and_single_gpu():
    cfg = config()
    cfg["num_gpus"] = 0
    with pytest.raises(ag.AutoGluonIntegrationError, match="num_gpus=1"):
        ag.load_autogluon_config_from_mapping(cfg)
