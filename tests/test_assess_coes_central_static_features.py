import csv
import json

import pytest

from scripts.assess_coes_central_static_features import (
    build_assessment,
    classify_variable,
    run,
)


def test_power_capacity_is_conditional_not_automatically_approved():
    result = classify_variable(
        "p46_potencia_efectiva", "Potencia Efectiva", "CENTRAL", "[MW]",
        100.0, 77, 0, 77
    )
    assert result["physical_group"] == "CENTRAL_ELECTRICAL_CAPABILITY"
    assert result["decision"] == "CONDITIONAL_CANDIDATE"
    assert result["recommended_scope"] == "GLOBAL_AFTER_VINTAGE_AND_BOUNDARY_VALIDATION"


def test_minimum_power_is_an_operational_constraint_not_static_capacity():
    result = classify_variable(
        "p941_potencia_minima", "Potencia mínima", "CENTRAL", "[MW]",
        98.7, 76, 0, 76
    )
    assert result["physical_group"] == "RESTRICTIONS_AND_OPERATIONAL_PARAMETERS"
    assert result["decision"] == "REQUIRES_ENGINEERING_REVIEW"
    assert result["predictor_role"] == "OPERATING_CONSTRAINT_REQUIRES_VINTAGE"


def test_sparse_flow_is_subset_only_and_not_global_candidate():
    result = classify_variable(
        "p1972_caudal_turbinado_a_potencia_efectiva",
        "Caudal turbinado a potencia efectiva",
        "CENTRAL", "[m3/s]", 11.7, 9, 0, 9
    )
    assert result["physical_group"] == "HYDRAULIC"
    assert result["decision"] == "REQUIRES_ENGINEERING_REVIEW"
    assert result["recommended_scope"] == "SUBSET_ONLY_OR_HOLD"


def test_document_fields_are_metadata_only():
    result = classify_variable(
        "p1514_diagramas_unifilares", "Diagramas unifilares", "ELECTRICAL",
        "[Archivo]", 45.0, 0, 20, 20
    )
    assert result["physical_group"] == "DOCUMENTATION"
    assert result["decision"] == "METADATA_ONLY"
    assert result["predictor_role"] == "DOCUMENT_PROVENANCE_ONLY"


def test_empty_values_are_not_promoted_to_predictors():
    result = classify_variable(
        "p2258_reservorio_volumen_maximo", "Volumen máximo de operación",
        "HYDRAULIC", "[hm3]", 0.0, 0, 0, 0
    )
    assert result["decision"] == "EXCLUDE_FROM_MODEL"
    assert result["observed_data_type"] == "NO_OBSERVATIONS"


def sample_artifacts():
    coverage_rows = [{
        "field_key": "p46_power",
        "property_id": "46",
        "variable_label": "Potencia efectiva",
        "section_group": "CENTRAL",
        "section_paths": "DATOS DE LA CENTRAL > Potencia",
        "declared_units": "MW",
        "coverage_pct": "100.0",
        "n_centrals": "2",
        "n_numeric_candidates": "2",
        "n_text_values": "0",
        "n_nonmissing": "2",
        "n_missing": "0",
        "coverage_band": "COMPLETE",
        "n_zero_values": "0",
        "n_unique_nonmissing": "2",
        "numeric_min_candidate": "10",
        "numeric_max_candidate": "20",
    }]
    wide_rows = [
        {"central_id": "1", "p46_power": "10"},
        {"central_id": "2", "p46_power": "20"},
    ]
    dictionary_rows = [{
        "field_key": "p46_power",
        "property_id": "46",
        "field_labels": json.dumps(["Potencia efectiva"]),
        "section_paths": json.dumps(["DATOS DE LA CENTRAL > Potencia"]),
        "declared_units": json.dumps(["MW"]),
    }]
    long_rows = [
        {"entity_type": "central", "central_id": "1", "field_key": "p46_power", "value_raw": "10"},
        {"entity_type": "central", "central_id": "2", "field_key": "p46_power", "value_raw": "20"},
    ]
    return coverage_rows, wide_rows, dictionary_rows, long_rows


def test_assessment_requires_exact_alignment_with_wide_columns():
    coverage_rows, wide_rows, _, _ = sample_artifacts()
    rows, shortlist, summary = build_assessment(coverage_rows, wide_rows)
    assert len(rows) == 1
    assert len(shortlist) == 1
    assert rows[0]["decision"] == "CONDITIONAL_CANDIDATE"
    assert rows[0]["model_authorization"] == "NOT_AUTHORIZED"
    assert summary["training_authorized"] is False


def test_assessment_cross_checks_dictionary_long_form_and_repeated_values():
    coverage_rows, wide_rows, dictionary_rows, long_rows = sample_artifacts()
    rows, _, summary = build_assessment(
        coverage_rows, wide_rows, dictionary_rows, long_rows
    )
    assert rows[0]["n_long_records"] == 2
    assert rows[0]["n_long_centrals"] == 2
    assert rows[0]["long_wide_disagreement_centrals"] == 0
    assert summary["source_artifact_audit"]["profile_mismatch_keys"] == {}


def test_long_wide_disagreement_demotes_candidate_to_engineering_review():
    coverage_rows, wide_rows, dictionary_rows, long_rows = sample_artifacts()
    long_rows[0]["value_raw"] = "11"
    rows, _, summary = build_assessment(
        coverage_rows, wide_rows, dictionary_rows, long_rows
    )
    assert rows[0]["decision"] == "REQUIRES_ENGINEERING_REVIEW"
    assert rows[0]["long_wide_disagreement_centrals"] == 1
    assert summary["source_artifact_audit"]["long_wide_disagreement_centrals"] == {
        "p46_power": 1
    }


def write_input_files(input_dir, coverage_rows, wide_rows, dictionary_rows, long_rows):
    def write(name, rows):
        with (input_dir / name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    write("coes_hydro_central_ficha_coverage.csv", coverage_rows)
    write("coes_hydro_central_ficha_wide.csv", wide_rows)
    write("coes_hydro_central_ficha_dictionary.csv", dictionary_rows)
    write("coes_hydro_central_ficha_long.csv", long_rows)


def test_run_writes_assessment_outputs_from_all_four_source_csvs(tmp_path):
    input_dir, output_dir = tmp_path / "input", tmp_path / "output"
    input_dir.mkdir()
    write_input_files(input_dir, *sample_artifacts())

    summary = run(input_dir, output_dir, expected_variables=1)
    assert summary["variables_assessed"] == 1
    assert summary["source_artifact_audit"]["dictionary_properties"] == 1
    assert summary["source_artifact_audit"]["long_form_rows"] == 2
    assert (output_dir / "coes_hydro_central_ficha_assessment.csv").is_file()
    assert (output_dir / "coes_hydro_static_feature_shortlist.csv").is_file()
    assert json.loads(
        (output_dir / "coes_hydro_static_assessment_summary.json").read_text()
    )["training_authorized"] is False


def test_run_rejects_stale_coverage_profile(tmp_path):
    input_dir, output_dir = tmp_path / "input", tmp_path / "output"
    input_dir.mkdir()
    coverage_rows, wide_rows, dictionary_rows, long_rows = sample_artifacts()
    coverage_rows[0]["n_nonmissing"] = "1"
    coverage_rows[0]["n_missing"] = "1"
    write_input_files(input_dir, coverage_rows, wide_rows, dictionary_rows, long_rows)

    with pytest.raises(ValueError, match="coverage no coincide"):
        run(input_dir, output_dir, expected_variables=1)
