from __future__ import annotations

import pytest

from scripts.audit_pisco_arnovic_external_geometry import gpkg_wkb_offset, haversine_m


@pytest.mark.parametrize(
    ("envelope_code", "expected"),
    [(0, 8), (1, 40), (2, 56), (3, 56), (4, 72)],
)
def test_gpkg_wkb_offset_accounts_for_envelope(envelope_code: int, expected: int) -> None:
    flags = envelope_code << 1
    # GeoPackage header: magic (2), version (1), flags (1), SRS ID (4).
    blob = b"GP" + bytes([0, flags]) + b"\x00" * 4 + b"\x00" * (expected - 8) + b"\x01"
    assert gpkg_wkb_offset(blob) == expected


def test_gpkg_wkb_offset_rejects_invalid_header() -> None:
    with pytest.raises(ValueError, match="Invalid GeoPackage"):
        gpkg_wkb_offset(b"not-a-gpkg-blob")


def test_gpkg_wkb_offset_rejects_unsupported_envelope() -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        gpkg_wkb_offset(b"GP" + bytes([0, 10]) + b"\x00" * 80)


def test_haversine_distance_is_zero_for_identical_coordinates() -> None:
    assert haversine_m((-75.0, -10.0), (-75.0, -10.0)) == pytest.approx(0.0)


def test_haversine_distance_is_symmetric() -> None:
    a, b = (-75.0, -10.0), (-75.001, -10.001)
    assert haversine_m(a, b) == pytest.approx(haversine_m(b, a))
