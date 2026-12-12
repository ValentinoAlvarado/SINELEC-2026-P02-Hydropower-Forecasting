from datetime import date

from scripts.probe_coes_medidores_daily_api import inspect_payload


def _row(day: str, *, label: str = "POTENCIA ACTIVA GEN", code: int = 15):
    row = {
        "Medifecha": "0001-01-01T00:00:00",
        "DatePeriodo": "0001-01-01T00:00:00",
        "FechaFila": "0001-01-01T00:00:00",
        "Ptomedicodi": 404,
        "Emprcodi": 0,
        "Central": None,
        "Tipoinfocodidesc": label,
        "TptoMediCodi": code,
    }
    row.update({f"H{i}": 1.0 for i in range(1, 97)})
    return row


def test_profile_does_not_mistake_sentinel_dates_for_valid_dates():
    result = inspect_payload([_row("2026-11-01")], date(2026, 11, 1))
    assert result["rows_with_any_valid_date"] == 0
    assert result["matching_date_rows"] == 0
    assert result["date_field_profile"]["Medifecha"]["sentinel"] == 1
    assert result["rows_with_96_interval_fields"] == 1
    assert result["rows_with_96_non_null_interval_values"] == 1


def test_profile_classifies_active_and_reactive_measurements_separately():
    payload = [
        _row("2026-11-01", label="POTENCIA ACTIVA GEN", code=15),
        _row("2026-11-01", label="POTENCIA REACT GEN", code=58),
    ]
    result = inspect_payload(payload, date(2026, 11, 1))
    assert result["active_power_rows_by_label"] == 1
    assert result["reactive_power_rows_by_label"] == 1
    assert result["measurement_code_frequencies"] == {"15": 1, "58": 1}


def test_matching_date_can_be_found_in_any_documented_date_field():
    row = _row("2026-11-01")
    row["FechaFila"] = "2026-11-01T00:00:00-05:00"
    result = inspect_payload([row], date(2026, 11, 1))
    assert result["matching_date_rows"] == 1


def test_schema_presence_is_not_conditioned_on_date_filter_match():
    result = inspect_payload([_row("2026-11-01")], date(2026, 11, 2))
    assert result["matching_date_rows"] == 0
    assert result["has_96_interval_schema"] is True
