import json

import pytest

from scripts.ingest_official_sources import (
    SourceIngestionError,
    _write_source,
    ingest_osinergmin,
)


def test_write_source_records_hash_and_refuses_overwrite(tmp_path):
    raw = tmp_path / "raw"
    manifests = tmp_path / "manifests"
    result = _write_source(
        raw, manifests, "fixture", "fixture.json", b'{"ok":true}',
        {"institution": "test", "license": "test"},
    )
    assert result["bytes"] == len(b'{"ok":true}')
    manifest = json.loads((manifests / "fixture.json").read_text(encoding="utf-8"))
    assert manifest["sha256"] == result["sha256"]
    with pytest.raises(SourceIngestionError, match="Refusing to overwrite"):
        _write_source(raw, manifests, "fixture", "fixture.json", b"new", {})


def test_osinergmin_rejects_non_geojson(monkeypatch, tmp_path):
    def fake_read_url(url, timeout=90):
        return b'{"error":"bad request"}', {"Content-Type": "application/json"}, 200

    monkeypatch.setattr("scripts.ingest_official_sources._read_url", fake_read_url)
    with pytest.raises(SourceIngestionError, match="FeatureCollection"):
        ingest_osinergmin(tmp_path / "raw", tmp_path / "manifests")


def test_osinergmin_validates_schema(monkeypatch, tmp_path):
    payload = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"NOMBRE": "X"}, "geometry": None}],
    }

    def fake_read_url(url, timeout=90):
        return json.dumps(payload).encode(), {"Content-Type": "application/geo+json"}, 200

    monkeypatch.setattr("scripts.ingest_official_sources._read_url", fake_read_url)
    with pytest.raises(SourceIngestionError, match="schema mismatch"):
        ingest_osinergmin(tmp_path / "raw", tmp_path / "manifests")
