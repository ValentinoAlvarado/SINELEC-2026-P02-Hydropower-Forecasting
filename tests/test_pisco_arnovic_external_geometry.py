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


def test_run_groups_source_records_and_writes_audit(tmp_path, monkeypatch) -> None:
    import json
    import sqlite3

    import scripts.audit_pisco_arnovic_external_geometry as audit

    rivers = tmp_path / "rivers.gpkg"
    connection = sqlite3.connect(rivers)
    connection.execute(
        'CREATE TABLE "riv_pisco_arnovic_v1.1" '
        '(COMID TEXT, NextDownID TEXT, from_node TEXT, to_node TEXT, geom BLOB)'
    )
    connection.executemany(
        'INSERT INTO "riv_pisco_arnovic_v1.1" VALUES (?, ?, ?, ?, ?)',
        [
            ("101", "999", "11", "77", b"first"),
            ("102", "999", "12", "77", b"second"),
        ],
    )
    connection.commit()
    connection.close()

    topology = tmp_path / "topology.json"
    topology.write_text(
        json.dumps({"unresolved_nextdown": [
            {"target": "999", "source": "101"},
            {"target": "999", "source": "102"},
        ]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        audit, "geometry_endpoints",
        lambda blob: [(0.0, 0.0, 0, "START"), (0.001, 0.0, 0, "END")] if blob == b"first"
        else [(0.0011, 0.0, 0, "START"), (0.002, 0.0, 0, "END")],
    )

    result = audit.run(rivers, topology, tmp_path / "out")

    assert result["external_target_count"] == 1
    row = result["results"][0]
    assert row["shared_to_node_count"] == 1
    assert row["shared_to_node"] == "77"
    assert row["source_pair_count"] == 1
    assert row["minimum_endpoint_pair_distance_m"] == pytest.approx(11.119, abs=0.01)
    assert row["exact_endpoint_match_count"] == 0
    assert row["has_exact_endpoint_match"] is False
    assert row["closest_endpoint_a_part"] == 0
    assert row["closest_endpoint_a_side"] == "END"
    assert row["closest_endpoint_b_part"] == 0
    assert row["closest_endpoint_b_side"] == "START"
    assert result["internal_link_orientation_calibration"]["internal_directed_link_count"] == 0
    assert (tmp_path / "out" / "internal_link_endpoint_orientation.csv").is_file()
    assert (tmp_path / "out" / "external_downstream_geometry_audit.csv").is_file()
    assert (tmp_path / "out" / "external_downstream_geometry_audit.json").is_file()
    assert (tmp_path / "out" / "external_downstream_geometry_audit.md").is_file()
