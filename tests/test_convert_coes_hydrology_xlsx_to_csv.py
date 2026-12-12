from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from scripts.convert_coes_hydrology_xlsx_to_csv import write_sheet_csv


class FakeSheet:
    name = "DIARIO"

    def to_python(self, *, skip_empty_area: bool = False):
        assert skip_empty_area is False
        return [
            ["Punto", "Valor"],
            ["CENTRAL A", 1.234],
            ["CENTRAL B", "1.234"],
            ["CENTRAL C", 0],
            ["CENTRAL D", None],
        ]


def test_converter_emits_hashed_sidecar_for_typed_excel_numeric_cells(tmp_path: Path):
    output = tmp_path / "caudal__DIARIO.csv"

    result = write_sheet_csv(FakeSheet(), output, force=False)

    sidecar = Path(result["numeric_cells_path"])
    assert sidecar.is_file()
    assert result["numeric_cell_count"] == 2
    assert hashlib.sha256(sidecar.read_bytes()).hexdigest() == result["numeric_cells_sha256"]

    with sidecar.open("r", encoding="utf-8", newline="") as stream:
        cells = list(csv.DictReader(stream))

    assert cells == [
        {
            "row_index_zero_based": "1",
            "column_index_zero_based": "1",
            "cell_type": "FLOAT",
        },
        {
            "row_index_zero_based": "3",
            "column_index_zero_based": "1",
            "cell_type": "INTEGER",
        },
    ]

    with output.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[1][1] == "1.234"
    assert rows[2][1] == "1.234"
    assert rows[3][1] == "0"


def test_converter_reuses_identical_csv_and_numeric_sidecar(tmp_path: Path):
    output = tmp_path / "caudal__DIARIO.csv"
    first = write_sheet_csv(FakeSheet(), output, force=False)
    second = write_sheet_csv(FakeSheet(), output, force=False)

    assert second["execution_status"] == "REUSED_IDENTICAL_CSV"
    assert second["numeric_cells_execution_status"] == "REUSED_IDENTICAL"
    assert second["csv_sha256"] == first["csv_sha256"]
    assert second["numeric_cells_sha256"] == first["numeric_cells_sha256"]
