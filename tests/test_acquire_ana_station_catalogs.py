from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts.acquire_ana_station_catalogs import (
    AcquisitionError,
    SOURCES,
    classify_station,
    query_layer,
    run_acquisition,
)


class FakeResponse:
    def __init__(self, payload: dict[str, Any], url: str = "https://example.test/response") -> None:
        self._payload = payload
        self.content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.url = url

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeSession:
    def __init__(self, *, mismatch: bool = False) -> None:
        self.mismatch = mismatch
        self.requested_batches: list[list[int]] = []

    def get(self, url: str, params: dict[str, Any] | None = None, timeout: int = 120) -> FakeResponse:
        params = params or {}
        if url == SOURCES["national"].layer_url:
            return FakeResponse({
                "name": "Hidrometeorológica",
                "geometryType": "esriGeometryPoint",
                "objectIdField": "OBJECTID_1",
                "maxRecordCount": 2,
                "fields": [{"name": "OBJECTID_1", "type": "esriFieldTypeOID"}],
                "extent": {"spatialReference": {"wkid": 3857}},
            })
        if url.endswith("/query") and params.get("returnIdsOnly") == "true":
            return FakeResponse({"objectIdFieldName": "OBJECTID_1", "objectIds": [1, 2, 3]})
        if url.endswith("/query") and "objectIds" in params:
            ids = [int(value) for value in params["objectIds"].split(",")]
            self.requested_batches.append(ids)
            features = [
                {
                    "type": "Feature",
                    "id": value,
                    "geometry": {"type": "Point", "coordinates": [-75.0 - value, -12.0]},
                    "properties": {
                        "OBJECTID_1": value,
                        "CODIGO": f"ST-{value}",
                        "Nombre": f"Estacion {value}",
                        "TIP_EST": "HIDROMETRICA" if value == 1 else "CLIMATICA",
                        "TIP_SUBEST": "PLUVIOMETRICA" if value == 2 else "",
                        "RIO": "Rio test",
                    },
                }
                for value in ids
            ]
            if self.mismatch:
                features = features[:-1]
            return FakeResponse({"type": "FeatureCollection", "features": features})
        raise AssertionError(f"Unexpected request: {url} {params}")


def test_query_layer_pages_all_object_ids_and_preserves_raw_responses(tmp_path: Path) -> None:
    session = FakeSession()
    result = query_layer(session, SOURCES["national"], tmp_path, batch_size=2)

    assert result["object_id_count"] == 3
    assert result["feature_count"] == 3
    assert len(result["page_records"]) == 2
    assert session.requested_batches == [[1, 2], [3]]
    page_dir = tmp_path / SOURCES["national"].source_id
    assert len(list(page_dir.glob("*.geojson"))) == 2
    assert (page_dir / "layer_metadata.json").is_file()
    assert (page_dir / "object_ids_response.json").is_file()


def test_query_layer_fails_when_a_page_returns_fewer_features_than_requested(tmp_path: Path) -> None:
    with pytest.raises(AcquisitionError, match="requested 2 ObjectIDs"):
        query_layer(FakeSession(mismatch=True), SOURCES["national"], tmp_path, batch_size=2)


def test_pluviometric_subtype_is_classified_as_pluviometric_candidate() -> None:
    classification = classify_station(
        SOURCES["national"].source_id,
        {"TIP_EST": "CLIMATICA", "TIP_SUBEST": "PLUVIOMETRICA"},
    )
    assert classification == "PLUVIOMETRIC_CANDIDATE"


def test_pluviographic_subtype_is_classified_as_pluviometric_candidate() -> None:
    classification = classify_station(
        SOURCES["national"].source_id,
        {"TIP_EST": "CLIMATICA", "TIP_SUBEST": "PLUVIOGRAFICA"},
    )
    assert classification == "PLUVIOMETRIC_CANDIDATE"


def test_climatic_ordinary_station_is_not_assumed_to_be_pluviometric() -> None:
    classification = classify_station(
        SOURCES["national"].source_id,
        {"TIP_EST": "CLIMATICA", "TIP_SUBEST": "CLIMATICA ORDINARIA"},
    )
    assert classification == "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC"


def test_liminimetric_subtype_is_classified_as_hydrometric_candidate() -> None:
    classification = classify_station(
        SOURCES["national"].source_id,
        {"TIP_EST": "CLIMATICA", "TIP_SUBEST": "LIMNIMETRICA"},
    )
    assert classification == "HYDROMETRIC_CANDIDATE"


def test_run_acquisition_writes_csv_manifest_and_keeps_training_on_hold(tmp_path: Path) -> None:
    result = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=FakeSession(),
        batch_size=2,
    )

    manifest = result["manifest"]
    assert manifest["source_success_count"] == 1
    assert manifest["candidate_feature_count_total_before_deduplication"] == 3
    assert manifest["training_authorized"] is False
    assert result["candidate_csv_path"].is_file()
    assert result["manifest_path"].is_file()
    stored = json.loads(result["manifest_path"].read_text(encoding="utf-8"))
    assert stored["scientific_use_status"] == "HOLD"



def test_run_acquisition_reuses_checksum_valid_cache_without_network(tmp_path: Path) -> None:
    first = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=FakeSession(),
        batch_size=2,
    )

    class NoNetworkSession:
        def get(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("A valid ANA cache must not issue another HTTP request.")

    second = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=NoNetworkSession(),  # type: ignore[arg-type]
        batch_size=2,
    )

    assert second["execution_status"] == "REUSED_VALID_CACHE"
    assert second["manifest_path"] == first["manifest_path"]
    assert second["candidate_csv_path"] == first["candidate_csv_path"]


def test_run_acquisition_fails_closed_when_cached_csv_checksum_changes(tmp_path: Path) -> None:
    first = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=FakeSession(),
        batch_size=2,
    )
    first["candidate_csv_path"].write_text("tampered\\n", encoding="utf-8")

    class NoNetworkSession:
        def get(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("A corrupt cache must fail closed, not silently redownload.")

    with pytest.raises(AcquisitionError, match="candidate CSV does not match"):
        run_acquisition(
            source_names=["national"],
            raw_root=tmp_path / "raw",
            interim_root=tmp_path / "interim",
            manifest_root=tmp_path / "manifests",
            session=NoNetworkSession(),  # type: ignore[arg-type]
            batch_size=2,
        )


def test_run_acquisition_refresh_creates_new_run_and_preserves_old_manifest(tmp_path: Path) -> None:
    first = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=FakeSession(),
        batch_size=2,
    )
    second = run_acquisition(
        source_names=["national"],
        raw_root=tmp_path / "raw",
        interim_root=tmp_path / "interim",
        manifest_root=tmp_path / "manifests",
        session=FakeSession(),
        batch_size=2,
        refresh=True,
    )

    assert second["manifest"]["run_id"] != first["manifest"]["run_id"]
    assert first["manifest_path"].is_file()
    assert second["manifest_path"].is_file()
    assert len(list((tmp_path / "manifests").glob("ana_station_catalog_*.json"))) == 2
