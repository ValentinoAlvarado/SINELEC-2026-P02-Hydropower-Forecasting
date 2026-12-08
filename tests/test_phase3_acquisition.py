from __future__ import annotations

from datetime import date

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


def test_pisco_fails_closed_when_file_licence_is_absent():
    with pytest.raises(PISCOError, match="No data bytes were downloaded"):
        resolve_license({}, {}, NoNetworkSession())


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
