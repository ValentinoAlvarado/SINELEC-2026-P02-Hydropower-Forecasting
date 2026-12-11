from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from hydropower_forecasting.data.coes_partition_audit import (
    audit_partition_contract,
    audit_raw_fingerprint_alignment,
    resolve_partition_audit_status,
    generate_identity_crosswalk_template,
)


def _expected():
    return [
        {
            "file": f"part-{index}.csv",
            "rows": 2,
            "first_timestamp": f"2026-01-0{index}T00:15:00",
            "last_timestamp": f"2026-01-0{index}T00:30:00",
        }
        for index in range(1, 6)
    ]


def _bronze_and_catalog(labels=None):
    expected = _expected()
    files = []
    catalog = []
    for index, item in enumerate(expected, start=1):
        label = labels[index - 1] if labels else "PLANT G1"
        files.append({
            "source_file": item["file"],
            "rows": 2,
            "first_timestamp": item["first_timestamp"],
            "last_timestamp": item["last_timestamp"],
            "duplicate_timestamp_count": 0,
            "cadence_error_count": 0,
            "contiguous_with_previous_file": True,
            "measurement_non_numeric_count": 0,
            "measurement_missing_count": 0,
            "measurement_zero_count": 0,
            "measurement_negative_count": 0,
            "measurement_columns": 1,
            "bytes": 10,
            "sha256": f"{index:064x}",
        })
        catalog.append({
            "source_file": item["file"],
            "source_column_position": 2,
            "source_series_id": f"raw-{index}",
            "source_series_label": label,
        })
    report = {
        "files": files,
        "rows_total": 10,
        "bronze_integrity": "PASS",
        "period_contiguity_pass": True,
    }
    return report, pd.DataFrame(catalog)


def test_five_partition_contract_passes_only_when_order_bounds_and_rows_match():
    bronze, catalog = _bronze_and_catalog()
    result = audit_partition_contract(
        bronze,
        catalog,
        expected_partitions=_expected(),
        expected_total_rows=10,
        expected_first_timestamp="2026-01-01T00:15:00",
        expected_last_timestamp="2026-01-05T00:30:00",
    )
    assert result["status"] == "PASS_PARTITION_COVERAGE"
    assert all(result["checks"].values())
    assert result["physical_meter_identity_resolved"] is False
    assert result["training_authorized"] is False


def test_partition_order_mismatch_is_held():
    bronze, catalog = _bronze_and_catalog()
    bronze["files"] = list(reversed(bronze["files"]))
    result = audit_partition_contract(
        bronze,
        catalog,
        expected_partitions=_expected(),
        expected_total_rows=10,
        expected_first_timestamp="2026-01-01T00:15:00",
        expected_last_timestamp="2026-01-05T00:30:00",
    )
    assert result["status"] == "HOLD_PARTITION_COVERAGE"
    assert not result["checks"]["expected_partition_inventory_matches_order"]


def test_header_schema_changes_are_reported_but_not_promoted_to_identity():
    bronze, catalog = _bronze_and_catalog(
        ["PLANT G1", "PLANT G1", "PLANT G2", "PLANT G1", "PLANT G1"]
    )
    result = audit_partition_contract(
        bronze,
        catalog,
        expected_partitions=_expected(),
        expected_total_rows=10,
        expected_first_timestamp="2026-01-01T00:15:00",
        expected_last_timestamp="2026-01-05T00:30:00",
    )
    assert result["status"] == "PASS_PARTITION_COVERAGE"
    assert result["header_schema_drift_requires_manual_review"] is True
    assert result["cross_partition_header_keys_are_candidates_only"] is True
    assert result["schema_comparison"][2]["schema_drift_vs_previous_partition"] is True


def _fingerprint_inputs():
    current = [
        {"file": "2018-2019.csv", "bytes": 10, "sha256": "a" * 64},
        {"file": "2020-2021.csv", "bytes": 12, "sha256": "b" * 64},
    ]
    bronze = {
        "files": [
            {"source_file": "2018-2019.csv", "bytes": 10, "sha256": "a" * 64},
            {"source_file": "2020-2021.csv", "bytes": 12, "sha256": "b" * 64},
        ]
    }
    silver = {
        "input_files": [
            {"file": "2018-2019.csv", "bytes": 10, "sha256": "a" * 64},
            {"file": "2020-2021.csv", "bytes": 12, "sha256": "b" * 64},
        ]
    }
    return current, bronze, silver


def test_raw_fingerprint_alignment_requires_current_bronze_and_silver_hashes_equal():
    current, bronze, silver = _fingerprint_inputs()

    result = audit_raw_fingerprint_alignment(current, bronze, silver)

    assert result["status"] == "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH"
    assert all(result["checks"].values())


def test_raw_fingerprint_alignment_holds_if_current_raw_changed_after_build():
    current, bronze, silver = _fingerprint_inputs()
    current[0]["sha256"] = "c" * 64

    result = audit_raw_fingerprint_alignment(current, bronze, silver)

    assert result["status"] == "HOLD_RAW_FINGERPRINT_MISMATCH"
    assert result["checks"]["all_raw_hashes_match_bronze_and_silver"] is False


def test_raw_fingerprint_alignment_holds_if_silver_does_not_cover_every_partition():
    current, bronze, silver = _fingerprint_inputs()
    silver["input_files"].pop()

    result = audit_raw_fingerprint_alignment(current, bronze, silver)

    assert result["status"] == "HOLD_RAW_FINGERPRINT_MISMATCH"
    assert result["checks"]["current_raw_names_match_silver"] is False


def test_partition_audit_status_distinguishes_stale_raw_hashes_from_lineage_failure():
    result = resolve_partition_audit_status(
        "PASS_PARTITION_COVERAGE",
        "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY",
        True,
        "HOLD_RAW_FINGERPRINT_MISMATCH",
    )
    assert result == "HOLD_RAW_FINGERPRINT_MISMATCH"


def test_partition_audit_status_keeps_lineage_failure_distinct_from_raw_hash_mismatch():
    result = resolve_partition_audit_status(
        "PASS_PARTITION_COVERAGE",
        "HOLD_LINEAGE_REVIEW_REQUIRED",
        True,
        "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH",
    )
    assert result == "HOLD_BRONZE_SILVER_RECONCILIATION_REQUIRED"


def test_partition_audit_status_passes_only_when_every_technical_gate_passes():
    result = resolve_partition_audit_status(
        "PASS_PARTITION_COVERAGE",
        "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY",
        True,
        "PASS_RAW_BRONZE_SILVER_FINGERPRINTS_MATCH",
    )
    assert result == "PASS_BRONZE_SILVER_LINEAGE_CANDIDATES_READY_FOR_IDENTITY_REVIEW"


def test_crosswalk_template_preserves_source_mappings_and_stays_on_hold(tmp_path):
    catalog_path = tmp_path / "silver_catalog.csv"
    pd.DataFrame([{
        "source_series_id": "s_candidate_1",
        "source_series_label_candidate": "PLANT G1",
        "source_column_mappings": json.dumps([
            {"source_file": "2018-2019.csv", "source_column_position": 2, "source_header": "PLANT G1"},
            {"source_file": "2020-2021.csv", "source_column_position": 4, "source_header": "PLANT G1"},
        ]),
    }]).to_csv(catalog_path, index=False)
    output = tmp_path / "crosswalk.csv"

    report = generate_identity_crosswalk_template(catalog_path, output)

    frame = pd.read_csv(output, keep_default_na=False)
    assert report["status"] == "HOLD_ONLY_REVIEW_TEMPLATE"
    assert report["all_rows_hold"] is True
    assert frame.loc[0, "status"] == "HOLD"
    assert frame.loc[0, "measurement_point_id"] == ""
    mappings = json.loads(frame.loc[0, "source_column_mappings"])
    assert [(item["source_file"], item["source_column_position"]) for item in mappings] == [
        ("2018-2019.csv", 2), ("2020-2021.csv", 4)
    ]


def test_crosswalk_template_refuses_to_overwrite_existing_review(tmp_path):
    catalog_path = tmp_path / "silver_catalog.csv"
    pd.DataFrame([{
        "source_series_id": "s_candidate_1",
        "source_series_label_candidate": "PLANT G1",
        "source_column_mappings": json.dumps([
            {"source_file": "2018-2019.csv", "source_column_position": 2, "source_header": "PLANT G1"}
        ]),
    }]).to_csv(catalog_path, index=False)
    output = tmp_path / "crosswalk.csv"
    output.write_text("reviewed,content\n", encoding="utf-8")

    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        generate_identity_crosswalk_template(catalog_path, output)



def _write_schema_audit_inputs(tmp_path):
    bronze_path = tmp_path / "bronze_series_catalog.csv"
    silver_path = tmp_path / "silver_coes_series_catalog.csv"
    bronze = pd.DataFrame([
        {"source_file": "p1.csv", "source_column_position": 2, "source_series_id": "raw-1", "source_series_label": "PLANT G1"},
        {"source_file": "p1.csv", "source_column_position": 3, "source_series_id": "raw-2", "source_series_label": "PLANT G1"},
        {"source_file": "p1.csv", "source_column_position": 4, "source_series_id": "raw-3", "source_series_label": "HIDROMARAÃ±ON G1"},
        {"source_file": "p2.csv", "source_column_position": 2, "source_series_id": "raw-4", "source_series_label": "PLANT G1"},
        {"source_file": "p2.csv", "source_column_position": 3, "source_series_id": "raw-5", "source_series_label": "PLANT G2"},
    ])
    silver_rows = [
        {
            "source_series_id": "s-plant-g1",
            "source_series_label_candidate": "PLANT G1",
            "source_column_mappings": json.dumps([
                {"source_file": "p1.csv", "source_column_position": 2, "source_header": "PLANT G1"},
                {"source_file": "p2.csv", "source_column_position": 2, "source_header": "PLANT G1"},
            ]),
        },
        {
            "source_series_id": "s-plant-g1-duplicate",
            "source_series_label_candidate": "PLANT G1",
            "source_column_mappings": json.dumps([
                {"source_file": "p1.csv", "source_column_position": 3, "source_header": "PLANT G1"},
            ]),
        },
        {
            "source_series_id": "s-mojibake",
            "source_series_label_candidate": "HIDROMARAÃ±ON G1",
            "source_column_mappings": json.dumps([
                {"source_file": "p1.csv", "source_column_position": 4, "source_header": "HIDROMARAÃ±ON G1"},
            ]),
        },
        {
            "source_series_id": "s-plant-g2",
            "source_series_label_candidate": "PLANT G2",
            "source_column_mappings": json.dumps([
                {"source_file": "p2.csv", "source_column_position": 3, "source_header": "PLANT G2"},
            ]),
        },
    ]
    bronze.to_csv(bronze_path, index=False, encoding="utf-8-sig")
    pd.DataFrame(silver_rows).to_csv(silver_path, index=False, encoding="utf-8-sig")
    return bronze_path, silver_path


def test_schema_evolution_audit_reports_duplicate_positions_and_mojibake_without_repair(tmp_path):
    from hydropower_forecasting.data.coes_schema_evolution import audit_coes_schema_evolution

    bronze_path, silver_path = _write_schema_audit_inputs(tmp_path)
    output = tmp_path / "audit"

    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv"], output
    )

    assert report["status"] == "REVIEW_REQUIRED_SCHEMA_DRIFT_DUPLICATES_OR_ENCODING"
    assert report["exact_bronze_silver_source_columns"] == 5
    assert report["duplicate_header_groups"] == 1
    assert report["schema_transition_events"] == 3
    assert report["mojibake_suspect_columns"] == 1
    assert report["automatic_header_repairs_applied"] == 0

    duplicates = pd.read_csv(output / "duplicate_header_positions.csv", encoding="utf-8-sig")
    assert duplicates.loc[0, "source_column_positions"] == "2;3"
    assert duplicates.loc[0, "identity_resolution"] == "HOLD_DUPLICATE_HEADER"

    encoding = pd.read_csv(output / "header_encoding_suspects.csv", encoding="utf-8-sig")
    assert encoding.loc[0, "repair_candidate_only"] == "HIDROMARAñON G1"
    assert bool(encoding.loc[0, "automatic_repair_applied"]) is False


def test_schema_evolution_audit_holds_when_silver_mapping_is_missing(tmp_path):
    from hydropower_forecasting.data.coes_schema_evolution import audit_coes_schema_evolution

    bronze_path, silver_path = _write_schema_audit_inputs(tmp_path)
    silver = pd.read_csv(silver_path, dtype=str, keep_default_na=False)
    silver = silver.loc[silver["source_series_id"].ne("s-plant-g2")]
    silver.to_csv(silver_path, index=False, encoding="utf-8-sig")

    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv"], tmp_path / "audit"
    )

    assert report["status"] == "HOLD_BRONZE_SILVER_COLUMN_MAPPING_INCONSISTENCY"
    assert report["missing_silver_mappings"] == 1
    assert report["promotion"]["training_authorized"] is False


def test_integrated_runner_records_missing_raw_partitions_without_replacing_them(tmp_path):
    from scripts.audit_coes_partition_set import main

    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    bronze = {
        "inputs": ["data/raw/coes/energy_daily/2018-2019.csv"],
        "output_dir": "data/interim/bronze",
    }
    silver = {
        "inputs": ["data/raw/coes/energy_daily/2018-2019.csv"],
        "output_dir": "data/processed/silver",
    }
    (config_dir / "bronze.yaml").write_text(
        yaml.safe_dump(bronze), encoding="utf-8"
    )
    (config_dir / "silver.yaml").write_text(
        yaml.safe_dump(silver), encoding="utf-8"
    )

    code = main([
        "--root", str(tmp_path),
        "--bronze-config", "configs/bronze.yaml",
        "--silver-config", "configs/silver.yaml",
        "--output-dir", "outputs/audit",
        "--skip-build",
    ])

    report_path = tmp_path / "outputs/audit/partition_set_audit.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert code == 2
    assert report["status"] == "BLOCKED_RAW_PARTITIONS_MISSING"
    assert report["missing_inputs"] == ["2018-2019.csv"]
    assert report["promotion"]["gold_authorized"] is False
    assert report["promotion"]["training_authorized"] is False
    assert report["workflow"]["workflow_manifest_written"] is False
    assert not (tmp_path / "outputs/coes_interval_workflow/run_manifest.json").exists()
