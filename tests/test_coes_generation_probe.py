import json
from scripts.probe_coes_generation_meters import INTERVAL_FIELDS, parse_rows, profile_rows

def test_parse_rows_discards_json_reference_entries():
    payload = json.dumps([{"PTOMEDICODI": "point-1", "H1": 12.5}, {"$ref": "1"}]).encode()
    assert parse_rows(payload) == [{"PTOMEDICODI": "point-1", "H1": 12.5}]

def test_parse_rows_accepts_wrapped_collection():
    payload = json.dumps({"Data": [{"PTOMEDICODI": "point-1"}]}).encode()
    assert parse_rows(payload) == [{"PTOMEDICODI": "point-1"}]

def test_profile_reports_intervals_without_unit_inference():
    result = profile_rows([{"PTOMEDICODI": "point-1", "H1": 10.0, "H96": None,
                            "Tipoinfocodidesc": "Activa"}])
    assert result["record_count"] == 1
    assert result["distinct_ptomedicodi_values"] == 1
    assert result["interval_fields_present"] == ["H1", "H96"]
    assert result["interval_non_null_record_counts"] == {"H1": 1}
    assert result["measurement_descriptions"] == {"Activa": 1}
    assert len(INTERVAL_FIELDS) == 96
