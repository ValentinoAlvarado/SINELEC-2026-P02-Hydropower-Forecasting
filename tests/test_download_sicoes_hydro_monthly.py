from __future__ import annotations

from datetime import date
from pathlib import Path

import requests

from scripts.download_sicoes_hydro_monthly import (
    SICOESHydroDownloader, build_payload, filter_fingerprint, is_csv_response, month_windows,
)


def test_month_windows_respect_partial_first_and_last_month():
    assert list(month_windows(date(2025, 1, 15), date(2025, 3, 2))) == [
        (date(2025, 1, 15), date(2025, 1, 31)),
        (date(2025, 2, 1), date(2025, 2, 28)),
        (date(2025, 3, 1), date(2025, 3, 2)),
    ]


def test_payload_uses_explicit_hydro_filters_and_gridvia_form_contract():
    payload = build_payload(
        date(2025, 1, 1), date(2025, 1, 31), companies="12,34",
        generation_type="HYDRO_ID", central="ALL",
        parameter_id="ACTIVE_PARAMETER_ID", export_type="3",
    )
    assert payload == {
        "fechaInicial": "01/01/2025",
        "fechaFinal": "31/01/2025",
        "empresas": "12,34",
        "tiposGeneracion": "HYDRO_ID",
        "central": "ALL",
        "parametros": "ACTIVE_PARAMETER_ID",
        "tipo": "3",
    }


def test_html_login_or_error_page_is_not_accepted_as_csv():
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/html"
    response._content = b"<!doctype html><html>login</html>"
    assert not is_csv_response(response)


def test_csv_response_is_accepted():
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/csv"
    response._content = b"Medifecha,Ptomedicodi,H1\n,123,10.2\n"
    assert is_csv_response(response)


class FakeResponse:
    def __init__(self, content=b"", status=200, content_type="text/csv"):
        self.content = content
        self.status_code = status
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class FakeSession:
    def __init__(self):
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        if url == "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion":
            return FakeResponse(b"portal", content_type="text/html")
        return FakeResponse(b"Medifecha,Ptomedicodi,H1\n,123,10.2\n")

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return FakeResponse(b"ok", content_type="application/json")

    def close(self):
        pass


def test_downloader_preserves_raw_response_and_manifest(tmp_path, monkeypatch):
    downloader = SICOESHydroDownloader(
        tmp_path, companies="12", generation_type="HYDRO", central="ALL",
        parameter_id="ACTIVE_PARAMETER_ID", pause_seconds=0,
    )
    session = FakeSession()
    monkeypatch.setattr(downloader, "_new_session", lambda: session)
    monkeypatch.setattr("scripts.download_sicoes_hydro_monthly.time.sleep", lambda _: None)

    result = downloader.run(date(2025, 1, 1), date(2025, 1, 31))
    assert len(result) == 1
    filters = {
        "company_ids": "12",
        "generation_type_id": "HYDRO",
        "central_filter_id": "ALL",
        "parameter_id": "ACTIVE_PARAMETER_ID",
        "export_type": "3",
    }
    digest = filter_fingerprint(filters)
    raw = tmp_path / f"sicoes_hydro_20250101_20250131_{digest}.csv"
    manifest = tmp_path / f"sicoes_hydro_20250101_20250131_{digest}.manifest.json"
    assert raw.read_bytes() == b"Medifecha,Ptomedicodi,H1\n,123,10.2\n"
    assert manifest.exists()
    manifest_json = __import__("json").loads(manifest.read_text(encoding="utf-8"))
    assert manifest_json["filters"]["parameter_id"] == "ACTIVE_PARAMETER_ID"
    assert manifest_json["filters"]["company_ids"] == "12"
    assert manifest_json["filter_fingerprint"] == digest
    manifest_bytes = manifest.read_bytes()
    assert manifest_bytes.endswith(bytes([10]))
    import json
    json.loads(manifest_bytes)
    assert any(call[0] == "POST" and call[1].endswith("/validarexportacion") for call in session.calls)
    assert any(call[0] == "POST" and call[1].endswith("/exportar") for call in session.calls)



def test_filter_fingerprint_is_stable_and_changes_with_any_filter():
    base = {
        "company_ids": "12",
        "generation_type_id": "HYDRO",
        "central_filter_id": "ALL",
        "parameter_id": "ACTIVE_PARAMETER_ID",
        "export_type": "3",
    }
    assert filter_fingerprint(base) == filter_fingerprint(dict(reversed(list(base.items()))))
    changed = {**base, "parameter_id": "ANOTHER_PARAMETER"}
    assert filter_fingerprint(base) != filter_fingerprint(changed)


def test_changed_filter_selection_writes_a_separate_raw_export(tmp_path, monkeypatch):
    import json

    old_filters = {
        "company_ids": "OLD_COMPANY",
        "generation_type_id": "HYDRO",
        "central_filter_id": "ALL",
        "parameter_id": "OLD_PARAMETER",
        "export_type": "3",
    }
    old_digest = filter_fingerprint(old_filters)
    old_stem = f"sicoes_hydro_20250101_20250131_{old_digest}"
    old_raw = tmp_path / f"{old_stem}.csv"
    old_manifest = tmp_path / f"{old_stem}.manifest.json"
    old_bytes = b"original raw export"
    old_raw.write_bytes(old_bytes)
    old_manifest.write_text(json.dumps({
        "window_start": "2025-01-01",
        "window_end": "2025-01-31",
        "filters": old_filters,
        "filter_fingerprint": old_digest,
        "raw_sha256": __import__("hashlib").sha256(old_bytes).hexdigest(),
    }), encoding="utf-8")

    current_filters = {
        "company_ids": "12",
        "generation_type_id": "HYDRO",
        "central_filter_id": "ALL",
        "parameter_id": "ACTIVE_PARAMETER_ID",
        "export_type": "3",
    }
    new_digest = filter_fingerprint(current_filters)
    new_stem = f"sicoes_hydro_20250101_20250131_{new_digest}"
    new_raw = tmp_path / f"{new_stem}.csv"
    new_manifest = tmp_path / f"{new_stem}.manifest.json"

    downloader = SICOESHydroDownloader(
        tmp_path, companies="12", generation_type="HYDRO", central="ALL",
        parameter_id="ACTIVE_PARAMETER_ID", pause_seconds=0,
    )
    session = FakeSession()
    monkeypatch.setattr(downloader, "_new_session", lambda: session)
    monkeypatch.setattr("scripts.download_sicoes_hydro_monthly.time.sleep", lambda _: None)

    result = downloader.run(date(2025, 1, 1), date(2025, 1, 31))

    assert result[0]["cache"] == "MISS"
    assert any(call[0] == "POST" and call[1].endswith("/exportar") for call in session.calls)
    assert old_raw.read_bytes() == old_bytes
    assert old_manifest.is_file()
    assert new_raw.is_file()
    refreshed = json.loads(new_manifest.read_text(encoding="utf-8"))
    assert refreshed["filters"] == current_filters
    assert refreshed["filter_fingerprint"] == new_digest
    assert refreshed["raw_file"] == new_raw.name
