from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.train_coes_daily_candidate_exploratory import (
    build_direct_horizon_examples,
    chronological_split,
    regression_metrics,
)


def _candidates(days: int = 500) -> pd.DataFrame:
    dates = pd.date_range("2020-01-01", periods=days, freq="D")
    rows = []
    for series_index in range(2):
        for index, day in enumerate(dates):
            value = 100.0 + 10.0 * series_index + 0.05 * index + 3.0 * np.sin(index / 8)
            rows.append({
                "source_series_id": f"series_{series_index}",
                "date": day,
                "generation_energy_mwh_candidate": value,
                "derivation_status": "DERIVED_CANDIDATE_FROM_CORROBORATED_PORTAL_SEMANTICS",
            })
    return pd.DataFrame(rows)


def test_horizon_examples_use_only_values_before_origin():
    frame = _candidates()
    examples, report = build_direct_horizon_examples(
        frame, horizon_days=1, min_valid_days_per_series=365
    )

    assert len(examples) > 0
    assert report["source_series_meeting_minimum_valid_days"] == 2
    row = examples.iloc[0]
    assert row["forecast_origin_date"] < row["target_date"]
    assert row["lag_1d"] < row["target_date"].day + 1000
    assert row["lag_1d"] == pytest.approx(100.0 + 0.05 * 28 + 3.0 * np.sin(28 / 8))


def test_temporal_split_keeps_training_targets_before_test_targets():
    examples, _ = build_direct_horizon_examples(
        _candidates(), horizon_days=7, min_valid_days_per_series=365
    )
    train, test, cutoff = chronological_split(examples, test_fraction=0.2)

    assert not train.empty
    assert not test.empty
    assert train["target_date"].max() < pd.Timestamp(cutoff)
    assert test["forecast_origin_date"].min() >= pd.Timestamp(cutoff)
    assert pd.Timestamp(cutoff) == test["forecast_origin_date"].min()


def test_metrics_are_finite_for_nonzero_actuals():
    result = regression_metrics(
        np.asarray([10.0, 20.0]),
        np.asarray([12.0, 18.0]),
    )
    assert result["mae_candidate_units"] == pytest.approx(2.0)
    assert result["rmse_candidate_units"] == pytest.approx(2.0)
    assert result["wape"] == pytest.approx(4 / 30)
