import json

from scripts.probe_coes_generation_post_metadata import build_audit, parse_rows


def test_parse_rows_accepts_wrappers_and_discards_reference_rows():
    payload = json.dumps({
        "Data": [
            {"Ptomedicodi": 404, "Central": "CENTRAL X"},
            {"$ref": "1"},
        ]
    }).encode()
    assert parse_rows(payload) == [{"Ptomedicodi": 404, "Central": "CENTRAL X"}]


def test_audit_extracts_central_equipment_company_and_dates_without_approving_training():
    rows = [{
        "Ptomedicodi": 404,
        "Central": "C.H. EJEMPLO",
        "Equinomb": "G1",
        "Emprnomb": "EMPRESA EJEMPLO",
        "Tgenernomb": "Hidráulica",
        "Medifecha": "2024-01-01T00:15:00-05:00",
        "Tipoinfocodidesc": "POTENCIA ACTIVA GEN",
        "H1": 12.3,
        "H96": 11.8,
    }]
    audit = build_audit(rows, "2024-01-01", b"fixture")
    assert audit["distinct_ptomedicodi_count"] == 1
    candidate = audit["point_metadata_candidates"][0]
    assert candidate["ptomedicodi"] == "404"
    assert candidate["metadata_variants"][0]["Central"] == "C.H. EJEMPLO"
    assert candidate["mapping_status"] == "CANDIDATE_REQUIRES_PRIMARY_CROSS_VALIDATION"
    assert audit["unit_status"] == "NOT ESTABLISHED BY THIS PROBE"
    assert audit["training_ready"] is False


def test_missing_central_metadata_is_explicitly_unresolved():
    audit = build_audit(
        [{"Ptomedicodi": 404, "H1": 1.0}],
        "2024-01-01",
        b"fixture",
    )
    assert audit["point_metadata_candidates"][0]["mapping_status"] == (
        "UNRESOLVED_NO_CENTRAL_OR_EQUIPMENT_LABEL"
    )
    assert "Central" in audit["metadata_fields_missing"]
