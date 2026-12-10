from __future__ import annotations

import pandas as pd
import pytest

from scripts.audit_sicoes_daily_target_availability import audit_profiles


SLOTS = [f"source_slot_{index:02d}" for index in range(1, 97)]


def _row(date: str, point: str, central: str, unit: str, total, slot_value: float) -> dict:
    row = {
        "measurement_date": date,
        "measurement_point": point,
        "company": "COMPANY",
        "central": central,
        "unit": unit,
        "reported_total_energy_active_mwh": total,
    }
    row.update({column: slot_value for column in SLOTS})
    return row


def _fixture() -> pd.DataFrame:
    return pd.DataFrame([
        _row("2026-11-01", "001", "C.H. ALFA", "ALFA G1", "25.0", 1.0),
        _row("2026-11-02", "001", "C.H. ALFA", "ALFA G1", "0", 0.0),
        _row("2026-11-01", "002", "BESS-YARUCAYA", "BESS-YARUCAYA", "-0.1", -0.1),
        _row("2026-11-02", "003", "C.H. BETA", "BETA G1", "", 0.5),
        _row("2026-11-02", "004", "BESS-TEST", "BESS-TEST", "0", 0.001),
    ])


def test_availability_audit_classifies_source_reported_totals_without_imputation():
    rows, series, exceptions, report = audit_profiles(_fixture())

    assert len(rows) == 5
    assert len(series) == 4
    assert report["daily_total_status_counts"] == {
        "POSITIVE": 1,
        "ZERO": 2,
        "NEGATIVE": 1,
        "MISSING": 1,
    }
    assert report["missing_total_with_interval_values"] == 1
    assert report["missing_total_with_positive_interval_sum"] == 1
    assert report["zero_total_interval_nonzero"] == 1
    assert report["negative_total_bess_candidate"] == 1
    assert report["engineering_decision"]["daily_mwh_target"] == "NOT_AUTHORIZED"
    assert report["engineering_decision"]["training_authorized"] is False
    assert "generation_energy_mwh" not in rows.columns
    assert rows.loc[rows["measurement_point"] == "003", "reported_total_status"].iloc[0] == "MISSING"
    assert rows.loc[rows["measurement_point"] == "002", "technology_screening_class"].iloc[0] == "BESS_STORAGE_CANDIDATE"
    assert rows.loc[rows["measurement_point"] == "003", "technology_screening_class"].iloc[0] == "NON_BESS_TECHNOLOGY_UNVERIFIED"
    assert len(exceptions) == 4


def test_availability_audit_rejects_duplicate_point_date_rows():
    frame = _fixture()
    duplicate = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
    rows, series, exceptions, report = audit_profiles(duplicate)

    assert report["duplicate_series_date_rows"] == 2
    assert rows["duplicate_series_date_key"].sum() == 2
    assert len(exceptions) == 5


def test_availability_audit_rejects_missing_slot_columns():
    frame = _fixture().drop(columns=["source_slot_96"])
    with pytest.raises(ValueError, match="source_slot_96"):
        audit_profiles(frame)


def test_availability_audit_rejects_invalid_measurement_dates():
    frame = _fixture()
    frame.loc[0, "measurement_date"] = "not-a-date"
    with pytest.raises(ValueError, match="Invalid measurement_date"):
        audit_profiles(frame)
