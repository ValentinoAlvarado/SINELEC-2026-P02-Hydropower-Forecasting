from __future__ import annotations

import json

import pandas as pd

from hydropower_forecasting.data.coes_unit_static_assessment import (
    assess_files,
    build_coverage_profile,
    build_assessment,
)


ATTACHED = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"


def _write_inputs(tmp_path):
    input_dir = tmp_path / "technical_sheets"
    input_dir.mkdir()
    bridge_path = tmp_path / "P02_COES_series_unit_static_bridge.csv"

    common = {
        "entity_type": "unit",
        "central_id": 277,
        "central_ids": json.dumps([277]),
        "company": "ELECTROPERU",
        "ficha_id": 32,
    }
    wide_rows = [
        {
            **common,
            "entity_id": 101,
            "entity_name": "MRO1",
            "source_file": "coes_hydro_unit_101.json",
            "source_sha256": "a" * 64,
            "property_101": "120",
            "property_102": "FABRICANTE A",
        },
        {
            **common,
            "entity_id": 102,
            "entity_name": "MRO2",
            "source_file": "coes_hydro_unit_102.json",
            "source_sha256": "b" * 64,
            "property_101": "0",
            "property_102": "FABRICANTE B",
        },
    ]
    pd.DataFrame(wide_rows).to_csv(
        input_dir / "coes_hydro_unit_static_candidates_wide.csv", index=False
    )

    dictionary_rows = [
        {
            "feature_key": "property_101",
            "property_id": 101,
            "property_labels": json.dumps(["Potencia efectiva"]),
            "section_path_examples": json.dumps(["Unidad > Datos eléctricos"]),
            "declared_units": json.dumps(["MW"]),
            "entity_types": json.dumps(["unit"]),
            "n_units_present": 2,
            "unit_ids_present": json.dumps([101, 102]),
        },
        {
            "feature_key": "property_102",
            "property_id": 102,
            "property_labels": json.dumps(["Fabricante"]),
            "section_path_examples": json.dumps(["Unidad > Datos generales"]),
            "declared_units": json.dumps([]),
            "entity_types": json.dumps(["unit"]),
            "n_units_present": 2,
            "unit_ids_present": json.dumps([101, 102]),
        },
    ]
    pd.DataFrame(dictionary_rows).to_csv(
        input_dir / "coes_hydro_static_candidate_dictionary.csv", index=False
    )

    long_rows = []
    values = {
        101: ((101, "Potencia efectiva", "120", "MW"), (102, "Fabricante", "FABRICANTE A", "")),
        102: ((101, "Potencia efectiva", "0", "MW"), (102, "Fabricante", "FABRICANTE B", "")),
    }
    for unit_id, (capacity, manufacturer) in values.items():
        for property_id, label, value, unit in (capacity, manufacturer):
            long_rows.append({
                "entity_type": "unit",
                "entity_id": unit_id,
                "central_id": 277,
                "property_id": property_id,
                "section_path": (
                    "Unidad > Datos eléctricos"
                    if property_id == 101 else "Unidad > Datos generales"
                ),
                "property_label_raw": label,
                "value_raw": value,
                "value_clean": value,
                "unit_raw": unit,
            })
    pd.DataFrame(long_rows).to_csv(
        input_dir / "coes_hydro_technical_items_long.csv", index=False
    )

    metadata_rows = []
    for unit_id, name, source_hash in (
        (101, "MRO1", "a" * 64),
        (102, "MRO2", "b" * 64),
    ):
        metadata_rows.append({
            **common,
            "entity_id": unit_id,
            "entity_name": name,
            "source_file": f"coes_hydro_unit_{unit_id}.json",
            "source_sha256": source_hash,
        })
    pd.DataFrame(metadata_rows).to_csv(
        input_dir / "coes_hydro_ficha_metadata.csv", index=False
    )

    pd.DataFrame([
        {
            "source_series_id": f"series_{unit_id}",
            "unit_static_bridge_status": ATTACHED,
            "candidate_unit_element_id": unit_id,
            "candidate_unit_ficha_id": 32,
        }
        for unit_id in (101, 102)
    ]).to_csv(bridge_path, index=False)

    return input_dir, bridge_path


def test_profiles_unit_population_and_checks_long_wide_provenance(tmp_path):
    input_dir, bridge_path = _write_inputs(tmp_path)
    wide_path = input_dir / "coes_hydro_unit_static_candidates_wide.csv"
    dictionary_path = input_dir / "coes_hydro_static_candidate_dictionary.csv"
    long_path = input_dir / "coes_hydro_technical_items_long.csv"
    metadata_path = input_dir / "coes_hydro_ficha_metadata.csv"

    wide = pd.read_csv(wide_path, keep_default_na=False)
    dictionary = pd.read_csv(dictionary_path, keep_default_na=False)
    long_rows = pd.read_csv(long_path, keep_default_na=False)
    metadata = pd.read_csv(metadata_path, keep_default_na=False)
    bridge = pd.read_csv(bridge_path, keep_default_na=False)

    coverage, summary = build_coverage_profile(
        wide.to_dict("records"),
        list(wide.columns),
        dictionary.to_dict("records"),
        long_rows.to_dict("records"),
        metadata.to_dict("records"),
        bridge.to_dict("records"),
        expected_units=2,
    )

    assert summary["status"] == "PROFILED_REQUIRES_ENGINEERING_REVIEW"
    assert summary["population"]["unit_rows"] == 2
    assert summary["population"]["bridge_unique_units"] == 2
    assert summary["population"]["integrity_status"] == "PASS"

    by_key = {row["field_key"]: row for row in coverage}
    assert by_key["property_101"]["coverage_pct"] == 100.0
    assert by_key["property_101"]["n_zero_values"] == 1
    assert by_key["property_101"]["declared_units"] == "MW"
    assert by_key["property_102"]["n_text_values"] == 2


def test_unit_assessment_never_authorizes_predictors(tmp_path):
    input_dir, bridge_path = _write_inputs(tmp_path)
    output_dir = tmp_path / "output"
    profile = __import__(
        "hydropower_forecasting.data.coes_unit_static_assessment",
        fromlist=["profile_files"],
    ).profile_files(input_dir, output_dir, bridge_path, expected_units=2)
    assert profile["population"]["integrity_status"] == "PASS"

    summary = assess_files(output_dir, output_dir, bridge_path, expected_units=2)

    assessment = pd.read_csv(
        output_dir / "coes_hydro_unit_ficha_assessment.csv",
        keep_default_na=False,
    )
    decisions = dict(zip(assessment["field_key"], assessment["decision"]))

    assert decisions["property_101"] == "REQUIRES_ENGINEERING_REVIEW"
    assert decisions["property_102"] == "METADATA_ONLY"
    assert summary["approved_candidates"] == 0
    assert summary["static_predictors_authorized"] is False
    assert summary["unit_to_central_aggregation_verified"] is False
    assert summary["training_authorized"] is False


def test_long_wide_disagreement_is_retained_as_a_source_hold(tmp_path):
    input_dir, bridge_path = _write_inputs(tmp_path)
    wide = pd.read_csv(
        input_dir / "coes_hydro_unit_static_candidates_wide.csv",
        keep_default_na=False,
    )
    dictionary = pd.read_csv(
        input_dir / "coes_hydro_static_candidate_dictionary.csv",
        keep_default_na=False,
    )
    long_rows = pd.read_csv(
        input_dir / "coes_hydro_technical_items_long.csv",
        keep_default_na=False,
    )
    metadata = pd.read_csv(
        input_dir / "coes_hydro_ficha_metadata.csv",
        keep_default_na=False,
    )
    bridge = pd.read_csv(bridge_path, keep_default_na=False)
    long_rows.loc[
        (long_rows["entity_id"] == 101) & (long_rows["property_id"] == 101),
        "value_clean",
    ] = "121"

    coverage, summary = build_coverage_profile(
        wide.to_dict("records"),
        list(wide.columns),
        dictionary.to_dict("records"),
        long_rows.to_dict("records"),
        metadata.to_dict("records"),
        bridge.to_dict("records"),
        expected_units=2,
    )

    assert summary["population"]["integrity_status"] == "REQUIRES_REVIEW"
    assert (
        summary["population"]["long_wide_disagreement_units_by_feature"]["property_101"]
        == 1
    )
