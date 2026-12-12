from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

from scripts import run_p02_local_data_pipeline as pipeline


def _write_config(tmp_path: Path, source_dir: Path, manifest: Path) -> Path:
    config_path = tmp_path / "configs/coes_hydrology_manual_exports.yaml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump({
            "source_dir": str(source_dir),
            "conversion_manifest": str(manifest),
            "inventory_dir": "data/interim/coes/hydrology_raw_inventory",
            "daily_output_dir": "data/interim/coes/hydrology_daily",
            "workflow_report": "outputs/coes_hydrology_ingestion/workflow_report.json",
        }),
        encoding="utf-8",
    )
    return config_path


def test_coes_readiness_requires_exact_five_workbooks_before_first_conversion(
    tmp_path: Path, monkeypatch
):
    source_dir = tmp_path / "Downloads/New folder"
    source_dir.mkdir(parents=True)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    config = _write_config(
        tmp_path,
        source_dir,
        tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json",
    )
    monkeypatch.setattr(pipeline, "COES_HYDRO_CONFIG", config)

    (source_dir / "2018-2021_Caudal.xlsx").write_bytes(b"original-1")
    (source_dir / "2022-2026_Caudal.xlsx").write_bytes(b"original-2")
    partial = pipeline._coes_hydrology_readiness()
    assert partial["status"] == "SOURCE_WORKBOOKS_PARTIAL_OR_MISSING"
    assert partial["ready"] is False
    assert partial["missing_workbooks"] == [
        "2018-2020_Volumen",
        "2021-2023_Volumen",
        "2024-2026_Volumen",
    ]

    for stem in partial["missing_workbooks"]:
        (source_dir / f"{stem}.xlsx").write_bytes(f"original-{stem}".encode())
    complete = pipeline._coes_hydrology_readiness()
    assert complete["status"] == "ALL_FIVE_SOURCE_WORKBOOKS_PRESENT"
    assert complete["ready"] is True
    assert complete["source_workbook_count"] == 5


def test_existing_coes_conversion_manifest_is_sufficient_for_reuse(
    tmp_path: Path, monkeypatch
):
    source_dir = tmp_path / "Downloads/New folder"
    manifest = tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({
            "files": [
                {"source_filename": f"{stem}.xlsx"}
                for stem in pipeline.COES_HYDRO_EXPECTED_STEMS
            ]
        }),
        encoding="utf-8",
    )
    config = _write_config(tmp_path, source_dir, manifest)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "COES_HYDRO_CONFIG", config)

    result = pipeline._coes_hydrology_readiness()
    assert result["status"] == "REUSE_EXISTING_CONVERSION_MANIFEST"
    assert result["ready"] is True
    assert result["conversion_manifest_exists"] is True


def test_latest_historical_sicoes_profile_is_preferred_without_overwriting_snapshot(
    tmp_path: Path, monkeypatch
):
    root = tmp_path
    snapshot = root / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"
    historical_dir = root / "data/interim/coes/sicoes_historical"
    historical_dir.mkdir(parents=True)
    historical = historical_dir / "sicoes_meter_intervals_20180101_20261130_a1b2c3d4_p500_daily_profiles.csv"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text("snapshot", encoding="utf-8")
    historical.write_text("historical", encoding="utf-8")
    monkeypatch.setattr(pipeline, "ROOT", root)
    monkeypatch.setattr(pipeline, "PROFILE", snapshot)
    assert pipeline._current_sicoes_profile() == historical
    assert snapshot.read_text(encoding="utf-8") == "snapshot"


def test_coes_readiness_falls_back_to_preserved_raw_workbooks(tmp_path: Path, monkeypatch):
    configured_dir = tmp_path / "Downloads/COES"
    configured_dir.mkdir(parents=True)
    preserved_dir = tmp_path / "data/raw/coes/hydrology/xlsx"
    preserved_dir.mkdir(parents=True)
    for stem in pipeline.COES_HYDRO_EXPECTED_STEMS:
        (preserved_dir / f"{stem}.xlsx").write_bytes(stem.encode("utf-8"))
    manifest = tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    config = _write_config(tmp_path, configured_dir, manifest)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "COES_HYDRO_CONFIG", config)

    result = pipeline._coes_hydrology_readiness()
    assert result["status"] == "ALL_FIVE_SOURCE_WORKBOOKS_PRESENT"
    assert result["ready"] is True
    assert Path(result["source_dir"]) == preserved_dir
    assert result["source_workbook_count"] == 5


def test_coes_readiness_holds_conflicting_complete_source_folders(tmp_path: Path, monkeypatch):
    configured_dir = tmp_path / "Downloads/COES"
    preserved_dir = tmp_path / "data/raw/coes/hydrology/xlsx"
    configured_dir.mkdir(parents=True)
    preserved_dir.mkdir(parents=True)
    for stem in pipeline.COES_HYDRO_EXPECTED_STEMS:
        (configured_dir / f"{stem}.xlsx").write_bytes(f"download-{stem}".encode())
        (preserved_dir / f"{stem}.xlsx").write_bytes(f"preserved-{stem}".encode())
    manifest = tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    config = _write_config(tmp_path, configured_dir, manifest)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "COES_HYDRO_CONFIG", config)

    result = pipeline._coes_hydrology_readiness()
    assert result["status"] == "AMBIGUOUS_CONFLICTING_SOURCE_DIRECTORIES"
    assert result["ready"] is False
    assert result["conflicting_workbooks"] == list(pipeline.COES_HYDRO_EXPECTED_STEMS)


def test_missing_data_assessment_returns_every_crosswalk_counter_used_by_report(
    tmp_path: Path, monkeypatch
):
    register = tmp_path / "required_external_data_register.csv"
    register.write_text(
        "requirement_id,priority,variable_family,required_dataset,source_owner,"
        "expected_grain,expected_unit,temporal_resolution,required_period,"
        "minimum_native_fields,current_evidence,status_when_missing,access_dependency,hard_rule\n"
        "REQ-001,P0,target,dataset,COES,plant-day,MWh/day,1D,2018-01-01,"
        "plant_id;unit_id,evidence,,ACCESS,do not infer\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "REGISTER", register)
    monkeypatch.setattr(pipeline, "OUTPUT", tmp_path / "outputs/p02_local_data_pipeline")
    monkeypatch.setattr(
        pipeline,
        "PROFILE",
        tmp_path / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv",
    )
    monkeypatch.setattr(pipeline, "_latest", lambda pattern, directory: None)
    monkeypatch.delenv("COES_COOKIE", raising=False)
    monkeypatch.delenv("COES_COMPANIES", raising=False)
    monkeypatch.delenv("CDSAPI_URL", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)

    result = pipeline.assess_missing_data()
    assert result["validated_crosswalk_rows"] == 0
    assert result["validated_coes_point_identity_links"] == 0
    assert result["validated_station_to_basin_links"] == 0
    assert result["validated_basin_to_plant_links"] == 0
    assert result["coes_caudal_candidate_rows"] == 0
    assert result["coes_volumen_candidate_rows"] == 0
    assert result["era5_land_manifest_count"] == 0
    assert result["era5_land_raw_files_present"] == 0



def test_coes_readiness_marks_stale_manifest_rebuildable_from_local_originals(
    tmp_path: Path, monkeypatch
):
    source_dir = tmp_path / "Downloads/New folder"
    source_dir.mkdir(parents=True)
    for stem in pipeline.COES_HYDRO_EXPECTED_STEMS:
        (source_dir / f"{stem}.xlsx").write_bytes(f"source-{stem}".encode("utf-8"))

    manifest = tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "files": [
            {"source_filename": f"{stem}.xlsx"}
            for stem in (
                "2018-2021_Caudal",
                "2022-2026_Caudal",
                "2019-2020_Volumen",
                "2021-2023_Volumen",
                "2024-2026_Volumen",
            )
        ]
    }), encoding="utf-8")

    config = _write_config(tmp_path, source_dir, manifest)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "COES_HYDRO_CONFIG", config)

    result = pipeline._coes_hydrology_readiness()

    assert result["ready"] is True
    assert result["status"] == "SOURCE_WORKBOOKS_PRESENT_MANIFEST_REBUILD_REQUIRED"
    assert result["source_workbook_count"] == 5
    assert result["missing_workbooks"] == []
    assert result["conversion_manifest_exists"] is True
    assert manifest.is_file()


def test_missing_data_assessment_rejects_extra_csv_columns_with_line_number(
    tmp_path: Path, monkeypatch
):
    register = tmp_path / "required_external_data_register.csv"
    register.write_text(
        "requirement_id,priority,variable_family,required_dataset,source_owner,"
        "expected_grain,expected_unit,temporal_resolution,required_period,"
        "minimum_native_fields,current_evidence,status_when_missing,access_dependency,hard_rule\n"
        "REQ-001,P0,target,dataset,COES,plant-day,MWh/day,1D,2018-01-01,"
        "plant_id;unit_id,evidence,,ACCESS,do not guess,EXTRA\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "REGISTER", register)
    monkeypatch.setattr(pipeline, "OUTPUT", tmp_path / "outputs/p02_local_data_pipeline")
    monkeypatch.setattr(pipeline, "PROFILE", tmp_path / "missing.csv")
    monkeypatch.setattr(pipeline, "_latest", lambda pattern, directory: None)
    monkeypatch.delenv("COES_COOKIE", raising=False)
    monkeypatch.delenv("COES_COMPANIES", raising=False)
    monkeypatch.delenv("CDSAPI_URL", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)

    import pytest

    with pytest.raises(ValueError, match="line 2"):
        pipeline.assess_missing_data()


def test_run_stage_streams_subprocess_output_and_persists_complete_log(
    tmp_path: Path, monkeypatch, capsys
):
    output_dir = tmp_path / "outputs/p02_local_data_pipeline"
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "OUTPUT", output_dir)

    stage = pipeline.run_stage(
        "streaming_probe",
        [
            sys.executable,
            "-c",
            "print('progress-one', flush=True); print('progress-two', flush=True)",
        ],
        timeout_seconds=10,
    )

    captured = capsys.readouterr()
    log_path = output_dir / "logs/streaming_probe.log"
    assert stage["status"] == "SUCCESS"
    assert stage["return_code"] == 0
    assert "[streaming_probe] progress-one" in captured.out
    assert "[streaming_probe] progress-two" in captured.out
    assert "progress-one" in log_path.read_text(encoding="utf-8")
    assert "progress-two" in log_path.read_text(encoding="utf-8")


def test_run_stage_preserves_timeout_and_streams_partial_output(
    tmp_path: Path, monkeypatch, capsys
):
    output_dir = tmp_path / "outputs/p02_local_data_pipeline"
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "OUTPUT", output_dir)

    stage = pipeline.run_stage(
        "timeout_probe",
        [
            sys.executable,
            "-c",
            "import time; print('started-before-timeout', flush=True); time.sleep(3)",
        ],
        timeout_seconds=0.3,
    )

    captured = capsys.readouterr()
    log_path = output_dir / "logs/timeout_probe.log"
    assert stage["status"] == "TIMEOUT"
    assert stage["return_code"] == 124
    assert "[timeout_probe] started-before-timeout" in captured.out
    assert "started-before-timeout" in log_path.read_text(encoding="utf-8")
