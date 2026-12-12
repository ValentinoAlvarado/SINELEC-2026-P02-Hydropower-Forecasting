from __future__ import annotations

import hashlib
import json

import pandas as pd

from hydropower_forecasting.data.coes_catalog_reconciliation import (
    reconcile_bronze_silver_catalogs,
)


def _candidate_id(label: str, occurrence: int) -> str:
    payload = f"{label}\0{occurrence}".encode("utf-8")
    return "s_" + hashlib.sha256(payload).hexdigest()[:16]


def _write_inputs(tmp_path):
    bronze = tmp_path / "bronze"
    silver = tmp_path / "silver"
    bronze.mkdir()
    silver.mkdir()
    file_sha = "a" * 64

    pd.DataFrame([
        {
            "source_file": "2018-2019.csv",
            "source_column_position": 2,
            "source_series_id": "bronze-a",
            "source_series_label": "PLANT X",
        },
        {
            "source_file": "2018-2019.csv",
            "source_column_position": 3,
            "source_series_id": "bronze-b",
            "source_series_label": "PLANT X",
        },
    ]).to_csv(bronze / "bronze_series_catalog.csv", index=False)

    first_id = _candidate_id("plant x", 1)
    second_id = _candidate_id("plant x", 2)
    pd.DataFrame([
        {
            "source_series_id": first_id,
            "source_series_label_candidate": "PLANT X",
            "normalised_header_candidate": "plant x",
            "duplicate_label_occurrence": 1,
            "source_column_mappings": json.dumps([{
                "source_file": "2018-2019.csv",
                "source_column_position": 2,
                "source_header": "PLANT X",
            }]),
        },
        {
            "source_series_id": second_id,
            "source_series_label_candidate": "PLANT X",
            "normalised_header_candidate": "plant x",
            "duplicate_label_occurrence": 2,
            "source_column_mappings": json.dumps([{
                "source_file": "2018-2019.csv",
                "source_column_position": 3,
                "source_header": "PLANT X",
            }]),
        },
    ]).to_csv(silver / "silver_coes_series_catalog.csv", index=False)

    (bronze / "bronze_manifest.json").write_text(json.dumps({
        "files": [{
            "source_file": "2018-2019.csv", "bytes": 100, "sha256": file_sha,
        }]
    }), encoding="utf-8")
    (silver / "silver_manifest.json").write_text(json.dumps({
        "input_files": [{
            "file": "2018-2019.csv", "bytes": 100, "sha256": file_sha,
        }]
    }), encoding="utf-8")
    return bronze, silver


def test_reconciles_exact_column_positions_and_candidate_hashes(tmp_path):
    bronze, silver = _write_inputs(tmp_path)
    summary = reconcile_bronze_silver_catalogs(
        bronze, silver, tmp_path / "audit"
    )

    assert summary["status"] == "PASS_LINEAGE_RECONCILED_CANDIDATE_IDENTITIES_ONLY"
    assert summary["bronze_measurement_columns"] == 2
    assert summary["silver_source_mapping_count"] == 2
    assert summary["matched_exact_position_and_header"] == 2
    assert summary["candidate_id_hash_mismatches"] == 0
    assert summary["partition_manifest_mismatches"] == 0
    assert summary["training_authorized"] is False

    audit = pd.read_csv(
        tmp_path / "audit" / "coes_bronze_silver_column_reconciliation.csv"
    )
    assert audit["reconciliation_status"].eq(
        "MATCHED_EXACT_POSITION_AND_HEADER"
    ).all()


def test_holds_when_a_silver_column_mapping_is_missing(tmp_path):
    bronze, silver = _write_inputs(tmp_path)
    silver_catalog_path = silver / "silver_coes_series_catalog.csv"
    catalog = pd.read_csv(silver_catalog_path)
    catalog = catalog.iloc[:1]
    catalog.to_csv(silver_catalog_path, index=False)

    summary = reconcile_bronze_silver_catalogs(
        bronze, silver, tmp_path / "audit"
    )

    assert summary["status"] == "HOLD_LINEAGE_REVIEW_REQUIRED"
    assert summary["missing_silver_mappings"] == 1
    assert summary["training_authorized"] is False
