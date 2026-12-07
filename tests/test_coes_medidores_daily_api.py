from datetime import date

from scripts.probe_coes_medidores_daily_api import inspect_payload


def test_inspect_payload_requires_requested_measurement_date():
    row = {"Medifecha": "2026-11-01T00:00:00-05:00"}
    row.update({f"H{i}": 1.0 for i in range(1, 97)})
    result = inspect_payload([row], date(2026, 11, 1))
    assert result["matching_date_rows"] == 1
    assert result["has_96_interval_schema"] is True


def test_inspect_payload_does_not_accept_wrong_date():
    row = {"Medifecha": "2026-11-02T00:00:00-05:00"}
    row.update({f"H{i}": 1.0 for i in range(1, 97)})
    result = inspect_payload([row], date(2026, 11, 1))
    assert result["matching_date_rows"] == 0
    assert result["has_96_interval_schema"] is False
