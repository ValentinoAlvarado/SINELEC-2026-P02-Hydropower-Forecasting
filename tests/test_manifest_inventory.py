from __future__ import annotations
import hashlib
import json
from pathlib import Path

from hydropower_forecasting.data.manifest_inventory import discover_bronze_assets


def _record(path: Path) -> dict:
    payload = path.read_bytes()
    return {"path": str(path.relative_to(path.parents[2]).as_posix()), "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}


def test_discovers_single_raw_manifest_outside_external_folder(tmp_path: Path) -> None:
    root = tmp_path
    raw = root / "data/raw/pisco/PISCOp_d.nc"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"netcdf-placeholder")
    manifest = root / "data/manifests/pisco/piscop_v3_daily.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "source_id": "senamhi_piscop_v3_daily_precipitation",
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "raw": {"relative_path": "data/raw/pisco/PISCOp_d.nc",
                "bytes": raw.stat().st_size,
                "sha256": hashlib.sha256(raw.read_bytes()).hexdigest()},
        "license": {"status": "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY"},
    }), encoding="utf-8")
    assets = discover_bronze_assets(root)
    assert len(assets) == 1
    assert assets[0]["status"] == "ACQUIRED"
    assert assets[0]["license_status"] == "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY"


def test_discovers_each_component_in_multifile_manifest(tmp_path: Path) -> None:
    root = tmp_path
    raw_dir = root / "data/raw/pisco_arnovic_v1_1"
    raw_dir.mkdir(parents=True)
    components = {}
    for name, payload in (("flow.nc", b"flow"), ("rivers.gpkg", b"rivers")):
        path = raw_dir / name
        path.write_bytes(payload)
        components[name] = {"path": f"data/raw/pisco_arnovic_v1_1/{name}",
                            "bytes": len(payload),
                            "sha256": hashlib.sha256(payload).hexdigest()}
    manifest = root / "data/manifests/pisco_arnovic/pisco_arnovic_daily.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "source_id": "pisco_arnovic_v1_1",
        "dataset_id": "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow",
        "components": components,
    }), encoding="utf-8")
    assets = discover_bronze_assets(root)
    assert len(assets) == 2
    assert all(item["status"] == "ACQUIRED" for item in assets)
    assert {item["component"] for item in assets} == {"flow.nc", "rivers.gpkg"}


def test_missing_or_tampered_asset_remains_hold(tmp_path: Path) -> None:
    root = tmp_path
    manifest = root / "data/manifests/pisco/source.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "source_id": "senamhi_piscop_v3_daily_precipitation",
        "raw": {"relative_path": "data/raw/missing.nc", "bytes": 5, "sha256": "0" * 64},
    }), encoding="utf-8")
    assets = discover_bronze_assets(root)
    assert len(assets) == 1
    assert assets[0]["status"] == "HOLD"
