import csv
import json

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


def test_assessment_requires_exact_alignment_with_wide_columns():
    coverage_rows = [{
        "field_key": "p46_power",
        "property_id": "46",
        "variable_label": "Potencia efectiva",
        "section_group": "CENTRAL",
        "declared_units": "MW",
        "coverage_pct": "100",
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
    rows, shortlist, summary = build_assessment(coverage_rows, wide_rows)
    assert len(rows) == 1
    assert len(shortlist) == 1
    assert rows[0]["decision"] == "CONDITIONAL_CANDIDATE"
    assert rows[0]["model_authorization"] == "NOT_AUTHORIZED"
    assert summary["training_authorized"] is False


def test_run_writes_assessment_outputs(tmp_path):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    with (input_dir / "coes_hydro_central_ficha_coverage.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "field_key", "property_id", "variable_label", "section_group", "declared_units",
            "coverage_pct", "n_numeric_candidates", "n_text_values", "n_nonmissing",
            "n_missing", "coverage_band", "n_zero_values", "n_unique_nonmissing",
            "numeric_min_candidate", "numeric_max_candidate",
        ])
        writer.writeheader()
        writer.writerow({
            "field_key": "p46_power", "property_id": "46",
            "variable_label": "Potencia efectiva", "section_group": "CENTRAL",
            "declared_units": "MW", "coverage_pct": "100",
            "n_numeric_candidates": "2", "n_text_values": "0", "n_nonmissing": "2",
            "n_missing": "0", "coverage_band": "COMPLETE", "n_zero_values": "0",
            "n_unique_nonmissing": "2", "numeric_min_candidate": "10",
            "numeric_max_candidate": "20",
        })
    with (input_dir / "coes_hydro_central_ficha_wide.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=["central_id", "p46_power"])
        writer.writeheader()
        writer.writerows([{"central_id": "1", "p46_power": "10"}, {"central_id": "2", "p46_power": "20"}])

    summary = run(input_dir, output_dir, expected_variables=1)
    assert summary["variables_assessed"] == 1
    assert (output_dir / "coes_hydro_central_ficha_assessment.csv").is_file()
    assert (output_dir / "coes_hydro_static_feature_shortlist.csv").is_file()
    assert json.loads((output_dir / "coes_hydro_static_assessment_summary.json").read_text())["training_authorized"] is False
