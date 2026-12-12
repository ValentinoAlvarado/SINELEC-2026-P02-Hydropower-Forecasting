from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from scripts.audit_sicoes_daily_total_source_html_lineage import _profile_key
from scripts.rebuild_sicoes_profiles_from_preserved_html import (
    rebuild_profiles_from_lineage,
)


def _html_page(total: str) -> str:
    intervals = "".join(
        f"<th>{hour:02d}:{minute:02d}</th>"
        for hour in range(24)
        for minute in (0, 15, 30, 45)
    )
    values = "".join("<td>1,5</td>" for _ in range(96))
    return (
        "<table><thead><tr><th>Fecha</th><th>Punto de Medición</th>"
        "<th>Empresa</th><th>Central</th><th>Unidad</th>"
        "<th>Total Energía Activa (MWh)</th>"
        + intervals
        + "</tr></thead><tbody><tr><td>01/11/2026</td><td>PT-001</td>"
        "<td>Empresa A</td><td>Central A</td><td>U1</td><td>"
        + total
        + "</td>"
        + values
        + "</tr></tbody></table>"
    )


def test_rebuild_recovers_locale_lost_total_without_modifying_original(tmp_path: Path):
    raw = tmp_path / "raw"
    raw.mkdir()
    page = raw / "page.html"
    page.write_text(_html_page("1.234,56"), encoding="utf-8")
    page_hash = hashlib.sha256(page.read_bytes()).hexdigest()

    original = pd.DataFrame([{
        "measurement_date": "2026-11-01",
        "measurement_point": "PT-001",
        "company": "Empresa A",
        "central": "Central A",
        "unit": "U1",
        "reported_total_energy_active_mwh": "",
        "source_files": "page.html",
        "source_sha256s": page_hash,
    }])
    profiles_path = tmp_path / "profiles.csv"
    original.to_csv(profiles_path, index=False)
    input_hash = hashlib.sha256(profiles_path.read_bytes()).hexdigest()

    lineage = pd.DataFrame([{
        "measurement_date": "2026-11-01",
        "measurement_point": "PT-001",
        "company": "Empresa A",
        "central": "Central A",
        "unit": "U1",
        "source_files_resolved": "page.html",
        "source_html_paths_resolved": str(page),
        "source_html_total_status": "LIKELY_LOCALE_PARSER_LOSS",
        "source_html_sha256_verified": True,
    }])
    lineage_path = tmp_path / "lineage.csv"
    lineage.to_csv(lineage_path, index=False)
    report_path = tmp_path / "lineage_report.json"
    report_path.write_text(json.dumps({"profile_input_sha256": input_hash}), encoding="utf-8")

    result = rebuild_profiles_from_lineage(
        profiles_path, lineage_path, report_path, tmp_path / "rebuilt"
    )

    assert result["recovered_total_rows"] == 1
    assert result["remaining_missing_total_rows"] == 0
    recovered = pd.read_csv(result["recovered_profiles_csv"])
    assert recovered.loc[0, "reported_total_energy_active_mwh"] == pytest.approx(1234.56)
    assert recovered.loc[0, "measurement_point_source_header"] == "Punto de Medición"
    assert recovered.loc[0, "measurement_point_identifier_type"] == (
        "PORTAL_POINT_LABEL_IDENTIFIER_UNVERIFIED"
    )
    assert pd.read_csv(profiles_path).loc[0, "reported_total_energy_active_mwh"] != 1234.56
    manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert manifest["engineering_decision"]["gold_authorized"] is False
    assert manifest["engineering_decision"]["training_authorized"] is False


def test_rebuild_rejects_lineage_for_different_original_profile(tmp_path: Path):
    profiles_path = tmp_path / "profiles.csv"
    pd.DataFrame([{
        "measurement_date": "2026-11-01",
        "measurement_point": "PT-001",
        "company": "Empresa A",
        "central": "Central A",
        "unit": "U1",
        "reported_total_energy_active_mwh": "",
        "source_files": "page.html",
        "source_sha256s": "abc",
    }]).to_csv(profiles_path, index=False)
    lineage_path = tmp_path / "lineage.csv"
    pd.DataFrame(columns=[
        "measurement_date", "measurement_point", "company", "central", "unit",
        "source_files_resolved", "source_html_paths_resolved",
        "source_html_total_status", "source_html_sha256_verified",
    ]).to_csv(lineage_path, index=False)
    report_path = tmp_path / "lineage_report.json"
    report_path.write_text(json.dumps({"profile_input_sha256": "wrong"}), encoding="utf-8")

    with pytest.raises(ValueError, match="different profile file hash"):
        rebuild_profiles_from_lineage(
            profiles_path, lineage_path, report_path, tmp_path / "rebuilt"
        )



def test_rebuild_cli_imports_when_executed_directly(tmp_path: Path):
    repository_root = Path(__file__).resolve().parents[1]
    script = repository_root / "scripts" / "rebuild_sicoes_profiles_from_preserved_html.py"
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Rebuild SICOES source-native daily profiles" in result.stdout
