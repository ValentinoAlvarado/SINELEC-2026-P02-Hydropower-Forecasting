from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

from scripts.build_coes_hydrology_daily_long import build_daily_long, parse_decimal


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(tmp: Path) -> Path:
    xlsx_dir = tmp / "data/raw/coes/hydrology/xlsx"
    csv_dir = tmp / "data/raw/coes/hydrology/csv"
    xlsx_dir.mkdir(parents=True)
    csv_dir.mkdir(parents=True)
    specs = [
        ("2018-2021_Caudal", "m3/s", "0.17"),
        ("2022-2026_Caudal", "m3/s", "0.20"),
        ("2018-2020_Volumen", "Hm3", "5.82"),
        ("2021-2023_Volumen", "Hm3", "5.90"),
        ("2024-2026_Volumen", "Hm3", "6.00"),
    ]
    files = []
    for stem, unit, value in specs:
        xlsx = xlsx_dir / f"{stem}.xlsx"
        xlsx.write_bytes(f"original-{stem}".encode())
        csv_path = csv_dir / f"{stem}__DIARIO.csv"
        matrix = [
            ["", "", "REPORTE EJECUTADO HISTORICO - DIARIO"],
            [""],
            ["", "Fecha Inicio:", "01/01/2018", "Fecha Fin:", "31/12/2018"],
            ["", "PUNTO DE MEDICIÓN", "PRESA A"],
            ["", "CÓDIGO", "40163.0"],
            ["", "CUENCA", "RIMAC"],
            ["", "EMPRESA", "EMPRESA A"],
            ["", "RECURSO", "EMB"],
            ["", "EQUIPO", "PRESA A"],
            ["", "TIPO", "CAUDAL NATURAL"],
            ["", "FECHA-HORA/UNIDAD", unit],
            ["", "01/01/2018", value],
            ["", "02/01/2018", value],
        ]
        with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows(matrix)
        files.append({
            "source_filename": xlsx.name,
            "preserved_original_path": str(xlsx),
            "source_sha256": sha(xlsx),
            "sheets": [{
                "sheet_name": "DIARIO",
                "csv_path": str(csv_path),
                "csv_sha256": sha(csv_path),
            }],
        })
    manifest = tmp / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")
    return manifest


def read_matrix(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def write_matrix(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def test_builds_separate_caudal_and_volumen_candidates(tmp_path: Path):
    report = build_daily_long(fixture(tmp_path), tmp_path / "out", tmp_path)
    datasets = {item["variable"]: item for item in report["datasets"]}
    assert datasets["caudal"]["rows"] == 4
    assert datasets["volumen"]["rows"] == 6
    assert datasets["caudal"]["units"] == ["m3/s"]
    assert datasets["volumen"]["units"] == ["Hm3"]
    assert report["gold_authorized"] is False
    assert report["training_authorized"] is False
    assert Path(datasets["caudal"]["output_path"]).is_file()


def test_preserves_zero_and_blank_as_distinct_quality_flags(tmp_path: Path):
    manifest = fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    csv_path = Path(data["files"][0]["sheets"][0]["csv_path"])
    rows = read_matrix(csv_path)
    rows[11][2] = "0"
    rows[12][2] = ""
    write_matrix(csv_path, rows)
    data["files"][0]["sheets"][0]["csv_sha256"] = sha(csv_path)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    caudal = next(x for x in report["datasets"] if x["variable"] == "caudal")
    assert caudal["numeric_values"] >= 1
    assert caudal["blank_values"] >= 1

    with gzip.open(caudal["output_path"], "rt", encoding="utf-8", newline="") as stream:
        observations = list(csv.DictReader(stream))
    zero = next(row for row in observations if row["observation_date"] == "2018-01-01")
    blank = next(row for row in observations if row["observation_date"] == "2018-01-02")
    assert zero["value_source"] == "0"
    assert zero["value_numeric"] == "0"
    assert zero["quality_flag"] == "SOURCE_VALUE_PRESERVED"
    assert blank["value_numeric"] == ""
    assert blank["quality_flag"] == "SOURCE_BLANK"


def test_parse_decimal_supports_both_locale_conventions_and_holds_ambiguous_values():
    assert parse_decimal("1.234,56") == "1234.56"
    assert parse_decimal("1,234.56") == "1234.56"
    assert parse_decimal("1234,56") == "1234.56"
    assert parse_decimal("1234.56") == "1234.56"
    assert parse_decimal("1.234.567") == "1234567"
    assert parse_decimal("1,234,567") == "1234567"
    assert parse_decimal("0") == "0"
    assert parse_decimal("-0") == "-0"
    assert parse_decimal("1,234") is None
    assert parse_decimal("1.234") is None
    assert parse_decimal("12.34,56") is None


def test_detects_filename_report_period_mismatch(tmp_path: Path):
    manifest = fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    csv_path = Path(data["files"][2]["sheets"][0]["csv_path"])
    rows = read_matrix(csv_path)
    rows[2][2] = "01/01/2019"
    rows[2][4] = "31/12/2020"
    write_matrix(csv_path, rows)
    data["files"][2]["sheets"][0]["csv_sha256"] = sha(csv_path)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    mismatch = next(x for x in report["sheets"] if x["source_filename"] == "2018-2020_Volumen.xlsx")
    assert mismatch["actual_start"] == "2018-01-01"
    assert mismatch["reported_start"] == "2019-01-01"
    assert report["filename_vs_report_period_warnings"]


def test_excel_numeric_sidecar_preserves_dot_decimal_with_three_places(tmp_path: Path):
    manifest = fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    sheet = data["files"][0]["sheets"][0]
    csv_path = Path(sheet["csv_path"])
    rows = read_matrix(csv_path)
    rows[11][2] = "1.234"
    write_matrix(csv_path, rows)
    sheet["csv_sha256"] = sha(csv_path)

    numeric_cells_path = csv_path.with_name(f"{csv_path.stem}__numeric_cells.csv")
    numeric_cells_path.write_text(
        "row_index_zero_based,column_index_zero_based,cell_type\n11,2,FLOAT\n",
        encoding="utf-8",
    )
    sheet["numeric_cells_path"] = str(numeric_cells_path)
    sheet["numeric_cells_sha256"] = sha(numeric_cells_path)
    sheet["numeric_cell_count"] = 1
    manifest.write_text(json.dumps(data), encoding="utf-8")

    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    caudal = next(x for x in report["datasets"] if x["variable"] == "caudal")
    with gzip.open(caudal["output_path"], "rt", encoding="utf-8", newline="") as stream:
        observations = list(csv.DictReader(stream))
    numeric = next(
        row for row in observations
        if row["source_filename"] == "2018-2021_Caudal.xlsx"
        and row["observation_date"] == "2018-01-01"
    )

    assert numeric["value_source"] == "1.234"
    assert numeric["value_numeric"] == "1.234"
    assert numeric["source_cell_type"] == "EXCEL_NUMERIC"
    assert numeric["quality_flag"] == "SOURCE_VALUE_PRESERVED"
    assert caudal["typed_excel_numeric_values"] == 1
    assert caudal["ambiguous_numeric_values"] == 0


def test_ambiguous_text_decimal_is_preserved_and_flagged_not_guessed(tmp_path: Path):
    manifest = fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    csv_path = Path(data["files"][0]["sheets"][0]["csv_path"])
    rows = read_matrix(csv_path)
    rows[11][2] = "1.234"
    write_matrix(csv_path, rows)
    data["files"][0]["sheets"][0]["csv_sha256"] = sha(csv_path)
    manifest.write_text(json.dumps(data), encoding="utf-8")

    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    caudal = next(x for x in report["datasets"] if x["variable"] == "caudal")
    with gzip.open(caudal["output_path"], "rt", encoding="utf-8", newline="") as stream:
        observations = list(csv.DictReader(stream))
    ambiguous = next(
        row for row in observations
        if row["source_filename"] == "2018-2021_Caudal.xlsx"
        and row["observation_date"] == "2018-01-01"
    )

    assert ambiguous["value_source"] == "1.234"
    assert ambiguous["value_numeric"] == ""
    assert ambiguous["source_cell_type"] == "TEXT_OR_UNTYPED"
    assert ambiguous["quality_flag"] == "AMBIGUOUS_NUMERIC_FORMAT_HOLD"
    assert caudal["ambiguous_numeric_values"] == 1
    assert caudal["status"] == "BUILT_WITH_NUMERIC_FORMAT_REVIEW_HOLDS"
    assert report["status"] == "BUILT_WITH_NUMERIC_FORMAT_REVIEW_HOLDS"


def test_duplicate_reconciliation_report_retains_source_lineage_without_deduplicating(
    tmp_path: Path,
):
    manifest = fixture(tmp_path)
    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    caudal = next(item for item in report["datasets"] if item["variable"] == "caudal")

    audit_path = Path(caudal["duplicate_reconciliation_report"])
    with audit_path.open("r", encoding="utf-8-sig", newline="") as stream:
        audit_rows = list(csv.DictReader(stream))

    assert len(audit_rows) == 2
    assert caudal["duplicate_key_groups"] == 2
    assert caudal["duplicate_extra_rows"] == 2
    assert caudal["conflicting_numeric_value_key_groups"] == 2
    assert caudal["source_rows_deduplicated"] == 0
    assert all(
        row["reconciliation_status"] == "CONFLICTING_NUMERIC_VALUES_REVIEW_REQUIRED"
        for row in audit_rows
    )
    lineage = json.loads(audit_rows[0]["source_lineage_json"])
    assert {row["source_filename"] for row in lineage} == {
        "2018-2021_Caudal.xlsx",
        "2022-2026_Caudal.xlsx",
    }
    assert all(row["source_row_number"] for row in lineage)

    with gzip.open(caudal["output_path"], "rt", encoding="utf-8", newline="") as stream:
        observations = list(csv.DictReader(stream))
    assert len(observations) == 4
    assert report["gold_authorized"] is False
    assert report["training_authorized"] is False


def test_identical_numeric_duplicates_are_reported_but_not_silently_collapsed(
    tmp_path: Path,
):
    manifest = fixture(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    second_caudal = Path(data["files"][1]["sheets"][0]["csv_path"])
    rows = read_matrix(second_caudal)
    rows[11][2] = "0.17"
    rows[12][2] = "0.17"
    write_matrix(second_caudal, rows)
    data["files"][1]["sheets"][0]["csv_sha256"] = sha(second_caudal)
    manifest.write_text(json.dumps(data), encoding="utf-8")

    report = build_daily_long(manifest, tmp_path / "out", tmp_path)
    caudal = next(item for item in report["datasets"] if item["variable"] == "caudal")
    audit_path = Path(caudal["duplicate_reconciliation_report"])
    with audit_path.open("r", encoding="utf-8-sig", newline="") as stream:
        audit_rows = list(csv.DictReader(stream))

    assert caudal["duplicate_key_groups"] == 2
    assert caudal["identical_value_key_groups"] == 2
    assert caudal["conflicting_numeric_value_key_groups"] == 0
    assert caudal["duplicate_extra_rows"] == 2
    assert all(
        row["reconciliation_status"] == "IDENTICAL_NUMERIC_VALUES_NOT_DEDUPLICATED"
        for row in audit_rows
    )
    with gzip.open(caudal["output_path"], "rt", encoding="utf-8", newline="") as stream:
        observations = list(csv.DictReader(stream))
    assert len(observations) == 4
