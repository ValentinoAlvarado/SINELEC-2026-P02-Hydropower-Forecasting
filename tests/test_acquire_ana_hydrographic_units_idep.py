from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

from scripts.acquire_ana_hydrographic_units_idep import (
    AcquisitionError,
    acquire,
    normalize_feature,
    resolve_manifest_path,
)


FIELD_NAMES = [
    "OBJECTID_1", "NIVEL1", "NIVEL2", "NIVEL3", "NIVEL4",
    "NIVEL5", "NIVEL6", "NIVEL7", "NOMB_UH_N1", "NOMB_UH_N2",
    "NOMB_UH_N3", "NOMB_UH_N4", "NOMB_UH_N5", "NOMB_UH_N6",
    "NOMB_UH_N7", "CODIGO", "NOMBRE", "ORDEN", "AREA_KM2", "OBJECTID",
]


def _feature(layer_id: int, object_id: int = 10, code: str = "UH001"):
    properties = {
        "OBJECTID_1": object_id,
        "NIVEL1": "1",
        "NIVEL2": "12",
        "NIVEL3": "123",
        "NIVEL4": "1234",
        "NIVEL5": "12345",
        "NIVEL6": "123456",
        "NIVEL7": "1234567",
        "NOMB_UH_N1": "Nivel uno",
        "NOMB_UH_N2": "Nivel dos",
        "NOMB_UH_N3": "Nivel tres",
        "NOMB_UH_N4": "Nivel cuatro",
        "NOMB_UH_N5": "Nivel cinco",
        "NOMB_UH_N6": "Nivel seis",
        "NOMB_UH_N7": "Nivel siete",
        "CODIGO": code,
        "NOMBRE": "Cuenca de prueba",
        "ORDEN": 1.0,
        "AREA_KM2": 123.4,
        "OBJECTID": object_id,
    }
    return {
        "type": "Feature",
        "id": object_id,
        "properties": properties,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [-76.0, -12.0],
                [-75.9, -12.0],
                [-75.9, -12.1],
                [-76.0, -12.0],
            ]],
        },
    }


def _metadata():
    return {
        "name": "Unidades Hidrográficas",
        "geometryType": "esriGeometryPolygon",
        "maxRecordCount": 1000,
        "extent": {"spatialReference": {"wkid": 102100}},
        "fields": [{"name": field} for field in FIELD_NAMES],
        "displayField": "NIVEL1",
    }


class _Response:
    def __init__(self, payload, url):
        self.payload = payload
        self.url = url
        self.content = json.dumps(payload).encode("utf-8")

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _FakeSession:
    def __init__(self, *, duplicate_page_ids: bool = False, wrong_geometry: bool = False):
        self.headers = {}
        self.duplicate_page_ids = duplicate_page_ids
        self.wrong_geometry = wrong_geometry
        self.requests = []

    def get(self, url, params, timeout):
        self.requests.append({"url": url, "params": dict(params), "timeout": timeout})
        layer_id = int(urlparse(url).path.rstrip("/").split("/")[-1]) if not url.endswith("/query") else int(urlparse(url).path.rstrip("/").split("/")[-2])
        if url.endswith("/query") and params.get("returnCountOnly") == "true":
            return _Response({"count": 2 if self.duplicate_page_ids else 1}, url)
        if url.endswith("/query"):
            offset = int(params.get("resultOffset", 0))
            feature = _feature(layer_id, 10 if not offset else 10)
            if self.wrong_geometry:
                feature["geometry"] = {"type": "Point", "coordinates": [-76.0, -12.0]}
            return _Response({
                "type": "FeatureCollection",
                "features": [feature],
                "spatialReference": {"wkid": 4326},
            }, url)
        return _Response(_metadata(), url)


def test_normalizes_ana_feature_preserving_pfafstetter_hierarchy():
    normalized, row = normalize_feature(
        _feature(7),
        layer_id=7,
        layer_name="Unidades Hidrográficas",
    )

    assert normalized["id"] == "idep_ana_7_10"
    assert normalized["properties"]["CODIGO"] == "UH001"
    assert normalized["properties"]["NIVEL7"] == "1234567"
    assert normalized["properties"]["crosswalk_status"] == "CANDIDATE_NOT_LINKED_TO_COES"
    assert row["source_layer_id"] == 7
    assert row["source_hydrographic_unit_code"] == "UH001"


def test_acquires_both_ana_idep_layers_and_writes_hash_manifests(tmp_path):
    session = _FakeSession()
    result = acquire(
        raw_dir=tmp_path / "raw",
        output_dir=tmp_path / "interim",
        manifest_dir=tmp_path / "manifests",
        session=session,
    )

    assert result["execution_status"] == "BUILT"
    assert result["feature_count"] == 2
    assert result["layer_feature_counts"] == {"7": 1, "8": 1}
    assert result["crosswalk_status"] == "NOT_LINKED_TO_COES_CENTRALS_OR_UNITS"
    manifest = json.loads(
        (tmp_path / "manifests" / "ana_hydrographic_units_manifest.json").read_text()
    )
    assert len(manifest["raw_files"]) == 4
    assert manifest["outputs"]["geojson"]["row_count"] == 2
    assert manifest["outputs"]["catalog_csv"]["row_count"] == 2
    assert all(Path(record["path"]).is_file() for record in manifest["raw_files"])
    assert all(
        Path(record["path"]).is_file()
        for record in manifest["outputs"].values()
    )


def test_rejects_duplicate_source_ids_across_pages(tmp_path):
    session = _FakeSession(duplicate_page_ids=True)

    with pytest.raises(AcquisitionError, match="repeats source feature ID"):
        acquire(
            raw_dir=tmp_path / "raw",
            output_dir=tmp_path / "interim",
            manifest_dir=tmp_path / "manifests",
            session=session,
        )


def test_rejects_non_polygon_geometry(tmp_path):
    session = _FakeSession(wrong_geometry=True)

    with pytest.raises(AcquisitionError, match="not Polygon"):
        acquire(
            raw_dir=tmp_path / "raw",
            output_dir=tmp_path / "interim",
            manifest_dir=tmp_path / "manifests",
            session=session,
        )


def test_reuses_only_checksum_validated_cache(tmp_path):
    session = _FakeSession()
    kwargs = {
        "raw_dir": tmp_path / "raw",
        "output_dir": tmp_path / "interim",
        "manifest_dir": tmp_path / "manifests",
        "session": session,
    }
    first = acquire(**kwargs)
    second = acquire(**kwargs)

    assert first["execution_status"] == "BUILT"
    assert second["execution_status"] == "REUSED_VALID_CACHE"


def test_rejects_feature_without_stable_code():
    feature = _feature(7)
    feature["properties"]["CODIGO"] = ""

    with pytest.raises(AcquisitionError, match="lacks CODIGO or NOMBRE"):
        normalize_feature(
            feature,
            layer_id=7,
            layer_name="Unidades Hidrográficas",
        )



def test_refresh_archives_previous_ana_outputs_and_manifest_without_deleting_raw(tmp_path: Path) -> None:
    kwargs = {
        "raw_dir": tmp_path / "raw",
        "output_dir": tmp_path / "interim",
        "manifest_dir": tmp_path / "manifests",
        "session": _FakeSession(),
    }
    first = acquire(**kwargs)
    old_raw_paths = [Path(item["path"]) for item in first["raw_files"]]
    old_geojson = kwargs["output_dir"] / "ana_hydrographic_units_idep_candidate_aois.geojson"
    old_csv = kwargs["output_dir"] / "ana_hydrographic_units_idep_candidate_catalog.csv"
    old_manifest = kwargs["manifest_dir"] / "ana_hydrographic_units_manifest.json"
    old_geojson_bytes = old_geojson.read_bytes()
    old_csv_bytes = old_csv.read_bytes()

    second = acquire(**kwargs, refresh=True)

    history_dirs = list((kwargs["output_dir"] / "history").glob("refresh_*"))
    archived_geojson = history_dirs[0] / old_geojson.name
    archived_csv = history_dirs[0] / old_csv.name
    archived_manifests = list((kwargs["manifest_dir"] / "history").glob("ana_hydrographic_units_manifest_*.json"))

    assert second["execution_status"] == "BUILT"
    assert second["retrieved_at_utc"] != first["retrieved_at_utc"]
    assert archived_geojson.read_bytes() == old_geojson_bytes
    assert archived_csv.read_bytes() == old_csv_bytes
    assert archived_manifests
    archived_previous = json.loads(archived_manifests[0].read_text(encoding="utf-8"))
    current_manifest = json.loads(old_manifest.read_text(encoding="utf-8"))
    assert archived_previous["retrieved_at_utc"] == first["retrieved_at_utc"]
    assert current_manifest["retrieved_at_utc"] == second["retrieved_at_utc"]
    assert current_manifest["retrieved_at_utc"] != archived_previous["retrieved_at_utc"]
    assert all(path.is_file() for path in old_raw_paths)
    assert old_geojson.is_file() and old_csv.is_file()


def test_resolves_old_runner_absolute_manifest_paths_after_artifact_restore(tmp_path: Path) -> None:
    restored_file = tmp_path / "data/raw/ana/hydrographic_units_idep/previous-run/page.geojson"
    restored_file.parent.mkdir(parents=True)
    restored_file.write_bytes(b"ANA artifact bytes")
    old_runner_path = (
        "/home/runner/work/P02/P02/data/raw/ana/"
        "hydrographic_units_idep/previous-run/page.geojson"
    )

    resolved = resolve_manifest_path(old_runner_path, tmp_path)

    assert resolved == restored_file
