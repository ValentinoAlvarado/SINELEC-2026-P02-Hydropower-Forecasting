import json
from pathlib import Path

from pathlib import Path

import pandas as pd
import pytest

from hydropower_forecasting.sources.senamhi import SENAMHIExportAdapter
from scripts.normalize_institutional_export import normalize_export


def _manifest(tmp_path: Path, body: str) -> Path:
    source = tmp_path / "source.csv"
    source.write_text(body, encoding="utf-8")
    metadata = {
        "station_id": "S-1",
        "basin_id": "B-1",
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
        "period_evidence": "Fixture rows, not observations.",
        "available_at_field": "released_at",
    }
    result = SENAMHIExportAdapter().import_export(source, tmp_path, metadata)
    manifest = tmp_path / result["manifest_path"]
    return manifest


def test_normalizer_preserves_available_at_and_source_hash(tmp_path):
    manifest = _manifest(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1.5\n"
        "2020-01-02,2020-01-03T06:00:00-05:00,2.0\n",
    )
    report = normalize_export(
        manifest,
        observed_at_column="date",
        available_at_column="released_at",
        value_column="rain",
        output_root=tmp_path / "silver",
        repo_root=tmp_path,
    )
    output_path = Path(report["output"])
    if not output_path.is_absolute():
        output_path = tmp_path / output_path
    output = pd.read_csv(output_path)
    assert report["normalization_status"] == "NORMALIZED"
    assert report["unit_conversions_applied"] is False
    assert output.loc[0, "available_at"] == "2020-01-02T11:00:00+00:00"
    assert output.loc[0, "source_sha256"] == report["raw_sha256"]


def test_trace_is_not_converted_to_zero(tmp_path):
    manifest = _manifest(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,T\n",
    )
    report = normalize_export(
        manifest,
        observed_at_column="date",
        available_at_column="released_at",
        value_column="rain",
        trace_code="T",
        output_root=tmp_path / "silver",
        repo_root=tmp_path,
    )
    output_path = Path(report["output"])
    if not output_path.is_absolute():
        output_path = tmp_path / output_path
    output = pd.read_csv(output_path)
    assert pd.isna(output.loc[0, "value"])
    assert output.loc[0, "quality_flag"] == "TRACE_NOT_ZERO"
    assert report["trace_values_not_converted_to_zero"] == 1


def test_normalizer_rejects_duplicates_and_missing_availability(tmp_path):
    duplicate_manifest = _manifest(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1\n"
        "2020-01-01,2020-01-02T06:00:00-05:00,2\n",
    )
    with pytest.raises(ValueError, match="Duplicate observation"):
        normalize_export(
            duplicate_manifest, observed_at_column="date", available_at_column="released_at",
            value_column="rain", output_root=tmp_path / "silver1",
            repo_root=tmp_path,
        )
    missing_manifest = _manifest(
        tmp_path,
        "date,rain\n2020-01-01,1\n",
    )
    with pytest.raises(ValueError, match="Source columns not found"):
        normalize_export(
            missing_manifest, observed_at_column="date", available_at_column="released_at",
            value_column="rain", output_root=tmp_path / "silver2",
            repo_root=tmp_path,
        )



def test_normalizer_builds_observations_without_inventing_availability(tmp_path):
    manifest = _manifest(
        tmp_path,
        "date,rain\n2020-01-01,1.5\n2020-01-02,2.0\n",
    )
    report = normalize_export(
        manifest,
        observed_at_column="date",
        available_at_column=None,
        value_column="rain",
        output_root=tmp_path / "silver",
        repo_root=tmp_path,
    )
    output_path = Path(report["output"])
    if not output_path.is_absolute():
        output_path = tmp_path / output_path
    output = pd.read_csv(output_path)
    assert report["normalization_status"] == "NORMALIZED"
    assert report["availability_status"] == "NOT_ESTABLISHED"
    assert report["quality_status"] == "HOLD_AVAILABILITY_NOT_ESTABLISHED"
    assert output["available_at"].isna().all()
    assert report["training_authorized"] is False


def test_normalizer_reuses_matching_silver_cache_and_emits_product_ids(tmp_path):
    manifest = _manifest(
        tmp_path,
        "date,released_at,rain\n2020-01-01,2020-01-02T06:00:00-05:00,1.5\n"
        "2020-01-02,2020-01-03T06:00:00-05:00,2.0\n",
    )
    kwargs = {
        "observed_at_column": "date",
        "available_at_column": "released_at",
        "value_column": "rain",
        "output_root": tmp_path / "silver",
        "repo_root": tmp_path,
    }
    first = normalize_export(manifest, **kwargs)
    second = normalize_export(manifest, **kwargs)
    output_path = Path(first["output"])
    if not output_path.is_absolute():
        output_path = tmp_path / output_path
    output = pd.read_csv(output_path)

    assert first["execution_status"] == "BUILT"
    assert second["execution_status"] == "REUSED_VALID_CACHE"
    assert first["output"] == second["output"]
    assert output["dataset_id"].eq("senamhi_station_observations").all()
    assert output["source_record_id"].notna().all()
    assert output["source_record_id"].is_unique


def test_normalizer_rejects_availability_before_observation(tmp_path):
    manifest = _manifest(
        tmp_path,
        "date,released_at,rain\n2020-01-02,2020-01-01T06:00:00-05:00,1.5\n",
    )
    with pytest.raises(ValueError, match="available_at precedes observed_at"):
        normalize_export(
            manifest,
            observed_at_column="date",
            available_at_column="released_at",
            value_column="rain",
            output_root=tmp_path / "silver",
            repo_root=tmp_path,
        )
