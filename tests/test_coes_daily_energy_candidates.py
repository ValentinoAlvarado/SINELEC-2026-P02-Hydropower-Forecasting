from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

import pandas as pd

from scripts.build_coes_daily_energy_candidates import build_daily_energy_candidates


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _record(path: Path) -> dict:
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": _sha(path)}


def _build_silver_fixture(root: Path) -> Path:
    silver = root / "silver"
    silver.mkdir(parents=True)
    panel = silver / "silver_coes_15min_panel.csv.gz"
    daily = silver / "silver_coes_daily_quality.csv"

    headers = [
        "interval_end_timestamp_source",
        "interval_start_timestamp_candidate",
        "operating_date_candidate",
        "source_file",
        "timestamp_sequence_flag",
        "s_complete",
        "s_incomplete",
    ]
    with gzip.open(panel, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        for index in range(96):
            stamp = pd.Timestamp("2025-01-01 00:15") + pd.Timedelta(minutes=15 * index)
            writer.writerow([
                stamp.isoformat(),
                (stamp - pd.Timedelta(minutes=15)).isoformat(),
                "2025-01-01",
                "2024-2025.csv",
                "EXPECTED_CADENCE" if index else "FIRST_TIMESTAMP",
                "1.0",
                "" if index == 95 else "2.0",
            ])

    pd.DataFrame([
        {
            "source_series_id": "s_complete",
            "source_series_label_candidate": "Central A",
            "operating_date_candidate": "2025-01-01",
            "negative_intervals": 0,
            "complete_96_unique_regular_valid_intervals": True,
        },
        {
            "source_series_id": "s_incomplete",
            "source_series_label_candidate": "Central B",
            "operating_date_candidate": "2025-01-01",
            "negative_intervals": 0,
            "complete_96_unique_regular_valid_intervals": False,
        },
    ]).to_csv(daily, index=False)

    manifest = {
        "outputs": [_record(panel), _record(daily)],
        "zero_run_review_threshold_intervals": 4,
        "zero_run_review_threshold_minutes": 60,
        "daily_energy_derived": False,
        "training_authorized": False,
    }
    (silver / "silver_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    return silver


def test_builds_candidate_mwh_only_for_complete_96_interval_days(tmp_path):
    silver = _build_silver_fixture(tmp_path)

    result = build_daily_energy_candidates(silver)
    assert result["status"] == "BUILT"
    assert result["derived_rows"] == 1

    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    incomplete = output.loc[output["source_series_id"].eq("s_incomplete")].iloc[0]

    assert complete["generation_energy_mwh_candidate"] == 24.0
    assert complete["valid_interval_count_in_panel"] == 96
    assert complete["derivation_status"] == (
        "FORMULA_APPLIED_96_INTERVAL_AVERAGE_MW_ASSUMPTION"
    )
    assert pd.isna(incomplete["generation_energy_mwh_candidate"])
    assert incomplete["derivation_status"] == "HOLD_INCOMPLETE_96_INTERVAL_DAY"


def test_daily_energy_candidate_builder_reuses_matching_output_cache(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    first = build_daily_energy_candidates(silver)
    second = build_daily_energy_candidates(silver)

    assert first["status"] == "BUILT"
    assert second["status"] == "REUSED"
    assert second["derived_rows"] == 1


def test_negative_interval_keeps_daily_energy_candidate_on_hold(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    daily_path = silver / "silver_coes_daily_quality.csv"
    daily = pd.read_csv(daily_path)
    daily.loc[daily["source_series_id"].eq("s_complete"), "negative_intervals"] = 1
    daily.to_csv(daily_path, index=False)

    # Refresh source Silver hashes in the fixture manifest.
    manifest_path = silver / "silver_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel_path = silver / "silver_coes_15min_panel.csv.gz"
    manifest["outputs"] = [_record(panel_path), _record(daily_path)]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = build_daily_energy_candidates(silver)
    assert result["derived_rows"] == 0
    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    assert pd.isna(complete["generation_energy_mwh_candidate"])
    assert complete["derivation_status"] == "HOLD_NEGATIVE_INTERVAL_REVIEW"

def test_no_complete_days_emits_hold_candidates_instead_of_crashing(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    daily_path = silver / "silver_coes_daily_quality.csv"
    daily = pd.read_csv(daily_path)
    daily["complete_96_unique_regular_valid_intervals"] = False
    daily.to_csv(daily_path, index=False)

    manifest_path = silver / "silver_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel_path = silver / "silver_coes_15min_panel.csv.gz"
    manifest["outputs"] = [_record(panel_path), _record(daily_path)]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = build_daily_energy_candidates(silver)
    assert result["derived_rows"] == 0
    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    assert output["generation_energy_mwh_candidate"].isna().all()
    assert set(output["derivation_status"]) == {"HOLD_INCOMPLETE_96_INTERVAL_DAY"}
