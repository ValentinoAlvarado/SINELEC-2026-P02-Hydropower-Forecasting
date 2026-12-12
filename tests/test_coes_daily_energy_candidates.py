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



def _write_semantics(
    root: Path,
    *,
    parameter_class: str = "ACTIVE_ENERGY_DELIVERED",
    quantity_unit: str = "kWh",
) -> Path:
    path = root / "coes_interval_semantics.approved.json"
    payload = {
        "review_status": "VERIFIED",
        "parameter_id": "4",
        "parameter_label": "Energía activa entregada",
        "information_type": "Activa",
        "parameter_class": parameter_class,
        "quantity_unit": quantity_unit,
        "interval_minutes": 15,
        "intervals_per_day": 96,
        "timestamp_timezone": "America/Lima",
        "timestamp_semantics": "END_OF_INTERVAL",
        "timestamp_timezone_status": "VERIFIED",
        "timestamp_semantics_status": "VERIFIED",
        "operating_day_rule": "interval_end_minus_15min_calendar_date",
        "operating_day_rule_status": "VERIFIED",
        "parameter_evidence_ref": "COES meter export parameter selection",
        "unit_evidence_ref": "COES export metadata / signed source specification",
        "measurement_boundary": "Bornes de generación de la unidad",
        "measurement_boundary_status": "VERIFIED",
        "measurement_boundary_evidence_ref": "COES approved meter-point record",
        "reviewer": "P02 engineering review",
        "reviewed_at": "2026-12-09T15:00:00-05:00",
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_corroborated_candidate_semantics(root: Path) -> Path:
    path = root / "coes_interval_semantics.corroborated.yaml"
    payload = {
        "review_status": "CORROBORATED_CANDIDATE",
        "reviewer": "P02 engineering audit",
        "reviewed_at": "2026-12-09T16:00:00-05:00",
        "parameter_id": "1",
        "parameter_label": "Potencia Activa (MW)",
        "information_type": "Activa",
        "parameter_class": "AVERAGE_ACTIVE_POWER_CANDIDATE",
        "quantity_unit": "MW",
        "interval_minutes": 15,
        "intervals_per_day": 96,
        "timestamp_timezone": "America/Lima",
        "timestamp_semantics": "END_OF_INTERVAL",
        "timestamp_timezone_status": "CANDIDATE_NOT_VERIFIED",
        "timestamp_semantics_status": "CANDIDATE_NOT_VERIFIED",
        "operating_day_rule": "interval_end_minus_15min_calendar_date",
        "operating_day_rule_status": "CANDIDATE_NOT_VERIFIED",
        "source_selection_status": "CODE_PATH_CONFIRMED_EXPORT_FILTER_MANIFEST_NOT_PRESERVED",
        "source_selection_provenance_ref": "scripts/download_coes_hydro_portal.py",
        "parameter_evidence_ref": "COES portal parameter selector",
        "unit_evidence_ref": "COES portal label Potencia Activa (MW)",
        "interval_statistic_evidence_ref": "118-row portal energy reconciliation",
        "daily_energy_reconciliation_evidence_ref": "median 0.00025 MWh; max 0.0035 MWh",
        "timestamp_evidence_ref": "COES H1-H96 quarter-hour slot labels",
        "regulatory_metering_evidence_ref": "Osinergmin PR-20 section 6.10.1",
        "empirical_reconciliation": {
            "rows_examined": 118,
            "rows_with_96_numeric_slots": 118,
            "median_abs_difference_mwh": 0.00025,
            "max_abs_difference_mwh": 0.0035,
        },
        "measurement_boundary": "UNRESOLVED_PER_SERIES",
        "measurement_boundary_status": "UNRESOLVED",
        "measurement_boundary_evidence_ref": "PR-20 defines locations but this series point is unresolved",
        "temporal_availability_status": "NOT_ESTABLISHED",
        "gold_authorized": False,
        "training_authorized": False,
    }
    import yaml
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path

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


def test_default_behavior_holds_when_source_semantics_are_not_verified(tmp_path):
    silver = _build_silver_fixture(tmp_path)

    result = build_daily_energy_candidates(silver)
    assert result["status"] == "BUILT"
    assert result["derived_rows"] == 0

    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    assert output["generation_energy_mwh_candidate"].isna().all()
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    incomplete = output.loc[output["source_series_id"].eq("s_incomplete")].iloc[0]
    assert complete["derivation_status"] == "HOLD_SOURCE_SEMANTICS_NOT_VERIFIED"
    assert incomplete["derivation_status"] == "HOLD_INCOMPLETE_96_INTERVAL_DAY"


def test_sums_interval_energy_and_converts_kwh_to_mwh_only_with_verified_contract(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_semantics(tmp_path, parameter_class="ACTIVE_ENERGY_DELIVERED", quantity_unit="kWh")

    result = build_daily_energy_candidates(silver, semantics_manifest=semantics)
    assert result["status"] == "BUILT"
    assert result["derived_rows"] == 1

    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    assert complete["generation_energy_mwh_candidate"] == 0.096
    assert complete["valid_interval_count_in_panel"] == 96
    assert complete["derivation_status"] == "DERIVED_CANDIDATE_FROM_VERIFIED_INTERVAL_SEMANTICS"
    assert complete["formula"] == "sum(interval_active_energy) with unit conversion"
    assert complete["entity_identity_status"] == "UNMAPPED_CANDIDATE_SERIES"
    assert str(complete["gold_authorized"]).lower() == "false"


def test_integrates_interval_average_power_only_when_power_statistic_is_explicit(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_semantics(tmp_path, parameter_class="AVERAGE_ACTIVE_POWER_DELIVERED", quantity_unit="MW")

    result = build_daily_energy_candidates(silver, semantics_manifest=semantics)
    assert result["derived_rows"] == 1

    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    assert complete["generation_energy_mwh_candidate"] == 24.0
    assert complete["formula"] == "0.25 * sum(interval_average_power_MW)"



def test_corrobated_portal_evidence_allows_candidate_mwh_but_not_gold(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_corroborated_candidate_semantics(tmp_path)

    result = build_daily_energy_candidates(silver, semantics_manifest=semantics)
    assert result["status"] == "BUILT"
    assert result["derived_rows"] == 1

    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    complete = output.loc[output["source_series_id"].eq("s_complete")].iloc[0]
    assert complete["generation_energy_mwh_candidate"] == 24.0
    assert complete["derivation_status"] == (
        "DERIVED_CANDIDATE_FROM_CORROBORATED_PORTAL_SEMANTICS"
    )
    assert complete["semantics_review_status"] == "CORROBORATED_CANDIDATE"
    assert complete["measurement_boundary_status"] == "UNRESOLVED"
    assert complete["temporal_availability_status"] == "NOT_ESTABLISHED"
    assert str(complete["gold_authorized"]).lower() == "false"
    assert str(complete["training_authorized"]).lower() == "false"

def test_corroborated_candidate_rejects_verified_timezone_claim_without_evidence(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_corroborated_candidate_semantics(tmp_path)
    import yaml
    payload = yaml.safe_load(semantics.read_text(encoding="utf-8"))
    payload["timestamp_timezone_status"] = "VERIFIED"
    semantics.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    import pytest
    with pytest.raises(ValueError, match="CANDIDATE_NOT_VERIFIED"):
        build_daily_energy_candidates(silver, semantics_manifest=semantics)


def test_semantics_manifest_must_be_complete_and_explicit(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_semantics(tmp_path)
    payload = json.loads(semantics.read_text(encoding="utf-8"))
    payload["timestamp_semantics"] = "START_OF_INTERVAL"
    semantics.write_text(json.dumps(payload), encoding="utf-8")

    import pytest
    with pytest.raises(ValueError, match="END_OF_INTERVAL"):
        build_daily_energy_candidates(silver, semantics_manifest=semantics)


def test_daily_energy_candidate_builder_reuses_matching_output_cache(tmp_path):
    silver = _build_silver_fixture(tmp_path)
    semantics = _write_semantics(tmp_path)
    first = build_daily_energy_candidates(silver, semantics_manifest=semantics)
    second = build_daily_energy_candidates(silver, semantics_manifest=semantics)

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

    semantics = _write_semantics(tmp_path)
    result = build_daily_energy_candidates(silver, semantics_manifest=semantics)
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

    semantics = _write_semantics(tmp_path)
    result = build_daily_energy_candidates(silver, semantics_manifest=semantics)
    assert result["derived_rows"] == 0
    output = pd.read_csv(silver / "coes_daily_energy_candidates.csv")
    assert output["generation_energy_mwh_candidate"].isna().all()
    assert set(output["derivation_status"]) == {"HOLD_INCOMPLETE_96_INTERVAL_DAY"}
