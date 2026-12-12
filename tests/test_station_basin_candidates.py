from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.build_station_basin_candidates import build_spatial_candidates


def _write_csv(path: Path, rows: list[dict], columns: list[str]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_station_basin_builder_keeps_candidates_unvalidated(tmp_path):
    basin = tmp_path / "basins.geojson"
    basin.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "basin_id": "01",
                "aoi_id": "aoi-01",
                "crosswalk_status": "VALIDATED",
                "source_hydrographic_unit_name": "Basin 01",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]],
            },
        }],
    }), encoding="utf-8")

    ana_columns = [
        "source_id", "station_code_candidate", "station_name_candidate",
        "station_class_candidate", "source_station_type", "source_station_subtype",
        "station_status_source", "river_candidate", "latitude_wgs84", "longitude_wgs84",
    ]
    ana = _write_csv(tmp_path / "ana.csv", [
        {"source_id": "ANA", "station_code_candidate": "A1", "station_name_candidate": "inside",
         "station_class_candidate": "HIDROMETRICA", "source_station_type": "HIDROMETRICA",
         "source_station_subtype": "LIMNIMETRICA", "station_status_source": "ACTIVA",
         "river_candidate": "R1", "latitude_wgs84": "1", "longitude_wgs84": "1"},
        {"source_id": "ANA", "station_code_candidate": "A2", "station_name_candidate": "outside",
         "station_class_candidate": "HIDROMETRICA", "source_station_type": "HIDROMETRICA",
         "source_station_subtype": "LIMNIMETRICA", "station_status_source": "ACTIVA",
         "river_candidate": "R2", "latitude_wgs84": "3", "longitude_wgs84": "3"},
    ], ana_columns)
    sen_columns = [
        "dataset_id", "source_id", "source_layer", "source_feature_id",
        "station_code_candidate", "station_name_candidate",
        "longitude_wgs84", "latitude_wgs84", "geometry_type",
    ]
    sen = _write_csv(tmp_path / "senamhi.csv", [
        {"dataset_id": "S", "source_id": "S", "source_layer": "L1", "source_feature_id": "1",
         "station_code_candidate": "S1", "station_name_candidate": "inside",
         "longitude_wgs84": "0.5", "latitude_wgs84": "0.5", "geometry_type": "Point"},
        {"dataset_id": "S", "source_id": "S", "source_layer": "L1", "source_feature_id": "2",
         "station_code_candidate": "S2", "station_name_candidate": "missing",
         "longitude_wgs84": "", "latitude_wgs84": "", "geometry_type": "Point"},
    ], sen_columns)

    report = build_spatial_candidates(basin, ana, sen, tmp_path / "out")
    assert report["status"] == "BUILT_SPATIAL_CANDIDATES_ONLY"
    assert report["station_to_basin_links_validated"] == 0
    with (tmp_path / "out/ana_station_basin_spatial_candidates.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["spatial_match_status"] == "UNIQUE_INTERIOR_CONTAINMENT_CANDIDATE"
    assert rows[0]["crosswalk_status"] == "CANDIDATE_NOT_VALIDATED"
    assert rows[1]["spatial_match_status"] == "NO_LAYER8_POLYGON_CONTAINS_POINT"
    with (tmp_path / "out/senamhi_station_basin_spatial_candidates.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        sen_rows = list(csv.DictReader(stream))
    assert sen_rows[1]["spatial_match_status"] == "HOLD_MISSING_OR_INVALID_COORDINATE"
