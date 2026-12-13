from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path

import pytest
from netCDF4 import Dataset, date2num

from scripts.acquire_piscop_v3 import (
    AcquisitionError,
    inspect_netcdf,
    resolve_license,
    _archive_valid_prior_release,
)
class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    def get(self, url, timeout):
        self.urls.append(url)
        return _FakeResponse(self.payload)


def test_figshare_missing_license_fields_uses_documented_platform_default_cc0():
    session = _FakeSession([])

    result = resolve_license(
        {"title": "PISCOp v3.0", "doi": "10.6084/m9.figshare.32411886.v2"},
        {"files": [{"name": "PISCOp_d.nc"}]},
        session,
    )

    assert result["name"].startswith("CC0 1.0 Universal")
    assert result["url"] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert result["status"] == "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY"
    assert result["basis"] == "FIGSHARE_PLATFORM_DEFAULT_LICENSE_POLICY"
    assert result["explicit_record_license"] is False
    assert result["policy_reference"] == "https://info.figshare.com/user-guide/figshare-policies/"
    assert session.urls == []


def test_explicit_figshare_cc_by_license_takes_precedence_over_default_policy():
    session = _FakeSession([])
    result = resolve_license(
        {"license": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}},
        {},
        session,
    )

    assert result["status"] == "VERIFIED_FROM_FIGSHARE_RECORD"
    assert result["basis"] == "FIGSHARE_ARTICLE_OR_VERSION_LICENSE_METADATA"
    assert result["explicit_record_license"] is True
    assert result["policy_reference"] == ""


def test_unknown_nonempty_figshare_license_is_not_silently_replaced_by_cc0():
    session = _FakeSession([])
    import pytest

    with pytest.raises(AcquisitionError, match="non-allowlisted or conflicting"):
        resolve_license(
            {"license": {"name": "Custom restrictive", "url": "https://example.org/license"}},
            {},
            session,
        )


def _write_grid_netcdf(
    path: Path,
    *,
    time_dimension: str,
    time_count: int,
    with_cf_time: bool,
) -> Path:
    with Dataset(path, "w", format="NETCDF4") as dataset:
        dataset.createDimension("y", 2)
        dataset.createDimension("x", 3)
        dataset.createDimension(time_dimension, time_count)
        if with_cf_time:
            time = dataset.createVariable(time_dimension, "i4", (time_dimension,))
            time.units = "days since 1981-01-01 00:00:00"
            time.calendar = "standard"
            values = [
                datetime(1981, 1, 1) + timedelta(days=index)
                for index in range(time_count)
            ]
            time[:] = date2num(values, units=time.units, calendar=time.calendar)
        precipitation = dataset.createVariable(
            "precipitation", "f4", ("y", "x", time_dimension), zlib=True
        )
        precipitation.units = "mm/day"
        precipitation.long_name = "daily precipitation"
        precipitation[:] = 1.0
    return path


def test_inspects_piscop_with_cf_time_coordinate(monkeypatch, tmp_path):
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_TIME_COUNT", 4)
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_START", "1981-01-01")
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_END", "1981-01-04")
    path = _write_grid_netcdf(
        tmp_path / "piscop_cf.nc",
        time_dimension="time",
        time_count=4,
        with_cf_time=True,
    )

    result = inspect_netcdf(path)

    assert result["time_axis_basis"] == "CF_TIME_COORDINATE"
    assert result["time_count"] == 4
    assert result["received_start"] == "1981-01-01"
    assert result["received_end"] == "1981-01-04"
    assert result["variables"][0]["units"] == "mm/day"


def test_inspects_piscop_without_cf_time_using_declared_layer_count(monkeypatch, tmp_path):
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_TIME_COUNT", 4)
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_START", "1981-01-01")
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_END", "1981-01-04")
    path = _write_grid_netcdf(
        tmp_path / "piscop_z_layers.nc",
        time_dimension="z",
        time_count=4,
        with_cf_time=False,
    )

    result = inspect_netcdf(path)

    assert result["time_coordinate"] == "z"
    assert result["time_axis_basis"] == (
        "FIGSHARE_SENAMHI_PRODUCT_CATALOGUE_LAYER_COUNT_FALLBACK"
    )
    assert result["time_count"] == 4
    assert result["received_start"] == "1981-01-01"
    assert result["received_end"] == "1981-01-04"


def test_rejects_ambiguous_non_cf_daily_axes(monkeypatch, tmp_path):
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_TIME_COUNT", 4)
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_START", "1981-01-01")
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_END", "1981-01-04")
    path = tmp_path / "ambiguous.nc"
    with Dataset(path, "w", format="NETCDF4") as dataset:
        dataset.createDimension("z", 4)
        dataset.createDimension("time", 4)
        dataset.createDimension("y", 2)
        dataset.createDimension("x", 3)
        data = dataset.createVariable("precipitation", "f4", ("y", "x", "z"))
        data[:] = 1.0

    with pytest.raises(AcquisitionError, match="ambiguous"):
        inspect_netcdf(path)


def test_rejects_piscop_with_wrong_daily_layer_count(monkeypatch, tmp_path):
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_TIME_COUNT", 4)
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_START", "1981-01-01")
    monkeypatch.setattr("scripts.acquire_piscop_v3.EXPECTED_END", "1981-01-04")
    path = _write_grid_netcdf(
        tmp_path / "short.nc",
        time_dimension="z",
        time_count=3,
        with_cf_time=False,
    )

    with pytest.raises(AcquisitionError, match="ambiguous"):
        inspect_netcdf(path)



def test_archives_checksum_valid_prior_release_without_overwriting(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    manifest_dir = tmp_path / "manifests"
    raw_dir.mkdir()
    manifest_dir.mkdir()
    raw_path = raw_dir / "PISCOp_d_v3.0_1981-2025.nc"
    manifest_path = manifest_dir / "piscop_v3_daily.json"
    payload = b"verified prior PISCOp edition"
    raw_path.write_bytes(payload)
    manifest_path.write_text(json.dumps({
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "figshare_version": 2,
        "figshare_file_id": 123456,
        "raw": {
            "bytes": len(payload),
            "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
    }), encoding="utf-8")
    status_path = manifest_dir / "acquisition_status.json"
    status_path.write_text(json.dumps({
        "status": "ACQUIRED_BRONZE",
        "sha256": hashlib.sha256(payload).hexdigest(),
    }), encoding="utf-8")

    archived = _archive_valid_prior_release(
        raw_path, manifest_path, raw_dir=raw_dir, manifest_dir=manifest_dir
    )

    archived_raw = Path(archived["raw_archive_path"])
    archived_manifest = Path(archived["manifest_archive_path"])
    assert archived_raw.read_bytes() == payload
    assert json.loads(archived_manifest.read_text(encoding="utf-8"))["figshare_version"] == 2
    archived_status = Path(archived["status_archive_path"])
    assert json.loads(archived_status.read_text(encoding="utf-8"))["sha256"] == hashlib.sha256(payload).hexdigest()
    assert not raw_path.exists()
    assert not manifest_path.exists()
    assert not status_path.exists()
    assert archived["raw_sha256"] == hashlib.sha256(payload).hexdigest()


def test_refuses_to_archive_piscop_raw_that_does_not_match_its_manifest(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    manifest_dir = tmp_path / "manifests"
    raw_dir.mkdir()
    manifest_dir.mkdir()
    raw_path = raw_dir / "PISCOp_d_v3.0_1981-2025.nc"
    manifest_path = manifest_dir / "piscop_v3_daily.json"
    raw_path.write_bytes(b"changed bytes")
    manifest_path.write_text(json.dumps({
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "figshare_version": 2,
        "figshare_file_id": 123456,
        "raw": {"bytes": 1, "md5": "bad", "sha256": "bad"},
    }), encoding="utf-8")

    with pytest.raises(AcquisitionError, match="does not match its own manifest"):
        _archive_valid_prior_release(
            raw_path, manifest_path, raw_dir=raw_dir, manifest_dir=manifest_dir
        )

    assert raw_path.read_bytes() == b"changed bytes"
    assert manifest_path.is_file()
