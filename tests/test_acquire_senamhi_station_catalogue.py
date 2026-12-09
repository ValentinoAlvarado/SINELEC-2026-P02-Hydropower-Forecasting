from __future__ import annotations

from xml.etree import ElementTree as ET

import pytest

from scripts.acquire_senamhi_station_catalogue import (
    AcquisitionError,
    _validate_feature_collection,
    discover_feature_types,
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
