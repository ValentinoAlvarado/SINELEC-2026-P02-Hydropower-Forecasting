import json

import pandas as pd
import pytest

from hydropower_forecasting.data.coes_audit import (
    CoesAuditError,
    load_point_records,
    numeric_profiles,
    slot_zero_frequency,
    summarize_points,
)


def _row(date="2025-02-05", point="152", kind="MW"):
    row={"Ptomedicodi":point,"Medifecha":date+"T00:00:00","Tipoinfoabrev":kind}
    row.update({f"h{i}":0.0 if i<=45 else 5.0 for i in range(1,49)})
    return row

def test_loader_skips_auxiliary_json_with_warning(tmp_path):
    (tmp_path/"measurements.json").write_text(json.dumps([_row()]),encoding="utf-8")
    (tmp_path/"annual_audit.json").write_text(json.dumps({"year":2025,"count":636}),encoding="utf-8")
    with pytest.warns(RuntimeWarning,match="annual_audit.json"):
        frame=load_point_records(tmp_path)
    assert len(frame)==1 and frame.iloc[0].point_code=="152"

def test_loader_accepts_common_api_envelope(tmp_path):
    (tmp_path/"wrapped.json").write_text(json.dumps({"data":[_row()]}),encoding="utf-8")
    frame=load_point_records(tmp_path)
    assert len(frame)==1

def test_profile_zero_counts_and_mean():
    row={"date":"2025-02-05","point_code":"152","measurement_type":"MW"}
    row.update({f"h{i}":0.0 for i in range(1,46)})
    row.update({"h46":5.1,"h47":5.0,"h48":5.0})
    result=numeric_profiles(pd.DataFrame([row]))
    assert result.loc[0,"zero_slots"]==45
    assert result.loc[0,"positive_slots"]==3
    assert result.loc[0,"mean_mw"]==pytest.approx(0.314583)

def test_duplicate_daily_profiles_fail():
    row={"date":"2025-01-01","point_code":"152","measurement_type":"MW"}
    row.update({f"h{i}":1.0 for i in range(1,49)})
    with pytest.raises(CoesAuditError,match="Duplicate"):
        numeric_profiles(pd.DataFrame([row,row]))

def test_slot_frequency_and_point_summary():
    rows=[]
    for day in range(2):
        row={"date":f"2025-01-0{day+1}","point_code":"152","measurement_type":"MW"}
        row.update({f"h{i}":0.0 if day==0 and i<3 else 1.0 for i in range(1,49)})
        rows.append(row)
    frame=pd.DataFrame(rows)
    slots=slot_zero_frequency(frame)
    assert slots.iloc[0].zero_days==1 and slots.iloc[2].zero_days==0
    summary=summarize_points(numeric_profiles(frame))
    assert summary.loc[0,"days"]==2 and summary.loc[0,"total_zero_slots"]==2
