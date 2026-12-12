from __future__ import annotations

import json
from pathlib import Path

import pytest

from hydropower_forecasting.data.coes_static_audit_manifest import (
    StaticAuditManifestError,
    build_static_audit_manifest,
)


def _fixture(root: Path, *, files_failed: int = 0) -> None:
    (root / "configs").mkdir(parents=True)
    (root / "configs/coes_hydro_technical_sheets.json").write_text(
        json.dumps({
            "inventory_count": 2,
            "elements": [
                {"id_elemento": 101, "name": "CENTRAL A"},
                {"id_elemento": 102, "name": "CENTRAL B"},
            ],
        }),
        encoding="utf-8",
    )
    raw = root / "data/raw/coes/technical_sheets/json"
    raw.mkdir(parents=True)
    for element_id in (101, 102):
        (raw / f"coes_hydro_{element_id}.json").write_text(
            json.dumps({"id_elemento": element_id, "ficha": {}}),
            encoding="utf-8",
        )

    audit = root / "data/interim/coes/technical_sheets"
    audit.mkdir(parents=True)
    extraction = {
        "status": "EXTRACTED_REQUIRES_ENGINEERING_REVIEW",
        "files_found": 2,
        "files_extracted": 2 - files_failed,
        "files_failed": files_failed,
        "item_rows": 120,
        "equipment_rows": 4,
        "metadata_rows": 2 - files_failed,
        "unique_elements": 2 - files_failed,
        "expected_catalog_elements": 2,
        "missing_catalog_element_ids": [102] if files_failed else [],
        "unexpected_element_ids": [],
        "errors": [{"source_file": "coes_hydro_102.json"}] if files_failed else [],
    }
    (audit / "extraction_summary.json").write_text(
        json.dumps(extraction), encoding="utf-8"
    )
    (audit / "coes_hydro_technical_items_long.csv").write_text(
        "element_id,property_label_raw,value_raw\\n101,caudal,4\\n",
        encoding="utf-8",
    )
    (audit / "coes_hydro_equipment_long.csv").write_text(
        "element_id,Equicodi\\n101,501\\n",
        encoding="utf-8",
    )
    (audit / "coes_hydro_ficha_metadata.csv").write_text(
        "element_id,element_name_raw\\n"
        + ("101,CENTRAL A\\n102,CENTRAL B\\n" if not files_failed else "101,CENTRAL A\\n"),
        encoding="utf-8",
    )
    (audit / "coes_hydro_extraction_errors.csv").write_text(
        "source_file,error_type,error\\n",
        encoding="utf-8",
    )


def test_json_longform_extraction_builds_provenance_manifest_without_approving_predictors(
    tmp_path: Path,
):
    _fixture(tmp_path)
    result = build_static_audit_manifest(root=tmp_path)

    assert result["status"] == "MANIFEST_BUILT"
    assert result["mode"] == "STRUCTURAL_JSON_LONGFORM_AUDIT"
    assert result["central_count"] == 2
    assert result["unit_count"] == 0
    manifest = json.loads((tmp_path / result["manifest"]).read_text(encoding="utf-8"))
    assert manifest["gates"]["target_status"] == "TARGET_HOLD"
    assert manifest["gates"]["approved_static_features"] == 0
    assert manifest["gates"]["static_predictors_authorized"] is False
    assert manifest["gates"]["gold_authorized"] is False
    assert manifest["gates"]["training_authorized"] is False
    assert manifest["cohort"]["technical_item_rows"] == 120
    assert manifest["unit_discovery"]["status"] == (
        "CENTRAL_EQUIPMENT_EXTRACTED_UNIT_FICHA_NOT_VALIDATED"
    )
    assert len(manifest["raw_files"]) == 2
    assert len(manifest["audit_outputs"]) == 5


def test_json_longform_manifest_rejects_incomplete_central_population(tmp_path: Path):
    _fixture(tmp_path, files_failed=1)

    with pytest.raises(StaticAuditManifestError, match="77-central source-identity contract"):
        build_static_audit_manifest(root=tmp_path)
