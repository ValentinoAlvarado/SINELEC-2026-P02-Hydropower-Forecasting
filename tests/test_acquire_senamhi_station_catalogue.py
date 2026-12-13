from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from scripts.acquire_senamhi_station_catalogue import (
    AcquisitionError,
    _validate_feature_collection,
    discover_feature_types,
    _archive_manifest,
    resolve_manifest_path,
)


def test_discovers_station_and_hydrometeorological_feature_types_only():
    root = ET.fromstring(
        """
        <wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0">
          <wfs:FeatureTypeList>
            <wfs:FeatureType>
              <wfs:Name>ide:estaciones_meteorologicas</wfs:Name>
              <wfs:Title>Red de estaciones meteorológicas</wfs:Title>
              <wfs:Abstract>Ubicación de estaciones y atributos.</wfs:Abstract>
              <wfs:DefaultCRS>urn:ogc:def:crs:EPSG::4326</wfs:DefaultCRS>
            </wfs:FeatureType>
            <wfs:FeatureType>
              <wfs:Name>ide:limites_departamentales</wfs:Name>
              <wfs:Title>Límites departamentales</wfs:Title>
            </wfs:FeatureType>
          </wfs:FeatureTypeList>
        </wfs:WFS_Capabilities>
        """
    )

    result = discover_feature_types(root)

    assert len(result) == 1
    assert result[0]["type_name"] == "ide:estaciones_meteorologicas"
    assert result[0]["default_crs"] == "urn:ogc:def:crs:EPSG::4326"


def test_discovers_official_semap_station_layers_but_excludes_meteorological_alerts():
    root = ET.fromstring(
        """
        <wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0">
          <wfs:FeatureTypeList>
            <wfs:FeatureType>
              <wfs:Name>g_semap_esta_ctrl_calidad:view_semap_esta</wfs:Name>
              <wfs:Title>view_semap_esta</wfs:Title>
            </wfs:FeatureType>
            <wfs:FeatureType>
              <wfs:Name>g_100_01:aviso001</wfs:Name>
              <wfs:Title>AVISO METEOROLOGICO NO 001</wfs:Title>
            </wfs:FeatureType>
          </wfs:FeatureTypeList>
        </wfs:WFS_Capabilities>
        """
    )

    result = discover_feature_types(root)

    assert [item["type_name"] for item in result] == [
        "g_semap_esta_ctrl_calidad:view_semap_esta"
    ]


def test_normalizes_point_station_feature_without_promoting_crosswalk():
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "stations.123",
                "geometry": {"type": "Point", "coordinates": [-75.2, -12.1]},
                "properties": {
                    "codigo_estacion": "123",
                    "nombre_estacion": "Estación de prueba",
                    "tipo": "Hidrométrica",
                },
            }
        ],
    }

    rows, invalid = _validate_feature_collection("ide:estaciones", payload)

    assert invalid == 0
    assert len(rows) == 1
    assert rows[0]["source_feature_id"] == "stations.123"
    assert rows[0]["station_code_candidate"] == "123"
    assert rows[0]["station_name_candidate"] == "Estación de prueba"
    assert rows[0]["crosswalk_status"] == "CANDIDATE_NOT_LINKED_TO_P02_BASINS"


def test_counts_non_point_geometry_as_invalid_instead_of_station():
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "stations.1",
                "geometry": {"type": "Polygon", "coordinates": []},
                "properties": {"nombre": "not-a-station-point"},
            }
        ],
    }

    rows, invalid = _validate_feature_collection("ide:estaciones", payload)

    assert rows == []
    assert invalid == 1


def test_rejects_features_without_stable_source_id():
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-75.2, -12.1]},
                "properties": {"nombre": "Station"},
            }
        ],
    }

    with pytest.raises(AcquisitionError, match="stable source feature ID"):
        _validate_feature_collection("ide:estaciones", payload)


def test_rejects_duplicate_source_feature_ids():
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "stations.1",
                "geometry": {"type": "Point", "coordinates": [-75.2, -12.1]},
                "properties": {},
            },
            {
                "type": "Feature",
                "id": "stations.1",
                "geometry": {"type": "Point", "coordinates": [-75.3, -12.2]},
                "properties": {},
            },
        ],
    }

    with pytest.raises(AcquisitionError, match="repeats feature ID"):
        _validate_feature_collection("ide:estaciones", payload)


def test_rejects_coordinates_outside_wgs84():
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "stations.1",
                "geometry": {"type": "Point", "coordinates": [220.0, -12.1]},
                "properties": {},
            }
        ],
    }

    with pytest.raises(AcquisitionError, match="outside EPSG:4326"):
        _validate_feature_collection("ide:estaciones", payload)



def test_resolves_old_runner_absolute_wfs_path_after_artifact_restore(tmp_path: Path) -> None:
    restored = tmp_path / "data/raw/senamhi/station_catalogue_wfs/old-run/page_0001.geojson"
    restored.parent.mkdir(parents=True)
    restored.write_bytes(b"restored SENAMHI page")
    old_path = (
        "/home/runner/work/P02/P02/data/raw/senamhi/"
        "station_catalogue_wfs/old-run/page_0001.geojson"
    )

    assert resolve_manifest_path(old_path, tmp_path) == restored


def test_refresh_archives_pointer_manifest_and_keeps_previous_source_pages(tmp_path: Path) -> None:
    manifest = tmp_path / "data/manifests/senamhi/senamhi_station_catalogue_wfs.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"run_id": "previous-run"}), encoding="utf-8")
    raw_page = tmp_path / "data/raw/senamhi/station_catalogue_wfs/previous-run/page.geojson"
    raw_page.parent.mkdir(parents=True)
    raw_page.write_bytes(b"previous page")
    normalized = tmp_path / "data/interim/senamhi/senamhi_station_candidates_previous-run.csv"
    normalized.parent.mkdir(parents=True)
    normalized.write_bytes(b"previous,csv")

    archived = _archive_manifest(manifest)

    assert archived.is_file()
    assert json.loads(archived.read_text(encoding="utf-8"))["run_id"] == "previous-run"
    assert not manifest.exists()
    assert raw_page.read_bytes() == b"previous page"
    assert normalized.read_bytes() == b"previous,csv"
