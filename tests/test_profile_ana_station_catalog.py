from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from scripts.profile_ana_station_catalog import classify_declared_period, profile_catalog


def test_profile_catalog_reclassifies_subtypes_and_audits_periods_and_duplicates(
    tmp_path: Path,
) -> None:
    source = tmp_path / "ana_candidates.csv"
    frame = pd.DataFrame([
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_objectid": "1",
            "source_station_type": "CLIMATICA",
            "source_station_subtype": "PLUVIOMETRICA",
            "station_status_source": "FUNCIONANDO",
            "station_code_candidate": "A1",
            "station_name_candidate": "Rain gauge",
            "river_candidate": "Rio A",
            "latitude_wgs84": "-12.0",
            "longitude_wgs84": "-75.0",
            "station_class_candidate": "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC",
            "source_properties_json": json.dumps({"ANO_INICIO": "1990", "ANO_FINAL": "2020"}),
        },
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_objectid": "2",
            "source_station_type": "CLIMATICA",
            "source_station_subtype": "CLIMATICA ORDINARIA",
            "station_status_source": "CERRADO",
            "station_code_candidate": "A2",
            "station_name_candidate": "Climate station",
            "river_candidate": "",
            "latitude_wgs84": "-13.0",
            "longitude_wgs84": "-76.0",
            "station_class_candidate": "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC",
            "source_properties_json": json.dumps({"ANO_INICIO": "1950", "ANO_FINAL": "2007"}),
        },
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_objectid": "3",
            "source_station_type": "HIDROMETRICA",
            "source_station_subtype": "LIMNIGRAFICA",
            "station_status_source": "FUNCIONANDO",
            "station_code_candidate": "A3",
            "station_name_candidate": "River gauge",
            "river_candidate": "Rio C",
            "latitude_wgs84": "-14.0",
            "longitude_wgs84": "-77.0",
            "station_class_candidate": "HYDROMETRIC_CANDIDATE",
            "source_properties_json": json.dumps({"ANO_INICIO": "1980", "ANO_FINAL": "0"}),
        },
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_objectid": "4",
            "source_station_type": "HIDROMETRICA",
            "source_station_subtype": "LIMNIMETRICA",
            "station_status_source": "CERRADO",
            "station_code_candidate": "A3",
            "station_name_candidate": "Different station",
            "river_candidate": "Rio D",
            "latitude_wgs84": "-14.1",
            "longitude_wgs84": "-77.1",
            "station_class_candidate": "HYDROMETRIC_CANDIDATE",
            "source_properties_json": json.dumps({"ANO_INICIO": "1970", "ANO_FINAL": "1999"}),
        },
    ])
    frame.to_csv(source, index=False)
    original_bytes = source.read_bytes()

    result = profile_catalog(source, tmp_path / "audit")

    assert source.read_bytes() == original_bytes
    output = pd.read_csv(result["outputs"]["classified_csv"], dtype=str)
    assert output["station_class_candidate_reviewed"].tolist() == [
        "PLUVIOMETRIC_CANDIDATE",
        "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC",
        "HYDROMETRIC_CANDIDATE",
        "HYDROMETRIC_CANDIDATE",
    ]
    assert output["declared_period_status_2018_2026_candidate"].tolist() == [
        "DECLARED_YEARS_INTERSECT_STUDY_WINDOW",
        "DECLARED_END_BEFORE_STUDY_WINDOW",
        "START_YEAR_ONLY_END_UNKNOWN",
        "DECLARED_END_BEFORE_STUDY_WINDOW",
    ]
    assert result["classification_counts"]["PLUVIOMETRIC_CANDIDATE"] == 1
    assert result["classification_counts"]["HYDROMETRIC_CANDIDATE"] == 2
    assert result["records_with_declared_end_before_2018"] == 2
    assert result["records_with_unknown_or_sentinel_period"] == 0
    assert result["duplicate_nonempty_station_code_groups"] == {"A3": 2}
    assert result["duplicate_code_groups_with_multiple_identity_signatures"] == 1
    assert result["outputs"]["duplicate_code_records_rows"] == 2
    assert Path(result["outputs"]["duplicate_code_records_csv"]).is_file()
    assert result["interpretation"]["training_authorized"] is False
    profile_path = Path(result["outputs"]["profile_json"])
    stored = json.loads(profile_path.read_text(encoding="utf-8"))
    assert stored["input_rows"] == 4


def test_declared_period_classifier_treats_zero_and_blank_as_unknown() -> None:
    assert classify_declared_period("1963", "2007") == "DECLARED_END_BEFORE_STUDY_WINDOW"
    assert classify_declared_period("1980", "0") == "START_YEAR_ONLY_END_UNKNOWN"
    assert classify_declared_period("", "") == "PERIOD_UNKNOWN_MISSING_OR_ZERO"
    assert classify_declared_period("2030", "2035") == "DECLARED_START_AFTER_STUDY_WINDOW"
    assert classify_declared_period("2020", "2010") == "INVALID_START_AFTER_END"
