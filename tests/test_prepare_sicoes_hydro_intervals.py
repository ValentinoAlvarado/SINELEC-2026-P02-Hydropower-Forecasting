from datetime import date

from scripts.prepare_sicoes_hydro_intervals import month_windows


def test_month_windows_split_cross_year_range_without_overlap():
    assert list(month_windows(date(2025, 12, 15), date(2026, 2, 10))) == [
        (date(2025, 12, 15), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 10)),
    ]


def test_month_windows_support_single_day():
    assert list(month_windows(date(2026, 11, 3), date(2026, 11, 3))) == [
        (date(2026, 11, 3), date(2026, 11, 3))
    ]
