from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.acquire_era5_land import AcquisitionError, resolve_aoi_from_geojson


def _feature(code: str, coordinates: list[list[list[float]]]) -> dict:
    return {
        "type": "Feature",
        "properties": {
            "basin_id": code,
            "crosswalk_status": "VALIDATED",
            "plant_crosswalk_status": "NOT_VALIDATED",
            "station_crosswalk_status": "NOT_VALIDATED",
        },
        "geometry": {"type": "Polygon", "coordinates": coordinates},
    }


def test_resolve_aoi_uses_only_matching_official_pfafstetter_descendants(tmp_path: Path) -> None:
    geojson = tmp_path / "basins.geojson"
    payload = {
        "type": "FeatureCollection",
        "features": [
            _feature("499612", [[[-75.0, -11.0], [-74.0, -11.0], [-74.0, -10.0], [-75.0, -11.0]]]),
            _feature("499623", [[[-73.0, -13.0], [-72.0, -13.0], [-72.0, -12.0], [-73.0, -13.0]]]),
            _feature("4001", [[[-80.0, -5.0], [-79.0, -5.0], [-79.0, -4.0], [-80.0, -5.0]]]),
        ],
    }
    geojson.write_text(json.dumps(payload), encoding="utf-8")
    manifest = tmp_path / "basins.manifest.json"
    manifest.write_text(json.dumps({
        "status": "BUILT_BASIN_REFERENCE_AOIS",
        "output_geojson_sha256": hashlib.sha256(geojson.read_bytes()).hexdigest(),
    }), encoding="utf-8")

    area, provenance = resolve_aoi_from_geojson(geojson, "4996", manifest)

    assert area == (-10.0, -75.0, -13.0, -72.0)
    assert provenance["selected_feature_count"] == 2
    assert provenance["selected_basin_codes"] == ["499612", "499623"]
    assert provenance["approval_status"] == "CANDIDATE_NOT_APPROVED"
    assert provenance["plant_crosswalk_status"] == "NOT_VALIDATED"


def test_resolve_aoi_rejects_missing_manifest_or_mismatched_hash(tmp_path: Path) -> None:
    geojson = tmp_path / "basins.geojson"
    geojson.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            _feature("499612", [[[-75.0, -11.0], [-74.0, -11.0], [-74.0, -10.0], [-75.0, -11.0]]])
        ],
    }), encoding="utf-8")
    manifest = tmp_path / "basins.manifest.json"
    manifest.write_text(json.dumps({
        "status": "BUILT_BASIN_REFERENCE_AOIS",
        "output_geojson_sha256": "not-the-current-hash",
    }), encoding="utf-8")

    with pytest.raises(AcquisitionError, match="does not match"):
        resolve_aoi_from_geojson(geojson, "4996", manifest)


def test_resolve_aoi_fails_closed_when_parent_code_has_no_descendants(tmp_path: Path) -> None:
    geojson = tmp_path / "basins.geojson"
    geojson.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            _feature("4001", [[[-80.0, -5.0], [-79.0, -5.0], [-79.0, -4.0], [-80.0, -5.0]]])
        ],
    }), encoding="utf-8")

    with pytest.raises(AcquisitionError, match="No validated ANA Pfafstetter"):
        resolve_aoi_from_geojson(geojson, "4996")
