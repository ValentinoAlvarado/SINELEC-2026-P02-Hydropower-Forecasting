from __future__ import annotations

import pandas as pd
import pytest

from scripts.audit_sicoes_daily_target_missingness import audit_missingness


def _row(day: str, point: str, status: str, interval_sum: float = 1.0) -> dict:
    return {
        "measurement_date": day,
        "measurement_point": point,
        "company": "COMPANY",
        "central": f"CENTRAL-{point}",
        "unit": f"UNIT-{point}",
        "reported_total_status": status,
        "interval_value_count": 96,
        "interval_sum_source_native": interval_sum,
        "duplicate_series_date_key": False,
    }


def _fixture() -> pd.DataFrame:
    return pd.DataFrame([
        _row("2026-11-01", "001", "POSITIVE"),
        _row("2026-11-02", "001", "MISSING"),
        _row("2026-11-03", "001", "MISSING"),
        _row("2026-11-01", "002", "MISSING"),
        _row("2026-11-02", "002", "MISSING"),
        _row("2026-11-03", "002", "MISSING"),
        _row("2026-11-02", "003", "ZERO", interval_sum=0.0),
    ])


def test_missingness_audit_separates_persistent_and_intermittent_series():
    by_series, by_date, runs, report = audit_missingness(_fixture())

    assert len(by_series) == 2
    assert report["missing_total_rows_with_valid_dates"] == 5
    assert report["affected_series"] == 2
    assert report["series_all_observed_dates_missing"] == 1
    assert report["series_with_intermittent_missingness"] == 1
    assert report["missing_date_runs"] == 2
    persistent = by_series.loc[
        by_series["measurement_point"] == "002"
    ].iloc[0]
    intermittent = by_series.loc[
        by_series["measurement_point"] == "001"
    ].iloc[0]
    assert persistent["missingness_class"] == "ALL_OBSERVED_DATES_MISSING"
    assert persistent["missing_rate_pct"] == 100.0
    assert intermittent["missingness_class"] == "INTERMITTENT_MISSING"
    assert intermittent["longest_missing_run_days"] == 2
    assert len(by_date) == 3
    assert by_date.loc[
        by_date["measurement_date"] == "2026-11-02", "missing_total_rows"
    ].iloc[0] == 2
    assert len(runs) == 2
    assert report["engineering_decision"]["training_authorized"] is False


def test_missingness_audit_quarantines_unparseable_dates_from_calendar_patterns():
    frame = _fixture()
    frame.loc[1, "measurement_date"] = "not-a-date"

    by_series, by_date, runs, report = audit_missingness(frame)

    assert report["input_rows"] == 7
    assert report["invalid_or_unparseable_date_rows"] == 1
    assert report["missing_total_rows_including_invalid_dates"] == 5
    assert report["missing_total_rows_with_valid_dates"] == 4
    assert len(by_date) == 3


def test_missingness_audit_requires_row_audit_schema():
    with pytest.raises(ValueError, match="interval_value_count"):
        audit_missingness(pd.DataFrame({"measurement_date": ["2026-11-01"]}))
