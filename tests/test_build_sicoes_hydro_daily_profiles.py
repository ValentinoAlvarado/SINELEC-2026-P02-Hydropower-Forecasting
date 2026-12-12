from __future__ import annotations

import pandas as pd
import pytest

from scripts.build_sicoes_hydro_daily_profiles import build_daily_profiles


def staging():
    rows = []
    for i in range(96):
        rows.append({
            "measurement_date": "01/11/2026",
            "measurement_point": "PT-001",
            "company": "Empresa A",
            "central": "Central A",
            "unit": "U1",
            "total_energy_active_mwh": "100",
            "interval_label": f"{i // 4:02d}:{(i % 4) * 15:02d}",
            "raw_interval_value": str(i / 10),
            "source_row_number": 1,
            "source_column_number": i + 7,
            "source_file": "page.html",
            "source_sha256": "abc123",
        })
    return pd.DataFrame(rows)


def test_builds_dated_daily_profile_and_preserves_source_slots():
    profile, report = build_daily_profiles(staging())
    assert len(profile) == 1
    assert profile.loc[0, "measurement_date"] == "2026-11-01"
    assert profile.loc[0, "measurement_point"] == "PT-001"
    assert profile.loc[0, "source_slot_01"] == pytest.approx(0.0)
    assert profile.loc[0, "source_slot_96"] == pytest.approx(9.5)
    assert profile.loc[0, "reported_total_energy_active_mwh"] == pytest.approx(100.0)
    assert bool(profile.loc[0, "profile_complete"])
    assert report["training_authorized"] is False
    assert report["target_semantics"] == "UNVERIFIED_SOURCE_NATIVE_VALUES"


def test_missing_value_is_preserved_and_profile_marked_incomplete():
    frame = staging()
    frame.loc[0, "raw_interval_value"] = ""
    profile, _ = build_daily_profiles(frame)
    assert pd.isna(profile.loc[0, "source_slot_01"])
    assert profile.loc[0, "missing_value_count"] == 1
    assert not bool(profile.loc[0, "profile_complete"])


def test_duplicate_interval_is_rejected():
    frame = pd.concat([staging(), staging().iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="Duplicate"):
        build_daily_profiles(frame)


def test_undated_source_row_is_rejected():
    frame = staging()
    frame.loc[0, "measurement_date"] = "0001-01-01"
    # Sentinel is a syntactically valid date but is not an operational date.
    with pytest.raises(ValueError, match="sentinel"):
        build_daily_profiles(frame)

@pytest.mark.parametrize(
    ("source_value", "expected"),
    [
        ("1234,56", 1234.56),
        ("1.234,56", 1234.56),
        ("1,234.56", 1234.56),
        ("1234.56", 1234.56),
        ("-2.500,125", -2500.125),
    ],
)
def test_daily_total_parser_preserves_localized_decimal_and_grouping(
    source_value, expected
):
    frame = staging()
    frame["total_energy_active_mwh"] = source_value
    profile, _ = build_daily_profiles(frame)
    assert profile.loc[0, "reported_total_energy_active_mwh"] == pytest.approx(expected)

