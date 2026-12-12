from __future__ import annotations

import json

import pandas as pd

from hydropower_forecasting.data.coes_wa_mediciones_profile import (
    profile_wa_mediciones_files,
)


CENTRAL_ATTACHED = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
UNIT_ATTACHED = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"


def _write_inputs(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    raw_path = raw_dir / "medidores_generacion_2026.json"

    row_unit = {
        "Ptomedicodi": 901,
        "Tipoinfocodidesc": "POTENCIA ACTIVA GEN",
        "Equicodi": 1001,
        "Equipadre": 277,
        "Central": "MANTARO",
        "Equinomb": "MRO1",
        "Equiabrev": "MRO1",
        "Emprcodi": 10,
        "Emprnomb": "ELECTROPERU",
        "Fenergnomb": "HIDRAULICA",
        "Tgenernomb": "HIDRO",
        "Medifecha": "2026-01-01T00:00:00-05:00",
        "FechaFila": "2026-01-01T00:00:00-05:00",
        "DatePeriodo": "0001-01-01T00:00:00",
        "EnvioFechaPeriodoAct": "2026-01-01T01:00:00-05:00",
        **{f"H{i}": float(i) for i in range(1, 97)},
    }
    row_reactive = {
        **row_unit,
        "Ptomedicodi": 902,
        "Tipoinfocodidesc": "POTENCIA REACT GEN",
        "Equicodi": 0,
        "Equipadre": 0,
        "Central": "",
        "Equinomb": "",
        "Emprcodi": 0,
        "Emprnomb": "",
        "Medifecha": "0001-01-01T00:00:00",
        "FechaFila": "0001-01-01T00:00:00",
        "EnvioFechaPeriodoAct": "0001-01-01T00:00:00",
        **{f"H{i}": "" for i in range(1, 97)},
    }
    raw_path.write_text(json.dumps([row_unit, row_reactive]), encoding="utf-8")

    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps([
            {
                "Ptomedicodi": 901,
                "Ptomedielenomb": "MRO1",
                "Ptomedidesc": "MANTARO MRO1",
                "Equicodi": 1001,
                "Lastdate": "2026-01-01T00:00:00-05:00",
            },
        ]),
        encoding="utf-8",
    )

    central_bridge = tmp_path / "central_bridge.csv"
    pd.DataFrame([{
        "source_series_id": "s_mro1",
        "static_bridge_status": CENTRAL_ATTACHED,
        "candidate_central_element_id": 277,
    }]).to_csv(central_bridge, index=False)

    unit_bridge = tmp_path / "unit_bridge.csv"
    pd.DataFrame([{
        "source_series_id": "s_mro1",
        "unit_static_bridge_status": UNIT_ATTACHED,
        "candidate_central_element_id": 277,
        "candidate_unit_element_id": 1001,
        "candidate_unit_ficha_id": 32,
    }]).to_csv(unit_bridge, index=False)
    return raw_path, catalog_path, central_bridge, unit_bridge


def test_profiles_informative_metadata_exact_catalog_and_unit_equipment_link(tmp_path):
    raw, catalog, central, unit = _write_inputs(tmp_path)
    output = tmp_path / "profile"

    report = profile_wa_mediciones_files(
        [raw],
        catalog_path=catalog,
        central_bridge_path=central,
        unit_bridge_path=unit,
        output_dir=output,
    )

    profile = pd.read_csv(
        output / "P02_COES_waMediciones_metadata_coverage.csv",
        keep_default_na=False,
    )
    medifecha = profile.loc[profile["field"].eq("Medifecha")].iloc[0]
    dateperiodo = profile.loc[profile["field"].eq("DatePeriodo")].iloc[0]
    equicodi = profile.loc[profile["field"].eq("Equicodi")].iloc[0]

    assert report["records_total"] == 2
    assert report["active_power_records_total"] == 1
    assert report["reactive_power_records_total"] == 1
    assert report["point_catalog_exact_intersection_ids"] == [901]
    assert report["rows_with_equicodi_unit_match"] == 1
    assert report["h1_h96_timestamp_mapping_verified"] is False
    assert report["engineering_unit_verified"] is False

    assert medifecha["present"] == 2
    assert medifecha["informative"] == 1
    assert dateperiodo["informative"] == 0
    assert equicodi["informative"] == 1

    point_output = pd.read_csv(
        output / "P02_COES_waMediciones_point_reconciliation.csv",
        keep_default_na=False,
    )
    unit_match = point_output.loc[
        point_output["ptomedicodi"].eq(901)
    ].iloc[0]
    assert unit_match["catalog_exact_ptomedicodi_match"]
    assert unit_match["exact_bridge_equicodi_unit_match"]
    assert unit_match["unit_parent_matches_static_bridge"]


def test_rejects_non_array_raw_json(tmp_path):
    raw = tmp_path / "not_array.json"
    raw.write_text(json.dumps({"data": []}), encoding="utf-8")

    # Empty static bridge paths are explicitly disabled in this isolated parse test.
    import pytest
    from hydropower_forecasting.data.coes_wa_mediciones_profile import (
        profile_wa_mediciones_files,
    )

    with pytest.raises(ValueError, match="expected a JSON array"):
        profile_wa_mediciones_files(
            [raw],
            catalog_path=None,
            central_bridge_path=None,
            unit_bridge_path=None,
            output_dir=tmp_path / "out",
        )
