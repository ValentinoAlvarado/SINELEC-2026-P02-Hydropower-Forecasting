from __future__ import annotations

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
    conversion_manifest.write_text(json.dumps({"files": []}), encoding="utf-8")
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


def test_daily_manifest_reuse_requires_source_and_output_checksums(tmp_path: Path):
    output = tmp_path / "daily/coes_hydrology_caudal_daily_long.csv.gz"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"daily-source-native-candidate")
    import hashlib

    conversion_manifest = tmp_path / "conversion_manifest.json"
    conversion_manifest.write_text(json.dumps({"files": []}), encoding="utf-8")
    conversion_sha = hashlib.sha256(conversion_manifest.read_bytes()).hexdigest()

    manifest_path = tmp_path / "daily/coes_hydrology_daily_build_manifest.json"
    manifest_path.write_text(json.dumps({
        "status": "BUILT_CANDIDATE",
        "conversion_manifest_sha256": conversion_sha,
        "datasets": [{
            "variable": "caudal",
            "rows": 10,
            "output_path": str(output),
            "output_bytes": output.stat().st_size,
            "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        }],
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
    conversion_manifest.write_text(json.dumps({"files": [{"changed": True}]}), encoding="utf-8")
    assert workflow._reusable_daily_manifest(
        manifest_path, tmp_path, conversion_manifest
    ) is None
