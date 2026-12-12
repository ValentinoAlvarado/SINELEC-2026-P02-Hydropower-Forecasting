from __future__ import annotations

import json
from pathlib import Path

from scripts.build_ana_pfafstetter_basin_aois import build_basin_aois


def test_build_basin_aoi_is_only_official_code_to_own_polygon_identity(tmp_path):
    source = tmp_path / "ana.geojson"
    source.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "source_layer_id": 8,
                "source_hydrographic_unit_code": "1234",
                "source_hydrographic_unit_name": "Test Basin",
                "source_feature_id": "OID-1",
                "source_object_id": "1",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]],
            },
        }],
    }), encoding="utf-8")
    manifest = tmp_path / "ana_manifest.json"
    manifest.write_text(json.dumps({
        "dataset_id": "ana_pfafstetter_hydrographic_units_2008"
    }), encoding="utf-8")
    output = tmp_path / "basins.geojson"
    report = build_basin_aois(source, output, manifest, expected_features=1)
    assert report["feature_count"] == 1
    assert report["plant_to_basin_links_validated"] == 0
    feature = json.loads(output.read_text(encoding="utf-8"))["features"][0]
    assert feature["properties"]["crosswalk_status"] == "VALIDATED"
    assert feature["properties"]["entity_mapping_method"] == "official_basin_polygon_v1"
    assert feature["properties"]["plant_crosswalk_status"] == "NOT_VALIDATED"


def test_build_basin_aoi_repairs_self_intersecting_official_polygon(tmp_path):
    source = tmp_path / "ana_invalid.geojson"
    source.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "source_layer_id": 8,
                "source_hydrographic_unit_code": "1394",
                "source_hydrographic_unit_name": "Self-intersecting basin",
                "source_feature_id": "OID-1394",
                "source_object_id": "1394",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]],
            },
        }],
    }), encoding="utf-8")
    manifest = tmp_path / "ana_manifest.json"
    manifest.write_text(json.dumps({
        "dataset_id": "ana_pfafstetter_hydrographic_units_2008"
    }), encoding="utf-8")

    output = tmp_path / "basins.geojson"
    report = build_basin_aois(source, output, manifest, expected_features=1)

    assert report["geometry_repair_summary"]["features_repaired"] == 1
    feature = json.loads(output.read_text(encoding="utf-8"))["features"][0]
    assert feature["properties"]["geometry_repair_status"] == "REPAIRED_WITH_MAKE_VALID"
    assert feature["geometry"]["type"] in {"Polygon", "MultiPolygon"}


def test_build_basin_aoi_fails_closed_for_empty_geometry(tmp_path):
    source = tmp_path / "ana_empty.geojson"
    source.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "source_layer_id": 8,
                "source_hydrographic_unit_code": "1394",
                "source_hydrographic_unit_name": "Empty basin",
                "source_feature_id": "OID-1394",
                "source_object_id": "1394",
            },
            "geometry": {"type": "Polygon", "coordinates": []},
        }],
    }), encoding="utf-8")
    manifest = tmp_path / "ana_manifest.json"
    manifest.write_text(json.dumps({
        "dataset_id": "ana_pfafstetter_hydrographic_units_2008"
    }), encoding="utf-8")

    import pytest
    from scripts.build_ana_pfafstetter_basin_aois import BasinAOIError

    with pytest.raises(BasinAOIError, match="empty source geometry"):
        build_basin_aois(source, tmp_path / "basins.geojson", manifest, expected_features=1)
