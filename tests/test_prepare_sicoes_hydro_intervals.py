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


import pandas as pd
import pytest

from scripts.prepare_sicoes_hydro_intervals import (
    _profile_output_path,
    _write_csv_immutable,
)


def test_derived_csv_is_idempotent_and_refuses_different_overwrite(tmp_path):
    output = tmp_path / "history/profiles.csv"
    first = pd.DataFrame({"point": ["A", "B"], "value": [1.0, 2.0]})
    built = _write_csv_immutable(first, output, force=False)
    assert built["execution_status"] == "BUILT_OR_FORCED"

    reused = _write_csv_immutable(first, output, force=False)
    assert reused["execution_status"] == "REUSED_IDENTICAL_DERIVED_OUTPUT"

    different = pd.DataFrame({"point": ["A", "B"], "value": [3.0, 4.0]})
    with pytest.raises(FileExistsError, match="Refusing to replace"):
        _write_csv_immutable(different, output, force=False)
    assert pd.read_csv(output)["value"].tolist() == [1.0, 2.0]

    replaced = _write_csv_immutable(different, output, force=True)
    assert replaced["execution_status"] == "BUILT_OR_FORCED"
    assert pd.read_csv(output)["value"].tolist() == [3.0, 4.0]


def test_profile_output_names_are_unique_for_custom_historical_staging(tmp_path):
    default = tmp_path / "sicoes_meter_intervals_raw.csv"
    dated = tmp_path / "sicoes_meter_intervals_20180101_20261130_a1b2c3d4_p500.csv"
    assert _profile_output_path(default).name == "sicoes_hydro_daily_profiles.csv"
    assert _profile_output_path(dated).name == (
        "sicoes_meter_intervals_20180101_20261130_a1b2c3d4_p500_daily_profiles.csv"
    )
