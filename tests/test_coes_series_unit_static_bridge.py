from __future__ import annotations

import json

import pandas as pd

from hydropower_forecasting.data.coes_series_unit_static_bridge import (
    build_series_unit_static_bridge,
)


def _write_inputs(tmp_path):
    identity = tmp_path / "identity.csv"
    central_bridge = tmp_path / "central_bridge.csv"
    unit_catalog = tmp_path / "unit_catalog.csv"
    unit_static = tmp_path / "unit_static.csv"
    metadata = tmp_path / "metadata.csv"
    equipment = tmp_path / "equipment.csv"
    mapping = tmp_path / "mapping.yaml"

    pd.DataFrame([
        {
            "source_series_id": "s_mro1",
            "source_series_label_candidate": "ELECTROPERU -MRO1",
            "matched_candidate_group": "ELECTROPERU -MRO1..MRO7",
            "matched_rule_ids": "MANTARO_MRO",
            "technology_candidate": "HYDRO",
        },
        {
            "source_series_id": "s_bess",
            "source_series_label_candidate": "HUAURA POWER GROUP -BESS-YARUCAYA",
            "matched_candidate_group": "HUAURA POWER GROUP -YARUCAYAG1/G2; -BESS-YARUCAYA",
            "matched_rule_ids": "YARUCAYA_BESS",
            "technology_candidate": "BESS",
        },
    ]).to_csv(identity, index=False)

    pd.DataFrame([
        {
            "source_series_id": "s_mro1",
            "static_bridge_status": "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED",
            "candidate_central_element_id": 277,
            "static_central_name": "C.H. MANTARO",
        },
        {
            "source_series_id": "s_bess",
            "static_bridge_status": "EXCLUDED_BESS_NO_HYDRO_STATIC_JOIN",
            "candidate_central_element_id": "",
            "static_central_name": "",
        },
    ]).to_csv(central_bridge, index=False)

    catalog_row = {
        "unit_ficha_id": 32,
        "unit_element_id": 9001,
        "unit_name": "MRO1",
        "unit_abbreviation": "MRO1",
        "central_ids": json.dumps([277]),
    }
    pd.DataFrame([catalog_row]).to_csv(unit_catalog, index=False)

    pd.DataFrame([{
        "entity_type": "unit",
        "entity_id": 9001,
        "central_id": 277,
        "central_ids": json.dumps([277]),
        "company": "ELECTROPERU",
        "ficha_id": 32,
        "source_file": "coes_hydro_unit_9001.json",
        "source_sha256": "c" * 64,
        "p46_potencia_efectiva": "107.2",
    }]).to_csv(unit_static, index=False)

    pd.DataFrame([
        {
            "entity_type": "central",
            "entity_id": 277,
            "central_id": 277,
            "central_ids": json.dumps([277]),
            "entity_name": "MANTARO",
            "company": "ELECTROPERU",
            "ficha_id": 31,
            "ficha_name": "Central Hidroeléctrica",
            "ficha_status": "A",
            "ficha_modified_raw": "2026-01-01",
            "ficha_validity_raw": "",
            "source_file": "coes_hydro_277.json",
            "source_sha256": "a" * 64,
        },
        {
            "entity_type": "unit",
            "entity_id": 9001,
            "central_id": 277,
            "central_ids": json.dumps([277]),
            "entity_name": "MRO1",
            "company": "ELECTROPERU",
            "ficha_id": 32,
            "ficha_name": "Unidad de Generación",
            "ficha_status": "A",
            "ficha_modified_raw": "2026-01-01",
            "ficha_validity_raw": "",
            "source_file": "coes_hydro_unit_9001.json",
            "source_sha256": "c" * 64,
        },
    ]).to_csv(metadata, index=False)

    pd.DataFrame([{
        "entity_type": "central",
        "entity_id": 277,
        "central_id": 277,
        "collection": "ListaEquipo",
        "source_sha256": "a" * 64,
        "Equicodi": 9001,
        "Equipadre": 277,
        "Equiabrev": "G1",
        "Equinomb": "MRO1",
        "Grupocodi": 101,
        "Famcodi": 2,
        "Osinergcodi": "G0036",
        "Equipot": 107.2,
    }]).to_csv(equipment, index=False)

    mapping.write_text(
        """mappings:
  - rule_id: MANTARO_MRO
    candidate_group: "ELECTROPERU -MRO1..MRO7"
    central_element_id: 277
    expected_company_tokens: [ELECTROPERU]
    series_to_unit_alias:
      - {series_suffix: MRO1, unit_alias: MRO1}
  - rule_id: YARUCAYA_HYDRO
    candidate_group: "HUAURA POWER GROUP -YARUCAYAG1/G2; -BESS-YARUCAYA"
    central_element_id: 17551
    expected_company_tokens: [HUAURA, POWER, GROUP]
    series_to_unit_alias:
      - {series_suffix: YARUCAYAG1, unit_alias: G1}
""",
        encoding="utf-8",
    )
    return identity, central_bridge, unit_catalog, unit_static, metadata, equipment, mapping


def test_attaches_unit_static_candidate_with_source_integrity_and_keeps_meter_unverified(tmp_path):
    identity, central_bridge, catalog, static, metadata, equipment, mapping = _write_inputs(tmp_path)
    output = tmp_path / "output"

    report = build_series_unit_static_bridge(
        identity, central_bridge, catalog, static, metadata, equipment, mapping, output
    )
    bridge = pd.read_csv(
        output / "P02_COES_series_unit_static_bridge.csv",
        keep_default_na=False,
    )
    mro = bridge.loc[bridge["source_series_id"].eq("s_mro1")].iloc[0]
    bess = bridge.loc[bridge["source_series_id"].eq("s_bess")].iloc[0]

    assert mro["unit_static_bridge_status"] == (
        "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
    )
    assert str(mro["candidate_unit_element_id"]) == "9001"
    assert str(mro["candidate_equicodi"]) == "9001"
    assert str(mro["candidate_unit_ficha_id"]) == "32"
    assert mro["static_central_name"] == "C.H. MANTARO"
    assert mro["candidate_osinergcodi"] == "G0036"
    assert float(mro["unit_static_attribute__p46_potencia_efectiva"]) == 107.2
    assert bess["unit_static_bridge_status"] == "EXCLUDED_BESS_NO_HYDRO_UNIT_STATIC_JOIN"
    assert bess["candidate_unit_element_id"] == ""
    assert report["series_with_unit_static_candidate"] == 1
    assert report["unique_units_matched"] == 1
    assert report["measurement_point_identity_verified"] is False
    assert report["training_authorized"] is False


def test_holds_unit_static_join_when_unit_raw_hash_disagrees(tmp_path):
    identity, central_bridge, catalog, static, metadata, equipment, mapping = _write_inputs(tmp_path)
    static_frame = pd.read_csv(static, keep_default_na=False)
    static_frame.loc[0, "source_sha256"] = "f" * 64
    static_frame.to_csv(static, index=False)

    output = tmp_path / "output"
    report = build_series_unit_static_bridge(
        identity, central_bridge, catalog, static, metadata, equipment, mapping, output
    )
    bridge = pd.read_csv(
        output / "P02_COES_series_unit_static_bridge.csv",
        keep_default_na=False,
    )
    mro = bridge.loc[bridge["source_series_id"].eq("s_mro1")].iloc[0]

    assert mro["unit_static_bridge_status"] == "HOLD_UNIT_SOURCE_VALIDATION"
    assert "unit_source_hash_agrees" in mro["unit_validation_failed_checks"]
    assert mro["candidate_unit_element_id"] == ""
    assert report["series_with_unit_static_candidate"] == 0
