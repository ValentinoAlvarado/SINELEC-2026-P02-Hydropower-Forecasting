from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.build_station_observation_acquisition_queue import build_queue


def _write(path: Path, source: str, rows: list[dict]) -> Path:
    fields = list(rows[0])
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_station_queue_does_not_promote_point_in_polygon_to_validated_link(tmp_path):
    ana = _write(tmp_path / "ana.csv", "ANA", [{
        "source_system": "ANA",
        "station_id": "A1", "station_name": "Gauge 1", "candidate_basin_id": "01",
        "candidate_basin_name": "Basin", "spatial_match_status": "UNIQUE_INTERIOR_CONTAINMENT_CANDIDATE",
        "station_status_source": "ACTIVO", "source_station_type": "HIDROMETRICA",
        "source_station_subtype": "LIMNIMETRICA", "source_layer": "L4",
        "source_feature_id": "1", "latitude_wgs84": "-12", "longitude_wgs84": "-75",
        "source_id": "ana", "source_properties_json": "{}",
    }])
    sen = _write(tmp_path / "sen.csv", "SENAMHI", [{
        "source_system": "SENAMHI",
        "station_id": "S1", "station_name": "Station 1", "candidate_basin_id": "02",
        "candidate_basin_name": "Basin 2", "spatial_match_status": "UNIQUE_INTERIOR_CONTAINMENT_CANDIDATE",
        "station_status_source": "", "source_station_type": "", "source_station_subtype": "",
        "source_layer": "WFS_LAYER", "source_feature_id": "2",
        "latitude_wgs84": "-12", "longitude_wgs84": "-75",
        "source_id": "senamhi", "source_properties_json": "{}",
    }])
    result = build_queue(
        ana_candidates=ana,
        senamhi_candidates=sen,
        output_dir=tmp_path / "out",
        period_start="2018-01-01",
        period_end="2026-11-30",
    )
    assert result["total_station_requests"] == 2
    assert result["ready_for_download_count"] == 0
    rows = list(csv.DictReader(
        (tmp_path / "out/station_observation_acquisition_queue.csv").open(
            encoding="utf-8-sig", newline=""
        )
    ))
    ana_row = next(row for row in rows if row["source_system"] == "ANA")
    sen_row = next(row for row in rows if row["source_system"] == "SENAMHI")
    assert ana_row["variable_candidate"] == "water_level"
    assert ana_row["unit_candidate"] == "UNRESOLVED"
    assert ana_row["crosswalk_status"] == "CANDIDATE_NOT_VALIDATED"
    assert sen_row["variable_candidate"] == "UNRESOLVED_FROM_WFS_INVENTORY"
    assert "VERIFY_EXACT_STATION_CODE" in sen_row["required_review"]
    report = json.loads((tmp_path / "out/station_observation_acquisition_queue.json").read_text())
    assert report["validated_station_to_basin_links"] == 0
