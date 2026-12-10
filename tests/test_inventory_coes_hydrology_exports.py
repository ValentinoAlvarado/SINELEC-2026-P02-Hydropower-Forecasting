from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from scripts.inventory_coes_hydrology_exports import inventory


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_inventory_verifies_five_source_exports_and_csv_sheets(tmp_path: Path):
    root = tmp_path
    xlsx_dir = root / "data/raw/coes/hydrology/xlsx"
    csv_dir = root / "data/raw/coes/hydrology/csv"
    xlsx_dir.mkdir(parents=True)
    csv_dir.mkdir(parents=True)
    files = []
    stems = [
        "2018-2021_Caudal", "2022-2026_Caudal",
        "2019-2020_Volumen", "2021-2023_Volumen", "2024-2026_Volumen",
    ]
    for stem in stems:
        source = xlsx_dir / f"{stem}.xlsx"
        source.write_bytes(f"xlsx:{stem}".encode())
        output = csv_dir / f"{stem}__Datos.csv"
        output.write_text("Fecha,Empresa,Valor\n2020-01-01,A,1.5\n2020-01-02,A,2.0\n", encoding="utf-8-sig")
        files.append({
            "source_filename": source.name,
            "preserved_original_path": str(source),
            "source_sha256": sha256(source),
            "sheets": [{
                "sheet_name": "Datos", "csv_path": str(output),
                "csv_sha256": sha256(output),
            }],
        })
    manifest = root / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")

    report = inventory(manifest, root / "inventory", root)

    assert report["status"] == "INVENTORY_COMPLETED"
    assert report["source_file_count"] == 5
    assert report["sheet_count"] == 5
    assert report["xlsx_originals_verified"] == 5
    assert report["csv_sheets_verified"] == 5
    assert report["caudal_candidate_data_rows"] == 4
    assert report["volumen_candidate_data_rows"] == 6
    assert report["status_training_authorized"] == False
    assert (root / "inventory/coes_hydrology_raw_inventory.json").is_file()
    assert (root / "inventory/coes_hydrology_sheet_inventory.csv").is_file()


def test_inventory_flags_missing_csv_and_hash_mismatch(tmp_path: Path):
    root = tmp_path
    xlsx = root / "data/raw/coes/hydrology/xlsx/2018-2021_Caudal.xlsx"
    xlsx.parent.mkdir(parents=True)
    xlsx.write_bytes(b"original")
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"files": [{
        "source_filename": xlsx.name,
        "preserved_original_path": str(xlsx),
        "source_sha256": "wrong-hash",
        "sheets": [{"sheet_name": "missing", "csv_path": str(root / "missing.csv"), "csv_sha256": "x"}],
    }]}), encoding="utf-8")

    report = inventory(manifest, root / "inventory", root)

    assert report["status"] == "INVENTORY_COMPLETED_WITH_INTEGRITY_HOLDS"
    assert report["missing_csv_files"] == ["missing.csv"]
    assert {x["kind"] for x in report["hash_errors"]} == {"xlsx_sha256_mismatch"}
    assert len(report["missing_expected_files"]) == 4


def test_missing_conversion_manifest_is_reported_not_crashed(tmp_path: Path):
    report = inventory(tmp_path / "not-found.json", tmp_path / "inventory", tmp_path)
    assert report["status"] == "CONVERSION_MANIFEST_NOT_FOUND"
    assert len(report["missing_expected_files"]) == 5
