from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts.summarize_hydromet_acquisition import build_summary, resolve_manifest_path


def _write_file(path: Path, content: bytes) -> dict[str, object]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return {
        "path": str(path),
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def test_summary_does_not_mark_missing_hydromet_sources_as_acquired(tmp_path):
    summary = build_summary(tmp_path)

    assert summary["decision"] == "NO_PUBLIC_SOURCE_ACQUISITION_VALIDATED"
    assert summary["source_results"]["piscop_v3"]["status"] == "NOT_ACQUIRED"
    assert summary["source_results"]["pisco_arnovic_v1_1"]["status"] == "NOT_ACQUIRED"
    assert summary["source_results"]["senamhi_station_observations"]["status"] == (
        "APPROVED_API_ACCOUNT_AND_API_KEY_REQUIRED"
    )
    assert summary["source_results"]["era5_land"]["status"] == (
        "CDS_TOKEN_TERMS_AND_AOI_REQUIRED"
    )
    assert summary["model_training_authorized"] is False



def test_summary_reports_senamhi_wfs_catalogue_as_inventory_not_observations(tmp_path):
    raw_path = tmp_path / "data/raw/senamhi/station_catalogue_wfs/run/capabilities.xml"
    raw_record = _write_file(raw_path, b"<WFS_Capabilities/>")
    csv_record = _write_file(
        tmp_path / "data/interim/senamhi/stations.csv",
        b"station_code_candidate,station_name_candidate\\n1,Station\\n",
    )
    manifest_path = tmp_path / "data/manifests/senamhi/senamhi_station_catalogue_wfs.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps({
            "raw_files": [raw_record],
            "normalized_csv": csv_record,
            "candidate_layer_count": 1,
            "feature_count_downloaded": 1,
            "layers": [{"type_name": "stations"}],
        }),
        encoding="utf-8",
    )

    summary = build_summary(tmp_path)

    result = summary["source_results"]["senamhi_station_catalogue"]
    assert result["status"] == "ACQUIRED_CANDIDATE_STATION_GEOMETRY"
    assert result["historical_station_observations_acquired"] is False
    assert result["panel_eligible"] is False

def test_summary_accepts_only_pisco_raw_with_matching_manifest_sha256(tmp_path):
    raw_path = tmp_path / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc"
    raw_record = _write_file(raw_path, b"netcdf-test-content")
    manifest_path = tmp_path / "data/manifests/pisco/piscop_v3_daily.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps({
            "dataset_id": "senamhi_piscop_v3_daily_precipitation",
            "raw": {
                "filename": raw_path.name,
                "bytes": raw_record["bytes"],
                "sha256": raw_record["sha256"],
            },
            "coverage": {"received_start": "1981-01-01", "received_end": "2025-12-31"},
            "license": {"status": "VERIFIED_ALLOWLISTED_FROM_FIGSHARE_RECORD"},
            "temporal_availability": {
                "availability_status": "HISTORICAL_PRODUCT_VINTAGE_NOT_VERIFIED"
            },
        }),
        encoding="utf-8",
    )

    summary = build_summary(tmp_path)

    result = summary["source_results"]["piscop_v3"]
    assert result["status"] == "ACQUIRED_BRONZE"
    assert result["raw_validation"] == "PASS"
    assert result["coverage"]["received_start"] == "1981-01-01"
    assert summary["model_training_authorized"] is False


def test_summary_detects_pisco_raw_hash_mismatch(tmp_path):
    raw_path = tmp_path / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc"
    raw_record = _write_file(raw_path, b"expected-content")
    manifest_path = tmp_path / "data/manifests/pisco/piscop_v3_daily.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps({
            "dataset_id": "senamhi_piscop_v3_daily_precipitation",
            "raw": {
                "filename": raw_path.name,
                "bytes": raw_record["bytes"],
                "sha256": "0" * 64,
            },
        }),
        encoding="utf-8",
    )

    summary = build_summary(tmp_path)

    assert summary["source_results"]["piscop_v3"]["status"] == "INVALID_OR_INCOMPLETE"
    assert summary["source_results"]["piscop_v3"]["raw_validation"] == "SHA256_MISMATCH_OR_MISSING"


def test_summary_validates_all_pisco_arnovic_components(tmp_path):
    raw_dir = tmp_path / "data/raw/pisco_arnovic_v1_1"
    component_specs = {
        "PISCO_ARNOVIC_v1.1_header_info.txt": b"header",
        "PISCO_ARNOVIC_v1.1.nc": b"netcdf",
        "riv_pisco_arnovic_v1.1.gpkg": b"river",
        "cat_pisco_arnovic_v1.1.gpkg": b"catchment",
    }
    components = {}
    for name, value in component_specs.items():
        components[name] = _write_file(raw_dir / name, value)

    manifest_dir = tmp_path / "data/manifests/pisco_arnovic"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / "pisco_arnovic_daily.json").write_text(
        json.dumps({
            "dataset_id": "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow",
            "components": components,
            "validation": {
                "PISCO_ARNOVIC_v1.1.nc": {
                    "variables": {
                        "flow": {
                            "finite_value_count": 100,
                            "missing_or_nonfinite_value_count": 0,
                            "negative_value_count": 2,
                            "negative_value_fraction_of_finite": 0.02,
                            "minimum_simulated_flow_m3_s": -1.0,
                            "maximum_simulated_flow_m3_s": 20.0,
                            "quality_status": "NEGATIVE_VALUES_REVIEW_REQUIRED",
                        }
                    }
                }
            },
            "data_quality": {
                "status": "NEGATIVE_VALUES_REVIEW_REQUIRED",
                "negative_value_count": 2,
                "negative_value_fraction_of_finite": 0.02,
            },
            "hydrology_product_class": "HYDROLOGICAL_MODEL_SIMULATION",
            "variable": "simulated_daily_discharge",
            "unit": "m3/s",
            "temporal_coverage_declared": "1981-01-01/2020-12-31",
            "available_at_status": "V1_1_RELEASE_VINTAGE_NOT_ESTABLISHED",
            "basin_crosswalk_status": "COMID_TO_COES_PLANT_OR_CENTRAL_NOT_VALIDATED",
            "panel_eligible": False,
        }),
        encoding="utf-8",
    )

    summary = build_summary(tmp_path)

    result = summary["source_results"]["pisco_arnovic_v1_1"]
    assert result["status"] == "ACQUIRED_BRONZE"
    assert len(result["components"]) == 4
    assert result["panel_eligible"] is False
    assert result["data_quality_status"] == "NEGATIVE_VALUES_REVIEW_REQUIRED"
    assert result["data_quality"]["negative_value_count"] == 2
    assert result["data_quality"]["negative_value_fraction_of_finite"] == 0.02


def test_summary_keeps_ana_polygons_distinct_from_observations(tmp_path):
    manifest_dir = tmp_path / "data/manifests/ana"
    raw_path = tmp_path / "data/raw/ana/hydrographic_units/ana_unidades_hidrograficas_pfafstetter.zip"
    raw_record = _write_file(raw_path, b"shape-zip")
    geojson_record = _write_file(tmp_path / "data/interim/ana/hydrographic_units/candidate.geojson", b"geojson")
    csv_record = _write_file(tmp_path / "data/interim/ana/hydrographic_units/candidate.csv", b"csv")
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / "ana_hydrographic_units_manifest.json").write_text(
        json.dumps({
            "raw": raw_record,
            "outputs": {"geojson": geojson_record, "catalog_csv": csv_record},
            "feature_count": 10,
            "unique_hydrographic_unit_codes": 8,
            "crosswalk_status": "NOT_LINKED_TO_COES_CENTRALS_OR_UNITS",
        }),
        encoding="utf-8",
    )

    summary = build_summary(tmp_path)

    assert summary["source_results"]["ana_hydrographic_units"]["status"] == (
        "ACQUIRED_CANDIDATE_AOI_GEOMETRY"
    )
    assert summary["source_results"]["ana_historical_observations"]["raw_files_present"] is False



def test_manifest_absolute_path_is_rebased_to_restored_data_directory(tmp_path: Path) -> None:
    restored_root = tmp_path / "restored-repository"
    relative = Path("data/raw/ana/hydrographic_units_idep/20261212T061026.769317Z/layer_8_page_0001.geojson")
    restored_file = restored_root / relative
    restored_file.parent.mkdir(parents=True)
    restored_file.write_bytes(b"restored source bytes")

    previous_runner_path = (
        "/home/runner/work/SINELEC-2026-P02-Hydropower-Forecasting/"
        "SINELEC-2026-P02-Hydropower-Forecasting/"
        + relative.as_posix()
    )

    resolved = resolve_manifest_path(previous_runner_path, restored_root)

    assert resolved == restored_file
    assert resolved.read_bytes() == b"restored source bytes"


def test_manifest_windows_absolute_path_is_rebased_to_restored_data_directory(tmp_path: Path) -> None:
    restored_root = tmp_path / "restored-repository"
    relative = Path("data/raw/senamhi/station_catalogue_wfs/20261210T122740.199909Z/page_0001.geojson")
    restored_file = restored_root / relative
    restored_file.parent.mkdir(parents=True)
    restored_file.write_bytes(b"restored SENAMHI page")

    previous_windows_path = (
        r"C:\Users\runneradmin\work\SINELEC-2026-P02-Hydropower-Forecasting\"
        r"SINELEC-2026-P02-Hydropower-Forecasting\"
        + relative.as_posix().replace("/", "\\")
    )

    resolved = resolve_manifest_path(previous_windows_path, restored_root)

    assert resolved == restored_file
    assert resolved.read_bytes() == b"restored SENAMHI page"



def test_summary_validates_era5_land_monthly_bronze_and_keeps_vintage_unverified(tmp_path: Path) -> None:
    raw_path = tmp_path / "data/raw/era5_land/era5_land_201801_basin4996.nc"
    raw_record = _write_file(raw_path, b"ERA5-Land monthly NetCDF test bytes")
    manifest_dir = tmp_path / "data/manifests/era5_land"
    manifest_dir.mkdir(parents=True)
    (manifest_dir / "era5_land_201801.json").write_text(json.dumps({
        "dataset_id": "era5_land_reanalysis",
        "source_id": "era5_land_201801_basin4996",
        "raw": {
            "filename": raw_path.name,
            "relative_path": "data/raw/era5_land/" + raw_path.name,
            "bytes": raw_record["bytes"],
            "sha256": raw_record["sha256"],
        },
        "aoi_provenance": {
            "source": "ANA_IDEP_PFAFSTETTER_LAYER8",
            "approval_status": "CANDIDATE_NOT_APPROVED",
            "plant_crosswalk_status": "NOT_VALIDATED",
        },
        "temporal_availability": {
            "available_at": None,
            "availability_status": "HISTORICAL_REANALYSIS_VINTAGE_NOT_VERIFIED",
        },
    }), encoding="utf-8")

    summary = build_summary(tmp_path)

    result = summary["source_results"]["era5_land"]
    assert result["status"] == "ACQUIRED_BRONZE"
    assert result["raw_files_present"] is True
    assert result["aoi_provenance"][0]["approval_status"] == "CANDIDATE_NOT_APPROVED"
    assert result["panel_eligible"] is False
