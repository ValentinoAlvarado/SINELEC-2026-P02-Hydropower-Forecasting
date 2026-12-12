from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
import xarray as xr

from scripts.build_piscop_basin_silver_parquet import build_silver


def _source(root: Path) -> tuple[Path, Path, Path]:
    raw = root / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc"
    raw.parent.mkdir(parents=True)
    values = np.array([
        [[1.0, 2.0], [3.0, 4.0]],
        [[2.0, 3.0], [4.0, 5.0]],
    ], dtype=np.float32)
    dataset = xr.Dataset(
        data_vars={
            "precipitation": (
                ("Z1", "latitude", "longitude"),
                values,
                {"units": "mm", "long_name": "Daily precipitation"},
            )
        },
        coords={
            "latitude": [-0.5, 0.5],
            "longitude": [0.5, 1.5],
        },
    )
    dataset.to_netcdf(raw)
    manifest = {
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "source_id": "senamhi_piscop_v3_daily_precipitation",
        "provider": "SENAMHI / Figshare",
        "product": "PISCOp v3.0 daily precipitation",
        "figshare_version": 2,
        "source_record_url": "https://doi.org/10.6084/m9.figshare.32411886.v2",
        "license": {
            "name": "CC0 platform-policy fallback",
            "status": "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY",
            "explicit_record_license": False,
        },
        "coverage": {
            "time_coordinate": "Z1",
            "time_axis_basis": "FIGSHARE_SENAMHI_PRODUCT_CATALOGUE_LAYER_COUNT_FALLBACK",
            "received_start": "1981-01-01",
            "received_end": "1981-01-02",
            "time_count": 2,
        },
        "raw": {
            "relative_path": "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc",
            "bytes": raw.stat().st_size,
            "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        },
        "temporal_availability": {
            "availability_status": "HISTORICAL_PRODUCT_VINTAGE_NOT_VERIFIED"
        },
    }
    manifest_path = root / "data/manifests/pisco/piscop_v3_daily.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    polygon = {
        "type": "Feature",
        "properties": {
            "aoi_id": "ana_pfafstetter_l8_01",
            "entity_id": "basin:01",
            "basin_id": "01",
            "crosswalk_status": "VALIDATED",
            "crosswalk_id": "ANA_IDEP_PFAFSTETTER_L8:01",
            "crosswalk_version": "ANA_IDEP_PFAFSTETTER_L8_v1",
            "crosswalk_evidence_ref": "ana_manifest#layer=8&code=01",
            "entity_mapping_method": "official_basin_polygon_v1",
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[0, -1], [2, -1], [2, 1], [0, 1], [0, -1]]],
        },
    }
    aoi = root / "basins.geojson"
    aoi.write_text(
        json.dumps({"type": "FeatureCollection", "features": [polygon]}),
        encoding="utf-8",
    )
    return raw, manifest_path, aoi


def test_build_piscop_parquet_uses_manifest_axis_and_preserves_holds(tmp_path):
    _, manifest, aoi = _source(tmp_path)
    result = build_silver(
        manifest_path=manifest,
        aoi_path=aoi,
        repo_root=tmp_path,
        output_dir=tmp_path / "silver",
        chunk_days=1,
        expected_aoi_count=1,
        expected_time_count=2,
    )
    assert result["status"] == "BUILT"
    assert result["rows"] == 2
    assert result["training_authorized"] is False
    partition = Path(result["output_dir"]) / "year=1981" / "part-00000.parquet"
    frame = pq.read_table(partition).to_pandas().sort_values("observed_at")
    assert frame["precipitation_mm"].tolist() == pytest.approx([2.5, 3.5])
    assert set(frame["quality_flag"]) == {"HOLD_TIME_AXIS_FALLBACK_AND_INFERRED_LICENSE"}
    assert frame["source_license_eligible"].eq(False).all()
    assert frame["available_at"].isna().all()
    assert frame["retrospective_product"].all()
    assert frame["training_authorized"].eq(False).all()

    reused = build_silver(
        manifest_path=manifest,
        aoi_path=aoi,
        repo_root=tmp_path,
        output_dir=tmp_path / "silver",
        chunk_days=1,
        expected_aoi_count=1,
        expected_time_count=2,
    )
    assert reused["status"] == "REUSED"


def test_piscop_rejects_raw_checksum_mismatch(tmp_path):
    raw, manifest, aoi = _source(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["raw"]["sha256"] = "f" * 64
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        build_silver(
            manifest_path=manifest,
            aoi_path=aoi,
            repo_root=tmp_path,
            output_dir=tmp_path / "silver",
            expected_aoi_count=1,
            expected_time_count=2,
        )


def test_negative_precipitation_is_held_and_out_of_grid_basin_is_retained(tmp_path):
    raw, manifest, aoi_path = _source(tmp_path)
    with xr.open_dataset(raw) as opened:
        dataset = opened.load()
    values = dataset["precipitation"].values.copy()
    values[0, 0, 0] = -1.0
    dataset["precipitation"] = (
        ("Z1", "latitude", "longitude"),
        values,
        {"units": "mm", "long_name": "Daily precipitation"},
    )
    dataset.to_netcdf(raw, mode="w")
    manifest_body = json.loads(manifest.read_text(encoding="utf-8"))
    manifest_body["raw"]["bytes"] = raw.stat().st_size
    manifest_body["raw"]["sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(manifest_body), encoding="utf-8")

    aoi_body = json.loads(aoi_path.read_text(encoding="utf-8"))
    aoi_body["features"].append({
        "type": "Feature",
        "properties": {
            "aoi_id": "ana_pfafstetter_l8_99",
            "entity_id": "basin:99",
            "basin_id": "99",
            "crosswalk_status": "VALIDATED",
            "crosswalk_id": "ANA_IDEP_PFAFSTETTER_L8:99",
            "crosswalk_version": "ANA_IDEP_PFAFSTETTER_L8_v1",
            "crosswalk_evidence_ref": "ana_manifest#layer=8&code=99",
            "entity_mapping_method": "official_basin_polygon_v1",
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[20, 20], [22, 20], [22, 22], [20, 22], [20, 20]]],
        },
    })
    aoi_path.write_text(json.dumps(aoi_body), encoding="utf-8")

    result = build_silver(
        manifest_path=manifest,
        aoi_path=aoi_path,
        repo_root=tmp_path,
        output_dir=tmp_path / "silver_qc",
        chunk_days=1,
        expected_aoi_count=2,
        expected_time_count=2,
    )
    assert result["status"] == "BUILT"
    assert result["rows"] == 4
    partition = Path(result["output_dir"]) / "year=1981" / "part-00000.parquet"
    frame = pq.read_table(partition).to_pandas()
    negative_day = frame.loc[
        (frame["basin_id"] == "01")
        & (frame["observed_at"] == pd.Timestamp("1981-01-01", tz="UTC"))
    ].iloc[0]
    assert pd.isna(negative_day["precipitation_mm"])
    assert negative_day["quality_flag"] == "HOLD_NEGATIVE_SOURCE_PRECIPITATION"
    assert int(negative_day["n_negative_grid_cells"]) == 1

    outside = frame.loc[frame["basin_id"] == "99"]
    assert len(outside) == 2
    assert outside["quality_flag"].eq("HOLD_NO_GRID_INTERSECTION").all()
    assert outside["precipitation_mm"].isna().all()
    assert outside["n_grid_cells_intersecting_aoi"].eq(0).all()

    output_manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert output_manifest["basins_without_grid_intersection"] == 1
    assert output_manifest["basin_days_with_negative_precipitation_cells"] == 1


def test_relative_raw_manifest_path_is_resolved_under_repo_root_not_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """A same-named CWD file must never shadow a repo_root-relative RAW path."""
    raw, manifest, aoi = _source(tmp_path)

    other_cwd = tmp_path / "unrelated_working_directory"
    decoy = other_cwd / "data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc"
    decoy.parent.mkdir(parents=True)
    decoy.write_bytes(b"not the manifest source")
    monkeypatch.chdir(other_cwd)

    result = build_silver(
        manifest_path=manifest,
        aoi_path=aoi,
        repo_root=tmp_path,
        output_dir=tmp_path / "silver_cwd_isolation",
        chunk_days=1,
        expected_aoi_count=1,
        expected_time_count=2,
    )

    assert result["status"] == "BUILT"
    output_manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert output_manifest["inputs"][0]["raw_sha256"] == hashlib.sha256(raw.read_bytes()).hexdigest()
