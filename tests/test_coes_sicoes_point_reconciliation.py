from __future__ import annotations

import json

import pandas as pd

from hydropower_forecasting.data.coes_sicoes_point_reconciliation import (
    audit_sicoes_point_catalogue,
    normalise_point_catalogue,
)


def _write_inputs(tmp_path):
    profiles_path = tmp_path / "profiles.csv"
    probe_path = tmp_path / "probe.json"
    catalogue_path = tmp_path / "point_catalogue.json"
    silver_path = tmp_path / "silver.csv"

    profiles = []
    for point, company, central, unit, total1, total2 in [
        (100, "ALFA POWER S.A.", "C.H. ALFA", "G1", "12.500", ""),
        (200, "BETA GENERACION", "C.H. BETA", "G2", "22.000", "22.100"),
    ]:
        slot_value_day1 = float(total1) / 24.0
        slot_value_day2 = ((float(total2) + 0.1) if total2 else 12.0) / 24.0
        profiles.extend([
            {
                "measurement_date": "01/11/2026",
                "measurement_point": point,
                "company": company,
                "central": central,
                "unit": unit,
                "interval_count": 96,
                "valid_interval_count": 96,
                "missing_interval_count": 0,
                "missing_value_count": 0,
                "profile_complete": True,
                "reported_total_energy_active_mwh": total1,
                **{f"source_slot_{i:02d}": slot_value_day1 for i in range(1, 97)},
            },
            {
                "measurement_date": "02/11/2026",
                "measurement_point": point,
                "company": company,
                "central": central,
                "unit": unit,
                "interval_count": 96,
                "valid_interval_count": 96,
                "missing_interval_count": 0,
                "missing_value_count": 0,
                "profile_complete": True,
                "reported_total_energy_active_mwh": total2,
                **{f"source_slot_{i:02d}": slot_value_day2 for i in range(1, 97)},
            },
        ])
    pd.DataFrame(profiles).to_csv(profiles_path, index=False)
    probe_path.write_text(json.dumps({
        "status": "SOURCE_NATIVE_PROFILE_BUILT",
        "parsed_interval_rows": 384,
        "acquisition": {
            "pagination_completeness": "EMPTY_TERMINAL_PAGE_OBSERVED",
            "empty_terminating_page": 27,
        },
        "daily_profile": {
            "rows": 4,
            "measurement_points": 2,
            "date_min": "2026-11-01",
            "date_max": "2026-11-02",
        },
    }), encoding="utf-8")
    catalogue_path.write_text(json.dumps([
        {
            "$id": "1",
            "Ptomedicodi": 100,
            "Ptomedielenomb": "PTO ALFA",
            "Ptomedidesc": "Punto de unidad Alfa G1",
            "Equicodi": 500,
            "Lastdate": "2026-12-10T10:00:00-05:00",
        },
        {"$ref": "1"},
        {
            "Ptomedicodi": 200,
            "Ptomedielenomb": "PTO BETA",
            "Ptomedidesc": "Punto de unidad Beta G2",
            "Equicodi": 600,
            "Lastdate": "2026-12-10T10:00:00-05:00",
        },
    ]), encoding="utf-8")
    pd.DataFrame([
        {"source_series_id": "s-alfa", "source_series_label_candidate": "ALFA POWER S.A. C.H. ALFA G1"},
        {"source_series_id": "s-unmatched", "source_series_label_candidate": "UNRELATED PLANT G9"},
    ]).to_csv(silver_path, index=False)
    return profiles_path, probe_path, catalogue_path, silver_path


def test_normalise_point_catalogue_resolves_json_references_without_losing_identity_fields():
    catalogue = normalise_point_catalogue([
        {
            "$id": "1",
            "Ptomedicodi": 100,
            "Equicodi": 500,
            "Ptomedielenomb": "PTO ALFA",
        },
        {"$ref": "1"},
    ])
    assert len(catalogue) == 2
    assert set(catalogue["measurement_point_id"]) == {100}
    assert set(catalogue["equipment_unit_id"]) == {500}


def test_sicoes_point_reconciliation_uses_exact_ptomedicodi_and_aliases_stay_candidates(tmp_path):
    profiles, probe, catalogue, silver = _write_inputs(tmp_path)
    report = audit_sicoes_point_catalogue(
        profiles, probe, catalogue, silver, tmp_path / "output"
    )

    assert report["status"] == "PASS_CURRENT_POINT_TO_EQUIPMENT_CATALOGUE_ONLY"
    assert report["actual_measurement_points"] == 2
    assert report["sicoes_points_found_in_current_catalogue"] == 2
    assert report["reported_daily_total_missing_rows"] == 1
    assert report["sicoes_daily_total_vs_slot_sum"]["comparable_rows"] == 3
    assert abs(report["sicoes_daily_total_vs_slot_sum"]["absolute_difference_median"]) < 1e-12
    assert abs(report["sicoes_daily_total_vs_slot_sum"]["absolute_difference_max"] - 0.1) < 1e-9
    assert report["sicoes_daily_total_vs_slot_sum"]["slot_unit_semantics_verified"] is False
    slot_audit = pd.read_csv(
        tmp_path / "output/sicoes_daily_total_vs_slot_sum.csv",
        dtype=str,
        keep_default_na=False,
    )
    assert len(slot_audit) == 4
    assert report["candidate_series_with_exact_composite_alias_match"] == 1
    assert report["candidate_series_without_exact_composite_alias_match"] == 1
    assert report["historical_point_equipment_validity"] == "NOT_ESTABLISHED"
    assert report["training_authorized"] is False

    candidates = pd.read_csv(
        tmp_path / "output/sicoes_wide_exact_label_alias_candidates.csv",
        dtype=str,
        keep_default_na=False,
    )
    alfa = candidates.loc[candidates["source_series_id"].eq("s-alfa")].iloc[0]
    assert alfa["measurement_point_id_candidate"] == "100"
    assert alfa["equipment_unit_id_candidate"] == "500"
    assert alfa["identity_validated"] == "False"


def test_sicoes_point_reconciliation_holds_when_ptomedicodi_has_conflicting_equicodi(tmp_path):
    profiles, probe, catalogue, silver = _write_inputs(tmp_path)
    payload = json.loads(catalogue.read_text(encoding="utf-8"))
    payload.append({
        "Ptomedicodi": 100,
        "Equicodi": 501,
        "Ptomedielenomb": "PTO ALFA CONFLICT",
    })
    catalogue.write_text(json.dumps(payload), encoding="utf-8")

    report = audit_sicoes_point_catalogue(
        profiles, probe, catalogue, silver, tmp_path / "output"
    )

    assert report["status"] == "HOLD_SICOES_POINT_CATALOGUE_RECONCILIATION"
    assert report["sicoes_points_with_ambiguous_equicodi"] == 1
