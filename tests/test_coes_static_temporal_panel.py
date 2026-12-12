from __future__ import annotations

import pandas as pd

from hydropower_forecasting.data.coes_static_temporal_panel import build_static_temporal_candidate_panel


def test_joins_series_and_daily_target_to_static_dimensions_with_snapshot_hold(tmp_path):
    identity = tmp_path / "identity.csv"
    centrals = tmp_path / "central_dimension.csv"
    units = tmp_path / "unit_dimension.csv"
    central_map = tmp_path / "central.yaml"
    unit_map = tmp_path / "unit.yaml"
    target = tmp_path / "target.csv"
    output = tmp_path / "output"

    pd.DataFrame([
        {"source_series_id": "s1", "source_series_label_candidate": "GEN TEST -G1",
         "matched_candidate_group": "TEST_GROUP", "matched_rule_ids": "TEST_RULE",
         "technology_candidate": "HYDRO"},
        {"source_series_id": "s2", "source_series_label_candidate": "OTHER LABEL",
         "matched_candidate_group": "", "matched_rule_ids": "",
         "technology_candidate": "UNRESOLVED"},
    ]).to_csv(identity, index=False)
    pd.DataFrame([{
        "central_element_id": 100, "central_name": "C.H. RIO TEST", "company": "GEN TEST S.A.",
        "consultation_datetime": "2026-12-09T02:14:00", "central__power_effective": "12.5",
    }]).to_csv(centrals, index=False)
    pd.DataFrame([{
        "unit_element_id": 101, "central_element_id": 100, "central_name": "C.H. RIO TEST",
        "company": "GEN TEST S.A.", "unit_name": "G1 (RIO TEST)", "unit_code_candidate": "G1",
        "consultation_datetime": "2026-12-09T02:14:00", "unit__power_effective": "7.5",
    }]).to_csv(units, index=False)
    central_map.write_text(
        "mappings:\n  - rule_id: TEST_RULE\n    candidate_group: TEST_GROUP\n"
        "    central_element_id: 100\n    expected_central_tokens: [RIO, TEST]\n"
        "    expected_company_tokens: [GEN, TEST]\n",
        encoding="utf-8",
    )
    unit_map.write_text(
        "mappings:\n  - rule_id: TEST_RULE\n    candidate_group: TEST_GROUP\n"
        "    central_element_id: 100\n    series_to_unit_alias:\n"
        "      - {series_suffix: G1, unit_alias: G1}\n",
        encoding="utf-8",
    )
    pd.DataFrame([{
        "source_series_id": "s1", "date": "2025-01-01",
        "generation_energy_mwh_candidate": 100.0, "derivation_status": "CANDIDATE",
    }]).to_csv(target, index=False)

    result = build_static_temporal_candidate_panel(
        identity, centrals, units, central_map, unit_map, output, target
    )
    assert result["series_count"] == 2
    assert result["central_static_candidate_series"] == 1
    assert result["unit_static_candidate_series"] == 1
    crosswalk = pd.read_csv(
        output / "P02_COES_series_static_candidate_crosswalk.csv", keep_default_na=False
    )
    matched = crosswalk.loc[crosswalk["source_series_id"].eq("s1")].iloc[0]
    assert str(matched["candidate_central_element_id"]) == "100"
    assert str(matched["candidate_unit_element_id"]) == "101"
    assert matched["static_predictors_authorized"] in (False, "False")
    panel = pd.read_csv(
        output / "P02_COES_static_target_candidate_panel.csv.gz", keep_default_na=False
    )
    assert len(panel) == 1
    assert panel.loc[0, "generation_energy_mwh_candidate"] == 100.0
    assert float(panel.loc[0, "unit__power_effective"]) == 7.5
    assert result["training_authorized"] is False


def test_static_temporal_panel_reuses_matching_hash_cache(tmp_path):
    identity = tmp_path / "identity.csv"
    centrals = tmp_path / "central_dimension.csv"
    units = tmp_path / "unit_dimension.csv"
    central_map = tmp_path / "central.yaml"
    unit_map = tmp_path / "unit.yaml"
    pd.DataFrame([{
        "source_series_id": "s1", "source_series_label_candidate": "UNKNOWN SERIES",
        "matched_candidate_group": "", "matched_rule_ids": "",
        "technology_candidate": "UNRESOLVED",
    }]).to_csv(identity, index=False)
    pd.DataFrame(columns=["central_element_id", "central_name", "company", "consultation_datetime"]).to_csv(centrals, index=False)
    pd.DataFrame(columns=["unit_element_id", "central_element_id", "unit_name", "unit_code_candidate", "consultation_datetime"]).to_csv(units, index=False)
    central_map.write_text("mappings: []\n", encoding="utf-8")
    unit_map.write_text("mappings: []\n", encoding="utf-8")
    output = tmp_path / "out"
    first = build_static_temporal_candidate_panel(identity, centrals, units, central_map, unit_map, output)
    second = build_static_temporal_candidate_panel(identity, centrals, units, central_map, unit_map, output)
    assert first["status"] == "BUILT"
    assert second["status"] == "REUSED_VALID_CACHE"
