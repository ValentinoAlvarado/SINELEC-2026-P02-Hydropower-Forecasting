from __future__ import annotations

import pandas as pd

from hydropower_forecasting.data.coes_series_audit import _cohort_assignment


def _row(series_id: str, label: str, first: str, last: str, profiled: int, complete: int, share: float, negatives: int = 0):
    return {
        "source_series_id": series_id,
        "source_series_label_candidate": label,
        "first_profile_date": first,
        "last_profile_date": last,
        "profiled_days": profiled,
        "complete_days": complete,
        "complete_day_share": share,
        "negative_intervals": negatives,
    }


def test_cohort_assignment_keeps_work_queues_disjoint():
    rows = [
        _row("a1", "HYDRO A", "2018-01-01", "2026-10-31", 3226, 3226, 1.0),
        _row("a2", "HYDRO B", "2018-01-01", "2026-10-31", 3226, 3200, 3200 / 3226),
        _row("b", "HYDRO C", "2020-01-01", "2026-10-31", 2496, 2000, 2000 / 2496),
        _row("d1", "DUPLICATE", "2018-01-01", "2019-12-31", 730, 10, 10 / 730),
        _row("d2", "DUPLICATE", "2018-01-01", "2019-12-31", 730, 8, 8 / 730),
        _row("bess", "COMPANY - BESS PLANT", "2022-01-01", "2026-10-31", 1765, 1000, 1000 / 1765, 25),
    ]
    result = _cohort_assignment(pd.DataFrame(rows))
    assert result.tolist() == [
        "A1_FULL_SPAN_COMPLETE",
        "A2_FULL_SPAN_WITH_GAPS",
        "B_PARTIAL_HISTORY",
        "X_DUPLICATE_HEADER_IDENTITY",
        "X_DUPLICATE_HEADER_IDENTITY",
        "X_BESS_SIGNED_POWER",
    ]


def test_bess_pattern_is_case_insensitive():
    frame = pd.DataFrame([_row("x", "Utility - bess station", "2024-01-01", "2026-10-31", 1000, 900, 0.9, 5)])
    assert _cohort_assignment(frame).iloc[0] == "X_BESS_SIGNED_POWER"
