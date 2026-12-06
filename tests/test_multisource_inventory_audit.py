import hashlib
import json

from scripts.audit_multisource_inventory import audit_asset, run_audit


def record_for(path):
    raw = path.read_bytes()
    return {
        "source_id": path.stem,
        "filename": path.name,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def test_csv_integrity_and_header_candidates(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    path = raw / "capacity.csv"
    path.write_text("Central;Empresa;Potencia MW\nA;Company;12\n", encoding="utf-8")
    result = audit_asset(raw, record_for(path))
    assert result["integrity"]["integrity_pass"]
    sheet = result["inspection"]["sheets"][0]
    assert sheet["columns"] == ["Central", "Empresa", "Potencia MW"]
    assert result["inspection"]["candidate_fields_only"]["capacity"]


def test_geojson_duplicate_names_are_flagged_not_joined(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    path = raw / "plants.geojson"
    path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"NOMBRE": "Central A", "TIPO_SISTEMA": "I"}, "geometry": None},
            {"type": "Feature", "properties": {"NOMBRE": "Central A", "TIPO_SISTEMA": "A"}, "geometry": None},
        ],
    }), encoding="utf-8")
    result = audit_asset(raw, record_for(path))
    detail = result["inspection"]
    assert detail["feature_count"] == 2
    assert detail["duplicate_normalized_plant_names"] == {"central a": 2}
    assert "no COES point crosswalk" in detail["semantic_validation"]


def test_report_never_authorizes_training(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    path = raw / "directory.csv"
    path.write_text("Empresa\nCompany A\n", encoding="utf-8")
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({
        "overall_status": "PASS",
        "results": [{"status": "PASS", "records": [record_for(path)]}],
    }), encoding="utf-8")
    report = run_audit(summary, raw, tmp_path / "out")
    assert report["integrity_status"] == "PASS"
    assert report["scientific_use_status"] == "HOLD"
    assert report["training_authorized"] is False
    assert (tmp_path / "out" / "multisource_inventory_audit.md").is_file()


def test_csv_ragged_rows_are_preserved_and_reported(tmp_path):
    from scripts.audit_multisource_inventory import read_csv

    path = tmp_path / "ragged.csv"
    path.write_text(
        "A;B;C\\n1;2;3\\n4;5;6;EXTRA\\n7;8\\n",
        encoding="utf-8",
    )
    frame, parser = read_csv(path)
    assert len(frame) == 3
    assert frame.iloc[1]["__extra_field_1"] == "EXTRA"
    assert frame.iloc[2]["C"] == ""
    assert parser["records_read"] == 3
    assert parser["ragged_record_count"] == 2
    assert parser["record_width_policy"].startswith("preserve_all_records")
