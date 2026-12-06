import hashlib

import pytest

from hydropower_forecasting.data.acquisition import AcquisitionError, acquire_source


def source():
    return {
        "source_id": "unit-test",
        "download_url": "https://data.example.org/file.csv",
        "filename": "file.csv",
        "allowed_hosts": ["data.example.org"],
        "institution": "Example",
        "license": "test-license",
        "units": {"flow": "m3/s"},
    }


def test_acquisition_rejects_unapproved_hosts(tmp_path):
    item = source()
    item["download_url"] = "https://evil.example.org/file.csv"
    with pytest.raises(AcquisitionError):
        acquire_source(item, tmp_path / "raw", tmp_path / "manifests")


def test_existing_original_is_skipped_incrementally(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    payload = b"verified-content"
    (raw / "file.csv").write_bytes(payload)
    item = source()
    item["expected_sha256"] = hashlib.sha256(payload).hexdigest()
    result = acquire_source(item, raw, tmp_path / "manifests")
    assert result["status"] == "SKIPPED_VALID"


def test_acquisition_blocks_unresolved_licence(tmp_path):
    item = source()
    item["license"] = "not_found"
    with pytest.raises(AcquisitionError):
        acquire_source(item, tmp_path / "raw", tmp_path / "manifests")
