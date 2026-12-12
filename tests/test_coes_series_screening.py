from __future__ import annotations

import json

import pandas as pd

from hydropower_forecasting.data.coes_series_screening import build_series_screening


def _write_silver_inputs(root):
    root.mkdir(parents=True)
    daily_rows = []
    for series_id, label, days, missing, negative, zero_run, positive in [
        ("s_a", "COMPANY A - PLANT A", 3, 0, 0, 1, True),
        ("s_b", "COMPANY B - PLANT B", 2, 4, 1, 0, True),
    ]:
        for day in range(1, days + 1):
            complete = missing == 0
            daily_rows.append({
                "source_series_id": series_id,
                "source_series_label_candidate": label,
                "operating_date_candidate": f"2025-01-0{day}",
                "interval_rows_present": 96,
                "duplicate_interval_timestamps": 0,
                "nonstandard_cadence_intervals": 0,
                "valid_numeric_intervals": 96 - missing,
                "missing_intervals": missing,
                "non_numeric_intervals": 0,
                "non_finite_intervals": 0,
                "zero_intervals": 10 if series_id == "s_a" else 0,
                "positive_intervals": 86 - missing if positive else 0,
                "negative_intervals": negative,
                "zero_run_threshold_events": int(zero_run and day == 1),
                "intervals_before_first_positive_candidate": 2 if day == 1 else 0,
                "complete_96_unique_regular_valid_intervals": complete,
                "complete_zero_day": False,
                "zero_share_review_flag": False,
                "zero_run_review_flag": bool(zero_run and day == 1),
                "pre_first_positive_candidate": day == 1,
            })
    pd.DataFrame(daily_rows).to_csv(root / "silver_coes_daily_quality.csv", index=False)
    pd.DataFrame([
        {
            "source_series_id": "s_a", "source_series_label_candidate": "COMPANY A - PLANT A",
            "source_column_mappings": json.dumps([{"source_file": "2018-2019.csv"}]),
            "first_positive_date_candidate": "2025-01-01",
            "identity_status": "UNVERIFIED_EXACT_HEADER_CANDIDATE",
            "crosswalk_status": "UNMAPPED", "official_operation_start_status": "NOT_AVAILABLE",
        },
        {
            "source_series_id": "s_b", "source_series_label_candidate": "COMPANY B - PLANT B",
            "source_column_mappings": json.dumps([{"source_file": "2020-2021.csv"}]),
            "first_positive_date_candidate": "2025-01-01",
            "identity_status": "UNVERIFIED_EXACT_HEADER_CANDIDATE",
            "crosswalk_status": "UNMAPPED", "official_operation_start_status": "NOT_AVAILABLE",
        },
    ]).to_csv(root / "silver_coes_series_catalog.csv", index=False)
    pd.DataFrame([
        {"source_series_id": "s_a", "duration_minutes": 60},
        {"source_series_id": "s_a", "duration_minutes": 120},
    ]).to_csv(root / "silver_coes_zero_runs_ge_threshold.csv", index=False)
    (root / "silver_manifest.json").write_text(json.dumps({
        "daily_energy_derived": False, "training_authorized": False
    }), encoding="utf-8")


def test_builds_multiaxis_candidate_screening_without_composite_score(tmp_path):
    silver = tmp_path / "silver"
    _write_silver_inputs(silver)
    output = tmp_path / "screening"

    summary = build_series_screening(silver, output)

    screening = pd.read_csv(output / "coes_series_screening.csv")
    yearly = pd.read_csv(output / "coes_series_yearly_coverage.csv")
    review = pd.read_csv(output / "coes_series_review_queue.csv")

    assert summary["candidate_series_count"] == 2
    assert summary["training_authorized"] is False
    assert summary["gold_authorized"] is False
    assert screening.iloc[0]["source_series_id"] == "s_a"
    assert screening.iloc[0]["complete_days"] == 3
    assert screening.iloc[0]["zero_run_events_at_least_threshold"] == 2
    assert screening.iloc[0]["zero_run_max_minutes_at_least_threshold"] == 120
    assert "composite_score" not in screening.columns
    assert len(yearly) == 2
    assert set(review["source_series_id"]) == {"s_a", "s_b"}


def test_empty_zero_run_file_is_supported(tmp_path):
    silver = tmp_path / "silver"
    _write_silver_inputs(silver)
    pd.DataFrame(columns=["source_series_id", "duration_minutes"]).to_csv(
        silver / "silver_coes_zero_runs_ge_threshold.csv", index=False
    )
    output = tmp_path / "screening"

    summary = build_series_screening(silver, output)

    assert summary["candidate_series_count"] == 2
    screening = pd.read_csv(output / "coes_series_screening.csv")
    assert screening["zero_run_events_at_least_threshold"].eq(0).all()
