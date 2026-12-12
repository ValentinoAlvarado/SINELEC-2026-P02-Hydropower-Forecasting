from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts.inventory_coes_hydrology_exports import inventory


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fixture(root: Path) -> Path:
    xlsx_dir = root / "data/raw/coes/hydrology/xlsx"
    csv_dir = root / "data/raw/coes/hydrology/csv"
    xlsx_dir.mkdir(parents=True)
    csv_dir.mkdir(parents=True)
    stems = [
        "2018-2021_Caudal", "2022-2026_Caudal",
        "2018-2020_Volumen", "2021-2023_Volumen", "2024-2026_Volumen",
    ]
    files = []
    for stem in stems:
        source = xlsx_dir / f"{stem}.xlsx"
        source.write_bytes(f"fake-xlsx-bytes:{stem}".encode())
        output = csv_dir / f"{stem}__Datos.csv"
        output.write_text(
            "Fecha,Empresa,Valor\n2020-01-01,A,1.5\n2020-01-02,A,2.0\n",
            encoding="utf-8-sig",
        )
        numeric_cells = output.with_name(f"{output.stem}__numeric_cells.csv")
        numeric_cells.write_text(
            "row_index_zero_based,column_index_zero_based,cell_type\n",
            encoding="utf-8",
        )
        files.append({
            "source_filename": source.name,
            "preserved_original_path": str(source),
            "source_sha256": sha256(source),
            "sheets": [{
                "sheet_name": "Datos",
                "csv_path": str(output),
                "csv_sha256": sha256(output),
                "numeric_cells_path": str(numeric_cells),
                "numeric_cells_sha256": sha256(numeric_cells),
                "numeric_cell_count": 0,
            }],
        })
    manifest = root / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")
    return manifest


def test_inventory_verifies_five_source_exports_and_csv_sheets(tmp_path: Path):
    manifest = make_fixture(tmp_path)
    report = inventory(manifest, tmp_path / "inventory", tmp_path)
    assert report["status"] == "INVENTORY_COMPLETED"
    assert report["source_file_count"] == 5
    assert report["sheet_count"] == 5
    assert report["xlsx_originals_verified"] == 5
    assert report["csv_sheets_verified"] == 5
    assert report["caudal_candidate_data_rows"] == 4
    assert report["volumen_candidate_data_rows"] == 6
    assert report["training_authorized"] is False
    assert (tmp_path / "inventory/coes_hydrology_raw_inventory.json").is_file()
    assert (tmp_path / "inventory/coes_hydrology_sheet_inventory.csv").is_file()


def test_inventory_reports_missing_csv_and_hash_mismatch(tmp_path: Path):
    manifest = make_fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    corrupt_csv = Path(data["files"][0]["sheets"][0]["csv_path"])
    corrupt_csv.write_text("different content\n", encoding="utf-8")
    data["files"][1]["sheets"][0]["csv_path"] = str(tmp_path / "missing.csv")
    manifest.write_text(json.dumps(data), encoding="utf-8")
    report = inventory(manifest, tmp_path / "inventory", tmp_path)
    assert report["status"] == "INVENTORY_COMPLETED_WITH_INTEGRITY_HOLDS"
    assert len(report["missing_csv_files"]) == 1
    assert any(x["kind"] == "csv_sha256_mismatch" for x in report["hash_errors"])


def test_missing_conversion_manifest_is_reported_not_crashed(tmp_path: Path):
    report = inventory(tmp_path / "not-found.json", tmp_path / "inventory", tmp_path)
    assert report["status"] == "CONVERSION_MANIFEST_NOT_FOUND"
    assert len(report["missing_expected_files"]) == 5


def test_inventory_requires_numeric_cell_sidecar_integrity(tmp_path: Path):
    manifest = make_fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    sidecar = Path(data["files"][0]["sheets"][0]["numeric_cells_path"])
    sidecar.write_text("tampered\\n", encoding="utf-8")
    report = inventory(manifest, tmp_path / "inventory", tmp_path)

    assert report["status"] == "INVENTORY_COMPLETED_WITH_INTEGRITY_HOLDS"
    assert report["numeric_cell_sidecars_verified"] == 4
    assert any(
        item["kind"] == "numeric_cell_type_sidecar_sha256_mismatch"
        for item in report["hash_errors"]
    )
