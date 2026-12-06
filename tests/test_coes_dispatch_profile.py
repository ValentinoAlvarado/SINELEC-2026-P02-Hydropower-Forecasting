import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from profile_coes_dispatch_year import INTERVAL_FIELDS, load_rows, numeric, profile  # noqa: E402


def test_profile_separates_hydro_name_candidates_from_verified_identity():
    rows = [
        {
            "Medifecha": "2025-01-01T00:00:00",
            "Ptomedicodi": 101,
            "NombreEquipo": "C.H. MANTARO",
            "NombreEmpresa": "ELECTROPERU",
            "Tipoinfoabrev": "MW",
            **{f"H{i}": 100 + i for i in range(1, 49)},
        },
        {
            "Medifecha": "2025-01-01T00:00:00",
            "Ptomedicodi": 900,
            "NombreEquipo": "TG1",
            "NombreEmpresa": "THERMAL CO",
            "Tipoinfoabrev": "MW",
            **{f"H{i}": 20 for i in range(1, 49)},
        },
    ]

    result = profile(rows)

    assert len(result["catalogue"]) == 2
    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["ptomedicodi"] == "101"
    assert result["candidates"][0]["identity_status"] == "UNVERIFIED"
    assert result["quality"]["record_count"] == 2
    assert result["quality"]["unique_dates"] == 1
    assert result["quality"]["unique_point_codes"] == 2


def test_profile_counts_missing_values_and_duplicate_observation_keys():
    base = {
        "Medifecha": "2025-01-01",
        "Ptomedicodi": "101",
        "NombreEquipo": "C.H. MANTARO",
        "NombreEmpresa": "ELECTROPERU",
        "Tipoinfoabrev": "MW",
    }
    rows = [
        {**base, **{f"H{i}": 10 for i in range(1, 49)}},
        {**base, **{f"H{i}": None if i == 1 else 10 for i in range(1, 49)}},
    ]

    result = profile(rows)

    assert result["quality"]["duplicate_day_point_measurement_groups"] == 1
    assert result["quality"]["MW_H1_nulls"] == 1
    assert result["quality"]["unique_point_codes"] == 1


def test_numeric_rejects_non_finite_and_accepts_decimal_comma():
    assert numeric("12,5") == 12.5
    assert numeric("NaN") is None
    assert numeric("Infinity") is None
    assert numeric(None) is None


def test_interval_schema_is_48_half_hour_fields():
    assert len(INTERVAL_FIELDS) == 48
    assert INTERVAL_FIELDS[0] == "H1"
    assert INTERVAL_FIELDS[-1] == "H48"


def test_load_rows_accepts_wrapped_response_and_filters_reference_objects(tmp_path):
    path = tmp_path / "fixture.json"
    path.write_text(
        '{"Data":[{"Ptomedicodi":101},{"$ref":"1"}]}',
        encoding="utf-8",
    )

    assert load_rows(path) == [{"Ptomedicodi": 101}]
