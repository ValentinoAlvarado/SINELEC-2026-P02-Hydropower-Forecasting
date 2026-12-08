import csv
import json

from scripts.profile_coes_central_ficha import build_coverage_profile, profile_files


def test_coverage_excludes_missing_tokens_and_keeps_literal_zero():
    wide_rows = [
        {"central_id": "1", "p10_power": "1.5", "p11_flow": "0"},
        {"central_id": "2", "p10_power": "-", "p11_flow": "s/d"},
        {"central_id": "3", "p10_power": "", "p11_flow": "n/a"},
        {"central_id": "4", "p10_power": "0", "p11_flow": "2,5"},
    ]
    dictionary_rows = [
        {
            "field_key": "p10_power",
            "property_id": "10",
            "field_labels": '["Potencia efectiva"]',
            "section_paths": '["DATOS DE LA CENTRAL > Potencia"]',
            "declared_units": '["MW"]',
        },
        {
            "field_key": "p11_flow",
            "property_id": "11",
            "field_labels": '["Caudal"]',
            "section_paths": '["DATOS HIDRAULICOS > Caudal"]',
            "declared_units": '["m3/s"]',
        },
    ]

    rows, summary = build_coverage_profile(
        wide_rows,
        ["central_id", "p10_power", "p11_flow"],
        dictionary_rows,
        expected_centrals=4,
    )
    by_key = {row["field_key"]: row for row in rows}

    assert by_key["p10_power"]["n_nonmissing"] == 2
    assert by_key["p10_power"]["n_missing"] == 2
    assert by_key["p10_power"]["coverage_pct"] == 50.0
    assert by_key["p10_power"]["n_zero_values"] == 1
    assert by_key["p10_power"]["section_group"] == "CENTRAL"

    assert by_key["p11_flow"]["n_nonmissing"] == 2
    assert by_key["p11_flow"]["n_numeric_candidates"] == 2
    assert by_key["p11_flow"]["n_zero_values"] == 1
    assert by_key["p11_flow"]["section_group"] == "HYDRAULIC"
    assert summary["central_rows"] == 4
    assert summary["technical_variables"] == 2
    assert summary["population_status"] == "MATCHES_EXPECTED"


def test_profile_files_writes_coverage_csv_and_summary(tmp_path):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    with (input_dir / "coes_hydro_central_ficha_wide.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=["central_id", "p46_power"])
        writer.writeheader()
        writer.writerows([
            {"central_id": "1", "p46_power": "10"},
            {"central_id": "2", "p46_power": ""},
        ])
    with (input_dir / "coes_hydro_central_ficha_dictionary.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "field_key", "property_id", "field_labels", "section_paths", "declared_units",
            "n_centrals_with_property",
        ])
        writer.writeheader()
        writer.writerow({
            "field_key": "p46_power",
            "property_id": "46",
            "field_labels": json.dumps(["Potencia efectiva"]),
            "section_paths": json.dumps(["DATOS DE LA CENTRAL > Potencia efectiva"]),
            "declared_units": json.dumps(["MW"]),
            "n_centrals_with_property": "2",
        })

    summary = profile_files(input_dir, output_dir, expected_centrals=2)
    assert summary["central_rows"] == 2
    assert summary["technical_variables"] == 1
    assert (output_dir / "coes_hydro_central_ficha_coverage.csv").is_file()
    assert (output_dir / "coes_hydro_central_ficha_profile_summary.json").is_file()
