from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from hydropower_forecasting.data.institutional_station_panel import (
    InstitutionalStationPanelError,
    standardize_institutional_station_observations,
)
from hydropower_forecasting.sources.senamhi import SENAMHIExportAdapter
from scripts.normalize_institutional_export import normalize_export


def _normalized_station(tmp_path: Path, body: str) -> Path:
    raw = tmp_path / "station.csv"
    raw.write_text(body, encoding="utf-8")
    metadata = {
        "station_id": "SEN-001",
        "basin_id": "UNRESOLVED",
        "variable": "precipitation",
        "declared_unit": "mm",
        "declared_frequency": "daily",
        "requested_start": "2020-01-01",
        "requested_end": "2020-01-02",
        "received_start": "2020-01-01",
        "received_end": "2020-01-02",
        "requested_at_utc": "2020-02-01T11:00:00-05:00",
        "retrieved_at_utc": "2020-02-01T11:05:00-05:00",
        "source_url": "https://example.invalid",
        "access_method": "fixture_only",
        "license_status": "TEST_FIXTURE",
        "source_timezone": "America/Lima",
        "period_evidence": "Test fixture only.",
    }
    imported = SENAMHIExportAdapter().import_export(raw, tmp_path, metadata)
    sidecar = tmp_path / imported["manifest_path"]
    normalized = normalize_export(
        sidecar,
        observed_at_column="date",
        available_at_column="released_at",
        value_column="rain",
        output_root=tmp_path / "silver",
        repo_root=tmp_path,
    )
    normalized_path = Path(normalized["output"])
    return normalized_path if normalized_path.is_absolute() else tmp_path / normalized_path


def _crosswalk(path: Path, status: str = "VALIDATED") -> Path:
    row = {
        "source_system": "SENAMHI",
        "source_entity_id": "SEN-001",
        "relationship": "senamhi_station_to_basin",
        "basin_id": "BASIN-09",
        "crosswalk_id": "SENAMHI-STATION-BASIN-2020",
        "crosswalk_version": "1.0",
        "method": "official_basin_membership",
        "evidence_reference": "official-station-register.pdf#station-SEN-001",
        "hydrographic_evidence_reference": "official-basin-map.pdf#BASIN-09",
        "source_latitude": "-10.0",
        "source_longitude": "-75.0",
        "valid_from": "2010-01-01",
        "valid_to": "2030-12-31",
        "reviewer": "reviewer",
        "reviewed_at": "2026-12-09T10:00:00-05:00",
        "status": status,
    }
    pd.DataFrame([row]).to_csv(path, index=False)
    return path


def test_station_observations_require_validated_documented_basin_edge(tmp_path):
    normalized = _normalized_station(
        tmp_path,
        "date,released_at,rain\n"
        "2020-01-01,2020-01-02T06:00:00-05:00,1.5\n"
        "2020-01-02,2020-01-03T06:00:00-05:00,2.0\n",
    )
    crosswalk = _crosswalk(tmp_path / "crosswalk.csv")
    report = standardize_institutional_station_observations(
        normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
    )
    panel = pd.read_csv(
        report["outputs"]["standardized_silver"]["path"],
        dtype={"dataset_id": str, "source_id": str, "crosswalk_id": str, "crosswalk_version": str},
    )
    assert report["status"] == "BUILT_CANDIDATE_SILVER"
    assert report["rows_standardized"] == 2
    assert panel["dataset_id"].eq("senamhi_station_observations").all()
    assert panel["entity_key"].eq("basin_id").all()
    assert panel["entity_id"].eq("BASIN-09").all()
    assert panel["spatial_id"].eq("SEN-001").all()
    assert panel["crosswalk_id"].eq("SENAMHI-STATION-BASIN-2020").all()
    assert panel["crosswalk_version"].eq("1.0").all()
    assert report["training_authorized"] is False


def test_station_observations_do_not_use_candidate_or_held_basin_links(tmp_path):
    normalized = _normalized_station(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1.5\n",
    )
    crosswalk = _crosswalk(tmp_path / "crosswalk.csv", status="CANDIDATE")
    report = standardize_institutional_station_observations(
        normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
    )
    assert report["status"] == "HOLD_NO_RESOLVED_STATION_RECORDS"
    assert report["rows_standardized"] == 0
    assert report["rows_unresolved"] == 1


def test_station_event_outside_crosswalk_validity_is_preserved_as_unresolved(tmp_path):
    normalized = _normalized_station(
        tmp_path,
        "date,released_at,rain\n2009-12-31,2010-01-01T06:00:00-05:00,1.5\n",
    )
    crosswalk = _crosswalk(tmp_path / "crosswalk.csv")
    report = standardize_institutional_station_observations(
        normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
    )
    assert report["rows_standardized"] == 0
    assert report["rows_unresolved"] == 1


def test_station_crosswalk_overlap_is_rejected(tmp_path):
    normalized = _normalized_station(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1.5\n",
    )
    crosswalk = _crosswalk(tmp_path / "crosswalk.csv")
    first = pd.read_csv(crosswalk)
    second = first.copy()
    second.loc[0, "basin_id"] = "BASIN-OTHER"
    pd.concat([first, second], ignore_index=True).to_csv(crosswalk, index=False)
    with pytest.raises(InstitutionalStationPanelError, match="Overlapping validated basin links"):
        standardize_institutional_station_observations(
            normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
        )


def test_station_panel_reuses_exact_input_and_crosswalk_cache(tmp_path):
    normalized = _normalized_station(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1.5\n",
    )
    crosswalk = _crosswalk(tmp_path / "crosswalk.csv")
    first = standardize_institutional_station_observations(
        normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
    )
    second = standardize_institutional_station_observations(
        normalized, crosswalk, output_dir=tmp_path / "standardized", repo_root=tmp_path
    )
    assert first["recipe_signature"] == second["recipe_signature"]
    assert second["execution_status"] == "REUSED_VALID_CACHE"
