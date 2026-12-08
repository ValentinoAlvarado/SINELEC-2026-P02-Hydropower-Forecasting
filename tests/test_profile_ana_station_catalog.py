from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from scripts.profile_ana_station_catalog import profile_catalog


def test_profile_catalog_reclassifies_subtypes_without_changing_source(tmp_path: Path) -> None:
    source = tmp_path / "ana_candidates.csv"
    frame = pd.DataFrame([
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_station_type": "CLIMATICA",
            "source_station_subtype": "PLUVIOMETRICA",
            "station_status_source": "FUNCIONANDO",
            "station_code_candidate": "A1",
            "station_name_candidate": "Rain gauge",
            "latitude_wgs84": "-12.0",
            "longitude_wgs84": "-75.0",
            "station_class_candidate": "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC",
        },
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_station_type": "CLIMATICA",
            "source_station_subtype": "CLIMATICA ORDINARIA",
            "station_status_source": "CERRADO",
            "station_code_candidate": "A2",
            "station_name_candidate": "Climate station",
            "latitude_wgs84": "-13.0",
            "longitude_wgs84": "-76.0",
            "station_class_candidate": "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC",
        },
        {
            "source_id": "ana_idep_hydrometeorological_candidates",
            "source_station_type": "HIDROMETRICA",
            "source_station_subtype": "LIMNIGRAFICA",
            "station_status_source": "FUNCIONANDO",
            "station_code_candidate": "A3",
            "station_name_candidate": "River gauge",
            "latitude_wgs84": "-14.0",
            "longitude_wgs84": "-77.0",
            "station_class_candidate": "HYDROMETRIC_CANDIDATE",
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
    ]
    assert result["classification_counts"]["PLUVIOMETRIC_CANDIDATE"] == 1
    assert result["classification_counts"]["HYDROMETRIC_CANDIDATE"] == 1
    assert result["interpretation"]["training_authorized"] is False
    profile_path = Path(result["outputs"]["profile_json"])
    stored = json.loads(profile_path.read_text(encoding="utf-8"))
    assert stored["input_rows"] == 3
