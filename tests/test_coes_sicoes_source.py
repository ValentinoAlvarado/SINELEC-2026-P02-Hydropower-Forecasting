from datetime import date

from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources import coes_sicoes


class FakeSession:
    def close(self):
        pass


class FakeDownloader:
    calls = []

    def __init__(self, *args, **kwargs):
        self.raw_dir = args[0]

    def _new_session(self):
        return FakeSession()

    def run(self, start, end, *, session=None, close_session=True):
        self.calls.append((start, end))
        return {
            "status": "STOPPED_ON_REPEATED_PAGE",
            "pages_received": 1,
            "pages": [{"page": 1, "raw_file": "source.html"}],
        }


def test_monthly_windows_cover_range_without_gaps():
    windows = coes_sicoes.COESSICOESSource.monthly_windows(
        AcquisitionWindow(date(2018, 2, 15), date(2018, 4, 2))
    )
    assert [(w.start, w.end) for w in windows] == [
        (date(2018, 2, 15), date(2018, 2, 28)),
        (date(2018, 3, 1), date(2018, 3, 31)),
        (date(2018, 4, 1), date(2018, 4, 2)),
    ]


def test_history_keeps_uncertified_pagination_and_hold(tmp_path, monkeypatch):
    FakeDownloader.calls = []
    monkeypatch.setattr(coes_sicoes, "SICOESMeterListDownloader", FakeDownloader)
    source = coes_sicoes.COESSICOESSource(tmp_path, companies="14260")
    result = source.acquire_history(
        AcquisitionWindow(date(2026, 1, 1), date(2026, 3, 31))
    )
    assert len(FakeDownloader.calls) == 3
    assert result["acquisition_status"] == "INCOMPLETE_OR_UNCERTIFIED"
    assert result["pagination_completeness_certified"] is False
    assert result["training_authorized"] is False


def test_company_ids_are_required(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="company IDs"):
        coes_sicoes.COESSICOESSource(tmp_path, companies=" ")


def test_history_reuses_verified_months_without_opening_http_session(tmp_path, monkeypatch):
    class CachedDownloader:
        def __init__(self, *args, **kwargs):
            self.raw_dir = args[0]
            self.max_pages = kwargs.get("max_pages", 500)

        def load_cached_summary(self, start, end, *, max_pages):
            return {
                "status": "COMPLETE_BY_SHORT_PAGE_HEURISTIC",
                "execution_status": "REUSED_VALID_CACHE",
                "pages_received": 2,
                "pages": [{"page": 1}, {"page": 2}],
            }

        def _new_session(self):
            raise AssertionError("All months are already cached; no HTTP session is allowed.")

        def run(self, *args, **kwargs):
            raise AssertionError("A complete cached month must not be downloaded again.")

    monkeypatch.setattr(coes_sicoes, "SICOESMeterListDownloader", CachedDownloader)
    source = coes_sicoes.COESSICOESSource(tmp_path, companies="14260")
    result = source.acquire_history(
        AcquisitionWindow(date(2026, 1, 1), date(2026, 3, 31))
    )
    assert result["months_requested"] == 3
    assert result["months_reused"] == 3
    assert result["months_resumed"] == 0
    assert result["months_newly_acquired"] == 0
    assert result["acquisition_status"] == "ALL_MONTHS_SHORT_PAGE_HEURISTIC"
    assert result["pagination_completeness_certified"] is False
    assert result["training_authorized"] is False
