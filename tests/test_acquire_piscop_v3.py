from __future__ import annotations

from scripts.acquire_piscop_v3 import (
    AcquisitionError,
    resolve_license,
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
