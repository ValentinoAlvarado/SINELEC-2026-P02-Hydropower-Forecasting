from __future__ import annotations

import importlib.util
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
    def __init__(self, status_code: int, content: bytes = b""):
        self.status_code = status_code
        self.content = content
        self.headers = {"Content-Type": "text/html"}


class FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        # Simulate COES returning HTTP 500 for validation while Gridvia's
        # workflow still proceeds to export and download in the same session.
        return FakeResponse(500 if url.endswith("/validarexportacion") else 200)

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        response = FakeResponse(200, b"x" * 2501)
        response.headers = {"Content-Type": "text/csv"}
        return response


def test_download_month_continues_after_validation_http_500():
    session = FakeSession()

    response = MODULE.download_month(session, 2025, 1)

    assert [call[0] for call in session.calls] == ["POST", "POST", "GET"]
    assert session.calls[0][1].endswith("/validarexportacion")
    assert session.calls[1][1].endswith("/exportar")
    assert session.calls[2][1].endswith("/descargar")
    assert response.coes_validation_status == 500
    assert response.coes_export_status == 200
    assert MODULE.es_csv(response)
    payload = session.calls[0][2]["data"]
    assert payload["empresas"] == MODULE.EMPRESAS
    assert payload["tiposGeneracion"] == "1"
    assert payload["fechaInicial"] == "01/01/2025"
    assert payload["fechaFinal"] == "31/01/2025"
