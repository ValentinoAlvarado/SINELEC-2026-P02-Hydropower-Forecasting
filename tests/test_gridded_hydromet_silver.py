from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from hydropower_forecasting.data.gridded_hydromet_silver import (
    GriddedHydrometError,
    build_gridded_hydromet_silver,
)


def _write_aoi(path: Path) -> Path:
    feature = {
        "type": "Feature",
        "properties": {
            "aoi_id": "BASIN-01",
            "entity_id": "basin:BASIN-01",
            "crosswalk_status": "VALIDATED",
            "basin_id": "BASIN-01",
            "crosswalk_id": "official-basin-aoi",
            "crosswalk_version": "1.0",
            "crosswalk_evidence_ref": "official-hydrographic-register.pdf#BASIN-01",
            "entity_mapping_method": "official_basin_polygon_v1",
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[0, -1], [2, -1], [2, 1], [0, 1], [0, -1]]],
        },
    }
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}), encoding="utf-8")
    return path


def _write_manifest(tmp_path: Path, source_type: str, dataset: xr.Dataset, filename: str) -> Path:
    raw_path = tmp_path / filename
    dataset.to_netcdf(raw_path)
    source_id = (
        "senamhi_piscop_v3_daily_precipitation"
        if source_type == "piscop_v3"
        else "era5_land_202001_AOI"
    )
    body = {
        "dataset_id": (
            "senamhi_piscop_v3_daily_precipitation"
            if source_type == "piscop_v3" else "era5_land_reanalysis"
        ),
        "source_id": source_id,
        "product": "PISCOp v3.0 daily precipitation" if source_type == "piscop_v3" else "reanalysis-era5-land",
        "license": {"status": "VERIFIED_ALLOWLISTED_FROM_FIGSHARE_RECORD"} if source_type == "piscop_v3" else {},
        "temporal_availability": {"availability_status": "HISTORICAL_PRODUCT_VINTAGE_NOT_VERIFIED"},
        "raw": {
            "relative_path": filename,
            "bytes": raw_path.stat().st_size,
            "sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        },
    }
    manifest_path = tmp_path / f"{filename}.manifest.json"
    manifest_path.write_text(json.dumps(body), encoding="utf-8")
    return manifest_path


def _tiny_grid(times: pd.DatetimeIndex, values: np.ndarray, variable: str = "precipitation") -> xr.Dataset:
    # NetCDF/CF timestamps are stored as UTC-naive coordinates; timezone semantics are UTC.
    netcdf_times = times.tz_convert("UTC").tz_localize(None) if times.tz is not None else times
    return xr.Dataset(
        data_vars={
            variable: (
                ("time", "latitude", "longitude"),
                values,
                {"units": "mm" if variable == "precipitation" else "K", "long_name": variable},
            )
        },
        coords={
            "time": netcdf_times,
            "latitude": [-0.5, 0.5],
            "longitude": [0.5, 1.5],
        },
    )



def test_candidate_aoi_crosswalk_is_rejected(tmp_path):
    from hydropower_forecasting.data.gridded_hydromet_silver import _load_aois

    aoi = _write_aoi(tmp_path / "candidate.geojson")
    payload = json.loads(aoi.read_text(encoding="utf-8"))
    payload["features"][0]["properties"]["crosswalk_status"] = "CANDIDATE"
    aoi.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(GriddedHydrometError, match="crosswalk_status=VALIDATED"):
        _load_aois(aoi)

def test_piscop_daily_basin_mean_uses_geodesic_cell_weights_and_is_cached(tmp_path):
    times = pd.date_range("2020-01-01", periods=2, freq="D")
    values = np.array([
        [[1.0, 2.0], [3.0, 4.0]],
        [[2.0, 3.0], [4.0, 5.0]],
    ])
    manifest = _write_manifest(tmp_path, "piscop_v3", _tiny_grid(times, values), "pisco.nc")
    aoi = _write_aoi(tmp_path / "basins.geojson")

    result = build_gridded_hydromet_silver(
        source_type="piscop_v3",
        variable="precipitation",
        temporal_mode="daily_value",
        aoi_path=aoi,
        manifest_paths=[manifest],
        output_dir=tmp_path / "silver",
        repo_root=tmp_path,
    )
    frame = pd.read_csv(result["output"])
    assert result["status"] == "BUILT"
    assert frame["value"].tolist() == pytest.approx([2.5, 3.5])
    assert frame["unit"].unique().tolist() == ["mm"]
    assert frame["available_at"].isna().all()
    assert frame["quality_flag"].tolist() == ["PASS_SCREENING_NOT_CAUSAL"] * 2
    assert frame["training_authorized"].astype(str).str.lower().eq("false").all()
    assert frame["dataset_id"].eq("senamhi_piscop_v3_daily_precipitation").all()
    assert frame["entity_key"].eq("basin_id").all()
    assert frame["entity_id"].eq("basin:BASIN-01").all()
    assert frame["spatial_id"].eq("BASIN-01").all()
    assert frame["crosswalk_status"].eq("VALIDATED").all()
    assert frame["crosswalk_id"].eq("official-basin-aoi").all()
    assert frame["source_spatial_ids"].str.contains("lat=").all()
    assert frame["source_record_id"].is_unique

    reused = build_gridded_hydromet_silver(
        source_type="piscop_v3",
        variable="precipitation",
        temporal_mode="daily_value",
        aoi_path=aoi,
        manifest_paths=[manifest],
        output_dir=tmp_path / "silver",
        repo_root=tmp_path,
    )
    assert reused["status"] == "REUSED"


def test_era5_hourly_mean_requires_complete_utc_days(tmp_path):
    times = pd.date_range("2020-01-01", periods=48, freq="h", tz="UTC")
    values = np.broadcast_to(np.arange(48, dtype=float)[:, None, None], (48, 2, 2)).copy()
    manifest = _write_manifest(
        tmp_path, "era5_land", _tiny_grid(times, values, "temperature"), "era5.nc"
    )
    aoi = _write_aoi(tmp_path / "basins.geojson")
    result = build_gridded_hydromet_silver(
        source_type="era5_land",
        variable="temperature",
        temporal_mode="hourly_mean",
        aoi_path=aoi,
        manifest_paths=[manifest],
        output_dir=tmp_path / "silver",
        repo_root=tmp_path,
    )
    frame = pd.read_csv(result["output"])
    assert frame["value"].tolist() == pytest.approx([11.5, 35.5])
    assert frame["observed_at"].tolist() == [
        "2020-01-01T00:00:00+00:00",
        "2020-01-02T00:00:00+00:00",
    ]
    assert frame["n_source_timesteps"].tolist() == [24, 24]


def test_era5_00utc_accumulations_are_assigned_to_previous_utc_day(tmp_path):
    times = pd.DatetimeIndex([
        "2020-01-01T00:00:00Z",
        "2020-01-01T01:00:00Z",
        "2020-01-02T00:00:00Z",
    ])
    values = np.broadcast_to(np.array([0.01, 0.99, 0.02])[:, None, None], (3, 2, 2)).copy()
    manifest = _write_manifest(
        tmp_path, "era5_land", _tiny_grid(times, values, "total_precipitation"), "era5_accum.nc"
    )
    aoi = _write_aoi(tmp_path / "basins.geojson")
    result = build_gridded_hydromet_silver(
        source_type="era5_land",
        variable="total_precipitation",
        temporal_mode="accumulation_at_00utc",
        aoi_path=aoi,
        manifest_paths=[manifest],
        output_dir=tmp_path / "silver",
        repo_root=tmp_path,
    )
    frame = pd.read_csv(result["output"])
    assert frame["value"].tolist() == pytest.approx([0.01, 0.02])
    assert frame["observed_at"].tolist() == [
        "2019-12-31T00:00:00+00:00",
        "2020-01-01T00:00:00+00:00",
    ]
    assert frame["source_valid_time"].tolist() == [
        "2020-01-01T00:00:00+00:00",
        "2020-01-02T00:00:00+00:00",
    ]


def test_wrong_source_manifest_or_non_allowlisted_aoi_fails_closed(tmp_path):
    manifest = _write_manifest(
        tmp_path,
        "era5_land",
        _tiny_grid(pd.date_range("2020-01-01", periods=1, freq="D"), np.ones((1, 2, 2))),
        "source.nc",
    )
    aoi = _write_aoi(tmp_path / "basins.geojson")
    with pytest.raises(GriddedHydrometError, match="Unexpected PISCOp manifest"):
        build_gridded_hydromet_silver(
            source_type="piscop_v3",
            variable="precipitation",
            temporal_mode="daily_value",
            aoi_path=aoi,
            manifest_paths=[manifest],
            output_dir=tmp_path / "silver",
            repo_root=tmp_path,
        )


def test_missing_variable_and_bad_hash_are_rejected(tmp_path):
    times = pd.date_range("2020-01-01", periods=1, freq="D")
    manifest = _write_manifest(
        tmp_path, "piscop_v3", _tiny_grid(times, np.ones((1, 2, 2))), "pisco.nc"
    )
    aoi = _write_aoi(tmp_path / "basins.geojson")
    with pytest.raises(GriddedHydrometError, match="absent"):
        build_gridded_hydromet_silver(
            source_type="piscop_v3",
            variable="wrong_variable",
            temporal_mode="daily_value",
            aoi_path=aoi,
            manifest_paths=[manifest],
            output_dir=tmp_path / "silver",
            repo_root=tmp_path,
        )

    body = json.loads(manifest.read_text(encoding="utf-8"))
    body["raw"]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(GriddedHydrometError, match="SHA-256 mismatch"):
        build_gridded_hydromet_silver(
            source_type="piscop_v3",
            variable="precipitation",
            temporal_mode="daily_value",
            aoi_path=aoi,
            manifest_paths=[manifest],
            output_dir=tmp_path / "silver2",
            repo_root=tmp_path,
        )


def test_github_actions_absolute_manifest_path_is_relocated_to_restored_data_tree(tmp_path):
    times = pd.date_range("2020-01-01", periods=2, freq="D")
    values = np.array([
        [[1.0, 2.0], [3.0, 4.0]],
        [[2.0, 3.0], [4.0, 5.0]],
    ])
    manifest = _write_manifest(tmp_path, "piscop_v3", _tiny_grid(times, values), "pisco.nc")
    local_raw = tmp_path / "data/raw/pisco/pisco.nc"
    local_raw.parent.mkdir(parents=True)
    (tmp_path / "pisco.nc").replace(local_raw)

    body = json.loads(manifest.read_text(encoding="utf-8"))
    body["raw"]["relative_path"] = (
        "/home/runner/work/p02/p02/data/raw/pisco/pisco.nc"
    )
    manifest.write_text(json.dumps(body), encoding="utf-8")
    aoi = _write_aoi(tmp_path / "basins.geojson")

    result = build_gridded_hydromet_silver(
        source_type="piscop_v3",
        variable="precipitation",
        temporal_mode="daily_value",
        aoi_path=aoi,
        manifest_paths=[manifest],
        output_dir=tmp_path / "silver",
        repo_root=tmp_path,
    )
    assert result["status"] == "BUILT"
    assert Path(result["output"]).is_file()


@pytest.mark.parametrize("dimension_units", ["", "index", "days", "1"])
def test_piscop_numeric_dimension_with_non_cf_units_uses_manifest_daily_axis_fallback(
    tmp_path: Path, dimension_units: str
):
    from hydropower_forecasting.data.gridded_hydromet_silver import _resolve_time_axis

    dataset = xr.Dataset(
        coords={
            "Z1": np.array([1, 2], dtype=np.int32),
            "latitude": [-0.5, 0.5],
            "longitude": [0.5, 1.5],
        }
    )
    if dimension_units:
        dataset["Z1"].attrs["units"] = dimension_units
    record = {
        "raw_path": tmp_path / "piscop_indexed.nc",
        "manifest": {
            "dataset_id": "senamhi_piscop_v3_daily_precipitation",
            "coverage": {
                "received_start": "1981-01-01",
                "received_end": "1981-01-02",
                "time_count": 2,
            },
        },
    }

    times, status = _resolve_time_axis(
        dataset,
        record,
        "Z1",
        allow_manifest_daily_fallback=True,
    )

    assert status == "MANIFEST_DAILY_AXIS_FALLBACK_HOLD"
    assert times.equals(pd.date_range("1981-01-01", periods=2, freq="D", tz="UTC"))


def test_non_cf_numeric_dimension_does_not_fallback_for_unapproved_sources(tmp_path: Path):
    from hydropower_forecasting.data.gridded_hydromet_silver import _resolve_time_axis

    dataset = xr.Dataset(coords={"Z1": np.array([1, 2], dtype=np.int32)})
    record = {
        "raw_path": tmp_path / "other.nc",
        "manifest": {"dataset_id": "era5_land_reanalysis", "coverage": {}},
    }

    with pytest.raises(GriddedHydrometError, match="restricted to the acquired PISCOp v3 product"):
        _resolve_time_axis(
            dataset,
            record,
            "Z1",
            allow_manifest_daily_fallback=True,
        )


def test_spatial_weight_bbox_prefilter_is_exactly_equivalent_to_full_grid_scan():
    from pyproj import Geod
    from shapely.geometry import Polygon, box

    from hydropower_forecasting.data.gridded_hydromet_silver import (
        _ascending_edges,
        _geodesic_area,
        _spatial_weights,
    )

    latitude = np.array([2.0, 1.0, 0.0, -1.0, -2.0])
    longitude = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
    geometry = Polygon([
        (-0.65, -0.75),
        (1.35, -0.45),
        (1.10, 1.55),
        (-0.40, 1.20),
        (-0.65, -0.75),
    ])

    actual = _spatial_weights(latitude, longitude, geometry)

    lat_order, lat_edges = _ascending_edges(latitude, "latitude")
    lon_values = ((longitude + 180.0) % 360.0) - 180.0
    lon_order, lon_edges = _ascending_edges(lon_values, "longitude")
    geod = Geod(ellps="WGS84")
    basin_area = _geodesic_area(geometry, geod)
    y_expected = []
    x_expected = []
    weights_expected = []
    min_x, min_y, max_x, max_y = geometry.bounds

    # Brute-force reference implementation of the previous full-grid scan.
    for sorted_y, original_y in enumerate(lat_order):
        y0 = max(-90.0, float(lat_edges[sorted_y]))
        y1 = min(90.0, float(lat_edges[sorted_y + 1]))
        if y1 <= min_y or y0 >= max_y:
            continue
        for sorted_x, original_x in enumerate(lon_order):
            x0 = max(-180.0, float(lon_edges[sorted_x]))
            x1 = min(180.0, float(lon_edges[sorted_x + 1]))
            if x1 <= min_x or x0 >= max_x:
                continue
            cell = box(x0, y0, x1, y1)
            if not geometry.intersects(cell):
                continue
            area = _geodesic_area(geometry.intersection(cell), geod)
            if area > 0:
                y_expected.append(int(original_y))
                x_expected.append(int(original_x))
                weights_expected.append(area)

    y_actual, x_actual, weights_actual, actual_basin_area, actual_grid_coverage = actual
    assert np.array_equal(y_actual, np.asarray(y_expected, dtype=int))
    assert np.array_equal(x_actual, np.asarray(x_expected, dtype=int))
    np.testing.assert_allclose(weights_actual, np.asarray(weights_expected), rtol=0, atol=1e-6)
    assert actual_basin_area == pytest.approx(basin_area, rel=0, abs=1e-6)
    assert actual_grid_coverage == pytest.approx(
        min(1.0, sum(weights_expected) / basin_area),
        rel=1e-14,
        abs=1e-14,
    )
