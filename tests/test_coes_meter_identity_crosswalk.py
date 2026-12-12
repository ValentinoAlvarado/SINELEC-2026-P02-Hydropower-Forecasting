from __future__ import annotations

import csv
import json

from scripts.validate_coes_meter_identity_crosswalk import validate_crosswalk


CROSSWALK_FIELDS = [
    "source_series_id", "source_series_label_candidate", "source_files",
    "source_column_positions", "source_column_mappings", "measurement_point_id",
    "measurement_point_name", "parameter_id", "parameter_label", "information_type_id",
    "information_type_label", "company_id", "company_name", "coes_central_name",
    "coes_central_element_id",
    "equipment_unit_id", "equipment_unit_name", "coes_unit_element_id",
    "canonical_plant_id", "canonical_unit_id", "basin_id", "relationship",
    "method", "evidence_reference", "crosswalk_id", "crosswalk_version",
    "measurement_boundary", "measurement_boundary_evidence_ref",
    "parameter_definition_evidence_ref", "unit_definition_evidence_ref",
    "valid_from", "valid_to", "reviewer", "reviewed_at", "status", "notes",
]


def _row(series_id: str, *, status: str = "VALIDATED", point_id: str = "101",
         canonical_unit_id: str = "UNIT-1", label: str = "HIDRO G1",
         position: int = 2, equipment_id: str = "20", unit_element_id: str = "200",
         central_id: str = "100", company_id: str = "10",
         canonical_plant_id: str = "PLANT-1") -> dict[str, str]:
    mappings = [
        {"source_file": "2018-2019.csv", "source_column_position": position, "source_header": label},
        {"source_file": "2020-2021.csv", "source_column_position": position, "source_header": label},
    ]
    return {
        "source_series_id": series_id,
        "source_series_label_candidate": label,
        "source_files": "2018-2019.csv;2020-2021.csv",
        "source_column_positions": f"{position};{position}",
        "source_column_mappings": json.dumps(mappings, sort_keys=True),
        "measurement_point_id": point_id,
        "measurement_point_name": f"Medidor {point_id}",
        "parameter_id": "4",
        "parameter_label": "Energía activa entregada",
        "information_type_id": "1",
        "information_type_label": "Activa",
        "company_id": company_id,
        "company_name": "Empresa de Generación",
        "coes_central_name": "Central Hidroeléctrica",
        "coes_central_element_id": central_id,
        "equipment_unit_id": equipment_id,
        "equipment_unit_name": "G1",
        "coes_unit_element_id": unit_element_id,
        "canonical_plant_id": canonical_plant_id,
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
    by_id = {str(row["source_series_id"]): row for row in rows}
    for index, candidate in enumerate(candidates):
        source_id = str(candidate["source_series_id"])
        source_row = by_id.get(source_id)
        if "source_column_mappings" not in candidate:
            if source_row is not None:
                candidate["source_column_mappings"] = source_row["source_column_mappings"]
            else:
                # A candidate without a crosswalk row exists only in negative-coverage
                # tests; its source mapping is irrelevant to the missing-row assertion.
                position = index + 2
                label = str(candidate["source_series_label_candidate"])
                candidate["source_column_mappings"] = json.dumps([
                    {"source_file": "2018-2019.csv", "source_column_position": position,
                     "source_header": label},
                    {"source_file": "2020-2021.csv", "source_column_position": position,
                     "source_header": label},
                ], sort_keys=True)
    with candidate_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "source_series_id",
                "source_series_label_candidate",
                "source_column_mappings",
            ],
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
        _row("S1", point_id="101", position=2),
        _row("S2", point_id="102", canonical_unit_id="UNIT-2",
             equipment_id="21", unit_element_id="201", central_id="101",
             canonical_plant_id="PLANT-2", position=3),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "IDENTITY_CROSSWALK_VALIDATED"
    assert result["candidate_series_count"] == 2
    assert result["validated_rows"] == 2
    assert result["unique_measurement_points"] == 2
    assert result["source_column_mapping_matches"] == 2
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


def test_validated_crosswalk_requires_complete_numeric_coes_hierarchy(tmp_path):
    candidates = [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}]
    row = _row("S1")
    row["coes_unit_element_id"] = ""
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, [row])

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"].startswith("validated_mapping_missing:")
        and "coes_unit_element_id" in item["error"]
        for item in result["errors"]
    )


def _write_point_bridge(tmp_path, **overrides):
    bridge_path = tmp_path / "point_bridge.csv"
    row = {
        "source_series_id": "S1",
        "candidate_central_element_id": "100",
        "candidate_unit_element_id": "200",
        "candidate_equicodi_from_unit_bridge": "20",
        "unit_equicodi_candidate": "20",
        "unit_ptomedicodi_candidate": "101",
        "series_to_ptomedicodi_link_status": (
            "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED"
        ),
    }
    row.update(overrides)
    with bridge_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    return bridge_path


def test_validated_crosswalk_must_match_exact_unit_point_bridge_ids(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row("S1", point_id="101", central_id="100", unit_element_id="200")],
    )
    point_bridge = _write_point_bridge(tmp_path)

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "IDENTITY_CROSSWALK_VALIDATED"
    assert result["point_catalogue_bridge_provided"] is True
    assert result["point_catalogue_bridge_matches"] == 1


def test_validated_crosswalk_is_invalid_when_point_id_disagrees_with_equicodi_bridge(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row("S1", point_id="102", central_id="100", unit_element_id="200")],
    )
    point_bridge = _write_point_bridge(tmp_path)

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "crosswalk_ids_conflict_with_point_catalogue_and_ficha_bridge"
        for item in result["errors"]
    )


def test_validated_crosswalk_compares_equicodi_separately_from_unit_element_id(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row(
            "S1", point_id="101", equipment_id="20",
            central_id="100", unit_element_id="200",
        )],
    )
    point_bridge = _write_point_bridge(
        tmp_path,
        candidate_unit_element_id="200",
        unit_equicodi_candidate="20",
    )

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "IDENTITY_CROSSWALK_VALIDATED"
    assert result["point_catalogue_bridge_matches"] == 1


def test_validated_crosswalk_is_invalid_when_upstream_lista_equipo_equicodi_disagrees(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row(
            "S1", point_id="101", equipment_id="20",
            central_id="100", unit_element_id="200",
        )],
    )
    point_bridge = _write_point_bridge(
        tmp_path,
        candidate_equicodi_from_unit_bridge="21",
        unit_equicodi_candidate="20",
    )

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "crosswalk_ids_conflict_with_point_catalogue_and_ficha_bridge"
        and item["point_bridge_ids"]["candidate_equicodi_from_unit_bridge"] == "21"
        for item in result["errors"]
    )


def test_validated_crosswalk_is_invalid_when_equicodi_disagrees_even_if_unit_element_matches(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row(
            "S1", point_id="101", equipment_id="21",
            central_id="100", unit_element_id="200",
        )],
    )
    point_bridge = _write_point_bridge(
        tmp_path,
        candidate_unit_element_id="200",
        unit_equicodi_candidate="20",
    )

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "crosswalk_ids_conflict_with_point_catalogue_and_ficha_bridge"
        and item["crosswalk_ids"]["equipment_unit_id_equicodi"] == "21"
        and item["point_bridge_ids"]["unit_equicodi_candidate"] == "20"
        for item in result["errors"]
    )


def test_validated_crosswalk_is_invalid_when_coes_unit_element_disagrees(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row(
            "S1", point_id="101", equipment_id="20",
            central_id="100", unit_element_id="201",
        )],
    )
    point_bridge = _write_point_bridge(
        tmp_path,
        candidate_unit_element_id="200",
        unit_equicodi_candidate="20",
    )

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "crosswalk_ids_conflict_with_point_catalogue_and_ficha_bridge"
        and item["crosswalk_ids"]["coes_unit_element_id"] == "201"
        and item["point_bridge_ids"]["candidate_unit_element_id"] == "200"
        for item in result["errors"]
    )


def test_validated_crosswalk_is_invalid_when_unit_point_bridge_is_held(tmp_path):
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"}],
        [_row("S1", point_id="101", central_id="100", unit_element_id="200")],
    )
    point_bridge = _write_point_bridge(
        tmp_path,
        unit_ptomedicodi_candidate="",
        series_to_ptomedicodi_link_status="HOLD_NO_UNIT_POINT_EQUICODI_MATCH",
    )

    result = validate_crosswalk(
        candidate_path, crosswalk_path, point_catalog_bridge_path=point_bridge
    )

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "point_catalogue_bridge_has_no_unique_unit_point_candidate"
        for item in result["errors"]
    )


def test_crosswalk_source_column_mapping_must_match_silver_candidate(tmp_path):
    row = _row("S1", position=2)
    candidate_mapping = json.dumps([
        {"source_file": "2018-2019.csv", "source_column_position": 4, "source_header": "HIDRO G1"},
        {"source_file": "2020-2021.csv", "source_column_position": 4, "source_header": "HIDRO G1"},
    ], sort_keys=True)
    candidate_path, crosswalk_path = _write_inputs(
        tmp_path,
        [{"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1",
          "source_column_mappings": candidate_mapping}],
        [row],
    )

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "crosswalk_source_column_mappings_do_not_match_silver_candidate"
        for item in result["errors"]
    )


def test_same_source_column_cannot_be_assigned_to_two_series(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G1"},
    ]
    rows = [
        _row("S1", point_id="101", position=2),
        _row("S2", point_id="102", canonical_unit_id="UNIT-2",
             equipment_id="21", unit_element_id="201", central_id="101",
             canonical_plant_id="PLANT-2", position=2),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "source_column_position_assigned_to_multiple_series"
        for item in result["errors"]
    )


def test_canonical_unit_cannot_belong_to_multiple_plants(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G1"},
    ]
    rows = [
        _row("S1", point_id="101", canonical_unit_id="UNIT-1", position=2),
        _row("S2", point_id="102", canonical_unit_id="UNIT-1", position=3,
             equipment_id="21", unit_element_id="201", central_id="101",
             canonical_plant_id="PLANT-2"),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "canonical_unit_id_maps_to_multiple_plants"
        for item in result["errors"]
    )


def test_one_meter_point_cannot_map_to_conflicting_canonical_units(tmp_path):
    candidates = [
        {"source_series_id": "S1", "source_series_label_candidate": "HIDRO G1"},
        {"source_series_id": "S2", "source_series_label_candidate": "HIDRO G2"},
    ]
    rows = [
        _row("S1", point_id="101", canonical_unit_id="UNIT-1", position=2),
        _row("S2", point_id="101", canonical_unit_id="UNIT-2",
             label="HIDRO G2", position=3),
    ]
    candidate_path, crosswalk_path = _write_inputs(tmp_path, candidates, rows)

    result = validate_crosswalk(candidate_path, crosswalk_path)

    assert result["status"] == "INVALID"
    assert any(
        item["error"] == "measurement_point_maps_to_conflicting_plant_unit_or_parameter"
        for item in result["errors"]
    )
