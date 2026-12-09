from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from hydropower_forecasting.data.coes_technical_sheet_exports import ingest_technical_sheet_exports


def _write(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def _central_rows() -> list[list[str]]:
    rows = [[""] * 7 for _ in range(12)]
    rows[3][0:2] = ["Ficha Técnica:", "Central Hidroeléctrica"]
    rows[4][0:2] = ["Fecha de consulta:", "09/12/2026 02:14"]
    rows[4][6] = "100"
    rows[5][6] = "Detalle"
    rows[6][0:2] = ["1", "DATOS GENERALES"]
    rows[7][1:3] = ["1.1", "Empresa"]
    rows[7][6] = "GENERACIÓN TEST S.A."
    rows[8][1:3] = ["1.2", "Central"]
    rows[8][6] = "C.H. RÍO TEST"
    rows[9][0:2] = ["2", "DATOS DE LA CENTRAL"]
    rows[10][1:3] = ["2.1", "Potencia Efectiva de la Central"]
    rows[10][5:7] = ["[MW]", "12.5"]
    rows[11][1:3] = ["2.2", "Tipo de Central"]
    rows[11][6] = "Hidraulica"
    return rows


def _unit_rows() -> list[list[str]]:
    rows = [[""] * 10 for _ in range(13)]
    rows[3][0:2] = ["Ficha Técnica:", "Ficha Técnica por Unidad de Generación Hidroeléctrica"]
    rows[4][0:2] = ["Fecha de consulta:", "09/12/2026 02:14"]
    rows[4][8:10] = ["101", "102"]
    rows[5][8:10] = ["Detalle", "Detalle"]
    rows[6][0:2] = ["1", "DATOS GENERALES"]
    rows[7][1:3] = ["1.1", "Empresa"]
    rows[7][8:10] = ["GENERACIÓN TEST S.A.", "GENERACIÓN TEST S.A."]
    rows[8][1:3] = ["1.2", "Central"]
    rows[8][8:10] = ["C.H. RÍO TEST", "C.H. RÍO TEST"]
    rows[9][1:3] = ["1.3", "Código de la Unidad"]
    rows[9][8:10] = ["G1 (RÍO TEST)", "G2 (RÍO TEST)"]
    rows[10][1:3] = ["1.6", "Potencia"]
    rows[10][3:5] = ["1.6.1", "Efectiva"]
    rows[10][7:10] = ["[MW]", "7.5", "8.0"]
    rows[11][0:2] = ["2", "TURBINA"]
    rows[12][1:3] = ["2.1", "Tipo"]
    rows[12][8:10] = ["Francis", "Pelton"]
    return rows


def test_ingests_central_and_unit_csvs_preserving_raw_and_numeric_values(tmp_path):
    source = tmp_path / "raw"
    output = tmp_path / "interim"
    source.mkdir()
    _write(source / "100__CENTRALES.csv", _central_rows())
    _write(source / "100__UNIDADES DE GENERACIÓN.csv", _unit_rows())

    result = ingest_technical_sheet_exports(source, output, expected_central_count=1)
    assert result["status"] == "BUILT"
    assert result["central_count"] == 1
    assert result["unit_count"] == 2

    central = pd.read_csv(output / "central_dimension.csv", encoding="utf-8-sig")
    units = pd.read_csv(output / "unit_dimension.csv", encoding="utf-8-sig")
    long = pd.read_csv(output / "unit_attributes_long.csv", encoding="utf-8-sig")
    assert central.loc[0, "central_element_id"] == 100
    assert central.loc[0, "central_name"] == "C.H. RÍO TEST"
    assert set(units["unit_element_id"]) == {101, 102}
    assert set(units["unit_code_candidate"]) == {"G1", "G2"}
    effective = long.loc[long["attribute_label"].eq("Efectiva")]
    assert sorted(effective["value_numeric_candidate"].astype(float)) == [7.5, 8.0]
    assert (effective["declared_unit"] == "[MW]").all()


def test_reuses_csv_ingestion_when_input_and_outputs_hashes_are_unchanged(tmp_path):
    source = tmp_path / "raw"
    output = tmp_path / "interim"
    source.mkdir()
    _write(source / "100__CENTRALES.csv", _central_rows())
    _write(source / "100__UNIDADES DE GENERACIÓN.csv", _unit_rows())
    first = ingest_technical_sheet_exports(source, output, expected_central_count=1)
    second = ingest_technical_sheet_exports(source, output, expected_central_count=1)
    assert first["status"] == "BUILT"
    assert second["status"] == "REUSED_VALID_CACHE"
    assert second["cache_hit"] is True


def test_catalog_mismatch_is_rejected(tmp_path):
    source = tmp_path / "raw"
    output = tmp_path / "interim"
    source.mkdir()
    _write(source / "100__CENTRALES.csv", _central_rows())
    _write(source / "100__UNIDADES DE GENERACIÓN.csv", _unit_rows())
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"elements": [{"id_elemento": 999}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Central IDs differ"):
        ingest_technical_sheet_exports(source, output, catalog, expected_central_count=1)
