from __future__ import annotations

import pandas as pd

from hydropower_forecasting.data.coes_series_static_bridge import (
    build_series_static_bridge,
)


def _write_inputs(tmp_path):
    identity = tmp_path / "identity.csv"
    static = tmp_path / "central_static.csv"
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
            "review_cohort": "A1_FULL_SPAN_COMPLETE",
            "complete_day_share": 1.0,
            "negative_intervals": 0,
        },
        {
            "source_series_id": "s_bess",
            "source_series_label_candidate": "HUAURA POWER GROUP S.A. -BESS-YARUCAYA",
            "matched_candidate_group": "HUAURA POWER GROUP -YARUCAYAG1/G2; -BESS-YARUCAYA",
            "matched_rule_ids": "YARUCAYA_BESS",
            "technology_candidate": "BESS",
            "review_cohort": "X_BESS_SIGNED_POWER",
            "complete_day_share": 0.6,
            "negative_intervals": 3,
        },
        {
            "source_series_id": "s_unknown",
            "source_series_label_candidate": "UNKNOWN HYDRO",
            "matched_candidate_group": "",
            "matched_rule_ids": "",
            "technology_candidate": "UNRESOLVED",
            "review_cohort": "B_PARTIAL_HISTORY",
            "complete_day_share": 0.2,
            "negative_intervals": 0,
        },
    ]).to_csv(identity, index=False)

    pd.DataFrame([
        {
            "central_id": 277,
            "central_name": "C.H. MANTARO",
            "company": "ELECTROPERU",
            "ficha_id": 31,
            "source_file": "coes_hydro_277.json",
            "source_sha256": "a" * 64,
            "p46_potencia_efectiva": "798",
        },
        {
            "central_id": 17551,
            "central_name": "C.H. YARUCAYA",
            "company": "HUAURA POWER GROUP S.A.",
            "ficha_id": 31,
            "source_file": "coes_hydro_17551.json",
            "source_sha256": "b" * 64,
            "p46_potencia_efectiva": "16.48",
        },
    ]).to_csv(static, index=False)

    pd.DataFrame([
        {
            "entity_type": "central",
            "entity_id": 277,
            "entity_name": "C.H. MANTARO",
            "company": "ELECTROPERU",
            "ficha_name": "FICHA TECNICA DE CENTRAL HIDROELECTRICA",
            "source_file": "coes_hydro_277.json",
            "source_sha256": "a" * 64,
        },
        {
            "entity_type": "central",
            "entity_id": 17551,
            "entity_name": "C.H. YARUCAYA",
            "company": "HUAURA POWER GROUP S.A.",
            "ficha_name": "FICHA TECNICA DE CENTRAL HIDROELECTRICA",
            "source_file": "coes_hydro_17551.json",
            "source_sha256": "b" * 64,
        },
    ]).to_csv(metadata, index=False)

    pd.DataFrame([
        {
            "entity_type": "central",
            "entity_id": 277,
            "central_id": 277,
            "collection": "ListaEquipo",
            "row_index": 0,
            "source_sha256": "a" * 64,
            "Equicodi": 9001,
            "Equiabrev": "MRO1",
            "Equinomb": "GENERADOR MRO1",
            "Equipadre": 277,
            "Famcodi": 1,
        }
    ]).to_csv(equipment, index=False)

    mapping.write_text(
        """schema_version: "1.0.0"
mappings:
  - rule_id: MANTARO_MRO
    candidate_group: "ELECTROPERU -MRO1..MRO7"
    technology_candidate: HYDRO
    central_element_id: 277
    expected_central_tokens: [MANTARO]
    expected_company_tokens: [ELECTROPERU]
  - rule_id: YARUCAYA_HYDRO
    candidate_group: "HUAURA POWER GROUP -YARUCAYAG1/G2; -BESS-YARUCAYA"
    technology_candidate: HYDRO
    central_element_id: 17551
    expected_central_tokens: [YARUCAYA]
    expected_company_tokens: [HUAURA, POWER, GROUP]
""",
        encoding="utf-8",
    )
    return identity, static, metadata, equipment, mapping


def test_attaches_central_static_candidates_but_keeps_unit_meter_on_hold(tmp_path):
    identity, static, metadata, equipment, mapping = _write_inputs(tmp_path)
    output = tmp_path / "output"

    report = build_series_static_bridge(
        identity, static, metadata, equipment, mapping, output
    )
    bridge = pd.read_csv(
        output / "P02_COES_series_central_static_bridge.csv",
        keep_default_na=False,
    )
    mro = bridge.loc[bridge["source_series_id"].eq("s_mro1")].iloc[0]
    bess = bridge.loc[bridge["source_series_id"].eq("s_bess")].iloc[0]
    unknown = bridge.loc[bridge["source_series_id"].eq("s_unknown")].iloc[0]

    assert mro["static_bridge_status"] == "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
    assert str(mro["candidate_central_element_id"]) == "277"
    assert float(mro["static_attribute__p46_potencia_efectiva"]) == 798.0
    assert bess["static_bridge_status"] == "EXCLUDED_BESS_NO_HYDRO_STATIC_JOIN"
    assert bess["candidate_central_element_id"] == ""
    assert unknown["static_bridge_status"] == "HOLD_NO_DOCUMENTARY_CENTRAL_MAPPING"
    assert mro["static_check__metadata_entity_name"] == True
    assert mro["static_ficha_name"] == "FICHA TECNICA DE CENTRAL HIDROELECTRICA"
    assert report["series_with_central_static_candidate"] == 1
    assert report["gold_authorized"] is False
    assert report["training_authorized"] is False

    equipment_candidates = pd.read_csv(
        output / "P02_COES_series_equipment_label_candidates.csv",
        keep_default_na=False,
    )
    assert len(equipment_candidates) == 1
    assert equipment_candidates.iloc[0]["candidate_equicodi"] == 9001


def test_holds_static_join_when_ficha_metadata_hash_disagrees(tmp_path):
    identity, static, metadata, equipment, mapping = _write_inputs(tmp_path)
    meta = pd.read_csv(metadata, keep_default_na=False)
    meta.loc[meta["entity_id"].eq(277), "source_sha256"] = "f" * 64
    meta.to_csv(metadata, index=False)

    output = tmp_path / "output"
    report = build_series_static_bridge(
        identity, static, metadata, equipment, mapping, output
    )
    bridge = pd.read_csv(
        output / "P02_COES_series_central_static_bridge.csv",
        keep_default_na=False,
    )
    mro = bridge.loc[bridge["source_series_id"].eq("s_mro1")].iloc[0]

    assert mro["static_bridge_status"] == "HOLD_STATIC_IDENTITY_VALIDATION"
    assert mro["candidate_central_element_id"] == ""
    assert report["series_with_central_static_candidate"] == 0
