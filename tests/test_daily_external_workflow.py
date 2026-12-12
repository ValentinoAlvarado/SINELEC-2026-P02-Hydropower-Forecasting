import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.daily_external_workflow import (
    _candidate_cache_valid,
    _era5_bounds_from_aoi,
    fingerprint,
    run_daily_external_workflow,
    sha256_file,
)


def test_candidate_cache_requires_matching_inputs_and_output_sha(tmp_path: Path):
    output = tmp_path / "candidate.csv"
    output.write_text("item,value\nA,1\n", encoding="utf-8")
    manifest = output.with_suffix(output.suffix + ".manifest.json")
    inputs = [{"kind": "target", "path": str(tmp_path / "target.csv"), "bytes": 1, "sha256": "x"}]
    manifest.write_text(json.dumps({
        "status": "CANDIDATE_PANEL_NOT_GOLD",
        "input_files": inputs,
        "output_bytes": output.stat().st_size,
        "output_sha256": sha256_file(output),
        "gold_authorized": False,
        "training_authorized": False,
    }), encoding="utf-8")

    assert _candidate_cache_valid(manifest, output, inputs)
    assert not _candidate_cache_valid(manifest, output, inputs + [{"kind": "new"}])

    output.write_text("item,value\nA,2\n", encoding="utf-8")
    assert not _candidate_cache_valid(manifest, output, inputs)


def test_era5_aoi_bounds_are_derived_from_geojson_polygon(tmp_path: Path):
    aoi = tmp_path / "basin.geojson"
    aoi.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"basin_id": "B1"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-72.0, -13.0], [-71.0, -13.0],
                    [-71.0, -12.0], [-72.0, -12.0],
                    [-72.0, -13.0],
                ]],
            },
        }],
    }), encoding="utf-8")

    assert _era5_bounds_from_aoi(aoi) == (-12.0, -72.0, -13.0, -71.0)


def test_daily_external_workflow_stays_hold_without_authorized_base_gold(tmp_path: Path):
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    status_dir = tmp_path / "outputs" / "coes_gold_daily"
    status_dir.mkdir(parents=True)
    (status_dir / "build_status.json").write_text(json.dumps({
        "status": "HOLD",
        "training_authorized": False,
    }), encoding="utf-8")
    config = {
        "target": {
            "gold_csv": "data/processed/gold.csv",
            "status_json": "outputs/coes_gold_daily/build_status.json",
            "timezone": "America/Lima",
            "horizons_days": [1, 3, 7, 14],
        },
        "daily_external": {
            "registry": "configs/daily_external_sources.yaml",
            "target_entity_column": "canonical_unit_id",
            "target_date_column": "target_date",
            "target_value_column": "generation_energy_mwh",
            "static_files": [],
            "observation_files": [],
            "forecast_files": [],
        },
        "paths": {
            "origin_targets": "data/interim/multisource/origin.csv",
            "candidate_panel": "data/interim/multisource/candidate.csv",
            "gold_feature_panel": "data/processed/gold_features.csv",
            "gold_feature_status": "outputs/gold_features.json",
            "workflow_report": "outputs/daily_external_panel_workflow/report.json",
        },
        "optional_stages": {},
    }
    config_path = config_dir / "workflow.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    result = run_daily_external_workflow(tmp_path, config_path)

    assert result["status"] == "HOLD"
    assert result["forecast_origin_targets"]["status"] == "SKIPPED_BASE_GOLD_NOT_READY"
    assert result["daily_external_candidate"]["status"] == "SKIPPED_BASE_GOLD_NOT_READY"
    assert result["gold_feature_panel"]["status"] == "SKIPPED_BASE_GOLD_NOT_READY"
    assert result["training_authorized"] is False
    assert result["raw_inputs_modified"] is False
    assert (tmp_path / "outputs/daily_external_panel_workflow/report.json").is_file()
    assert not (tmp_path / "data/interim/multisource/origin.csv").exists()


def test_fingerprint_records_hash_and_size(tmp_path: Path):
    source = tmp_path / "source.csv"
    source.write_text("x\n1\n", encoding="utf-8")
    record = fingerprint("observation", source)

    assert record["kind"] == "observation"
    assert record["bytes"] == source.stat().st_size
    assert record["sha256"] == sha256_file(source)
