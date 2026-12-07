from datetime import date
import pytest
from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource

def test_monthly_windows_cover_range_without_gaps():
    windows = COESSICOESSource.monthly_windows(AcquisitionWindow(date(2018,2,15), date(2018,4,2)))
    assert [(w.start,w.end) for w in windows] == [(date(2018,2,15),date(2018,2,28)),(date(2018,3,1),date(2018,3,31)),(date(2018,4,1),date(2018,4,2))]

def test_history_keeps_uncertified_pagination_and_hold(tmp_path, monkeypatch):
    source=COESSICOESSource(tmp_path,companies="14260"); calls=[]
    def fake(window): calls.append((window.start,window.end)); return {"status":"STOPPED_ON_REPEATED_PAGE","pages_received":1}
    monkeypatch.setattr(source,"acquire",fake)
    result=source.acquire_history(AcquisitionWindow(date(2026,1,1),date(2026,3,31)))
    assert len(calls)==3 and result["acquisition_status"]=="INCOMPLETE_OR_UNCERTIFIED"
    assert result["pagination_completeness_certified"] is False and result["training_authorized"] is False

def test_company_ids_are_required(tmp_path):
    with pytest.raises(ValueError,match="company IDs"): COESSICOESSource(tmp_path,companies=" ")
