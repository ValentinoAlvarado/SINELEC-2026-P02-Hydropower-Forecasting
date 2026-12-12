from __future__ import annotations

import hashlib
import json

import pandas as pd

from hydropower_forecasting.data.coes_gold import build_gold_daily


def _source_row(tmp_path, *, include_basin=True, include_canonical=True):
    raw = tmp_path / "raw_official_export.csv"
    raw.write_text("official COES daily source bytes\n", encoding="utf-8")
    row = {
        "date": "2025-01-01",
        "company_id": "company-1",
        "plant_id": "plant-1",
        "unit_id": "unit-1",
        "generation_energy_mwh": 120.5,
        "energy_unit": "MWh",
        "source_file": str(raw),
        "source_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        "observed_at": "2025-01-02T05:00:00Z",
        "available_at": "2025-01-02T08:00:00Z",
        "measurement_boundary": "unit_terminal",
        "measurement_boundary_status": "VERIFIED",
        "measurement_boundary_source_ref": "docs/meters/unit-1-boundary.pdf#p2",
        "identity_crosswalk_ref": "docs/identity/coes_unit_crosswalk.csv#unit-1",
        "target_definition_source_ref": "docs/target/official-daily-energy.pdf#p4",
        "unit_source_ref": "docs/target/energy-unit.pdf#p1",
        "identity_status": "VERIFIED",
        "unit_status": "VERIFIED",
        "target_definition_status": "VERIFIED",
        "validation_status": "VERIFIED",
    }
    if include_canonical:
        row["canonical_unit_id"] = "COES-UNIT-001"
        row["canonical_plant_id"] = "COES-PLANT-001"
    if include_basin:
        row["basin_id"] = "MANTARO"
    return row


def test_gold_preserves_canonical_unit_plant_and_optional_basin_keys(tmp_path):
    source = tmp_path / "official_daily.csv"
    output = tmp_path / "gold.csv"
    status = tmp_path / "build_status.json"
    pd.DataFrame([_source_row(tmp_path)]).to_csv(source, index=False)

    result = build_gold_daily(source, output, status)

    gold = pd.read_csv(output, dtype={
        "canonical_unit_id": "string",
        "canonical_plant_id": "string",
        "basin_id": "string",
    })
    assert result["status"] == "BUILT"
    assert gold.loc[0, "canonical_unit_id"] == "COES-UNIT-001"
    assert gold.loc[0, "canonical_plant_id"] == "COES-PLANT-001"
    assert gold.loc[0, "basin_id"] == "MANTARO"


def test_gold_keeps_unresolved_basin_as_null_without_inventing_a_link(tmp_path):
    source = tmp_path / "official_daily.csv"
    output = tmp_path / "gold.csv"
    status = tmp_path / "build_status.json"
    pd.DataFrame([_source_row(tmp_path, include_basin=False)]).to_csv(source, index=False)

    result = build_gold_daily(source, output, status)

    gold = pd.read_csv(output)
    assert result["status"] == "BUILT"
    assert "basin_id" in gold.columns
    assert pd.isna(gold.loc[0, "basin_id"])


def test_gold_blocks_target_without_canonical_unit_identity(tmp_path):
    source = tmp_path / "official_daily.csv"
    output = tmp_path / "gold.csv"
    status = tmp_path / "build_status.json"
    pd.DataFrame([_source_row(tmp_path, include_canonical=False)]).to_csv(source, index=False)

    result = build_gold_daily(source, output, status)

    assert result["status"] == "HOLD"
    assert result["training_authorized"] is False
    assert any("canonical_unit_id" in item for item in result["blockers"])
    assert pd.read_csv(output).empty
    persisted = json.loads(status.read_text(encoding="utf-8"))
    assert persisted["status"] == "HOLD"
