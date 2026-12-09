from __future__ import annotations

import csv

from scripts.validate_coes_meter_identity_crosswalk import validate_crosswalk


CROSSWALK_FIELDS = [
    "source_series_id", "source_series_label_candidate", "source_files",
    "source_column_positions", "measurement_point_id", "measurement_point_name",
    "parameter_id", "parameter_label", "information_type_id", "information_type_label",
    "company_id", "company_name", "coes_central_name", "coes_central_element_id",
    "equipment_unit_id", "equipment_unit_name", "coes_unit_element_id",
    "canonical_plant_id", "canonical_unit_id", "basin_id", "relationship",
    "method", "evidence_reference", "crosswalk_id", "crosswalk_version",
    "measurement_boundary", "measurement_boundary_evidence_ref",
    "parameter_definition_evidence_ref", "unit_definition_evidence_ref",
    "valid_from", "valid_to", "reviewer", "reviewed_at", "status", "notes",
]


def _row(series_id: str, *, status: str = "VALIDATED", point_id: str = "PM-1",
         canonical_unit_id: str = "UNIT-1", label: str = "HIDRO G1") -> dict[str, str]:
    return {
        "source_series_id": series_id,
        "source_series_label_candidate": label,
        "source_files": "2018-2019.csv;2020-2021.csv",
        "source_column_positions": "2;2",
        "measurement_point_id": point_id,
        "measurement_point_name": f"Medidor {point_id}",
        "parameter_id": "4",
        "parameter_label": "Energía activa entregada",
        "information_type_id": "1",
        "information_type_label": "Activa",
        "company_id": "10",
        "company_name": "Empresa de Generación",
        "coes_central_name": "Central Hidroeléctrica",
        "coes_central_element_id": "100",
        "equipment_unit_id": "20",
        "equipment_unit_name": "G1",
        "coes_unit_element_id": "200",
        "canonical_plant_id": "PLANT-1",
        "canonical_unit_id": canonical_unit_id,
        "basin_id": "BASIN-1",
        "relationship": "coes_point_to_generator_unit",
        "method": "exact_official_identifier",
        "evidence_reference": "COES point register / document.pdf#page=4",
        "crosswalk_id": "COES-METER-2026",
        "crosswalk_version": "1.0",
        "measurement_boundary": "Bornes de generación",
        "measurement_boundary_evidence_ref": "Meter engineering sheet.pdf#page=2",
        "parameter_definition_evidence_ref": "COES SICOES parameter definition",
        "unit_definition_evidence_ref": "Official export metadata",
        "valid_from": "2018-01-01",
        "valid_to": "2026-12-31",
        "reviewer": "P02 reviewer",
        "reviewed_at": "2026-12-09T15:00:00-05:00",
        "status": status,
        "notes": "",
    }


def _write_inputs(tmp_path, candidates, rows):
    candidate_path = tmp_path / "candidates.csv"
    with candidate_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["source_series_id", "source_series_label_candidate"]
        )
        writer.writeheader()
        writer.writerows(candidates)

    crosswalk_path = tmp_path / "crosswalk.csv"
    with crosswalk_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CROSSWALK_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return candidate_path, crosswalk_path


def test_full_documented_crosswalk_validates_identity_only(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G1"},
    ]
    rows = [
        _row("S1", point_id="PM-1"),
        _row("S2", point_id="PM-1"),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "IDENTITY_CROSSWALK_VALIDATED"
    assert result["candidate_series_count"] == 2
    assert result["validated_rows"] == 2
    assert result["unique_measurement_points"] == 1
    assert result["gold_authorized"] is False
    assert result["training_authorized"] is False


def test_unresolved_candidates_keep_crosswalk_on_hold(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G2"},
    ]
    rows = [_row("S1"), _row("S2", status="HOLD", point_id="")]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "HOLD"
    assert result["held_rows"] == 1
    assert result["gold_authorized"] is False


def test_crosswalk_must_cover_every_candidate_exactly_once(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G2"},
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, [_row("S1")])

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(item["error"] == "crosswalk_missing_candidate_series" for item in result["errors"])


def test_bess_series_cannot_be_validated_as_hydroelectric_generation(tmp_path):
    candidates = [{"source_series_id": "S1", "source_series_label_candidate": "BESS-YARUCAYA"}]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, [_row("S1", label="BESS-YARUCAYA")])

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(item["error"] == "bess_candidate_cannot_be_promoted_to_hydro_generation_target" for item in result["errors"])


def test_one_meter_point_cannot_map_to_conflicting_canonical_units(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G2"},
    ]
    rows = [
        _row("S1", point_id="PM-1", canonical_unit_id="UNIT-1"),
        _row("S2", point_id="PM-1", canonical_unit_id="UNIT-2"),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "measurement_point_maps_to_conflicting_plant_unit_or_parameter"
        for item in result["errors"]
    )
