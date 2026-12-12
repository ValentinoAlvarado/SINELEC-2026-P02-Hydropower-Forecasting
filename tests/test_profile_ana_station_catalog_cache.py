from __future__ import annotations

import pandas as pd

from scripts.profile_ana_station_catalog import profile_catalog


def test_profile_reuses_classified_ana_catalog_when_raw_hash_is_unchanged(tmp_path):
    source = tmp_path / "ana_station_candidates_20261208.csv"
    pd.DataFrame([{
        "source_id": "ana_snirh_mantaro_hydrometric_candidates",
        "source_station_type": "HIDROMETRICA",
        "source_station_subtype": "LIMNIMETRICA",
        "station_status_source": "FUNCIONANDO",
        "station_code_candidate": "ANA-001",
        "station_name_candidate": "Estación Mantaro",
        "latitude_wgs84": -12.0,
        "longitude_wgs84": -75.0,
        "source_properties_json": '{"ANO_INICIO":1980,"ANO_FINAL":2020}',
        "river_candidate": "Mantaro",
        "source_objectid": "1",
    }]).to_csv(source, index=False)

    output_dir = tmp_path / "catalog_audits"
    first = profile_catalog(source, output_dir)
    second = profile_catalog(source, output_dir)

    assert first["cache_status"] == "BUILT"
    assert second["cache_status"] == "REUSED"
    assert first["input_sha256"] == second["input_sha256"]
    assert first["outputs"]["classified_csv"] == second["outputs"]["classified_csv"]
    assert len(list(output_dir.glob("ana_station_catalog_classified_*.csv"))) == 1
    assert len(list(output_dir.glob("ana_station_catalog_profile_*.json"))) == 1
