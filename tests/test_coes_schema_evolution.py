from __future__ import annotations

import csv
import json

import pandas as pd

from hydropower_forecasting.data.coes_schema_evolution import (
    audit_coes_schema_evolution,
)


def _write_inputs(tmp_path):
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


def test_schema_evolution_reports_duplicate_physical_positions_and_encoding_suggestion(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)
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


def test_schema_evolution_compares_duplicate_raw_columns_without_merging(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)
    raw_path = tmp_path / "p1.csv"
    with raw_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["fechahora", "PLANT G1", "PLANT G1", "HIDROMARAÃ±ON G1"])
        writer.writerow(["2026-01-01 00:15", "1.0", "1.0", "2.0"])
        writer.writerow(["2026-01-01 00:30", "2.0", "2.5", "3.0"])
        writer.writerow(["2026-01-01 00:45", "", "", "4.0"])

    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv"], tmp_path / "audit",
        raw_files=[raw_path],
    )

    assert report["duplicate_header_value_comparison_status"] == "COMPLETED"
    assert report["duplicate_header_value_pairs_compared"] == 1
    assert report["duplicate_header_pairs_identical_raw_values"] == 0
    assert report["duplicate_header_pairs_with_different_values"] == 1

    compared = pd.read_csv(
        tmp_path / "audit/duplicate_header_value_comparison.csv",
        encoding="utf-8-sig",
    )
    pair = compared.iloc[0]
    assert pair["rows_compared"] == 3
    assert pair["exact_raw_value_equal_rows"] == 2
    assert pair["both_missing_rows"] == 1
    assert pair["different_nonempty_rows"] == 1

    samples = pd.read_csv(
        tmp_path / "audit/duplicate_header_value_difference_samples.csv",
        dtype=str,
        keep_default_na=False,
        encoding="utf-8-sig",
    )
    assert samples.iloc[0]["left_value_raw"] == "2.0"
    assert samples.iloc[0]["right_value_raw"] == "2.5"


def test_schema_evolution_holds_when_duplicate_header_raw_file_is_missing(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)
    report = audit_coes_schema_evolution(
        bronze_path,
        silver_path,
        ["p1.csv", "p2.csv"],
        tmp_path / "audit",
        raw_files=[tmp_path / "missing-p1.csv"],
    )
    assert report["status"] == "HOLD_DUPLICATE_RAW_FILES_MISSING"
    assert report["duplicate_header_raw_files_missing"] == ["p1.csv"]
    assert report["promotion"]["training_authorized"] is False


def test_schema_evolution_holds_when_expected_partition_is_absent_from_bronze_catalogue(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)

    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv", "p3.csv"], tmp_path / "audit"
    )

    assert report["status"] == "HOLD_SCHEMA_AUDIT_PARTITION_INVENTORY_MISMATCH"
    assert report["partition_inventory_pass"] is False
    assert report["missing_partition_files"] == ["p3.csv"]
    assert report["promotion"]["training_authorized"] is False


def test_schema_evolution_presence_rows_equal_silver_candidate_count(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)
    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv"], tmp_path / "audit"
    )
    assert report["silver_candidate_series"] == 4
    assert report["candidate_series_presence_rows"] == 4
    assert report["candidate_presence_reconciliation_pass"] is True
    assert report["candidate_presence_pattern_rows_total"] == 4
    assert report["candidate_series_missing_from_presence_audit"] == []


def test_schema_evolution_holds_when_a_bronze_source_column_is_unmapped(tmp_path):
    bronze_path, silver_path = _write_inputs(tmp_path)
    silver = pd.read_csv(silver_path, dtype=str, keep_default_na=False)
    silver = silver.loc[silver["source_series_id"].ne("s-plant-g2")]
    silver.to_csv(silver_path, index=False, encoding="utf-8-sig")

    report = audit_coes_schema_evolution(
        bronze_path, silver_path, ["p1.csv", "p2.csv"], tmp_path / "audit"
    )

    assert report["status"] == "HOLD_BRONZE_SILVER_COLUMN_MAPPING_INCONSISTENCY"
    assert report["missing_silver_mappings"] == 1
    assert report["promotion"]["training_authorized"] is False
