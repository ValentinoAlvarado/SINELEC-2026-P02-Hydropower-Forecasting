from __future__ import annotations

import json
import zipfile
from pathlib import Path

import shapefile

from scripts.inspect_local_hydromet_assets import (
    _compact_ana_manifest,
    _compact_ana_profile,
    _compact_pisco_status,
    _inspect_aoi_zip,
    diagnose_local_hydromet_assets,
)


def test_pisco_failure_status_is_exposed_without_reading_raw(tmp_path):
    status = tmp_path / "pisco_status.json"
    status.parent.mkdir(parents=True, exist_ok=True)
    status.write_text(json.dumps({
        "status": "BLOCKED_OR_FAILED",
        "error_type": "AcquisitionError",
        "error": "license gate failed",
        "raw_written": False,
    }), encoding="utf-8")

    result = _compact_pisco_status(status)
    assert result["status"] == "BLOCKED_OR_FAILED"
    assert result["error_type"] == "AcquisitionError"
    assert result["raw_written"] is False


def test_ana_profile_returns_counts_only(tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({
        "input_rows": 123,
        "unique_nonempty_station_codes": 100,
        "classification_counts": {"HYDROMETRIC_CANDIDATE": 25},
        "declared_period_status_counts_2018_2026_candidate": {"UNKNOWN": 10},
        "interpretation": "Metadata candidates only.",
    }), encoding="utf-8")

    result = _compact_ana_profile(profile)
    assert result["metrics"]["input_rows"] == 123
    assert result["counts"]["classification_counts"]["HYDROMETRIC_CANDIDATE"] == 25
    rendered = json.dumps(result).casefold()
    assert "secret_station_record" not in rendered


def test_ana_catalog_manifest_reports_historical_series_false_and_holds_rights(tmp_path):
    manifest = tmp_path / "ana_manifest.json"
    manifest.write_text(json.dumps({
        "run_id": "fixture",
        "source_count": 1,
        "source_success_count": 1,
        "candidate_feature_count_total_before_deduplication": 37,
        "candidate_csv": {"relative_path": "candidate.csv", "row_count": 37},
        "results": [{
            "source_id": "ana_snirh_mantaro_hydrometric_candidates",
            "status": "ACQUIRED_CANDIDATE_INVENTORY",
            "feature_count": 37,
            "historical_series_obtained": False,
            "rights_status": "HOLD",
        }],
        "limitations": ["Catalogue only."],
        "scientific_use_status": "HOLD",
        "training_authorized": False,
    }), encoding="utf-8")

    result = _compact_ana_manifest(manifest)
    assert result["source_success_count"] == 1
    assert result["results"][0]["historical_series_obtained"] is False
    assert result["training_authorized"] is False


def _write_test_shapefile_zip(path: Path) -> None:
    shp_stream, shx_stream, dbf_stream = (
        __import__("io").BytesIO(),
        __import__("io").BytesIO(),
        __import__("io").BytesIO(),
    )
    writer = shapefile.Writer(shp=shp_stream, shx=shx_stream, dbf=dbf_stream)
    writer.field("BASIN_ID", "C", size=20)
    writer.poly([[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]])
    writer.record("B-001")
    writer.close()

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("test_basin.shp", shp_stream.getvalue())
        archive.writestr("test_basin.shx", shx_stream.getvalue())
        archive.writestr("test_basin.dbf", dbf_stream.getvalue())
        archive.writestr(
            "test_basin.prj",
            'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
            'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]',
        )
        archive.writestr("test_basin.cpg", "UTF-8")


def test_aoi_shapefile_is_inspected_in_memory_without_feature_values(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    archive_path = tmp_path / "aoi.zip"
    _write_test_shapefile_zip(archive_path)

    result = _inspect_aoi_zip(archive_path)
    assert result["feature_count"] == 1
    assert result["geometry_type"] == "POLYGON"
    assert result["fields"][0]["name"] == "BASIN_ID"
    assert result["extracted_to_disk"] is False
    assert result["feature_attributes_exported"] is False
    assert result["scientific_status"] == "PILOT_AOI_REQUIRES_SOURCE_AND_BASIN_VALIDATION"


def test_missing_aoi_and_ana_profile_remain_explicit_holds(tmp_path, monkeypatch):
    # Isolate Path.home() as well as repo_root: real user Downloads folders may
    # contain AOI archives and must not leak into this empty-repository fixture.
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    result = diagnose_local_hydromet_assets(repo_root=tmp_path)
    assert result["ana_station_catalog_profile"]["profile_exists"] is False
    assert all(item["exists"] is False for item in result["aoi_archives"])
    assert result["privacy"]["observation_values_exported"] is False


def test_csv_header_detection_does_not_need_observation_rows(tmp_path):
    from scripts.inspect_local_hydromet_assets import _inspect_tabular_header

    source = tmp_path / "caudal_station.csv"
    source.write_text(
        "fecha,station_code,caudal_m3_s\n2020-01-01,S-001,OBSERVATION_SECRET\n",
        encoding="utf-8",
    )
    result = _inspect_tabular_header(source)
    assert result["timeseries_header_candidate"] is True
    assert "OBSERVATION_SECRET" not in json.dumps(result)
