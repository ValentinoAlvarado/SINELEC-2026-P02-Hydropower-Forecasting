from __future__ import annotations

import json
import zipfile
from pathlib import Path

from scripts.inventory_local_hydromet_assets import inventory_roots


def test_inventory_reads_csv_header_without_exporting_rows(tmp_path):
    source = tmp_path / "station_senamhi.csv"
    source.write_text(
        "fecha,precipitacion_mm\n2020-01-01,SECRET_OBSERVATION_VALUE\n",
        encoding="utf-8",
    )
    report = inventory_roots([tmp_path], repo_root=tmp_path)
    asset = report["assets"][0]

    assert asset["source_class"] == "senamhi"
    assert asset["columns"] == ["fecha", "precipitacion_mm"]
    assert report["privacy"]["observation_rows_exported"] is False
    assert report["privacy"]["raw_file_contents_exported"] is False
    assert "SECRET_OBSERVATION_VALUE" not in json.dumps(report)


def test_inventory_identifies_manifest_and_missing_raw(tmp_path):
    manifest = tmp_path / "ana_station.json"
    manifest.write_text(json.dumps({
        "source_id": "ana_snirh",
        "institution": "ANA",
        "raw": {
            "relative_path": "data/raw/external/ana_snirh/original.csv",
            "bytes": 123,
            "sha256": "a" * 64,
        },
    }), encoding="utf-8")

    report = inventory_roots([tmp_path], repo_root=tmp_path)
    assert report["manifest_count"] == 1
    assert report["assets"][0]["json_type"] == "SOURCE_MANIFEST"
    assert report["assets"][0]["raw_file_exists"] is False
    assert report["manifests_with_missing_raw"][0]["source_id"] == "ana_snirh"


def test_inventory_lists_zip_members_without_extracting(tmp_path):
    archive_path = tmp_path / "restore_phase3.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("ANA/flow_history.csv", "date,flow\n2020-01-01,1.2\n")
        archive.writestr("PISCO/PISCOp_d.nc", b"not-a-real-netcdf")

    report = inventory_roots([tmp_path], repo_root=tmp_path)
    asset = next(item for item in report["assets"] if item["extension"] == ".zip")

    assert asset["source_class"] == "unclassified"
    assert asset["candidate_member_count"] == 2
    assert asset["inspection_status"] == "MEMBER_NAMES_ONLY_NOT_EXTRACTED"
    assert not (tmp_path / "ANA").exists()
    assert report["privacy"]["archives_extracted"] is False


def test_inventory_reports_canonical_missing_locations(tmp_path):
    report = inventory_roots([tmp_path], repo_root=tmp_path)
    locations = report["canonical_locations"]
    assert locations["piscop_manifest"]["exists"] is False
    assert locations["era5_land_manifest_directory"]["exists"] is False


def test_inventory_skips_virtual_environments_and_cache_dirs(tmp_path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "hidden.csv").write_text("x\n1\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "visible.csv").write_text("x\n1\n")

    report = inventory_roots([tmp_path], repo_root=tmp_path)
    assert [item["filename"] for item in report["assets"]] == ["visible.csv"]


def test_inventory_uses_distinct_source_classes_for_existing_power_sources():
    from scripts.inventory_local_hydromet_assets import source_class

    assert source_class("data/raw/coes/generation.csv") == "coes"
    assert source_class("restore_minem_capacity/minem_capacity.xlsx") == "minem"
    assert source_class("outputs/OSINERGMIN/plants.csv") == "osinergmin"
    assert source_class("data/raw/external/era5_land/temperature.nc") == "era5_land"


def test_default_roots_prioritize_data_restore_directories_and_archives(tmp_path):
    from scripts.inventory_local_hydromet_assets import default_inventory_roots

    (tmp_path / "data").mkdir()
    (tmp_path / "restore_phase3").mkdir()
    (tmp_path / "restore_minem_capacity").mkdir()
    (tmp_path / "integration-inspection").mkdir()
    (tmp_path / "source_bundle.zip").write_bytes(b"not-a-valid-zip")
    roots = default_inventory_roots(tmp_path)

    assert [path.name for path in roots] == [
        "data", "restore_phase3", "restore_minem_capacity",
        "integration-inspection", "source_bundle.zip",
    ]


def test_inventory_limit_is_global_and_reported(tmp_path):
    for index in range(4):
        (tmp_path / f"source_{index}.csv").write_text("date,value\n", encoding="utf-8")

    report = inventory_roots([tmp_path], repo_root=tmp_path, max_files=2)
    assert report["asset_count"] == 2
    assert report["asset_limit"] == 2
    assert report["asset_limit_reached"] is True
    assert any("ASSET_LIMIT_REACHED_2" in issue["issue"] for issue in report["issues"])


def test_inventory_does_not_inventory_its_own_previous_json_report(tmp_path):
    (tmp_path / "station_senamhi.csv").write_text("date,rain\n", encoding="utf-8")
    (tmp_path / "local_hydromet_inventory.json").write_text("{}", encoding="utf-8")

    report = inventory_roots([tmp_path], repo_root=tmp_path)
    assert [asset["filename"] for asset in report["assets"]] == ["station_senamhi.csv"]


def test_inventory_zip_member_counts_classify_member_names(tmp_path):
    from scripts.inventory_local_hydromet_assets import inventory_roots

    archive_path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("PISCO/PISCOp_daily.nc", b"not-a-real-netcdf")
        archive.writestr("ERA5/temperature.nc", b"not-a-real-netcdf")
        archive.writestr("ANA/flow.csv", "date,flow\n")

    report = inventory_roots([tmp_path], repo_root=tmp_path)
    asset = next(item for item in report["assets"] if item["extension"] == ".zip")
    assert asset["candidate_member_count"] == 3
    assert asset["candidate_member_counts_by_source"] == {
        "ana": 1,
        "era5_land": 1,
        "piscop": 1,
    }


def test_summary_reads_only_inventory_and_exposes_relevant_asset_metadata(tmp_path):
    from scripts.summarize_local_hydromet_inventory import summarize_inventory

    archive_path = tmp_path / "era5_bundle.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("ERA5/temp.nc", b"metadata-only-fixture")

    inventory_path = tmp_path / "inventory.json"
    inventory_path.write_text(json.dumps({
        "schema_version": "1.1.0",
        "asset_count": 3,
        "assets": [
            {"path": str(tmp_path / "PISCO_daily.nc"), "filename": "PISCO_daily.nc",
             "extension": ".nc", "source_class": "piscop", "dimensions": {"time": 10},
             "data_variables": {"precip": {"units": "mm"}}},
            {"path": str(tmp_path / "other.csv"), "filename": "other.csv",
             "extension": ".csv", "source_class": "unclassified"},
            {"path": str(archive_path), "filename": "era5_bundle.zip",
             "extension": ".zip", "source_class": "era5_land",
             "candidate_member_count": 1,
             "candidate_member_counts_by_source": {"era5_land": 1},
             "members": [{"name": "ERA5/temp.nc", "bytes": 12, "source_class": "era5_land"}]},
        ],
    }), encoding="utf-8")

    summary = summarize_inventory(inventory_path)
    assert summary["class_counts"]["piscop"] == 1
    assert summary["archive_count"] == 1
    assert summary["archive_member_counts_by_source"] == {"era5_land": 1}
    assert summary["privacy"]["raw_assets_opened"] is False
    assert any(item["filename"] == "PISCO_daily.nc" for item in summary["target_assets"])

def test_summary_reads_zip_directory_without_extracting_member_contents(tmp_path):
    from scripts.summarize_local_hydromet_inventory import summarize_inventory

    archive_path = tmp_path / "hydromet_sources.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("PISCO/PISCOp_daily.nc", b"DO_NOT_READ_THIS_PAYLOAD")
        archive.writestr("ERA5/temperature.nc", b"DO_NOT_READ_THIS_PAYLOAD")
        archive.writestr("ANA/caudal.csv", b"date,flow\\nDO_NOT_READ_THIS_PAYLOAD")

    inventory_path = tmp_path / "inventory.json"
    inventory_path.write_text(json.dumps({
        "assets": [{
            "path": str(archive_path),
            "filename": archive_path.name,
            "extension": ".zip",
            "bytes": archive_path.stat().st_size,
            "source_class": "unclassified",
            "status": "INSPECTION_ERROR",
        }]
    }), encoding="utf-8")

    summary = summarize_inventory(inventory_path)
    archive = summary["archives"][0]
    assert archive["candidate_member_count"] == 3
    assert archive["candidate_member_counts_by_source"] == {
        "ana": 1, "era5_land": 1, "piscop": 1,
    }
    assert summary["privacy"]["zip_member_contents_read"] is False
    assert summary["privacy"]["zip_payloads_extracted"] is False
