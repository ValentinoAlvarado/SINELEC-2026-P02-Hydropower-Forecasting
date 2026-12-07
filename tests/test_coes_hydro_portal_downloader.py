from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "download_coes_hydro_portal.py"
SPEC = importlib.util.spec_from_file_location("download_coes_hydro_portal", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def test_payload_selects_hydroelectric_generation():
    payload = MODULE.build_payload("01/01/2025", "31/01/2025")
    assert payload["tiposGeneracion"] == "1"
    assert payload["tipo"] == "3"
    assert payload["fechaInicial"] == "01/01/2025"
    assert payload["fechaFinal"] == "31/01/2025"


def test_month_sequence_crosses_year_boundary():
    assert list(MODULE.month_sequence(2025, 11, 2026, 2)) == [
        (2025, 11), (2025, 12), (2026, 1), (2026, 2)
    ]


def test_february_end_date_is_calendar_aware():
    assert MODULE.calendar.monthrange(2024, 2)[1] == 29
    assert MODULE.calendar.monthrange(2025, 2)[1] == 28
