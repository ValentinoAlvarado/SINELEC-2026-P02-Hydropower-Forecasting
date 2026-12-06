from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts.build_coes_hydro_15min_dataset import build_target


def _row(point="9001", date="2025-03-01T00:00:00-05:00"):
    row = {
        "Ptomedicodi": int(point),
        "Medifecha": date,
        "Tipoinfocodidesc": "POTENCIA ACTIVA GEN ",
    }
    row.update({f"H{i}": float(i) for i in range(1, 97)})
    return row


def _crosswalk(path):
    pd.DataFrame([{
        "ptomedicodi": "9001",
        "entity_id": "hydro_unit_1",
        "plant_name": "Hydro Unit 1",
        "technology": "hydro",
        "approval_status": "APPROVED",
        "measurement_boundary": "generator_terminal",
        "unit_status": "VERIFIED",
    }]).to_csv(path, index=False)


def test_builds_96_quarter_hour_intervals_with_interval_end_timestamps(tmp_path):
    raw = tmp_path / "coes.json"
    raw.write_text(json.dumps([_row()]), encoding="utf-8")
    crosswalk = tmp_path / "crosswalk.csv"
    _crosswalk(crosswalk)

    frame, manifest = build_target([raw], crosswalk, "VERIFIED")

    assert len(frame) == 96
    assert frame.iloc[0]["active_power_mw_15min"] == 1.0
    assert frame.iloc[0]["observed_at"] == pd.Timestamp("2025-03-01 00:15:00", tz="America/Lima")
    assert frame.iloc[0]["interval_start"] == pd.Timestamp("2025-03-01 00:00:00", tz="America/Lima")
    assert frame.iloc[0]["interval_end"] == pd.Timestamp("2025-03-01 00:15:00", tz="America/Lima")
    assert frame.iloc[0]["forecast_origin"] == pd.Timestamp("2025-03-01 00:00:00", tz="America/Lima")
    assert frame.iloc[-1]["observed_at"] == pd.Timestamp("2025-03-02 00:00:00", tz="America/Lima")
    assert manifest["interval_minutes"] == 15
    assert manifest["forecast_origin_semantics"] == "interval_start_before_target_interval"
    assert manifest["training_authorized"] is True


def test_refuses_unverified_unit(tmp_path):
    raw = tmp_path / "coes.json"
    raw.write_text(json.dumps([_row()]), encoding="utf-8")
    crosswalk = tmp_path / "crosswalk.csv"
    _crosswalk(crosswalk)
    with pytest.raises(ValueError, match="unit is not verified"):
        build_target([raw], crosswalk, "UNVERIFIED")


def test_refuses_sentinel_medifecha(tmp_path):
    raw = tmp_path / "coes.json"
    raw.write_text(json.dumps([_row(date="0001-01-01T00:00:00")]), encoding="utf-8")
    crosswalk = tmp_path / "crosswalk.csv"
    _crosswalk(crosswalk)
    with pytest.raises(ValueError, match="sentinel Medifecha"):
        build_target([raw], crosswalk, "VERIFIED")


def test_refuses_unapproved_point_mapping(tmp_path):
    raw = tmp_path / "coes.json"
    raw.write_text(json.dumps([_row()]), encoding="utf-8")
    crosswalk = tmp_path / "crosswalk.csv"
    _crosswalk(crosswalk)
    data = pd.read_csv(crosswalk)
    data["approval_status"] = "HOLD"
    data.to_csv(crosswalk, index=False)
    with pytest.raises(ValueError, match="No approved hydro point mappings"):
        build_target([raw], crosswalk, "VERIFIED")
