from __future__ import annotations

import json

import pandas as pd
import pytest

from hydropower_forecasting.data.coes_measurement_point_bridge import (
    build_measurement_point_bridge,
)


CENTRAL_ATTACHED = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
UNIT_ATTACHED = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"


def _write_inputs(tmp_path, *, duplicate_central_point=False):
    raw = tmp_path / "points.json"
    central_bridge = tmp_path / "central_bridge.csv"
    unit_bridge = tmp_path / "unit_bridge.csv"
    metadata = tmp_path / "metadata.csv"

    points = [
        {
            "$id": "1",
            "Ptomedicodi": 101,
            "Ptomedielenomb": "MANTARO",
            "Ptomedidesc": "MANTARO",
            "Equicodi": 277,
            "Lastdate": None,
        },
        {
            "$id": "2",
            "Ptomedicodi": 150,
            "Ptomedielenomb": "CHIMAY",
            "Ptomedidesc": "CHIMAY",
            "Equicodi": 1191,
            "Lastdate": None,
        },
        {
            "$id": "3",
            "Ptomedicodi": 901,
            "Ptomedielenomb": "MRO1",
            "Ptomedidesc": "MANTARO MRO1",
            "Equicodi": 1001,
            "Lastdate": "2024-01-01T00:00:00",
        },
    ]
    if duplicate_central_point:
        points.append({
            "$id": "4",
            "Ptomedicodi": 102,
            "Ptomedielenomb": "MANTARO ALT",
            "Ptomedidesc": "MANTARO ALTERNATE",
            "Equicodi": 277,
            "Lastdate": None,
        })
    raw.write_text(json.dumps(points), encoding="utf-8")

    pd.DataFrame([
        {
            "source_series_id": "s_mro1",
            "source_series_label_candidate": "ELECTROPERU -MRO1",
            "static_bridge_status": CENTRAL_ATTACHED,
            "candidate_central_element_id": 277,
        },
        {
            "source_series_id": "s_chimay1",
            "source_series_label_candidate": "CHINANGO -CHIMAY1",
            "static_bridge_status": CENTRAL_ATTACHED,
            "candidate_central_element_id": 1191,
        },
    ]).to_csv(central_bridge, index=False)

    pd.DataFrame([
        {
            "source_series_id": "s_mro1",
            "unit_static_bridge_status": UNIT_ATTACHED,
            "candidate_central_element_id": 277,
            "candidate_unit_element_id": 1001,
            "candidate_equicodi": 1001,
            "candidate_unit_ficha_id": 32,
        },
        {
            "source_series_id": "s_chimay1",
            "unit_static_bridge_status": UNIT_ATTACHED,
            "candidate_central_element_id": 1191,
            "candidate_unit_element_id": 1101,
            "candidate_equicodi": 1101,
            "candidate_unit_ficha_id": 32,
        },
    ]).to_csv(unit_bridge, index=False)

    pd.DataFrame([
        {
            "entity_type": "central",
            "entity_id": 277,
            "entity_name": "MANTARO",
            "company": "ELECTROPERU",
            "ficha_id": 31,
        },
        {
            "entity_type": "central",
            "entity_id": 1191,
            "entity_name": "CHIMAY",
            "company": "CHINANGO",
            "ficha_id": 31,
        },
        {
            "entity_type": "unit",
            "entity_id": 1001,
            "entity_name": "MRO1",
            "company": "ELECTROPERU",
            "ficha_id": 32,
        },
        {
            "entity_type": "unit",
            "entity_id": 1101,
            "entity_name": "CHIMAY1",
            "company": "CHINANGO",
            "ficha_id": 32,
        },
    ]).to_csv(metadata, index=False)
    return raw, central_bridge, unit_bridge, metadata


def test_exact_equicodi_matches_are_kept_at_central_and_unit_scope(tmp_path):
    raw, central, unit, metadata = _write_inputs(tmp_path)
    output = tmp_path / "output"

    report = build_measurement_point_bridge(raw, central, unit, metadata, output)

    centrals = pd.read_csv(
        output / "P02_COES_central_point_catalog_candidates.csv",
        keep_default_na=False,
    )
    units = pd.read_csv(
        output / "P02_COES_unit_point_catalog_candidates.csv",
        keep_default_na=False,
    )
    series = pd.read_csv(
        output / "P02_COES_series_unit_point_candidate_bridge.csv",
        keep_default_na=False,
    )
    mantaro = centrals.loc[centrals["central_element_id"].eq(277)].iloc[0]
    chimay = centrals.loc[centrals["central_element_id"].eq(1191)].iloc[0]
    mro1 = units.loc[units["unit_element_id"].eq(1001)].iloc[0]
    chimay1 = units.loc[units["unit_element_id"].eq(1101)].iloc[0]

    assert str(mantaro["candidate_ptomedicodi"]) == "101"
    assert str(chimay["candidate_ptomedicodi"]) == "150"
    assert str(mro1["candidate_ptomedicodi"]) == "901"
    assert chimay1["unit_point_catalog_status"] == "HOLD_NO_UNIT_POINT_CATALOG_RECORD"

    mro_series = series.loc[series["source_series_id"].eq("s_mro1")].iloc[0]
    chimay_series = series.loc[series["source_series_id"].eq("s_chimay1")].iloc[0]
    assert str(mro_series["unit_ptomedicodi_candidate"]) == "901"
    assert str(mro_series["unit_equicodi_candidate"]) == "1001"
    assert str(mro_series["candidate_equicodi_from_unit_bridge"]) == "1001"
    assert str(mro1["catalog_equicodi"]) == "1001"
    assert chimay_series["unit_ptomedicodi_candidate"] == ""
    assert str(chimay_series["parent_central_ptomedicodi_candidate"]) == "150"
    assert report["central_exact_equicodi_matches"] == 2
    assert report["unit_exact_equicodi_matches"] == 1
    assert report["series_with_unit_point_candidate"] == 1
    assert report["measurement_boundary_verified"] is False
    assert report["training_authorized"] is False


def test_point_catalogue_join_uses_candidate_equicodi_not_unit_ficha_element_id(tmp_path):
    raw, central, unit, metadata = _write_inputs(tmp_path)
    unit_frame = pd.read_csv(unit, keep_default_na=False)
    unit_frame.loc[unit_frame["source_series_id"].eq("s_mro1"), "candidate_unit_element_id"] = 51001
    unit_frame.to_csv(unit, index=False)
    metadata_frame = pd.read_csv(metadata, keep_default_na=False)
    metadata_frame.loc[
        metadata_frame["entity_type"].eq("unit") & metadata_frame["entity_id"].eq(1001),
        "entity_id",
    ] = 51001
    metadata_frame.to_csv(metadata, index=False)

    output = tmp_path / "output"
    build_measurement_point_bridge(raw, central, unit, metadata, output)

    series = pd.read_csv(
        output / "P02_COES_series_unit_point_candidate_bridge.csv",
        keep_default_na=False,
    )
    mro = series.loc[series["source_series_id"].eq("s_mro1")].iloc[0]
    assert str(mro["candidate_unit_element_id"]) == "51001"
    assert str(mro["candidate_equicodi_from_unit_bridge"]) == "1001"
    assert str(mro["unit_equicodi_candidate"]) == "1001"
    assert str(mro["unit_ptomedicodi_candidate"]) == "901"


def test_duplicate_equicodi_across_unit_rows_is_rejected(tmp_path):
    raw, central, unit, metadata = _write_inputs(tmp_path)
    unit_frame = pd.read_csv(unit, keep_default_na=False)
    unit_frame.loc[unit_frame["source_series_id"].eq("s_chimay1"), "candidate_equicodi"] = 1001
    unit_frame.to_csv(unit, index=False)

    with pytest.raises(ValueError, match="One COES Equicodi is attached to multiple source series"):
        build_measurement_point_bridge(raw, central, unit, metadata, tmp_path / "output")


def test_ambiguous_central_equipment_match_is_held_not_selected(tmp_path):
    raw, central, unit, metadata = _write_inputs(
        tmp_path, duplicate_central_point=True
    )
    output = tmp_path / "output"

    report = build_measurement_point_bridge(raw, central, unit, metadata, output)
    centrals = pd.read_csv(
        output / "P02_COES_central_point_catalog_candidates.csv",
        keep_default_na=False,
    )
    mantaro = centrals.loc[centrals["central_element_id"].eq(277)].iloc[0]

    assert mantaro["central_point_catalog_status"] == "HOLD_MULTIPLE_POINT_CATALOG_RECORDS"
    assert mantaro["candidate_ptomedicodi"] == ""
    assert report["central_exact_equicodi_matches"] == 1


def test_point_catalog_bridge_reuses_outputs_only_when_inputs_and_outputs_match(tmp_path):
    raw, central, unit, metadata = _write_inputs(tmp_path)
    output = tmp_path / "output"

    first = build_measurement_point_bridge(raw, central, unit, metadata, output)
    second = build_measurement_point_bridge(raw, central, unit, metadata, output)

    assert first["execution_status"] == "BUILT"
    assert first["cache_hit"] is False
    assert second["execution_status"] == "REUSED_VALID_CACHE"
    assert second["cache_hit"] is True

    series_path = output / "P02_COES_series_unit_point_candidate_bridge.csv"
    series_path.write_text("corrupted\\n", encoding="utf-8")
    third = build_measurement_point_bridge(raw, central, unit, metadata, output)
    assert third["execution_status"] == "BUILT"
    assert third["cache_hit"] is False


def test_duplicate_ptomedicodi_in_catalog_is_rejected(tmp_path):
    raw, central, unit, metadata = _write_inputs(tmp_path)
    rows = json.loads(raw.read_text(encoding="utf-8"))
    rows.append({
        "$id": "duplicate",
        "Ptomedicodi": 101,
        "Ptomedielenomb": "DUPLICATE",
        "Ptomedidesc": "DUPLICATE",
        "Equicodi": 277,
    })
    raw.write_text(json.dumps(rows), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate Ptomedicodi"):
        build_measurement_point_bridge(
            raw, central, unit, metadata, tmp_path / "output"
        )
