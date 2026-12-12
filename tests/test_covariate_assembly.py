import pandas as pd
import pytest

from hydropower_forecasting.data.covariate_assembly import (
    CovariateAssemblyError,
    SourceSpec,
    attach_future_forecast_vintage,
    attach_past_observation_table,
    build_feature_matrix,
    join_static_dimension,
)


def test_past_observations_are_selected_by_both_event_and_availability_cutoffs():
    origins = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "timestamp": pd.to_datetime(["2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-01T23:59:00Z", "2026-01-02T23:59:00Z"]),
    })
    observations = pd.DataFrame({
        "entity_id": ["P1", "P1", "P1"],
        "event_time": pd.to_datetime([
            "2026-01-01T00:00:00Z", "2026-01-01T12:00:00Z", "2026-01-02T10:00:00Z"
        ]),
        "available_at": pd.to_datetime([
            "2026-01-01T01:00:00Z", "2026-01-02T00:01:00Z", "2026-01-02T10:01:00Z"
        ]),
        "flow_m3_s": [10.0, 20.0, 30.0],
    })
    result, audit = attach_past_observation_table(
        origins, observations, SourceSpec("ana", ("flow_m3_s",), "2D")
    )
    assert result["ana__flow_m3_s"].tolist() == [10.0, 30.0]
    assert audit["role"] == "past_observation"
    assert result.loc[0, "ana__event_time"] < result.loc[0, "forecast_origin"]


def test_past_observation_excludes_future_event_not_available_at_origin():
    origins = pd.DataFrame({
        "entity_id": ["P1"],
        "forecast_origin": pd.to_datetime(["2026-01-01T00:00:00Z"]),
    })
    source = pd.DataFrame({
        "entity_id": ["P1"], "event_time": pd.to_datetime(["2026-01-01T01:00:00Z"]),
        "available_at": pd.to_datetime(["2026-01-01T01:01:00Z"]), "rain_mm": [2.0],
    })
    result, _ = attach_past_observation_table(
        origins, source, SourceSpec("senamhi", ("rain_mm",), "2D")
    )
    assert pd.isna(result.loc[0, "senamhi__rain_mm"])


def test_future_vintage_uses_latest_eligible_issue_and_exact_valid_time():
    grid = pd.DataFrame({
        "entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-02T00:00:00Z"]),
    })
    source = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "issue_time": pd.to_datetime(["2026-01-01T00:00:00Z", "2026-01-02T00:30:00Z"]),
        "available_at": pd.to_datetime(["2026-01-01T01:00:00Z", "2026-01-02T00:45:00Z"]),
        "valid_time": pd.to_datetime(["2026-01-03T00:00:00Z", "2026-01-03T00:00:00Z"]),
        "precip_forecast_mm": [5.0, 9.0],
    })
    result, audit = attach_future_forecast_vintage(
        grid, source, source_id="nwp", value_columns=("precip_forecast_mm",)
    )
    assert result.loc[0, "nwp__precip_forecast_mm"] == 5.0
    assert audit["selected_grid_rows"] == 1


def test_future_vintage_rejects_mismatched_valid_time_and_future_issue():
    grid = pd.DataFrame({
        "entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-02T00:00:00Z"]),
    })
    source = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "issue_time": pd.to_datetime(["2026-01-01T00:00:00Z", "2026-01-02T02:00:00Z"]),
        "available_at": pd.to_datetime(["2026-01-01T01:00:00Z", "2026-01-02T02:10:00Z"]),
        "valid_time": pd.to_datetime(["2026-01-04T00:00:00Z", "2026-01-03T00:00:00Z"]),
        "precip_forecast_mm": [5.0, 9.0],
    })
    result, _ = attach_future_forecast_vintage(
        grid, source, source_id="nwp", value_columns=("precip_forecast_mm",)
    )
    assert pd.isna(result.loc[0, "nwp__precip_forecast_mm"])


def test_static_dimension_requires_one_verified_row_per_entity_and_retains_panel_grain():
    panel = pd.DataFrame({
        "entity_id": ["P1", "P1"], "timestamp": pd.to_datetime(["2026-01-01", "2026-01-02"]),
        "y": [1.0, 2.0],
    })
    dimension = pd.DataFrame({
        "entity_id": ["P1"], "capacity_mw": [100.0], "regime": ["seasonal_reservoir"],
        "status": ["VERIFIED"],
    })
    result, audit = join_static_dimension(
        panel, dimension, dimension_name="plant", value_columns=("capacity_mw", "regime"),
        required_status_column="status",
    )
    assert result["capacity_mw"].tolist() == [100.0, 100.0]
    assert audit["grain"] == "one_row_per_entity_id"
    assert len(result) == len(panel)


def test_static_dimension_rejects_duplicated_entity_versions_without_epoch_key():
    panel = pd.DataFrame({"entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-01"])})
    dimension = pd.DataFrame({
        "entity_id": ["P1", "P1"], "capacity_mw": [100.0, 110.0], "status": ["VERIFIED"] * 2,
    })
    with pytest.raises(CovariateAssemblyError, match="versioned dimensions"):
        join_static_dimension(
            panel, dimension, dimension_name="plant", value_columns=("capacity_mw",),
            required_status_column="status",
        )


def test_feature_matrix_keeps_source_families_separate_and_preserves_missing_values():
    panel = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "timestamp": pd.to_datetime(["2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-01T23:59:00Z", "2026-01-02T23:59:00Z"]),
        "y": [10.0, 12.0],
    })
    static = pd.DataFrame({
        "entity_id": ["P1"], "capacity_mw": [100.0], "status": ["VERIFIED"],
    })
    hydro = pd.DataFrame({
        "entity_id": ["P1"], "event_time": pd.to_datetime(["2026-01-01T00:00:00Z"]),
        "available_at": pd.to_datetime(["2026-01-01T01:00:00Z"]), "flow_m3_s": [8.0],
    })
    result, report = build_feature_matrix(
        panel,
        static_dimensions={"plant": (static, ("capacity_mw",), "status")},
        past_sources={"ana": (hydro, SourceSpec("ana", ("flow_m3_s",), "2D"))},
    )
    assert report["feature_roles"] == {
        "capacity_mw": "static_dimension",
        "ana__flow_m3_s": "past_observation",
    }
    assert len(result) == len(panel)
    assert not result[report["model_feature_columns"]].isna().any().any()


def test_non_numeric_model_covariates_are_rejected_not_silently_encoded():
    origins = pd.DataFrame({
        "entity_id": ["P1"], "forecast_origin": pd.to_datetime(["2026-01-01T00:00:00Z"]),
    })
    source = pd.DataFrame({
        "entity_id": ["P1"], "event_time": pd.to_datetime(["2025-12-31T00:00:00Z"]),
        "available_at": pd.to_datetime(["2025-12-31T01:00:00Z"]), "status_text": ["good"],
    })
    with pytest.raises(CovariateAssemblyError, match="must be numeric"):
        attach_past_observation_table(
            origins, source, SourceSpec("ana", ("status_text",), "2D")
        )

def test_build_feature_matrix_adds_future_vintage_columns_with_distinct_family():
    panel = pd.DataFrame({
        "entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-02T00:00:00Z"]), "y": [12.0],
    })
    grid = panel[["entity_id", "timestamp", "forecast_origin"]].copy()
    vintages = pd.DataFrame({
        "entity_id": ["P1"], "issue_time": pd.to_datetime(["2026-01-01T00:00:00Z"]),
        "available_at": pd.to_datetime(["2026-01-01T01:00:00Z"]),
        "valid_time": pd.to_datetime(["2026-01-03T00:00:00Z"]), "rain_fcst": [4.5],
    })
    result, report = build_feature_matrix(
        panel, future_sources={"nwp": (vintages, ("rain_fcst",))}, future_grid=grid,
    )
    assert result.loc[0, "nwp__rain_fcst"] == 4.5
    assert report["feature_roles"]["nwp__rain_fcst"] == "known_future_vintage"


def test_build_feature_matrix_rejects_deterministic_feature_collision():
    panel = pd.DataFrame({
        "entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-02T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-01T23:59:00Z"]),
    })
    static = pd.DataFrame({"entity_id": ["P1"], "cap_mw": [100.0]})
    deterministic = panel[["entity_id", "timestamp"]].assign(cap_mw=[0.5])
    with pytest.raises(CovariateAssemblyError, match="collisions"):
        build_feature_matrix(
            panel,
            static_dimensions={"plant": (static, ("cap_mw",), None)},
            deterministic_known=deterministic,
        )

def test_static_dimension_vintage_is_checked_against_origin_and_target_date():
    panel = pd.DataFrame({
        "entity_id": ["P1"],
        "timestamp": pd.to_datetime(["2026-01-03T00:00:00Z"]),
        "forecast_origin": pd.to_datetime(["2026-01-02T00:00:00Z"]),
    })
    dimension = pd.DataFrame({
        "entity_id": ["P1"], "capacity_mw": [100.0], "status": ["VERIFIED"],
        "metadata_available_at": pd.to_datetime(["2026-01-01T00:00:00Z"]),
        "metadata_valid_from": ["2026-01-01"], "metadata_valid_to": ["2026-12-31"],
    })
    joined, _ = join_static_dimension(
        panel, dimension, dimension_name="plant", value_columns=("capacity_mw",),
        required_status_column="status",
    )
    assert joined.loc[0, "capacity_mw"] == 100.0

    late = dimension.copy()
    late["metadata_available_at"] = pd.to_datetime(["2026-01-02T01:00:00Z"])
    with pytest.raises(CovariateAssemblyError, match="published after"):
        join_static_dimension(
            panel, late, dimension_name="plant", value_columns=("capacity_mw",),
            required_status_column="status",
        )

    expired = dimension.copy()
    expired["metadata_valid_to"] = ["2026-01-02"]
    with pytest.raises(CovariateAssemblyError, match="validity does not cover"):
        join_static_dimension(
            panel, expired, dimension_name="plant", value_columns=("capacity_mw",),
            required_status_column="status",
        )
