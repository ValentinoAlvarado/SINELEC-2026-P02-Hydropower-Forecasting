from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import yaml

from hydropower_forecasting.data import coes_hydrology_workflow as workflow


def test_converter_console_output_is_accepted_without_json(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        workflow.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="[CONVERT] 2018-2021_Caudal.xlsx\nCONVERSION COMPLETED\n",
            stderr="",
        ),
    )

    result = workflow._run(
        ["python", "scripts/convert_coes_hydrology_xlsx_to_csv.py"],
        tmp_path,
        (0,),
        parse_json=False,
    )

    assert result["status"] == "COMMAND_COMPLETED"
    assert "CONVERSION COMPLETED" in result["stdout_tail"]


def test_hydrology_workflow_reuses_conversion_manifest_and_writes_hold_report(
    monkeypatch, tmp_path: Path
):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/inventory_coes_hydrology_exports.py").write_text("# mock", encoding="utf-8")
    (tmp_path / "scripts/build_coes_hydrology_daily_long.py").write_text("# mock", encoding="utf-8")
    (tmp_path / "manifests").mkdir()
    conversion_manifest = tmp_path / "manifests/conversion.json"
    originals = tmp_path / "data/raw/coes/hydrology/xlsx"
    csv_dir = tmp_path / "data/raw/coes/hydrology/csv"
    originals.mkdir(parents=True)
    csv_dir.mkdir(parents=True)
    source_files = []
    for stem in sorted(workflow.EXPECTED_WORKBOOK_STEMS):
        filename = f"{stem}.xlsx"
        original = originals / filename
        original.write_bytes(f"source:{stem}".encode("utf-8"))
        csv_path = csv_dir / f"{stem}__sheet.csv"
        csv_path.write_text("date,value\n2020-01-01,1\n", encoding="utf-8")
        numeric_cells_path = csv_path.with_name(f"{csv_path.stem}__numeric_cells.csv")
        numeric_cells_path.write_text(
            "row_index_zero_based,column_index_zero_based,cell_type\n", encoding="utf-8"
        )
        source_files.append({
            "source_filename": filename,
            "preserved_original_path": str(original),
            "source_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
            "sheets": [{
                "sheet_name": "sheet",
                "csv_path": str(csv_path),
                "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                "numeric_cells_path": str(numeric_cells_path),
                "numeric_cells_sha256": hashlib.sha256(numeric_cells_path.read_bytes()).hexdigest(),
                "numeric_cell_count": 0,
            }],
        })
    conversion_manifest.write_text(
        json.dumps({"files": source_files}), encoding="utf-8"
    )
    config = {
        "source_dir": "missing_download_directory",
        "conversion_manifest": "manifests/conversion.json",
        "inventory_dir": "interim/inventory",
        "daily_output_dir": "interim/daily",
        "workflow_report": "outputs/workflow.json",
    }
    config_path = tmp_path / "workflow.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    inventory_json = tmp_path / "interim/inventory/coes_hydrology_raw_inventory.json"
    daily_manifest = tmp_path / "interim/daily/coes_hydrology_daily_build_manifest.json"

    def fake_run(command, root, accepted_codes, *, parse_json=True):
        if "inventory_coes_hydrology_exports.py" in command[1]:
            inventory_json.parent.mkdir(parents=True, exist_ok=True)
            inventory_json.write_text(json.dumps({
                "status": "INVENTORY_COMPLETED",
                "source_file_count": 5,
                "sheet_count": 12,
                "xlsx_originals_verified": 5,
                "csv_sheets_verified": 12,
            }), encoding="utf-8")
            return {"status": "INVENTORY_COMPLETED"}
        if "build_coes_hydrology_daily_long.py" in command[1]:
            daily_manifest.parent.mkdir(parents=True, exist_ok=True)
            daily_manifest.write_text(json.dumps({
                "status": "BUILT_CANDIDATE",
                "datasets": [{"variable": "caudal", "rows": 10}],
                "gold_authorized": False,
                "training_authorized": False,
            }), encoding="utf-8")
            return {"status": "BUILT_CANDIDATE"}
        raise AssertionError(command)

    monkeypatch.setattr(workflow, "_run", fake_run)
    result = workflow.run_coes_hydrology_workflow(tmp_path, config_path)

    assert result["status"] == "BUILT_CANDIDATE"
    assert result["conversion"]["status"] == "REUSED_EXISTING_CONVERSION_MANIFEST"
    assert result["inventory_report"]["sheet_count"] == 12
    assert result["daily_build"]["datasets"][0]["variable"] == "caudal"
    assert result["source_policy"]["gold_authorized"] is False
    assert result["source_policy"]["training_authorized"] is False
    assert (tmp_path / "outputs/workflow.json").is_file()


def test_daily_manifest_reuse_requires_source_output_and_duplicate_audit_checksums(
    tmp_path: Path,
):
    output = tmp_path / "daily/coes_hydrology_caudal_daily_long.csv.gz"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"daily-source-native-candidate")

    conversion_manifest = tmp_path / "conversion_manifest.json"
    conversion_manifest.write_text(json.dumps({"files": []}), encoding="utf-8")
    conversion_sha = hashlib.sha256(conversion_manifest.read_bytes()).hexdigest()

    manifest_path = tmp_path / "daily/coes_hydrology_daily_build_manifest.json"
    dataset = {
        "variable": "caudal",
        "rows": 10,
        "output_path": str(output),
        "output_bytes": output.stat().st_size,
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }
    # A pre-audit manifest must not be reused, even when its Parquet/CSV output
    # and source-conversion hashes are intact.
    manifest_path.write_text(json.dumps({
        "status": "BUILT_CANDIDATE",
        "conversion_manifest_sha256": conversion_sha,
        "datasets": [dataset],
        "gold_authorized": False,
        "training_authorized": False,
    }), encoding="utf-8")
    assert workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    ) is None

    audit_path = tmp_path / "daily/duplicate_reconciliation/caudal_duplicates.csv"
    audit_path.parent.mkdir(parents=True)
    audit_path.write_text(
        "observation_date,measurement_point_code,occurrence_count,"
        "extra_duplicate_rows,reconciliation_status,unique_numeric_values_json,"
        "source_lineage_json\n",
        encoding="utf-8-sig",
    )
    dataset.update({
        "duplicate_reconciliation_report": str(audit_path),
        "duplicate_reconciliation_report_sha256": hashlib.sha256(
            audit_path.read_bytes()
        ).hexdigest(),
        "duplicate_key_groups": 0,
        "source_rows_deduplicated": 0,
    })
    manifest_path.write_text(json.dumps({
        "status": "BUILT_CANDIDATE",
        "conversion_manifest_sha256": conversion_sha,
        "datasets": [dataset],
        "gold_authorized": False,
        "training_authorized": False,
    }), encoding="utf-8")

    reusable = workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    )
    assert reusable is not None
    assert reusable["execution_status"] == "REUSED_VALID_DAILY_MANIFEST"

    output.write_bytes(b"changed-after-build")
    assert workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    ) is None

    output.write_bytes(b"daily-source-native-candidate")
    audit_path.write_text(audit_path.read_text(encoding="utf-8-sig") + "bad\n", encoding="utf-8-sig")
    assert workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    ) is None

    audit_path.write_text(
        "observation_date,measurement_point_code,occurrence_count,"
        "extra_duplicate_rows,reconciliation_status,unique_numeric_values_json,"
        "source_lineage_json\n",
        encoding="utf-8-sig",
    )
    dataset["duplicate_reconciliation_report_sha256"] = hashlib.sha256(
        audit_path.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps({
        "status": "BUILT_CANDIDATE",
        "conversion_manifest_sha256": conversion_sha,
        "datasets": [dataset],
        "gold_authorized": False,
        "training_authorized": False,
    }), encoding="utf-8")

    conversion_manifest.write_text(
        json.dumps({"files": [{"changed": True}]}), encoding="utf-8"
    )
    assert workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    ) is None

def test_workflow_rebuilds_stale_conversion_manifest_from_local_originals(
    monkeypatch, tmp_path: Path
):
    root = tmp_path
    source_dir = root / "Downloads/COES"
    source_dir.mkdir(parents=True)
    for stem in sorted(workflow.EXPECTED_WORKBOOK_STEMS):
        (source_dir / f"{stem}.xlsx").write_bytes(f"download-{stem}".encode("utf-8"))

    scripts = root / "scripts"
    scripts.mkdir()
    for name in (
        "convert_coes_hydrology_xlsx_to_csv.py",
        "inventory_coes_hydrology_exports.py",
        "build_coes_hydrology_daily_long.py",
    ):
        (scripts / name).write_text("# fixture entry point\n", encoding="utf-8")

    conversion_manifest = root / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    conversion_manifest.parent.mkdir(parents=True)
    conversion_manifest.write_text(json.dumps({"files": []}), encoding="utf-8")
    config = {
        "source_dir": str(source_dir),
        "conversion_manifest": str(conversion_manifest),
        "inventory_dir": "data/interim/coes/hydrology_raw_inventory",
        "daily_output_dir": "data/interim/coes/hydrology_daily",
        "workflow_report": "outputs/coes_hydrology_ingestion/workflow_report.json",
    }
    config_path = root / "configs/coes_hydrology_manual_exports.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    calls = []

    def fake_run(command, cwd, accepted_codes, *, parse_json=True):
        script_name = Path(command[1]).name
        calls.append(script_name)
        if script_name == "convert_coes_hydrology_xlsx_to_csv.py":
            raw_xlsx = root / "data/raw/coes/hydrology/xlsx"
            raw_csv = root / "data/raw/coes/hydrology/csv"
            raw_xlsx.mkdir(parents=True)
            raw_csv.mkdir(parents=True)
            records = []
            for stem in sorted(workflow.EXPECTED_WORKBOOK_STEMS):
                filename = f"{stem}.xlsx"
                original = raw_xlsx / filename
                original.write_bytes((source_dir / filename).read_bytes())
                csv_path = raw_csv / f"{stem}__sheet.csv"
                csv_path.write_text("date,value\n2020-01-01,1\n", encoding="utf-8")
                numeric_cells_path = csv_path.with_name(f"{csv_path.stem}__numeric_cells.csv")
                numeric_cells_path.write_text(
                    "row_index_zero_based,column_index_zero_based,cell_type\n", encoding="utf-8"
                )
                records.append({
                    "source_filename": filename,
                    "preserved_original_path": str(original),
                    "source_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
                    "sheets": [{
                        "sheet_name": "sheet",
                        "csv_path": str(csv_path),
                        "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                        "numeric_cells_path": str(numeric_cells_path),
                        "numeric_cells_sha256": hashlib.sha256(numeric_cells_path.read_bytes()).hexdigest(),
                        "numeric_cell_count": 0,
                    }],
                })
            conversion_manifest.write_text(
                json.dumps({"files": records}), encoding="utf-8"
            )
            return {"status": "COMMAND_COMPLETED"}
        if script_name == "inventory_coes_hydrology_exports.py":
            inventory_dir = root / "data/interim/coes/hydrology_raw_inventory"
            inventory_dir.mkdir(parents=True)
            (inventory_dir / "coes_hydrology_raw_inventory.json").write_text(
                json.dumps({
                    "status": "INVENTORY_COMPLETED",
                    "source_file_count": 5,
                    "sheet_count": 5,
                    "xlsx_originals_verified": 5,
                    "csv_sheets_verified": 5,
                }),
                encoding="utf-8",
            )
            return {"status": "INVENTORY_COMPLETED"}
        if script_name == "build_coes_hydrology_daily_long.py":
            daily_dir = root / "data/interim/coes/hydrology_daily"
            daily_dir.mkdir(parents=True)
            (daily_dir / "coes_hydrology_daily_build_manifest.json").write_text(
                json.dumps({
                    "status": "BUILT_WITH_DUPLICATE_RECONCILIATION_HOLD",
                    "datasets": [{"variable": "caudal", "rows": 10}],
                    "gold_authorized": False,
                    "training_authorized": False,
                }),
                encoding="utf-8",
            )
            return {"status": "BUILT_WITH_DUPLICATE_RECONCILIATION_HOLD"}
        raise AssertionError(command)

    monkeypatch.setattr(workflow, "_run", fake_run)
    result = workflow.run_coes_hydrology_workflow(root, config_path)

    assert calls == [
        "convert_coes_hydrology_xlsx_to_csv.py",
        "inventory_coes_hydrology_exports.py",
        "build_coes_hydrology_daily_long.py",
    ]
    assert result["conversion"]["status"] == "REBUILT_AND_VERIFIED"
    assert result["status"] == "BUILT_WITH_DUPLICATE_RECONCILIATION_HOLD"
    assert Path(result["conversion"]["previous_manifest_backup"]).is_file()
    assert result["source_policy"]["gold_authorized"] is False
    assert result["source_policy"]["training_authorized"] is False


def test_conversion_manifest_requires_all_five_originals_and_csv_checksums(tmp_path: Path):
    originals = tmp_path / "data/raw/coes/hydrology/xlsx"
    csv_dir = tmp_path / "data/raw/coes/hydrology/csv"
    originals.mkdir(parents=True)
    csv_dir.mkdir(parents=True)
    files = []
    for stem in sorted(workflow.EXPECTED_WORKBOOK_STEMS):
        name = f"{stem}.xlsx"
        xlsx = originals / name
        xlsx.write_bytes(f"source:{stem}".encode("utf-8"))
        csv_path = csv_dir / f"{stem}__sheet.csv"
        csv_path.write_text("date,value\n2020-01-01,1\n", encoding="utf-8")
        numeric_cells_path = csv_path.with_name(f"{csv_path.stem}__numeric_cells.csv")
        numeric_cells_path.write_text(
            "row_index_zero_based,column_index_zero_based,cell_type\n", encoding="utf-8"
        )
        files.append({
            "source_filename": name,
            "preserved_original_path": str(xlsx),
            "source_sha256": hashlib.sha256(xlsx.read_bytes()).hexdigest(),
            "sheets": [{
                "sheet_name": "sheet",
                "csv_path": str(csv_path),
                "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                "numeric_cells_path": str(numeric_cells_path),
                "numeric_cells_sha256": hashlib.sha256(numeric_cells_path.read_bytes()).hexdigest(),
                "numeric_cell_count": 0,
            }],
        })
    manifest = tmp_path / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")

    valid, report = workflow._validate_conversion_manifest(manifest, tmp_path)
    assert valid is True
    assert report["reason"] == "MANIFEST_AND_ALL_SOURCE_CHECKSUMS_VALID"
    assert report["workbook_count"] == 5

    csv_dir.joinpath("2018-2020_Volumen__sheet.csv").write_text(
        "tampered\n", encoding="utf-8"
    )
    valid_after_tamper, report_after_tamper = workflow._validate_conversion_manifest(
        manifest, tmp_path
    )
    assert valid_after_tamper is False
    assert report_after_tamper["reason"] == "MANIFEST_SOURCE_INTEGRITY_FAILED"
    assert any(
        item["kind"] == "csv_sha256_mismatch"
        for item in report_after_tamper["errors"]
    )
