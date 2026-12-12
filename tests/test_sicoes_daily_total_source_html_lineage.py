from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pandas as pd

from scripts.audit_sicoes_daily_total_source_html_lineage import (
    _resolve_page_candidate,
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


def test_hash_resolves_duplicate_basenames_with_different_content(tmp_path: Path):
    first_dir = tmp_path / "copy_a"
    second_dir = tmp_path / "copy_b"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / "page_0001.html"
    second = second_dir / "page_0001.html"
    first.write_text("<table>original</table>", encoding="utf-8")
    second.write_text("<table>different</table>", encoding="utf-8")
    expected = {hashlib.sha256(first.read_bytes()).hexdigest()}

    path, status, hashes = _resolve_page_candidate(
        [second, first], expected_hashes=expected, digest_cache={}
    )

    assert status == "RESOLVED"
    assert path == first
    assert hashes == sorted(expected)


def test_identical_duplicate_copies_are_safe_to_resolve(tmp_path: Path):
    first = tmp_path / "a" / "page.html"
    second = tmp_path / "b" / "page.html"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text("<table>same bytes</table>", encoding="utf-8")
    second.write_text("<table>same bytes</table>", encoding="utf-8")
    expected = {hashlib.sha256(first.read_bytes()).hexdigest()}

    path, status, hashes = _resolve_page_candidate(
        [second, first], expected_hashes=expected, digest_cache={}
    )

    assert status == "RESOLVED"
    assert path == first
    assert hashes == sorted(expected)


def test_hash_resolution_refuses_mismatch_and_unverified_ambiguity(tmp_path: Path):
    first = tmp_path / "a.html"
    second = tmp_path / "b.html"
    first.write_text("A", encoding="utf-8")
    second.write_text("B", encoding="utf-8")

    path, status, _ = _resolve_page_candidate(
        [first, second], expected_hashes={"not-a-real-hash"}, digest_cache={}
    )
    assert path is None
    assert status == "HASH_MISMATCH"

    path, status, hashes = _resolve_page_candidate(
        [first, second], expected_hashes=set(), digest_cache={}
    )
    assert path is None
    assert status == "AMBIGUOUS"
    assert len(hashes) == 2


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
    audit, report = audit_source_lineage(frame, raw_root=Path("/nonexistent"))

    assert audit.loc[0, "source_html_total_status"] == "SOURCE_HTML_FILE_NOT_FOUND"
    assert report["profile_total_missing_rows"] == 1
    assert report["engineering_decision"]["training_authorized"] is False
