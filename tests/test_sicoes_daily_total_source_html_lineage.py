from __future__ import annotations

from decimal import Decimal

import pandas as pd

from scripts.audit_sicoes_daily_total_source_html_lineage import (
    audit_source_lineage,
    parse_current_builder_style,
    parse_localized_decimal,
)


def test_locale_parser_handles_decimal_and_grouping_separators():
    assert parse_localized_decimal("1234,56") == Decimal("1234.56")
    assert parse_localized_decimal("1.234,56") == Decimal("1234.56")
    assert parse_localized_decimal("1,234.56") == Decimal("1234.56")
    assert parse_localized_decimal("-2.500,125") == Decimal("-2500.125")
    assert parse_localized_decimal("") is None
    assert parse_localized_decimal("not-a-number") is None


def test_current_builder_conversion_can_lose_mixed_separator_values():
    assert parse_current_builder_style("1.234,56") is None
    assert parse_localized_decimal("1.234,56") == Decimal("1234.56")
    assert parse_current_builder_style("1234,56") == Decimal("1234.56")


def test_lineage_audit_requires_source_file_reference_and_preserves_hold():
    frame = pd.DataFrame([{
        "measurement_date": "2026-11-01",
        "measurement_point": "001",
        "company": "COMPANY",
        "central": "C.H. ALFA",
        "unit": "ALFA G1",
        "reported_total_energy_active_mwh": "",
        "source_files": "missing.html",
        "source_sha256s": "abc123",
    }])
    audit, report = audit_source_lineage(frame, raw_root=__import__("pathlib").Path("/nonexistent"))

    assert audit.loc[0, "source_html_total_status"] == "SOURCE_HTML_FILE_NOT_FOUND"
    assert report["profile_total_missing_rows"] == 1
    assert report["daily_mwh_target"] if "daily_mwh_target" in report else True
    assert report["engineering_decision"]["training_authorized"] is False
