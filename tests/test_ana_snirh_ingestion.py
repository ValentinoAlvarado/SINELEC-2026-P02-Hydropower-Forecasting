import json

import pytest

from scripts.ingest_ana_snirh import (
    AnaIngestionError,
    _query_layer,
    acquire_ana_stations,
)


def test_query_layer_batches_all_object_ids(monkeypatch):
    calls = []

    def fake_get_json(url, params=None):
        calls.append(params)
        if params.get("returnIdsOnly"):
            return {"objectIds": [1, 2, 3], "objectIdFieldName": "OBJECTID"}
        return {"features": [
            {"attributes": {"OBJECTID": int(value)}, "geometry": None}
            for value in params["objectIds"].split(",")
        ]}

    monkeypatch.setattr("scripts.ingest_ana_snirh._get_json", fake_get_json)
    result = _query_layer("https://geosnirh.ana.gob.pe/FeatureServer", {"id": 4})
    assert len(result["features"]) == 3
    assert len(calls) == 2


def test_query_layer_rejects_incomplete_response(monkeypatch):
    def fake_get_json(url, params=None):
        if params.get("returnIdsOnly"):
            return {"objectIds": [1, 2], "objectIdFieldName": "OBJECTID"}
        return {"features": [{"attributes": {"OBJECTID": 1}, "geometry": None}]}

    monkeypatch.setattr("scripts.ingest_ana_snirh._get_json", fake_get_json)
    with pytest.raises(AnaIngestionError, match="expected 2"):
        _query_layer("https://geosnirh.ana.gob.pe/FeatureServer", {"id": 4})


def test_acquire_rejects_non_ana_host(tmp_path):
    with pytest.raises(AnaIngestionError, match="ANA-owned"):
        acquire_ana_stations(
            "https://example.com/FeatureServer",
            tmp_path / "raw", tmp_path / "manifest",
        )


def test_acquire_writes_hash_manifest(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "scripts.ingest_ana_snirh._get_json",
        lambda url, params=None: (
            {"layers": [{"id": 0, "name": "Estaciones Hidrométricas"}]}
            if url.endswith("FeatureServer")
            else {"objectIds": [7], "objectIdFieldName": "OBJECTID"}
            if params.get("returnIdsOnly")
            else {"features": [{"attributes": {"OBJECTID": 7}, "geometry": None}]}
        ),
    )
    records = acquire_ana_stations(
        "https://geosnirh.ana.gob.pe/FeatureServer",
        tmp_path / "raw", tmp_path / "manifest",
    )
    assert records[0]["feature_count"] == 1
    saved = json.loads((tmp_path / "manifest" / "ana_snirh_acquisition_summary.json").read_text())
    assert saved["training_authorized"] is False
    assert (tmp_path / "raw" / records[0]["filename"]).exists()
