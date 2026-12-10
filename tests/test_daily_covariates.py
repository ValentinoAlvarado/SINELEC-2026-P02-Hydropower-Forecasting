import pandas as pd
import pytest

from hydropower_forecasting.data.daily_covariates import (
    DailyCovariateError,
    KNOWN_FEATURE_COLUMNS,
    build_daily_known_covariates,
    build_static_feature_table,
    expand_static_as_known_covariates,
)


def test_daily_known_covariates_cover_future_dates_and_are_deterministic():
    grid = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "timestamp": pd.to_datetime([
            "2026-01-01T00:00:00-05:00",
            "2026-01-02T00:00:00-05:00",
        ]),
    })
    result = build_daily_known_covariates(grid)
    assert tuple(column for column in result if column.startswith("calendar__")) == KNOWN_FEATURE_COLUMNS
    assert len(result) == 2
    assert result["calendar__is_weekend"].tolist() == [0, 0]
    assert result.loc[0, "calendar__day_of_week_sin"] != result.loc[1, "calendar__day_of_week_sin"]


def test_daily_known_covariates_reject_naive_timestamps_and_duplicates():
    with pytest.raises(DailyCovariateError, match="timezone-aware"):
        build_daily_known_covariates(pd.DataFrame({
            "entity_id": ["P1"], "timestamp": pd.to_datetime(["2026-01-01"])
        }))
    duplicated = pd.DataFrame({
        "entity_id": ["P1", "P1"],
        "timestamp": pd.to_datetime([
            "2026-01-01T00:00:00-05:00", "2026-01-01T00:00:00-05:00"
        ]),
    })
    with pytest.raises(DailyCovariateError, match="duplicate"):
        build_daily_known_covariates(duplicated)


def static_cohort():
    return pd.DataFrame([{
        "entity_id": "P1",
        "operation_start_date": "2020-01-01",
        "operation_end_date": "2030-12-31",
        "regulation_regime": "seasonal_reservoir",
        "regulation_regime_status": "VERIFIED",
        "regulation_regime_source_ref": "source:regime",
        "regulation_regime_classification_rationale": "documented seasonal storage",
        "effective_capacity_mw": 100.0,
        "gross_head_m": 250.0,
        "metadata_available_at": "2019-12-01T12:00:00-05:00",
        "metadata_source_ref": "source:static",
        "metadata_valid_from": "2020-01-01",
        "metadata_valid_to": "2030-12-31",
        "metadata_status": "VERIFIED",
        "turbine_type": "Pelton",
    }])


def test_static_registry_is_one_row_per_entity_and_preserves_provenance():
    result = build_static_feature_table(static_cohort())
    assert len(result) == 1
    assert result.loc[0, "static__effective_capacity_mw"] == 100.0
    assert result.loc[0, "static__regulation_regime"] == "seasonal_reservoir"
    assert result.loc[0, "static__turbine_type"] == "Pelton"
    assert result.loc[0, "metadata_status"] == "VERIFIED"


def test_static_registry_rejects_unverified_or_invalid_metadata():
    cohort = static_cohort()
    cohort.loc[0, "metadata_status"] = "HOLD"
    with pytest.raises(DailyCovariateError, match="metadata_status=VERIFIED"):
        build_static_feature_table(cohort)
    cohort = static_cohort()
    cohort.loc[0, "gross_head_m"] = 0
    with pytest.raises(DailyCovariateError, match="gross_head_m"):
        build_static_feature_table(cohort)


def test_static_expansion_checks_vintage_and_validity_at_forecast_origin():
    static = build_static_feature_table(static_cohort())
    grid = pd.DataFrame([{
        "entity_id": "P1",
        "timestamp": pd.Timestamp("2026-01-02T00:00:00-05:00"),
        "forecast_origin": pd.Timestamp("2026-01-01T23:59:59-05:00"),
    }])
    result = expand_static_as_known_covariates(static, grid)
    assert result.loc[0, "plant_static__effective_capacity_mw"] == 100.0
    assert result.loc[0, "plant_regulation_regime__seasonal_reservoir"] == 1
    assert sum(
        int(result.loc[0, f"plant_regulation_regime__{level}"])
        for level in (
            "run_of_river", "intraday_pondage", "short_term_reservoir",
            "seasonal_reservoir", "multiannual_reservoir",
        )
    ) == 1

    late = grid.copy()
    late["forecast_origin"] = pd.Timestamp("2019-01-01T00:00:00-05:00")
    with pytest.raises(DailyCovariateError, match="not available"):
        expand_static_as_known_covariates(static, late)

    outside = grid.copy()
    outside["timestamp"] = pd.Timestamp("2031-01-01T00:00:00-05:00")
    with pytest.raises(DailyCovariateError, match="validity"):
        expand_static_as_known_covariates(static, outside)
