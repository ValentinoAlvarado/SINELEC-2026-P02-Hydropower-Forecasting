from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest
from netCDF4 import Dataset

from scripts.build_pisco_arnovic_silver import build_silver


def _make_source(root: Path) -> tuple[Path, Path]:
    raw_dir = root / "data/raw/pisco_arnovic_v1_1"
    manifest_dir = root / "data/manifests/pisco_arnovic"
    raw_dir.mkdir(parents=True)
    manifest_dir.mkdir(parents=True)
    raw = raw_dir / "PISCO_ARNOVIC_v1.1.nc"
    with Dataset(raw, "w", format="NETCDF4") as dataset:
        dataset.createDimension("time", 2)
        dataset.createDimension("comid", 2)
        time = dataset.createVariable("time", "i8", ("time",))
        time.units = "seconds since 1970-01-01 00:00:00+00:00"
        time.calendar = "gregorian"
        time[:] = [pd.Timestamp("1981-01-01", tz="UTC").timestamp(),
                   pd.Timestamp("1981-01-02", tz="UTC").timestamp()]
        comid = dataset.createVariable("comid", "i8", ("comid",))
        comid[:] = [1001, 1002]
        flow = dataset.createVariable("flow", "f4", ("time", "comid"), fill_value=-9999.0)
        flow.units = "m3/s"
        flow.long_name = "Daily discharge by COMID"
        flow[:] = [[-1.25, 2.0], [0.0, 4.0]]

    sha = hashlib.sha256(raw.read_bytes()).hexdigest()
    manifest = {
        "dataset_id": "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow",
        "source_id": "pisco_arnovic_v1_1",
        "provider": "SENAMHI / HydroShare",
        "source_record_url": "https://example.invalid/pisco-arnovic",
        "hydrology_product_class": "HYDROLOGICAL_MODEL_SIMULATION",
        "components": {
            raw.name: {"path": str(raw), "bytes": raw.stat().st_size, "sha256": sha}
        },
        "validation": {
            raw.name: {
                "variables": {
                    "flow": {
                        "finite_value_count": 4,
                        "negative_value_count": 1,
                    }
                }
            }
        },
    }
    manifest_path = manifest_dir / "pisco_arnovic_daily.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return raw_dir, manifest_path


def test_build_silver_preserves_negative_values_and_is_reusable(tmp_path):
    raw_dir, manifest_path = _make_source(tmp_path)
    result = build_silver(
        raw_dir=raw_dir,
        manifest_path=manifest_path,
        output_dir=tmp_path / "silver",
        chunk_days=1,
        expected_time_count=2,
        expected_comid_count=2,
        expected_start="1981-01-01",
        expected_end="1981-01-02",
    )
    assert result["status"] == "BUILT"
    assert result["rows"] == 4
    assert result["negative_value_count"] == 1
    assert result["training_authorized"] is False

    manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert manifest["modelled_not_observed"] is True
    assert manifest["comid_to_plant_crosswalk"] == "NOT_VALIDATED"
    assert manifest["negative_value_policy"] == "PRESERVED_AND_FLAGGED_NO_CLIPPING"
    assert manifest["time_start"].startswith("1981-01-01")

    partition = Path(result["output_dir"]) / "year=1981" / "part-00000.parquet"
    frame = pq.read_table(partition).to_pandas().sort_values(["observed_at", "comid"])
    negative = frame.loc[frame["simulated_discharge_m3_s"] < 0].iloc[0]
    assert negative["simulated_discharge_m3_s"] == pytest.approx(-1.25)
    assert int(negative["quality_code"]) == 1
    assert frame["modelled_not_observed"].all()
    assert frame["unit"].unique().tolist() == ["m3/s"]

    reused = build_silver(
        raw_dir=raw_dir,
        manifest_path=manifest_path,
        output_dir=tmp_path / "silver",
        chunk_days=1,
        expected_time_count=2,
        expected_comid_count=2,
        expected_start="1981-01-01",
        expected_end="1981-01-02",
    )
    assert reused["status"] == "REUSED"


def test_manifest_checksum_mismatch_stops_silver(tmp_path):
    raw_dir, manifest_path = _make_source(tmp_path)
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["components"]["PISCO_ARNOVIC_v1.1.nc"]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        build_silver(
            raw_dir=raw_dir,
            manifest_path=manifest_path,
            output_dir=tmp_path / "silver",
            expected_time_count=2,
            expected_comid_count=2,
            expected_start="1981-01-01",
            expected_end="1981-01-02",
        )
