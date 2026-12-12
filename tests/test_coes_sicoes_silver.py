from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from hydropower_forecasting.data.coes_sicoes_silver import (
    CoesSicoesSilverError,
    build_coes_sicoes_silver,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _profile_fixture(path: Path) -> None:
    slot_names = [f"source_slot_{i:02d}" for i in range(1, 97)]
    rows = []
    for date, point, central, unit, total in [
        ("2026-11-01", "001", "C.H. ALFA", "ALFA G1", "12.5"),
        ("2026-11-01", "002", "BESS TEST", "BESS TEST", "-0.2"),
        ("2026-11-02", "001", "C.H. ALFA", "ALFA G1", "0"),
    ]:
        row = {
            "measurement_date": date,
            "measurement_point": point,
            "company": "EMPRESA A",
            "central": central,
            "unit": unit,
            "reported_total_energy_active_mwh": total,
            "interval_count": 96,
            "valid_interval_count": 96,
            "missing_interval_count": 0,
            "profile_complete": True,
            "source_files": "page1.html",
            "source_sha256s": "abc",
        }
        row.update({name: 1.0 for name in slot_names})
        rows.append(row)
    pd.DataFrame(rows).to_csv(path, index=False)


def test_build_coes_source_native_silver_preserves_hold_and_excludes_bess_candidate(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for name, content in [("page1.html", b"data page"), ("page2.html", b"aggregate terminal page")]:
        (raw / name).write_bytes(content)
    profile = tmp_path / "profiles.csv"
    _profile_fixture(profile)
    probe = {
        "status": "SOURCE_NATIVE_PROFILE_BUILT",
        "requested_window": {"start": "2026-11-01", "end": "2026-11-02"},
        "acquisition": {
            "status": "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE",
            "pagination_completeness": "EMPTY_TERMINAL_PAGE_OBSERVED",
        },
        "raw_pages": [
            {"file": "page1.html", "bytes": 9, "sha256": _sha(raw / "page1.html"), "page": 1},
            {"file": "page2.html", "bytes": (raw / "page2.html").stat().st_size, "sha256": _sha(raw / "page2.html"), "page": 2},
        ],
        "daily_profile": {"output_sha256": _sha(profile)},
    }
    probe_path = tmp_path / "probe.json"
    probe_path.write_text(json.dumps(probe), encoding="utf-8")
    report = build_coes_sicoes_silver(
        profile_csv=profile,
        probe_report_json=probe_path,
        raw_dir=raw,
        output_dir=tmp_path / "silver",
    )
    silver = pd.read_csv(tmp_path / "silver/silver_coes_sicoes_daily_source_profiles.csv")
    assert report["rows"] == 3
    assert report["raw_pages_verified"] == 2
    assert report["source_reported_daily_energy_zero_retained"] == 1
    assert report["source_reported_daily_energy_negative"] == 1
    assert report["bess_storage_candidate_rows"] == 1
    assert report["gold_status"] == "HOLD"
    assert report["training_authorized"] is False
    assert "generation_energy_mwh" not in silver.columns
    assert silver.loc[silver["plant_name_source"] == "BESS TEST", "cohort_status"].iloc[0] == "EXCLUDE_NONHYDRO_STORAGE_CANDIDATE"
    assert silver["identity_status"].eq("UNVERIFIED").all()
    assert silver["target_admission_status"].eq("HOLD").all()
    assert silver["available_at"].isna().all()
    assert silver["interval_semantics_status"].eq("HOLD_PARAMETER_UNIT_AND_STATISTIC_NOT_RECONCILED").all()
    assert silver.filter(regex=r"^source_slot_").shape[1] == 96


def test_build_coes_silver_rejects_raw_sha_mismatch(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "page1.html").write_bytes(b"wrong")
    (raw / "page2.html").write_bytes(b"aggregate terminal page")
    profile = tmp_path / "profiles.csv"
    _profile_fixture(profile)
    probe = {
        "status": "SOURCE_NATIVE_PROFILE_BUILT",
        "acquisition": {"status": "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"},
        "raw_pages": [
            {"file": "page1.html", "bytes": 5, "sha256": "bad", "page": 1},
            {"file": "page2.html", "bytes": 24, "sha256": _sha(raw / "page2.html"), "page": 2},
        ],
        "daily_profile": {"output_sha256": _sha(profile)},
    }
    probe_path = tmp_path / "probe.json"
    probe_path.write_text(json.dumps(probe), encoding="utf-8")
    with pytest.raises(CoesSicoesSilverError, match="SHA-256 mismatch"):
        build_coes_sicoes_silver(
            profile_csv=profile,
            probe_report_json=probe_path,
            raw_dir=raw,
            output_dir=tmp_path / "silver",
        )
