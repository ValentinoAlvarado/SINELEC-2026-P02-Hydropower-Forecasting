import json

from scripts.probe_coes_generation_parameter_semantics import (
    build_report,
    parse_rows,
    profile_payload,
)


def _payload(point="P-1", value=1.0):
    return json.dumps([{
        "Ptomedicodi": point,
        "tipoinfocodidesc": "POTENCIA ACTIVA GEN",
        "h1": value,
    }]).encode()


def test_parse_rows_accepts_case_insensitive_wrapper_and_discards_refs():
    payload = json.dumps({"Data": [{"Ptomedicodi": "P-1"}, {"$ref": "1"}]}).encode()
    assert parse_rows(payload) == [{"Ptomedicodi": "P-1"}]


def test_profile_payload_is_deterministic_and_does_not_claim_units():
    profile = profile_payload(_payload())
    assert profile["record_count"] == 1
    assert profile["distinct_point_codes"] == 1
    assert profile["measurement_descriptions"] == {"POTENCIA ACTIVA GEN": 1}
    assert len(profile["raw_sha256"]) == 64


def test_report_detects_byte_identical_responses_without_approving_training():
    a = profile_payload(_payload())
    results = [
        {"requested_date": date, "http_status": 200, **a}
        for date in ("2024-01-01", "2024-06-01", "2024-12-01")
    ]
    report = build_report(results, created_at="2026-12-06T00:00:00+00:00")
    assert report["assessment"]["raw_responses_identical"] is True
    assert report["assessment"]["profiles_identical"] is True
    assert report["assessment"]["training_ready"] is False
    assert report["assessment"]["timestamp_semantics"] == "NOT ESTABLISHED"


def test_report_distinguishes_changed_responses():
    first = profile_payload(_payload("P-1", 1.0))
    second = profile_payload(_payload("P-2", 2.0))
    report = build_report([
        {"http_status": 200, **first},
        {"http_status": 200, **second},
    ])
    assert report["assessment"]["raw_responses_identical"] is False
    assert report["assessment"]["profiles_identical"] is False


def test_incomplete_comparison_is_not_interpreted():
    report = build_report([
        {"http_status": 200, **profile_payload(_payload())},
        {"http_status": None, "error": "timeout"},
    ])
    assert report["assessment"]["raw_responses_identical"] is None
    assert report["assessment"]["all_requests_succeeded"] is False
