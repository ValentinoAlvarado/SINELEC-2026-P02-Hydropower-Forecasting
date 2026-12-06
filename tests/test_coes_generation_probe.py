import json

from scripts.probe_coes_generation_meters import INTERVAL_FIELDS, parse_rows, profile_rows


def test_parse_rows_discards_json_reference_entries():
    payload = json.dumps([{"Ptomedicodi": "point-1", "h1": 12.5}, {"$ref": "1"}]).encode()
    assert parse_rows(payload) == [{"Ptomedicodi": "point-1", "h1": 12.5}]

def test_parse_rows_accepts_wrapped_collection_case_insensitively():
    payload = json.dumps({"Data": [{"Ptomedicodi": "point-1"}]}).encode()
    assert parse_rows(payload) == [{"Ptomedicodi": "point-1"}]

def test_profile_matches_actual_coes_casing_and_all_96_intervals():
    row = {
        "Ptomedicodi": 1234,
        "TptoMediCodi": 1,
        "tipoinfocodidesc": "ENERGIA ACTIVA",
        "tptomedinomb": "PUNTO DE MEDICION",
        **{f"h{i}": float(i) for i in range(1, 97)},
    }
    result = profile_rows([row])
    assert result["record_count"] == 1
    assert result["point_code_field_detected"] is True
    assert result["point_name_field_detected"] is True
    assert result["measurement_description_field_detected"] is True
    assert result["distinct_ptomedicodi_values"] == 1
    assert result["point_code_name_pairs"] == 1
    assert result["measurement_descriptions"] == {"ENERGIA ACTIVA": 1}
    assert result["interval_fields_present"] == [f"H{i}" for i in range(1, 97)]
    assert result["interval_non_null_record_counts"]["H1"] == 1
    assert result["interval_non_null_record_counts"]["H96"] == 1
    assert len(INTERVAL_FIELDS) == 96

def test_profile_handles_missing_interval_values():
    result = profile_rows([{"Ptomedicodi": "p-1", "h1": None, "h2": 2.0}])
    assert result["interval_fields_present"] == ["H1", "H2"]
    assert result["interval_non_null_record_counts"] == {"H2": 1}
