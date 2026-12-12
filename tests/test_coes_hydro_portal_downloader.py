from __future__ import annotations

import importlib.util

import pytest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "download_coes_hydro_portal.py"
SPEC = importlib.util.spec_from_file_location("download_coes_hydro_portal", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def test_payload_selects_hydroelectric_generation():
    payload = MODULE.build_payload("01/01/2025", "31/01/2025")
    assert payload["tiposGeneracion"] == "1"
    assert payload["tipo"] == "3"
    assert payload["fechaInicial"] == "01/01/2025"
    assert payload["fechaFinal"] == "31/01/2025"


def test_month_sequence_crosses_year_boundary():
    assert list(MODULE.month_sequence(2025, 11, 2026, 2)) == [
        (2025, 11), (2025, 12), (2026, 1), (2026, 2)
    ]


def test_february_end_date_is_calendar_aware():
    assert MODULE.calendar.monthrange(2024, 2)[1] == 29
    assert MODULE.calendar.monthrange(2025, 2)[1] == 28


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"", text: str = ""):
        self.status_code = status_code
        self.content = content
        self.text = text
        self.headers = {"Content-Type": "text/html"}
        self.url = "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion/validarexportacion"


class FakeSession:
    def __init__(self, validation_status=200):
        self.calls = []
        self.validation_status = validation_status

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        status = self.validation_status if url.endswith("/validarexportacion") else 200
        return FakeResponse(status, content=b"<html>validation diagnostic</html>", text="validation diagnostic")

    def close(self):
        pass

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        content = b"fechahora ,plant\n01/01/2025 00:15,1.0\n31/01/2025 23:45,2.0\n"
        response = FakeResponse(200, content)
        response.headers = {"Content-Type": "text/csv"}
        return response


def test_download_month_stops_after_validation_http_500():
    session = FakeSession(validation_status=500)

    try:
        MODULE.download_month(session, 2025, 1)
    except MODULE.COESValidationError as exc:
        assert exc.status_code == 500
        assert "validation diagnostic" in exc.detail
    else:
        raise AssertionError("Expected COESValidationError")

    assert [call[0] for call in session.calls] == ["POST"]
    assert session.calls[0][1].endswith("/validarexportacion")


def test_download_month_uses_requested_payload_when_validation_succeeds():
    session = FakeSession()

    response = MODULE.download_month(session, 2025, 1)

    assert [call[0] for call in session.calls] == ["POST", "POST", "GET"]
    assert session.calls[0][1].endswith("/validarexportacion")
    assert session.calls[1][1].endswith("/exportar")
    assert session.calls[2][1].endswith("/descargar")
    assert response.coes_validation_status == 200
    assert response.coes_export_status == 200
    payload = session.calls[0][2]["data"]
    assert payload["empresas"] == MODULE.EMPRESAS
    assert payload["tiposGeneracion"] == "1"
    assert payload["fechaInicial"] == "01/01/2025"
    assert payload["fechaFinal"] == "31/01/2025"


def test_validate_csv_period_accepts_requested_month():
    content = (
        b"fechahora ,plant\n"
        b"01/01/2025 00:15,1.0\n"
        b"31/01/2025 23:45,2.0\n"
    )
    first, last, rows = MODULE.validate_csv_period(content, 2025, 1)
    assert first == "2025-01-01 00:15:00"
    assert last == "2025-01-31 23:45:00"
    assert rows == 2


def test_validate_csv_period_rejects_stale_export():
    content = b"fechahora ,plant\n01/07/2026 00:15,1.0\n"
    try:
        MODULE.validate_csv_period(content, 2025, 1)
    except RuntimeError as exc:
        assert "requested 2025-01" in str(exc)
        assert "received 2026-07" in str(exc)
    else:
        raise AssertionError("Expected period mismatch")



def test_download_range_persists_validation_diagnostic_and_manifest(monkeypatch, tmp_path):
    session = FakeSession(validation_status=500)
    monkeypatch.setattr(MODULE, "make_session", lambda cookie=None: session)

    manifest = MODULE.download_range(
        2025, 1, 2025, 1, raw_dir=tmp_path, pause_seconds=0
    )

    diagnostic = tmp_path / "diagnostic_validation_2025_01.html"
    assert diagnostic.read_bytes() == b"<html>validation diagnostic</html>"
    assert manifest["files"][0]["status"] == "FAILED"
    assert manifest["files"][0]["validation_http_status"] == 500
    assert manifest["files"][0]["validation_response_file"] == str(diagnostic)
    assert diagnostic.exists()


def test_resolve_cookie_prefers_explicit_cli_value():
    assert MODULE.resolve_cookie(
        "explicit-session",
        environ={"COES_COOKIE": "canonical-session", "COES_PORTAL_COOKIE": "legacy-session"},
    ) == "explicit-session"


def test_resolve_cookie_uses_canonical_environment_variable():
    assert MODULE.resolve_cookie(environ={"COES_COOKIE": "canonical-session"}) == "canonical-session"


def test_resolve_cookie_accepts_legacy_alias_with_deprecation_warning():
    with pytest.warns(DeprecationWarning, match="COES_PORTAL_COOKIE is deprecated"):
        value = MODULE.resolve_cookie(environ={"COES_PORTAL_COOKIE": "legacy-session"})
    assert value == "legacy-session"


def test_resolve_cookie_rejects_conflicting_environment_aliases():
    with pytest.raises(ValueError, match="both set but differ"):
        MODULE.resolve_cookie(
            environ={"COES_COOKIE": "canonical-session", "COES_PORTAL_COOKIE": "legacy-session"}
        )


def test_resolve_cookie_reads_ignored_local_cookie_file(tmp_path):
    cookie_file = tmp_path / "cookie.txt"
    cookie_file.write_text("local-session\n", encoding="utf-8")
    assert MODULE.resolve_cookie(environ={}, cookie_file=cookie_file) == "local-session"
