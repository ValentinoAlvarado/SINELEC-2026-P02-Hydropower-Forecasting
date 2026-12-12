from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.coes_interval_workflow import (
    _bronze_cache_valid,
    _outputs_valid,
    _silver_cache_valid,
    run_coes_interval_workflow,
)


def write_output(directory: Path, name: str, content: str = "data\n") -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return {
        "path": name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_output_manifest_validation_checks_basename_size_and_sha(tmp_path: Path):
    record = write_output(tmp_path, "artifact.csv", "value\n1\n")
    manifest = {"outputs": [record]}

    assert _outputs_valid(tmp_path, manifest)
    assert not _outputs_valid(tmp_path, {"outputs": [{**record, "path": "../artifact.csv"}]})
    assert not _outputs_valid(tmp_path, {"outputs": [{**record, "sha256": "bad"}]})
    assert not _outputs_valid(tmp_path, {"outputs": []})


def test_bronze_and_silver_cache_requires_matching_raw_hashes_and_parameters(tmp_path: Path):
    raw = {"2018.csv": "abc"}
    bronze_dir = tmp_path / "bronze"
    silver_dir = tmp_path / "silver"
    bronze_output = write_output(bronze_dir, "catalog.csv")
    silver_output = write_output(silver_dir, "panel.csv.gz")
    bronze_manifest = bronze_dir / "bronze_manifest.json"
    silver_manifest = silver_dir / "silver_manifest.json"

    bronze_manifest.write_text(json.dumps({
        "files": [{"source_file": "2018.csv", "sha256": "abc"}],
        "expected_interval_minutes": 15,
        "expected_intervals_per_day": 96,
        "outputs": [bronze_output],
    }), encoding="utf-8")
    silver_manifest.write_text(json.dumps({
        "input_files": [{"file": "2018.csv", "sha256": "abc"}],
        "zero_run_review_threshold_intervals": 4,
        "daily_zero_ratio_review_threshold": 0.25,
        "daily_date_assignment": "date(timestamp - 15 minutes)",
        "outputs": [silver_output],
    }), encoding="utf-8")

    assert _bronze_cache_valid(
        bronze_manifest, bronze_dir, raw,
        {"expected_interval_minutes": 15, "expected_intervals_per_day": 96},
    )
    assert _silver_cache_valid(
        silver_manifest, silver_dir, raw,
        {
            "diagnostic_shift_minutes": 15,
            "zero_run_review_intervals": 4,
            "daily_zero_ratio_review_threshold": 0.25,
        },
    )
    assert not _bronze_cache_valid(
        bronze_manifest, bronze_dir, {"2018.csv": "changed"},
        {"expected_interval_minutes": 15, "expected_intervals_per_day": 96},
    )


def test_workflow_returns_hold_when_any_raw_partition_is_missing(tmp_path: Path):
    (tmp_path / "configs").mkdir()
    bronze_config = {
        "inputs": ["data/raw/2018.csv"],
        "output_dir": "data/interim/bronze",
        "expected_interval_minutes": 15,
        "expected_intervals_per_day": 96,
    }
    silver_config = {
        "inputs": ["data/raw/2018.csv"],
        "output_dir": "data/processed/silver",
        "interval_minutes": 15,
        "diagnostic_shift_minutes": 15,
        "zero_run_review_intervals": 4,
        "daily_zero_ratio_review_threshold": 0.25,
    }
    (tmp_path / "configs/bronze.yaml").write_text(
        yaml.safe_dump(bronze_config), encoding="utf-8"
    )
    (tmp_path / "configs/silver.yaml").write_text(
        yaml.safe_dump(silver_config), encoding="utf-8"
    )

    result = run_coes_interval_workflow(
        tmp_path,
        bronze_config_path="configs/bronze.yaml",
        silver_config_path="configs/silver.yaml",
    )

    assert result["status"] == "HOLD"
    assert result["raw_ready"] is False
    assert result["missing_partitions"] == ["2018.csv"]
    assert result["bronze"]["status"] == "SKIPPED_MISSING_RAW"
    assert result["silver"]["status"] == "SKIPPED_MISSING_RAW"
    assert result["gold_authorized"] is False
    assert result["training_authorized"] is False
    assert (tmp_path / "outputs/coes_interval_workflow/run_manifest.json").is_file()
