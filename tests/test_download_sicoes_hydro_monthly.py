from datetime import date
import requests

from scripts.download_sicoes_hydro_monthly import (
    LIST_URL, SICOESMeterListDownloader, build_payload, filter_fingerprint,
    is_html_table_response,
)
from scripts.parse_coes_sicoes_meter_html import is_empty_measurement_page


def test_browser_observed_payload():
    assert build_payload(date(2026,11,1),date(2026,11,30),companies="14260,69",
                         generation_type="1",central="1",parameter="1",page=7) == {
        "fechaInicial":"01/11/2026","fechaFinal":"30/11/2026","empresas":"14260,69",
        "tiposGeneracion":"1","central":"1","parametro":"1","nroPagina":"7"}


def test_filter_hash_order_independent():
    a={"company_ids":"1,2","generation_type_id":"1"}
    assert filter_fingerprint(a)==filter_fingerprint(dict(reversed(list(a.items()))))


def test_html_table_guard():
    r=requests.Response();r.status_code=200
    r.headers["Content-Type"]="text/html; charset=utf-8"
    r._content=b'<table id="tabla"><thead></thead></table>'
    assert is_html_table_response(r)
    r._content=b"<html>login</html>"
    assert not is_html_table_response(r)
    r.headers["Content-Type"]="text/csv";r._content=b"a,b"
    assert not is_html_table_response(r)


class FakeResponse:
    def __init__(self, content):
        self.content=content;self.status_code=200
        self.headers={"Content-Type":"text/html; charset=utf-8"}
    def raise_for_status(self): pass


class FakeSession:
    def __init__(self,pages): self.pages=pages;self.headers={};self.calls=[];self.closed=False
    def get(self,url,**kwargs):
        self.calls.append(("GET",url,kwargs));return FakeResponse(b"<html>portal</html>")
    def post(self,url,**kwargs):
        self.calls.append(("POST",url,kwargs))
        return FakeResponse(self.pages[int(kwargs["data"]["nroPagina"])-1])
    def close(self): self.closed=True


def test_saves_raw_html_pages_and_manifests(tmp_path,monkeypatch):
    pages=[b'<table id="tabla">page1</table>'+b" "*600,
           b'<table id="tabla">page2</table>'+b" "*600,
           b'<table id="tabla">page3</table>']
    dl=SICOESMeterListDownloader(tmp_path,companies="14260,69",pause_seconds=0,max_pages=5)
    session=FakeSession(pages);monkeypatch.setattr(dl,"_new_session",lambda:session)
    monkeypatch.setattr("scripts.download_sicoes_hydro_monthly.time.sleep",lambda _:None)
    summary=dl.run(date(2026,11,1),date(2026,11,30))
    assert summary["pages_received"]==3
    assert summary["status"]=="COMPLETE_BY_SHORT_PAGE_HEURISTIC"
    posts=[x for x in session.calls if x[0]=="POST"]
    assert all(x[1]==LIST_URL for x in posts)
    assert [x[2]["data"]["nroPagina"] for x in posts]==["1","2","3"]
    assert all(x[2]["data"]["tiposGeneracion"]=="1" for x in posts)
    assert session.closed and len(list(tmp_path.glob("*.html")))==3
    assert len(list(tmp_path.glob("*.manifest.json")))==3


def test_repeat_page_stops_without_saving_duplicate_page(tmp_path,monkeypatch):
    raw=b'<table id="tabla">same</table>'+b" "*700
    dl=SICOESMeterListDownloader(tmp_path,companies="14260",pause_seconds=0,max_pages=5)
    session=FakeSession([raw,raw]);monkeypatch.setattr(dl,"_new_session",lambda:session)
    monkeypatch.setattr("scripts.download_sicoes_hydro_monthly.time.sleep",lambda _:None)
    summary=dl.run(date(2026,11,1),date(2026,11,30))
    assert summary["status"]=="STOPPED_ON_REPEATED_PAGE"
    assert summary["pages_received"]==1 and len(list(tmp_path.glob("*.html")))==1
    assert summary["repeated_page"] == 2
    assert summary["pagination_stop_reason"] == (
        "COES returned a byte-identical response to an earlier page"
    )
    assert summary["pagination_completeness"] == "NOT_CERTIFIED"
    assert "completeness not certified" in summary["pagination_contract"]



def test_rejects_non_numeric_company_placeholders():
    import pytest

    with pytest.raises(ValueError, match="numeric COES company IDs"):
        build_payload(date(2026, 11, 1), date(2026, 11, 1),
                      companies="14260,69,ID4,ID5")


class ErrorResponse:
    status_code = 500
    headers = {"Content-Type": "text/html; charset=utf-8"}
    content = b"<html>session or parameter error</html>"
    text = content.decode("utf-8")


def test_http_error_preserves_server_body_without_leaking_headers(tmp_path):
    import pytest

    dl = SICOESMeterListDownloader(tmp_path, companies="14260")

    class Session:
        def post(self, *args, **kwargs):
            return ErrorResponse()

    with pytest.raises(RuntimeError, match="HTTP 500") as exc:
        dl._request_page(Session(), date(2026, 11, 1), date(2026, 11, 1), 1)
    assert "session or parameter error" in str(exc.value)


def _empty_aggregate_only_page():
    intervals = "".join(f"<th>{hour:02d}:{minute:02d}</th>" for hour in range(24) for minute in (0, 15, 30, 45))
    header = "<tr>" + "".join(
        f"<th>{value}</th>"
        for value in ["Fecha", "Punto Medición", "Empresa", "Central", "Unidad", "Total Energía Activa (MWh)"]
    ) + intervals + "</tr>"
    footer = '<tr><td colspan="5">TOTAL ENERGÍA (MWh)</td>' + "".join("<td>0,000</td>" for _ in range(97)) + "</tr>"
    return ("<table>" + header + footer + "</table>").encode("utf-8")


def test_recognizes_aggregate_only_terminal_page():
    assert is_empty_measurement_page(_empty_aggregate_only_page())
    assert not is_empty_measurement_page("<html>login required</html>")
    

def test_empty_aggregate_page_terminates_pagination_and_is_preserved(tmp_path, monkeypatch):
    data_page = b'<table id="tabla"><tr><th>Fecha</th><th>Punto</th></tr><tr><td>2026</td><td>1</td></tr></table>' + b" " * 600
    empty_page = _empty_aggregate_only_page()
    dl = SICOESMeterListDownloader(tmp_path, companies="14260", pause_seconds=0, max_pages=5)
    session = FakeSession([data_page, empty_page, data_page])
    monkeypatch.setattr(dl, "_new_session", lambda: session)
    monkeypatch.setattr("scripts.download_sicoes_hydro_monthly.time.sleep", lambda _: None)
    summary = dl.run(date(2026, 11, 1), date(2026, 11, 1))
    assert summary["status"] == "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
    assert summary["empty_terminating_page"] == 2
    assert summary["pages_received"] == 2
    assert len(list(tmp_path.glob("*.html"))) == 2


def test_verified_complete_month_cache_is_reused_without_http(tmp_path, monkeypatch):
    pages = [
        b'<table id="tabla">page1</table>' + b" " * 600,
        b'<table id="tabla">page2</table>',
    ]
    downloader = SICOESMeterListDownloader(
        tmp_path, companies="14260,69", pause_seconds=0, max_pages=5
    )
    first_session = FakeSession(pages)
    monkeypatch.setattr(downloader, "_new_session", lambda: first_session)
    first = downloader.run(date(2026, 11, 1), date(2026, 11, 30))
    assert first["status"] == "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
    assert first["execution_status"] == "ACQUIRED"
    assert len([call for call in first_session.calls if call[0] == "POST"]) == 2

    def unexpected_http():
        raise AssertionError("A checksum-verified complete month must not open HTTP.")

    monkeypatch.setattr(downloader, "_new_session", unexpected_http)
    cached = downloader.run(date(2026, 11, 1), date(2026, 11, 30))
    assert cached["status"] == "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
    assert cached["execution_status"] == "REUSED_VALID_CACHE"
    assert cached["cache_verified_pages"] == 2


def test_incomplete_month_resumes_from_next_page_only(tmp_path, monkeypatch):
    page_one = b'<table id="tabla">page1</table>' + b" " * 700
    page_two = b'<table id="tabla">page2</table>' + b" " * 700
    page_three = b'<table id="tabla">page3</table>'
    downloader = SICOESMeterListDownloader(
        tmp_path, companies="14260", pause_seconds=0, max_pages=2
    )
    first_session = FakeSession([page_one, page_two])
    monkeypatch.setattr(downloader, "_new_session", lambda: first_session)
    first = downloader.run(
        date(2026, 10, 1), date(2026, 10, 31), max_pages=2
    )
    assert first["status"] == "INCOMPLETE_PAGE_LIMIT"
    assert first["pages_received"] == 2
    assert "max_pages reached" in first["pagination_contract"]

    resumed_session = FakeSession([b"", b"", page_three])
    second = downloader.run(
        date(2026, 10, 1),
        date(2026, 10, 31),
        max_pages=5,
        session=resumed_session,
        close_session=False,
    )
    posts = [call for call in resumed_session.calls if call[0] == "POST"]
    assert [call[2]["data"]["nroPagina"] for call in posts] == ["3"]
    assert second["status"] == "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
    assert second["execution_status"] == "RESUMED_INCOMPLETE_CACHE"
    assert second["pages_received"] == 3
    assert len(list(tmp_path.glob("*.html"))) == 3


def test_corrupted_month_cache_fails_closed_without_replacing_raw(tmp_path, monkeypatch):
    raw = b'<table id="tabla">page1</table>' + b" " * 600
    terminal = b'<table id="tabla">end</table>'
    downloader = SICOESMeterListDownloader(
        tmp_path, companies="14260", pause_seconds=0, max_pages=5
    )
    first_session = FakeSession([raw, terminal])
    monkeypatch.setattr(downloader, "_new_session", lambda: first_session)
    downloader.run(date(2026, 9, 1), date(2026, 9, 30))
    page_path = next(tmp_path.glob("*_p0001.html"))
    page_path.write_bytes(b"tampered")

    def unexpected_http():
        raise AssertionError("Corrupted local cache must fail closed before HTTP.")

    monkeypatch.setattr(downloader, "_new_session", unexpected_http)
    import pytest
    with pytest.raises(ValueError, match="failed SHA/metadata verification"):
        downloader.run(date(2026, 9, 1), date(2026, 9, 30))
    assert page_path.read_bytes() == b"tampered"
