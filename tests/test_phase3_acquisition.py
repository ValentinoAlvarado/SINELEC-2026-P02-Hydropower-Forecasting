from __future__ import annotations

from datetime import date
from pathlib import Path
import hashlib
import json

import pytest

from scripts.acquire_era5_land import AcquisitionError as ERA5Error
from scripts.acquire_era5_land import acquire as acquire_era5
from scripts.acquire_era5_land import month_windows
from scripts.acquire_ana_mantaro_station_catalog import sha256_bytes as ana_sha256_bytes
from scripts.acquire_piscop_v3 import (
    AcquisitionError as PISCOError,
    resolve_file,
    resolve_license,
)


class NoNetworkSession:
    def get(self, *args, **kwargs):
        raise AssertionError("Licence lookup should not be needed for explicit URL metadata.")


def test_pisco_accepts_explicit_allowlisted_file_licence():
    result = resolve_license(
        {"license": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}},
        {},
        NoNetworkSession(),
    )
    assert result["name"] == "CC BY 4.0"
    assert result["url"].endswith("/by/4.0/")


def test_pisco_uses_figshare_default_cc0_policy_when_record_omits_licence_fields():
    result = resolve_license({}, {}, NoNetworkSession())
    assert result["url"] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert result["status"] == "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY"
    assert result["explicit_record_license"] is False


def test_pisco_resolves_numeric_licence_id_from_figshare_catalogue():
    class LicenseSession:
        def get(self, url, timeout):
            class Response:
                def raise_for_status(self):
                    pass

                def json(self):
                    return [
                        {
                            "value": 4,
                            "name": "Creative Commons Attribution 4.0",
                            "url": "https://creativecommons.org/licenses/by/4.0/",
                        }
                    ]

            assert url.endswith("/licenses")
            return Response()

    result = resolve_license({"license": 4}, {}, LicenseSession())
    assert result["url"] == "https://creativecommons.org/licenses/by/4.0/"


def test_pisco_selects_only_daily_netcdf_and_requires_checksum():
    article = {
        "title": "PISCOp v3.0 - Daily and Monthly Precipitation",
        "doi": "10.6084/m9.figshare.32411886.v2",
        "files": [{
            "id": 64968183,
            "name": "PISCOp_d.nc",
            "download_url": "https://ndownloader.figshare.com/files/64968183",
            "computed_md5": "0" * 32,
            "size": 1527191910,
        }],
    }
    assert resolve_file(article)["file_id"] == 64968183
    article["files"][0]["computed_md5"] = ""
    with pytest.raises(PISCOError, match="MD5/byte size"):
        resolve_file(article)


def test_era5_month_windows_split_without_overlap():
    assert list(month_windows(date(2025, 12, 15), date(2026, 2, 10))) == [
        (date(2025, 12, 15), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 10)),
    ]


def test_era5_requires_manual_terms_acceptance_and_token(tmp_path, monkeypatch):
    monkeypatch.delenv("CDS_TERMS_ACCEPTED", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    with pytest.raises(ERA5Error, match="Accept the ERA5-Land dataset terms"):
        acquire_era5(
            date(2025, 1, 1), date(2025, 1, 1),
            (-10.0, -76.0, -12.0, -74.0),
            tmp_path / "raw", tmp_path / "manifests",
        )


def test_ana_candidate_catalogue_module_imports_without_network():
    assert ana_sha256_bytes(b"snirh") == "88abaf05e01180857695f9d07c9605b17dc59b459cbe1859807b7eb1e4a41beb"


def test_era5_reuses_verified_month_without_cds_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("CDS_TERMS_ACCEPTED", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    area = (-10.0, -76.0, -12.0, -74.0)
    area_tag = "N-10p0_W-76p0_S-12p0_E-74p0".replace("-", "m")
    source_id = f"era5_land_202501_{area_tag}"
    filename = f"{source_id}.nc"
    raw_dir = tmp_path / "raw"
    manifest_dir = tmp_path / "manifests"
    raw_dir.mkdir()
    manifest_dir.mkdir()
    raw = raw_dir / filename
    raw.write_bytes(b"verified-era5-cache")
    request = {
        "variable": [
            "2m_temperature", "total_precipitation", "total_evaporation",
            "potential_evaporation", "runoff",
            "10m_u_component_of_wind", "10m_v_component_of_wind",
        ],
        "year": ["2025"],
        "month": ["01"],
        "day": ["01"],
        "time": [f"{hour:02d}:00" for hour in range(24)],
        "area": list(area),
        "data_format": "netcdf",
        "download_format": "unarchived",
    }
    payload = {
        "dataset_id": "era5_land_reanalysis",
        "source_id": source_id,
        "product": "reanalysis-era5-land",
        "acquisition_code_sha256": hashlib.sha256(
            Path(__file__).resolve().parent.joinpath("../scripts/acquire_era5_land.py").resolve().read_bytes()
        ).hexdigest(),
        "acquisition_contract_version": "1.1.0",
        "request": request,
        "requested_period": {"start": "2025-01-01", "end": "2025-01-01"},
        "coverage": {"time_count": 24},
        "raw": {
            "filename": filename,
            "bytes": raw.stat().st_size,
            "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        },
    }
    (manifest_dir / f"{source_id}.json").write_text(json.dumps(payload), encoding="utf-8")

    result = acquire_era5(
        date(2025, 1, 1), date(2025, 1, 1), area, raw_dir, manifest_dir
    )
    assert result[0]["execution_status"] == "REUSED_VALID_CACHE"
    assert result[0]["raw"]["sha256"] == hashlib.sha256(raw.read_bytes()).hexdigest()


def test_pisco_reuses_matching_bronze_and_manifest_without_redownload(tmp_path, monkeypatch):
    from scripts import acquire_piscop_v3 as pisco

    expected_bytes = b"immutable-piscop-bronze"
    expected_md5 = hashlib.md5(expected_bytes).hexdigest()
    expected_sha256 = hashlib.sha256(expected_bytes).hexdigest()
    raw_dir = tmp_path / "raw"
    manifest_dir = tmp_path / "manifests"
    raw_dir.mkdir()
    manifest_dir.mkdir()
    destination = raw_dir / "PISCOp_d_v3.0_1981-2025.nc"
    destination.write_bytes(expected_bytes)
    license_info = {
        "name": "CC BY 4.0",
        "url": "https://creativecommons.org/licenses/by/4.0/",
        "status": "VERIFIED_FROM_FIGSHARE_RECORD",
        "basis": "FIGSHARE_ARTICLE_OR_VERSION_LICENSE_METADATA",
        "explicit_record_license": True,
        "policy_reference": "",
    }
    article = {
        "title": "PISCOp v3.0 - Daily and Monthly Precipitation",
        "doi": "10.6084/m9.figshare.32411886.v2",
        "version": 2,
        "license": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"},
        "files": [{
            "id": 64968183,
            "name": "PISCOp_d.nc",
            "download_url": "https://ndownloader.figshare.com/files/64968183",
            "computed_md5": expected_md5,
            "size": len(expected_bytes),
        }],
    }
    class Response:
        def __init__(self, payload):
            self.payload = payload
        def raise_for_status(self):
            pass
        def json(self):
            return self.payload

    class Session:
        def __init__(self):
            self.headers = {}
            self.calls = []
        def get(self, url, **kwargs):
            self.calls.append(url)
            if url == pisco.ARTICLE_API:
                return Response(article)
            if url.endswith("/versions/2"):
                return Response({})
            raise AssertionError(f"Unexpected download/network call: {url}")

    session = Session()
    monkeypatch.setattr(pisco.requests, "Session", lambda: session)
    manifest = {
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "figshare_file_id": 64968183,
        "figshare_doi": article["doi"],
        "figshare_version": 2,
        "acquisition_code_sha256": hashlib.sha256(
            Path(pisco.__file__).resolve().read_bytes()
        ).hexdigest(),
        "acquisition_contract_version": "1.1.0",
        "license": license_info,
        "coverage": {"received_start": pisco.EXPECTED_START, "received_end": pisco.EXPECTED_END},
        "raw": {
            "bytes": len(expected_bytes),
            "md5": expected_md5,
            "sha256": expected_sha256,
        },
    }
    (manifest_dir / "piscop_v3_daily.json").write_text(json.dumps(manifest), encoding="utf-8")

    result = pisco.acquire(raw_dir, manifest_dir)
    assert result["execution_status"] == "REUSED_VALID_CACHE"
    assert session.calls == [pisco.ARTICLE_API, f"{pisco.ARTICLE_API}/versions/2"]
