from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts.build_daily_forecast_origin_targets import (
    ForecastOriginTargetError,
    build_forecast_origin_targets,
)


def _daily_gold(days: int = 20) -> pd.DataFrame:
    dates = pd.date_range("2020-01-01", periods=days, freq="D")
    rows = []
    for index, day in enumerate(dates):
        rows.append({
            "date": day.date().isoformat(),
            "company_id": "company-1",
            "plant_id": "plant-1",
            "unit_id": "unit-1",
            "canonical_unit_id": "canonical-unit-1",
            "canonical_plant_id": "canonical-plant-1",
            "basin_id": "basin-1",
            "generation_energy_mwh": float(100 + index),
            "energy_unit": "MWh/day",
            "quality_flag": "VERIFIED",
            "target_source": "COES_OFFICIAL_DAILY_ENERGY",
            "source_file": "coes_official_daily.csv",
            "source_sha256": "a" * 64,
            "observed_at": f"{day.date().isoformat()}T00:00:00-05:00",
            "available_at": f"{(day + pd.Timedelta(days=1)).date().isoformat()}T08:00:00-05:00",
            "measurement_boundary": "unit_terminal",
            "identity_crosswalk_ref": "docs/identity/crosswalk.csv#unit-1",
            "static_attributes_json": "{}",
        })
    return pd.DataFrame(rows)


def test_expands_daily_gold_to_multiple_origin_horizon_rows(tmp_path):
    gold = tmp_path / "gold.csv"
    output = tmp_path / "origin_targets.csv"
    _daily_gold().to_csv(gold, index=False)

    result = build_forecast_origin_targets(gold, output)

    panel = pd.read_csv(output)
    assert result["status"] == "BUILT"
    assert set(panel["horizon_days"]) == {1, 3, 7, 14}
    assert panel["canonical_unit_id"].nunique() == 1
    assert panel["canonical_plant_id"].nunique() == 1
    assert panel["basin_id"].nunique() == 1
    assert panel.duplicated([
        "canonical_unit_id", "target_date", "forecast_origin", "horizon_days"
    ]).sum() == 0
    origins = pd.to_datetime(panel["forecast_origin"], utc=True)
    target_dates = pd.to_datetime(panel["target_date"])
    origin_local_dates = origins.dt.tz_convert("America/Lima").dt.date
    expected_deltas = [
        (target_day.date() - origin_day).days
        for origin_day, target_day in zip(origin_local_dates, target_dates, strict=True)
    ]
    assert set(expected_deltas) == {1, 3, 7, 14}
    target_available = pd.to_datetime(panel["target_available_at"], utc=True)
    assert (target_available > origins).all()


def test_expansion_reuses_hash_valid_cache_without_rebuilding(tmp_path):
    gold = tmp_path / "gold.csv"
    output = tmp_path / "origin_targets.csv"
    _daily_gold().to_csv(gold, index=False)

    first = build_forecast_origin_targets(gold, output)
    second = build_forecast_origin_targets(gold, output)

    assert first["execution_status"] == "BUILT"
    assert second["execution_status"] == "REUSED_VALID_CACHE"
    assert second["output_sha256"] == first["output_sha256"]


def test_expansion_requires_canonical_unit_and_plant_identity(tmp_path):
    gold = tmp_path / "gold.csv"
    output = tmp_path / "origin_targets.csv"
    frame = _daily_gold()
    frame.drop(columns=["canonical_unit_id"]).to_csv(gold, index=False)

    with pytest.raises(ForecastOriginTargetError, match="canonical_unit_id"):
        build_forecast_origin_targets(gold, output)


def test_future_target_label_available_at_origin_is_excluded(tmp_path):
    gold = tmp_path / "gold.csv"
    output = tmp_path / "origin_targets.csv"
    frame = _daily_gold(days=5)
    # Day 3 target was published before the end of day 2. This cannot be used
    # as a genuine future target for the D+1 example.
    frame.loc[2, "available_at"] = "2020-01-02T20:00:00-05:00"
    frame.to_csv(gold, index=False)

    result = build_forecast_origin_targets(gold, output, horizons=(1,))
    panel = pd.read_csv(output)

    assert result["skipped_label_already_available"] >= 1
    assert not (
        (panel["target_date"] == "2020-01-03")
        & (panel["origin_date"] == "2020-01-02")
    ).any()


def test_gold_must_be_verified_official_daily_energy(tmp_path):
    gold = tmp_path / "gold.csv"
    output = tmp_path / "origin_targets.csv"
    frame = _daily_gold()
    frame.loc[0, "target_source"] = "COES_INTERVAL_CANDIDATE"
    frame.to_csv(gold, index=False)

    with pytest.raises(ForecastOriginTargetError, match="COES_OFFICIAL_DAILY_ENERGY"):
        build_forecast_origin_targets(gold, output)
