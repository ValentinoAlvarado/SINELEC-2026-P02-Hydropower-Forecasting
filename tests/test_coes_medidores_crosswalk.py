import json
import pandas as pd
import pytest

from hydropower_forecasting.data.coes_medidores_crosswalk import (
    MeterCrosswalkError, _normalize, _read_export, run_crosswalk,
)


def _meter_row(date="2025-01-01", point="152"):
    row = {"Medifecha": date, "Ptomedicodi": point, "Equicodi": "1198",
           "Central": "CHARCANI IV", "Emprcodi": "17"}
    row.update({f"H{i}": "1.25" for i in range(1, 97)})
    return row


def test_json_envelope_and_native_96_slots(tmp_path):
    path = tmp_path / "meters.json"
    path.write_text(json.dumps({"data": [_meter_row()]}), encoding="utf-8")
    frame, raw = _read_export(path)
    normalized = _normalize(frame, 96)
    assert len(normalized) == 1
    assert normalized.loc[0, "__valid_slot_count"] == 96
    assert raw


def test_missing_native_slot_fails():
    row = _meter_row()
    del row["H96"]
    with pytest.raises(MeterCrosswalkError, match="H96"):
        _normalize(pd.DataFrame([row]), 96)


def test_invalid_date_fails():
    with pytest.raises(MeterCrosswalkError, match="Invalid"):
        _normalize(pd.DataFrame([_meter_row("not-a-date")]), 96)


def test_csv_supported(tmp_path):
    path = tmp_path / "meters.csv"
    pd.DataFrame([_meter_row()]).to_csv(path, index=False)
    frame, _ = _read_export(path)
    assert "H96" in frame.columns
