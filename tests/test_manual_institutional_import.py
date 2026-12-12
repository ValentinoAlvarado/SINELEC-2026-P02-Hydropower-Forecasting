import hashlib
import json

import pytest

from hydropower_forecasting.sources.ana import ANAExportAdapter
from hydropower_forecasting.sources.local_import import LocalImportError
from hydropower_forecasting.sources.senamhi import SENAMHIExportAdapter


def metadata(**overrides):
    result = {
        "station_id": "ST-001",
        "basin_id": "BASIN-01",
        "variable": "river_level",
        "declared_unit": "m",
        "declared_frequency": "daily",
        "requested_start": "2020-01-01",
        "requested_end": "2020-01-31",
        "received_start": "2020-01-02",
        "received_end": "2020-01-30",
        "requested_at_utc": "2020-02-01T11:00:00-05:00",
        "retrieved_at_utc": "2020-02-01T11:05:00-05:00",
        "source_url": "https://example.invalid/export",
        "access_method": "manual_export",
        "license_status": "LICENSE_NOT_SPECIFIED",
        "source_timezone": "America/Lima",
        "period_evidence": "Dates inspected in source export.",
        "available_at_field": "available_at",
    }
    result.update(overrides)
    return result


def test_ana_adapter_preserves_bytes_and_records_provenance(tmp_path):
    source = tmp_path / "ana.csv"
    source.write_bytes(b"date,available_at,level\n2020-01-02,2020-01-03,2.1\n")
    manifest = ANAExportAdapter().import_export(source, tmp_path, metadata())
    raw_path = tmp_path / manifest["raw"]["relative_path"]
    assert raw_path.read_bytes() == source.read_bytes()
    assert manifest["acquisition_status"] == "ACQUIRED"
    assert manifest["requested_at_utc"] == "2020-02-01T16:00:00+00:00"
    assert manifest["retrieved_at_utc"] == "2020-02-01T16:05:00+00:00"
    assert manifest["received"]["coverage_status"] == "DECLARED_NOT_YET_VERIFIED"
    assert manifest["raw"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    saved = json.loads((tmp_path / manifest["manifest_path"]).read_text())
    assert saved["training_authorized"] is False


def test_ana_adapter_requires_basin_identifier(tmp_path):
    source = tmp_path / "ana.csv"
    source.write_text("date,value\n2020-01-01,1\n")
    with pytest.raises(ValueError, match="basin_id"):
        ANAExportAdapter().import_export(source, tmp_path, metadata(basin_id=None))


def test_senamhi_adapter_records_unlicensed_state_without_inference(tmp_path):
    source = tmp_path / "senamhi.txt"
    source.write_text("date,value\n2020-01-01,12\n")
    item = metadata(basin_id=None, variable="precipitation", declared_unit="mm")
    manifest = SENAMHIExportAdapter().import_export(source, tmp_path, item)
    assert manifest["rights"]["license_status"] == "LICENSE_NOT_SPECIFIED"
    assert manifest["measurement"]["declared_unit"] == "mm"


def test_import_refuses_overwrite(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("date,value\n2020-01-01,1\n")
    adapter = SENAMHIExportAdapter()
    adapter.import_export(source, tmp_path, metadata(basin_id=None))
    with pytest.raises(LocalImportError, match="refusing to overwrite"):
        adapter.import_export(source, tmp_path, metadata(basin_id=None))


def test_import_requires_timezone_and_period_evidence(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("date,value\n2020-01-01,1\n")
    with pytest.raises(LocalImportError, match="Missing required metadata"):
        SENAMHIExportAdapter().import_export(
            source, tmp_path, metadata(basin_id=None, source_timezone="", period_evidence="")
        )


def test_import_rejects_inverted_query_and_download_timestamps(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("date,value\n2020-01-01,1\n")
    with pytest.raises(LocalImportError, match="cannot be later"):
        SENAMHIExportAdapter().import_export(
            source,
            tmp_path,
            metadata(
                basin_id=None,
                requested_at_utc="2020-02-01T12:00:00Z",
                retrieved_at_utc="2020-02-01T11:59:00Z",
            ),
        )


def test_import_rejects_naive_query_timestamp(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("date,value\n2020-01-01,1\n")
    with pytest.raises(LocalImportError, match="explicit timezone offset"):
        SENAMHIExportAdapter().import_export(
            source, tmp_path, metadata(basin_id=None, requested_at_utc="2020-02-01T12:00:00")
        )
