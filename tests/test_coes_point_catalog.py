import json

import pytest

from hydropower_forecasting.data.coes_point_catalog import (
    PointCatalogError,
    build_point_crosswalk,
    load_meter_points,
    parse_point_catalog,
)


def test_parse_catalog_trims_names_and_preserves_equipment_key():
    catalog = parse_point_catalog([
        {
            "Ptomedicodi": 65333,
            "Ptomedielenomb": "CH_SAN GABAN III   ",
            "Ptomedidesc": " CH SAN GABAN III ",
            "Equicodi": 22468,
            "Lastdate": "2025-04-10T22:42:37",
        }
    ])
    assert catalog["65333"]["Ptomedielenomb"] == "CH_SAN GABAN III"
    assert catalog["65333"]["Equicodi"] == 22468


def test_duplicate_point_ids_are_rejected():
    with pytest.raises(PointCatalogError, match="Duplicate"):
        parse_point_catalog([
            {"Ptomedicodi": 404, "Equicodi": 1},
            {"Ptomedicodi": "404", "Equicodi": 2},
        ])


def test_meter_catalog_crosswalk_is_exact_and_does_not_fuzzy_match():
    catalog = parse_point_catalog([
        {"Ptomedicodi": 65333, "Ptomedielenomb": "CH_SAN GABAN III", "Equicodi": 22468}
    ])
    meter = {
        "65333": {
            "records": 10, "dates": {"2025-01-01"},
            "measurement_types": {"POTENCIA ACTIVA GEN"}, "source_files": {"2025.json"},
        },
        "65334": {
            "records": 2, "dates": set(),
            "measurement_types": set(), "source_files": {"2025.json"},
        },
    }
    rows = build_point_crosswalk(catalog, meter)
    assert rows[0]["catalog_match"] is True
    assert rows[0]["resolution_status"].startswith("POINT_TO_EQUIPMENT_ONLY")
    assert rows[1]["catalog_match"] is False
    assert rows[1]["resolution_status"] == "NO_EXACT_POINT_CATALOG_MATCH"


def test_load_meter_points_reads_json_list_and_keeps_invalid_dates_out_of_coverage(tmp_path):
    row = {
        "Ptomedicodi": 404,
        "Medifecha": "0001-01-01T00:00:00",
        "Tipoinfocodidesc": "POTENCIA ACTIVA GEN",
    }
    row.update({f"H{i}": 1.0 for i in range(1, 97)})
    path = tmp_path / "meters.json"
    path.write_text(json.dumps([row]), encoding="utf-8")
    points = load_meter_points([path])
    assert points["404"]["records"] == 1
    assert points["404"]["dates"] == set()
    assert points["404"]["measurement_types"] == {"POTENCIA ACTIVA GEN"}
