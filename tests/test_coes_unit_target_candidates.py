from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from scripts.build_coes_unit_target_candidates import (
    ATTACHED_STATUS,
    UnitTargetCandidateError,
    build_unit_target_candidates,
)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fingerprint(path):
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": _sha(path)}


def _inputs(tmp_path, *, duplicate_unit: bool = False):
    daily = pd.DataFrame([
        {
            "source_series_id": "S1",
            "source_series_label_candidate": "COES - G1",
            "date": "2025-01-01",
            "generation_energy_mwh_candidate": 120.5,
            "derivation_status": "DERIVED_CANDIDATE_FROM_CORROBORATED_PORTAL_SEMANTICS",
            "valid_interval_count_in_panel": 96,
            "negative_intervals": 0,
            "complete_96_unique_regular_valid_intervals": True,
            "gold_authorized": False,
            "training_authorized": False,
        },
        {
            "source_series_id": "S1",
            "source_series_label_candidate": "COES - G1",
            "date": "2025-01-02",
            "generation_energy_mwh_candidate": "",
            "derivation_status": "HOLD_INCOMPLETE_96_INTERVAL_DAY",
            "valid_interval_count_in_panel": 90,
            "negative_intervals": 0,
            "complete_96_unique_regular_valid_intervals": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
        {
            "source_series_id": "S2",
            "source_series_label_candidate": "COES - G2",
            "date": "2025-01-01",
            "generation_energy_mwh_candidate": 98.0,
            "derivation_status": "DERIVED_CANDIDATE_FROM_CORROBORATED_PORTAL_SEMANTICS",
            "valid_interval_count_in_panel": 96,
            "negative_intervals": 0,
            "complete_96_unique_regular_valid_intervals": True,
            "gold_authorized": False,
            "training_authorized": False,
        },
    ])
    daily_path = tmp_path / "daily_candidates.csv"
    daily.to_csv(daily_path, index=False)
    semantics = tmp_path / "semantics.yaml"
    semantics.write_text("review_status: CORROBORATED_CANDIDATE\n", encoding="utf-8")
    daily_manifest = {
        "dataset_id": "P02_COES_DAILY_ENERGY_CANDIDATES",
        "derivation_contract": "P02_COES_DAILY_ENERGY_CANDIDATE_V2",
        "semantics_status": "CORROBORATED_CANDIDATE",
        "derived_rows": 2,
        "output": _fingerprint(daily_path),
        "derivation": {
            "review_status": "CORROBORATED_CANDIDATE",
            "semantics_manifest_sha256": _sha(semantics),
            "formula": "0.25 * sum(interval_average_power_MW)",
        },
    }
    daily_manifest_path = tmp_path / "daily_candidates_manifest.json"
    daily_manifest_path.write_text(json.dumps(daily_manifest), encoding="utf-8")

    unit_2 = "20" if duplicate_unit else "21"
    crosswalk = pd.DataFrame([
        {
            "source_series_id": "S1",
            "source_series_label_candidate": "COES - G1",
            "static_bridge_status": ATTACHED_STATUS,
            "candidate_central_element_id": "100",
            "candidate_unit_element_id": "20",
            "candidate_central_name": "Central Hidro",
            "candidate_unit_name": "Unidad 1",
            "candidate_unit_code": "G1",
            "candidate_company": "Empresa",
            "matched_rule_ids": "TEST_RULE",
            "technology_candidate": "HYDRO",
            "measurement_point_id": "",
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
            "candidate_unit_source_file": "unit_20.csv",
            "candidate_unit_source_sha256": "a" * 64,
            "candidate_equicodi": "20",
        },
        {
            "source_series_id": "S2",
            "source_series_label_candidate": "COES - G2",
            "static_bridge_status": ATTACHED_STATUS if duplicate_unit else "HOLD_NO_EXACT_UNIT_MAPPING",
            "candidate_central_element_id": "100",
            "candidate_unit_element_id": unit_2 if duplicate_unit else "",
            "candidate_central_name": "Central Hidro",
            "candidate_unit_name": "Unidad 2" if duplicate_unit else "",
            "candidate_unit_code": "G2",
            "candidate_company": "Empresa",
            "matched_rule_ids": "TEST_RULE",
            "technology_candidate": "HYDRO",
            "measurement_point_id": "",
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
            "candidate_unit_source_file": "unit_21.csv",
            "candidate_unit_source_sha256": "b" * 64,
            "candidate_equicodi": unit_2 if duplicate_unit else "",
        },
    ])
    crosswalk_path = tmp_path / "unit_crosswalk.csv"
    crosswalk.to_csv(crosswalk_path, index=False)
    check_names = [
        "unit_check__catalog_parent_matches_central",
        "unit_check__catalog_ficha_is_unit_32",
        "unit_check__catalog_equicodi_matches_unit_id",
        "unit_check__central_lista_equipo_unique",
        "unit_check__central_lista_equipo_parent_matches",
        "unit_check__central_lista_equipo_hash_matches_central_metadata",
        "unit_check__central_source_metadata_provenance_present",
        "unit_check__unit_static_row_exists",
        "unit_check__unit_metadata_row_exists",
        "unit_check__unit_static_ficha_is_32",
        "unit_check__unit_metadata_ficha_is_32",
        "unit_check__unit_metadata_parent_matches",
        "unit_check__unit_static_parent_matches",
        "unit_check__unit_source_hash_agrees",
        "unit_check__unit_source_file_agrees",
        "unit_check__unit_company_matches_expected",
        "unit_check__unit_metadata_name_matches_catalog",
        "unit_check__catalog_central_scope_present",
    ]
    bridge_rows = []
    for series_id, unit_id, attached in (
        ("S1", "20", True),
        ("S2", unit_2, duplicate_unit),
    ):
        row = {
            "source_series_id": series_id,
            "unit_static_bridge_status": (
                "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
                if attached else "HOLD_NO_EXACT_UNIT_ALIAS_MAPPING"
            ),
            "candidate_central_element_id": "100" if attached else "",
            "candidate_unit_element_id": unit_id if attached else "",
            "candidate_unit_ficha_id": "32" if attached else "",
            "unit_validation_failed_checks": "",
        }
        row.update({name: attached for name in check_names})
        bridge_rows.append(row)
    unit_bridge_path = tmp_path / "P02_COES_series_unit_static_bridge.csv"
    pd.DataFrame(bridge_rows).to_csv(unit_bridge_path, index=False)
    unit_bridge_manifest = {
        "dataset_id": "P02_COES_SERIES_UNIT_STATIC_BRIDGE",
        "unit_ficha_id_required": 32,
        "physical_meter_identity_verified": False,
        "output_files": {
            unit_bridge_path.name: {
                "path": str(unit_bridge_path),
                "bytes": unit_bridge_path.stat().st_size,
                "sha256": _sha(unit_bridge_path),
            }
        },
    }
    unit_bridge_manifest_path = tmp_path / "P02_COES_series_unit_static_bridge_manifest.json"
    unit_bridge_manifest_path.write_text(
        json.dumps(unit_bridge_manifest), encoding="utf-8"
    )

    static_manifest = {
        "dataset_id": "P02_COES_STATIC_TEMPORAL_CANDIDATE_PANEL",
        "physical_meter_identity_verified": False,
        "gold_authorized": False,
        "training_authorized": False,
        "series_count": 2,
        "unit_static_candidate_series": 1 if not duplicate_unit else 2,
        "unique_units_joined": 1 if not duplicate_unit else 1,
        "input_files": [{
            "name": "unit_identity_bridge",
            "path": str(unit_bridge_path),
            "bytes": unit_bridge_path.stat().st_size,
            "sha256": _sha(unit_bridge_path),
        }],
        "outputs": [_fingerprint(crosswalk_path)],
    }
    static_manifest_path = tmp_path / "static_manifest.json"
    static_manifest_path.write_text(json.dumps(static_manifest), encoding="utf-8")
    return daily_path, daily_manifest_path, crosswalk_path, static_manifest_path, semantics


def _build(tmp_path, *, duplicate_unit=False):
    daily, daily_manifest, crosswalk, static_manifest, semantics = _inputs(
        tmp_path, duplicate_unit=duplicate_unit
    )
    return build_unit_target_candidates(
        daily,
        daily_manifest,
        crosswalk,
        static_manifest,
        tmp_path / "out",
        semantics,
    )


def test_builds_unit_grain_candidate_and_preserves_point_boundary_holds(tmp_path):
    result = _build(tmp_path)

    assert result["status"] == "UNIT_GRAIN_MWH_CANDIDATES_BUILT_GOLD_HOLD"
    assert result["rows"] == 2
    assert result["derived_rows"] == 1
    assert result["held_rows"] == 1
    assert result["series_count"] == 1
    assert result["unique_coes_units"] == 1
    assert result["gold_authorized"] is False
    assert result["training_authorized"] is False

    frame = pd.read_csv(result["output_path"], keep_default_na=False)
    complete = frame.loc[frame["date"].eq("2025-01-01")].iloc[0]
    assert int(complete["candidate_unit_element_id"]) == 20
    assert float(complete["generation_energy_mwh_candidate"]) == 120.5
    assert complete["unit_ficha_identity_status"] == (
        "EXACT_SUFFIX_ALIAS_PARENT_FICHA32_HASH_VALIDATED_CANDIDATE"
    )
    assert complete["measurement_point_identity_status"] == "UNRESOLVED_POINT_SPECIFIC"
    assert complete["physical_measurement_boundary_status"] == "UNRESOLVED_PER_POINT"
    assert complete["target_available_at_status"] == "NOT_ESTABLISHED"
    assert complete["admission_status"] == (
        "UNIT_GRAIN_MWH_CANDIDATE_POINT_BOUNDARY_AVAILABILITY_HOLD"
    )
    assert str(complete["gold_authorized"]).lower() == "false"


def test_rejects_two_series_mapped_to_same_unit_without_a_meter_aggregation_rule(tmp_path):
    daily, daily_manifest, crosswalk, static_manifest, semantics = _inputs(
        tmp_path, duplicate_unit=True
    )
    with pytest.raises(UnitTargetCandidateError, match="same COES unit"):
        build_unit_target_candidates(
            daily,
            daily_manifest,
            crosswalk,
            static_manifest,
            tmp_path / "out",
            semantics,
        )


def test_rejects_untracked_crosswalk_output_hash(tmp_path):
    daily, daily_manifest, crosswalk, static_manifest, semantics = _inputs(tmp_path)
    with crosswalk.open("a", encoding="utf-8") as stream:
        stream.write("\n")
    with pytest.raises(UnitTargetCandidateError, match="SHA-256"):
        build_unit_target_candidates(
            daily,
            daily_manifest,
            crosswalk,
            static_manifest,
            tmp_path / "out",
            semantics,
        )


def test_rejects_static_temporal_crosswalk_without_exact_unit_bridge_input(tmp_path):
    daily, daily_manifest, crosswalk, static_manifest, semantics = _inputs(tmp_path)
    body = json.loads(static_manifest.read_text(encoding="utf-8"))
    body["input_files"] = []
    static_manifest.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(UnitTargetCandidateError, match="did not consume the exact COES unit identity bridge"):
        build_unit_target_candidates(
            daily,
            daily_manifest,
            crosswalk,
            static_manifest,
            tmp_path / "out",
            semantics,
        )


def test_rejects_daily_candidates_without_corroborated_semantics_manifest(tmp_path):
    daily, daily_manifest, crosswalk, static_manifest, semantics = _inputs(tmp_path)
    body = json.loads(daily_manifest.read_text(encoding="utf-8"))
    body["semantics_status"] = "HOLD_SOURCE_SEMANTICS_NOT_VERIFIED"
    body["derivation"]["review_status"] = "HOLD"
    daily_manifest.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(UnitTargetCandidateError, match="not admitted"):
        build_unit_target_candidates(
            daily,
            daily_manifest,
            crosswalk,
            static_manifest,
            tmp_path / "out",
            semantics,
        )
