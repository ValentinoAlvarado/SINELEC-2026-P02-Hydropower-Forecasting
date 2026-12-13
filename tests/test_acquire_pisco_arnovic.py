from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from netCDF4 import Dataset, date2num

from scripts import acquire_pisco_arnovic as acquisition
from scripts.acquire_pisco_arnovic import AcquisitionError, validate_header_info


def _write_flow_netcdf(
    path: Path,
    *,
    dates: list[datetime] | None = None,
    comids: list[int] | None = None,
    units: str = "m3/s",
    negative_value: float | None = None,
) -> Path:
    dates = dates or [datetime(1981, 1, 1) + timedelta(days=index) for index in range(3)]
    comids = comids or [100, 101]
    with Dataset(path, "w", format="NETCDF4") as dataset:
        dataset.createDimension("time", len(dates))
        dataset.createDimension("comid", len(comids))
        time = dataset.createVariable("time", "i4", ("time",))
        time.units = "days since 1981-01-01 00:00:00"
        time.calendar = "standard"
        time[:] = date2num(dates, units=time.units, calendar=time.calendar)
        comid = dataset.createVariable("comid", "i4", ("comid",))
        comid[:] = comids
        flow = dataset.createVariable("flow", "f4", ("time", "comid"))
        flow.units = units
        flow.long_name = "simulated daily discharge"
        flow[:] = 1.0
        if negative_value is not None:
            flow[0, 0] = negative_value
    return path


def _write_gpkg(path: Path, *, geometry_type: str, srs_id: int = 4326) -> Path:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE gpkg_contents (
                table_name TEXT NOT NULL,
                data_type TEXT NOT NULL,
                identifier TEXT,
                description TEXT DEFAULT '',
                last_change DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                min_x DOUBLE,
                min_y DOUBLE,
                max_x DOUBLE,
                max_y DOUBLE,
                srs_id INTEGER
            );
            CREATE TABLE gpkg_geometry_columns (
                table_name TEXT NOT NULL,
                column_name TEXT NOT NULL,
                geometry_type_name TEXT NOT NULL,
                srs_id INTEGER NOT NULL,
                z TINYINT NOT NULL,
                m TINYINT NOT NULL
            );
            CREATE TABLE catchments (
                fid INTEGER PRIMARY KEY,
                comid INTEGER NOT NULL,
                geom BLOB
            );
            INSERT INTO gpkg_contents
                (table_name, data_type, identifier, srs_id)
                VALUES ('catchments', 'features', 'catchments', 4326);
            """
        )
        connection.execute(
            "INSERT INTO gpkg_geometry_columns VALUES (?, ?, ?, ?, 0, 0)",
            ("catchments", "geom", geometry_type, srs_id),
        )
        connection.execute(
            "INSERT INTO catchments (comid, geom) VALUES (?, ?)",
            (100, b"test-geometry"),
        )
        connection.commit()
    finally:
        connection.close()
    return path



def test_validates_current_2025_release_header_info(tmp_path):
    path = tmp_path / "PISCO_ARNOVIC_v1.1_header_info.txt"
    path.write_text(
        """
netcdf PISCO_ARNOVIC_v1.1 {
dimensions:
    comid = 11913 ;
    time = 16436 ;
variables:
    double time(time) ;
        time:units = "seconds since 1970-01-01 00:00:00+00:00" ;
    float flow(time, comid) ;
        flow:units = "m3/s" ;
// global attributes:
        :title = "The PISCO_ARNOVIC product (update 2025)" ;
}
""".strip(),
        encoding="utf-8",
    )

    result = validate_header_info(path)

    assert result["declared_time_count"] == 16436
    assert result["declared_comid_count"] == 11913
    assert result["release_title"].endswith("update 2025)")


def test_rejects_stale_2020_header_info_for_current_arnovic_file(tmp_path):
    path = tmp_path / "old_header.txt"
    path.write_text(
        """
netcdf PISCO_ARNOVIC_v1.1 {
dimensions:
    comid = 11913 ;
    time = 14610 ;
variables:
    float flow(time, comid) ;
        flow:units = "m3/s" ;
// global attributes:
        :title = "The PISCO_ARNOVIC product (update 2020)" ;
}
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(AcquisitionError, match="source header metadata"):
        validate_header_info(path)

def test_validates_daily_simulated_flow_netcdf(monkeypatch, tmp_path):
    monkeypatch.setattr(acquisition, "EXPECTED_TIME_COUNT", 3)
    monkeypatch.setattr(acquisition, "EXPECTED_COMID_COUNT", 2)
    monkeypatch.setattr(acquisition, "EXPECTED_START", "1981-01-01")
    monkeypatch.setattr(acquisition, "EXPECTED_END", "1981-01-03")
    path = _write_flow_netcdf(tmp_path / "flow.nc")

    result = acquisition.validate_netcdf(path)

    assert result["format"] == "NetCDF"
    assert result["variables"]["time"]["start"] == "1981-01-01"
    assert result["variables"]["time"]["end"] == "1981-01-03"
    assert result["variables"]["comid"]["unique_count"] == 2
    assert result["variables"]["flow"]["units"] == "m3/s"
    assert result["variables"]["flow"]["negative_value_count"] == 0
    assert result["variables"]["flow"]["quality_status"] == "NO_NEGATIVE_VALUES_DETECTED"
    assert result["modelled_not_observed"] is True



def test_flags_negative_simulated_flow_without_modifying_or_clipping_values(monkeypatch, tmp_path):
    monkeypatch.setattr(acquisition, "EXPECTED_TIME_COUNT", 3)
    monkeypatch.setattr(acquisition, "EXPECTED_COMID_COUNT", 2)
    monkeypatch.setattr(acquisition, "EXPECTED_START", "1981-01-01")
    monkeypatch.setattr(acquisition, "EXPECTED_END", "1981-01-03")
    path = _write_flow_netcdf(
        tmp_path / "flow_negative.nc",
        negative_value=-0.25,
    )

    result = acquisition.validate_netcdf(path)
    flow = result["variables"]["flow"]

    assert flow["negative_value_count"] == 1
    assert flow["negative_value_fraction_of_finite"] == 1 / 6
    assert flow["minimum_simulated_flow_m3_s"] == -0.25
    assert flow["quality_status"] == "NEGATIVE_VALUES_REVIEW_REQUIRED"
    assert flow["negative_flow_review_required"] is True

    with Dataset(path, "r") as dataset:
        assert float(dataset.variables["flow"][0, 0]) == -0.25

def test_rejects_non_daily_time_axis(monkeypatch, tmp_path):
    monkeypatch.setattr(acquisition, "EXPECTED_TIME_COUNT", 3)
    monkeypatch.setattr(acquisition, "EXPECTED_COMID_COUNT", 2)
    path = _write_flow_netcdf(
        tmp_path / "flow_gap.nc",
        dates=[datetime(1981, 1, 1), datetime(1981, 1, 2), datetime(1981, 1, 4)],
    )

    with pytest.raises(acquisition.AcquisitionError, match="not continuous daily"):
        acquisition.validate_netcdf(path)


def test_rejects_duplicate_comid(monkeypatch, tmp_path):
    monkeypatch.setattr(acquisition, "EXPECTED_TIME_COUNT", 3)
    monkeypatch.setattr(acquisition, "EXPECTED_COMID_COUNT", 2)
    path = _write_flow_netcdf(
        tmp_path / "flow_duplicate_comid.nc",
        comids=[100, 100],
    )

    with pytest.raises(acquisition.AcquisitionError, match="duplicate reach IDs"):
        acquisition.validate_netcdf(path)


def test_rejects_unknown_flow_units(monkeypatch, tmp_path):
    monkeypatch.setattr(acquisition, "EXPECTED_TIME_COUNT", 3)
    monkeypatch.setattr(acquisition, "EXPECTED_COMID_COUNT", 2)
    path = _write_flow_netcdf(tmp_path / "flow_bad_units.nc", units="mm/day")

    with pytest.raises(acquisition.AcquisitionError, match="Unexpected simulated flow units"):
        acquisition.validate_netcdf(path)


def test_validates_river_network_geopackage(tmp_path):
    path = _write_gpkg(tmp_path / "river.gpkg", geometry_type="MULTILINESTRING")

    result = acquisition.validate_gpkg(path, "river_network")

    assert result["format"] == "GeoPackage"
    assert result["integrity_check"] == "ok"
    assert result["layers"][0]["feature_count"] == 1
    assert result["layers"][0]["srs_id"] == 4326


def test_validates_catchment_geopackage(tmp_path):
    path = _write_gpkg(tmp_path / "catchments.gpkg", geometry_type="MULTIPOLYGON")

    result = acquisition.validate_gpkg(path, "catchments")

    assert result["layers"][0]["geometry_type"] == "MULTIPOLYGON"


def test_rejects_wrong_geopackage_geometry_type(tmp_path):
    path = _write_gpkg(tmp_path / "wrong.gpkg", geometry_type="POINT")

    with pytest.raises(acquisition.AcquisitionError, match="no line geometry"):
        acquisition.validate_gpkg(path, "river_network")


def test_rejects_non_wgs84_geopackage(tmp_path):
    path = _write_gpkg(tmp_path / "wrong_crs.gpkg", geometry_type="LINESTRING", srs_id=32718)

    with pytest.raises(acquisition.AcquisitionError, match="expected EPSG:4326"):
        acquisition.validate_gpkg(path, "river_network")


def test_existing_bronze_file_requires_matching_previous_manifest(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    destination = raw_dir / "copy.gpkg"
    destination.write_bytes(b"previous raw")
    session = __import__("requests").Session()
    try:
        with pytest.raises(acquisition.AcquisitionError, match="prior manifest"):
            acquisition.download_file(
                session,
                "riv_pisco_arnovic_v1.1.gpkg",
                destination,
                expected_size=len(b"previous raw"),
                timeout=5,
            )
    finally:
        session.close()


def test_validates_current_2025_header_metadata(tmp_path):
    path = tmp_path / "PISCO_ARNOVIC_v1.1_header_info.txt"
    path.write_text(
        """netcdf PISCO_ARNOVIC_v1.1 {
dimensions:
    comid = 11913 ;
    time = 16436 ;
variables:
    double time(time) ;
        time:units = "seconds since 1970-01-01 00:00:00+00:00" ;
    float flow(time, comid) ;
        flow:units = "m3/s" ;
// global attributes:
        :title = "The PISCO_ARNOVIC product (update 2025)" ;
}
""",
        encoding="utf-8",
    )

    result = acquisition.validate_header_info(path)

    assert result["declared_time_count"] == 16436
    assert result["declared_comid_count"] == 11913
    assert result["declared_flow_units"] == "m3/s"
    assert result["release_title"] == "The PISCO_ARNOVIC product (update 2025)"


def test_rejects_stale_2020_header_for_current_2025_arnovic_release(tmp_path):
    path = tmp_path / "stale_header_info.txt"
    path.write_text(
        """netcdf PISCO_ARNOVIC_v1.1 {
dimensions:
    comid = 11913 ;
    time = 14610 ;
variables:
    float flow(time, comid) ;
        flow:units = "m3/s" ;
// global attributes:
        :title = "The PISCO_ARNOVIC product (update 2020)" ;
}
""",
        encoding="utf-8",
    )

    with pytest.raises(acquisition.AcquisitionError, match="source header metadata"):
        acquisition.validate_header_info(path)



def test_reuses_checksum_valid_arnovic_without_rewriting_manifest(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    manifest_dir = tmp_path / "manifests"
    raw_dir.mkdir()
    manifest_dir.mkdir()
    file_name = "PISCO_ARNOVIC_v1.1.nc"
    raw_path = raw_dir / file_name
    raw_path.write_bytes(b"verified cached ARNO/VIC source bytes")
    manifest_path = manifest_dir / "pisco_arnovic_daily.json"
    original = {
        "dataset_id": "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow",
        "retrieved_at_utc": "2026-12-01T00:00:00+00:00",
        "components": {
            file_name: {
                "path": str(raw_path),
                "bytes": raw_path.stat().st_size,
                "sha256": acquisition.sha256_file(raw_path),
            }
        },
        "validation": {},
    }
    original_text = json.dumps(original, ensure_ascii=False, indent=2) + "\n"
    manifest_path.write_text(original_text, encoding="utf-8")

    result = acquisition.acquire(
        raw_dir,
        manifest_dir,
        components=[file_name],
    )

    assert result["execution_status"] == "REUSED_VALID_CACHE"
    assert result["retrieved_at_utc"] == original["retrieved_at_utc"]
    assert manifest_path.read_text(encoding="utf-8") == original_text
