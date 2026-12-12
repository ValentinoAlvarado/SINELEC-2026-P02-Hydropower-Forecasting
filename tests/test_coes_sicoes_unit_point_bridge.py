from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from hydropower_forecasting.data.coes_sicoes_unit_point_bridge import (
    ATTACHED_STATUS,
    build_sicoes_unit_point_candidates,
)


def _write_inputs(
    tmp_path: Path,
    *,
    profile_points: list[str] | None = None,
    duplicate_series: bool = False,
) -> tuple[Path, Path]:
    unit_rows = [
        {
            "source_series_id": "series_mro1",
            "source_series_label_candidate": "ELECTROPERU -MRO1",
            "technology_candidate": "HYDRO",
            "unit_static_bridge_status": ATTACHED_STATUS,
            "candidate_central_element_id": "277",
            "static_central_name": "C.H. MANTARO",
            "candidate_unit_element_id": "1",
            "candidate_unit_name": "MRO1",
            "candidate_unit_alias": "MRO1",
            "candidate_unit_company": "ELECTROPERU",
        },
        {
            "source_series_id": "series_mro2",
            "source_series_label_candidate": "ELECTROPERU -MRO2",
            "technology_candidate": "HYDRO",
            "unit_static_bridge_status": ATTACHED_STATUS,
            "candidate_central_element_id": "277",
            "static_central_name": "C.H. MANTARO",
            "candidate_unit_element_id": "2",
            "candidate_unit_name": "MRO2",
            "candidate_unit_alias": "MRO2",
            "candidate_unit_company": "ELECTROPERU",
        },
        {
            "source_series_id": "series_unresolved",
            "source_series_label_candidate": "UNKNOWN -G1",
            "technology_candidate": "HYDRO",
            "unit_static_bridge_status": "HOLD_NO_EXACT_UNIT_ALIAS_MAPPING",
            "candidate_central_element_id": "",
            "candidate_central_name": "",
            "candidate_unit_element_id": "",
            "candidate_unit_name": "",
            "candidate_unit_alias": "",
            "candidate_unit_company": "",
        },
    ]
    if duplicate_series:
        duplicate = dict(unit_rows[0])
        duplicate["source_series_id"] = "series_mro1_duplicate"
        unit_rows.append(duplicate)

    unit_path = tmp_path / "unit_bridge.csv"
    pd.DataFrame(unit_rows).to_csv(unit_path, index=False)

    rows = []
    for date in ("2026-11-01", "2026-11-02"):
        for unit, default_point in (("MRO1", "31"), ("MRO2", "32")):
            points = profile_points if profile_points is not None and unit == "MRO1" else [default_point]
            for point in points:
                row = {
                    "measurement_date": date,
                    "measurement_point": point,
                    "company": "ELECTROPERU",
                    "central": "C.H. MANTARO",
                    "unit": unit,
                    "reported_total_energy_active_mwh": "" if unit == "MRO1" else "10",
                    "source_files": "sicoes_meter_list.html",
                    "source_sha256s": "a" * 64,
                    "interval_count": "96",
                    "valid_interval_count": "96",
                    "profile_complete": "True",
                }
                row.update({f"source_slot_{index:02d}": "1.0" for index in range(1, 97)})
                rows.append(row)
    profiles_path = tmp_path / "sicoes_profiles.csv"
    pd.DataFrame(rows).to_csv(profiles_path, index=False)
    return unit_path, profiles_path


def test_exact_company_central_unit_tuple_emits_candidate_point_not_verified_identity(
    tmp_path: Path,
):
    unit_path, profiles_path = _write_inputs(tmp_path)
    result = build_sicoes_unit_point_candidates(
        unit_path, profiles_path, tmp_path / "out"
    )
    frame = pd.read_csv(result["output"]["path"], dtype=str, keep_default_na=False)

    mro1 = frame.loc[frame["source_series_id"].eq("series_mro1")].iloc[0]
    assert mro1["candidate_central_name"] == "C.H. MANTARO"
    assert mro1["sicoes_measurement_point_source_value"] == "31"
    assert mro1["sicoes_measurement_point_source_header"] == "LEGACY_HEADER_NOT_PRESERVED"
    assert mro1["sicoes_measurement_point_identifier_type"] == (
        "UNVERIFIED_LEGACY_PROFILE_SCHEMA"
    )
    assert mro1["candidate_status"] == (
        "MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED"
    )
    assert mro1["sicoes_profile_rows"] == "2"
    assert mro1["sicoes_distinct_profile_dates"] == "2"
    assert mro1["sicoes_complete_96_slot_profiles"] == "2"
    assert mro1["sicoes_reported_total_missing_rows"] == "2"
    assert mro1["ptomedicodi_verified"] == "False"
    assert result["measurement_point_identity_verified"] is False
    assert result["gold_authorized"] is False
    assert result["series_with_exact_sicoes_point_candidate"] == 2


def test_multiple_sicoes_point_values_for_exact_unit_tuple_are_held(tmp_path: Path):
    unit_path, profiles_path = _write_inputs(
        tmp_path, profile_points=["31", "999"]
    )
    result = build_sicoes_unit_point_candidates(
        unit_path, profiles_path, tmp_path / "out"
    )
    frame = pd.read_csv(result["output"]["path"], dtype=str, keep_default_na=False)
    mro1 = frame.loc[frame["source_series_id"].eq("series_mro1")].iloc[0]

    assert mro1["candidate_status"] == "HOLD_MULTIPLE_SICOES_POINTS_FOR_EXACT_TRIPLE"
    assert mro1["sicoes_measurement_point_count"] == "2"
    assert mro1["sicoes_measurement_point_source_value"] == ""
    assert result["measurement_point_identity_verified"] is False


def test_duplicate_coes_series_for_same_unit_tuple_are_held(tmp_path: Path):
    unit_path, profiles_path = _write_inputs(tmp_path, duplicate_series=True)
    result = build_sicoes_unit_point_candidates(
        unit_path, profiles_path, tmp_path / "out"
    )
    frame = pd.read_csv(result["output"]["path"], dtype=str, keep_default_na=False)
    rows = frame.loc[frame["source_series_id"].isin(
        ["series_mro1", "series_mro1_duplicate"]
    )]

    assert len(rows) == 2
    assert rows["candidate_status"].eq(
        "HOLD_MULTIPLE_COES_SERIES_FOR_SICOES_IDENTITY"
    ).all()
    assert result["gold_authorized"] is False
