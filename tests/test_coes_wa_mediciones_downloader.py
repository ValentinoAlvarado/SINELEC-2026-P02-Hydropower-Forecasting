from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "download_coes_wa_mediciones.py"
SPEC = importlib.util.spec_from_file_location("download_coes_wa_mediciones", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, status_code=200, content=b'[{"Fenergnomb":"Hidroelectrica","H1":1.2}]'):
        self.status_code = status_code
        self.content = content
        self.headers = {"Content-Type": "application/json"}


class FakeSession:
    def __init__(self, response=None):
        self.response = response or FakeResponse()
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_fetch_year_uses_documented_post_query():
    session = FakeSession()
    MODULE.fetch_year(2025, session=session)
    url, kwargs = session.calls[0]
    assert url == MODULE.API_URL
    assert kwargs["params"] == {"fechaInicio": "2025-01-01"}
    assert kwargs["headers"]["Accept"] == "application/json"


def test_fetch_year_rejects_invalid_year():
    try:
        MODULE.fetch_year(1999, session=FakeSession())
    except ValueError as exc:
        assert "year" in str(exc)
    else:
        raise AssertionError("Expected invalid year rejection")


def test_json_collection_requires_array_of_objects():
    assert MODULE.parse_json_collection(b'[{"H1": 1}]') == [{"H1": 1}]
    for content in (b'{}', b'[1]', b'not-json'):
        try:
            MODULE.parse_json_collection(content)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected invalid JSON collection rejection: {content!r}")


def test_acquire_year_preserves_raw_response_and_manifest(tmp_path):
    session = FakeSession()
    manifest = MODULE.acquire_year(2025, tmp_path, session=session)
    raw = tmp_path / "medidores_generacion_2025.json"
    assert raw.read_bytes() == session.response.content
    assert manifest["record_count"] == 1
    assert manifest["rows_with_hydroelectric_label"] == 1
    assert manifest["training_authorized"] is False
    assert manifest["sha256"] == MODULE.hashlib.sha256(raw.read_bytes()).hexdigest().upper()


def test_acquire_year_refuses_to_overwrite_changed_raw_file(tmp_path):
    raw = tmp_path / "medidores_generacion_2025.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"previous raw response")
    try:
        MODULE.acquire_year(2025, tmp_path, session=FakeSession())
    except FileExistsError:
        pass
    else:
        raise AssertionError("Expected immutable raw-file protection")
