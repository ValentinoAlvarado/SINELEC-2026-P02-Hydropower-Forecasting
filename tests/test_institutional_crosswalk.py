from scripts.validate_institutional_crosswalk import validate_rows


def test_station_to_plant_link_cannot_be_validated_by_distance_only():
    rows = [{
        "source_system": "ANA", "source_entity_id": "ST-1", "canonical_plant_id": "P-1",
        "relationship": "ana_station_to_plant", "evidence_reference": "station-map",
        "method": "nearest_distance", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "basin_id": "B-1", "hydrographic_evidence_reference": "basin-map",
        "source_latitude": "-10", "source_longitude": "-75",
        "plant_latitude": "-10.1", "plant_longitude": "-75.1", "status": "VALIDATED",
    }]
    report = validate_rows(rows)
    assert report["crosswalk_status"] == "HOLD"
    assert report["validated_links"] == 0


def test_station_to_plant_link_requires_documented_hydrographic_method():
    row = {
        "source_system": "SENAMHI", "source_entity_id": "ST-2", "canonical_plant_id": "P-2",
        "relationship": "senamhi_station_to_plant", "evidence_reference": "official-basin-map",
        "method": "official_basin_membership", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "basin_id": "B-2", "hydrographic_evidence_reference": "official-basin-map#sheet-2",
        "source_latitude": "-10", "source_longitude": "-75",
        "plant_latitude": "-10.1", "plant_longitude": "-75.1", "status": "VALIDATED",
    }
    assert validate_rows([row])["crosswalk_status"] == "VALIDATED"


def test_station_without_basin_membership_cannot_be_validated():
    row = {
        "source_system": "ANA", "source_entity_id": "ST-3", "canonical_plant_id": "P-3",
        "relationship": "ana_station_to_plant", "evidence_reference": "record",
        "method": "engineering_document", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "basin_id": "", "hydrographic_evidence_reference": "",
        "source_latitude": "-10", "source_longitude": "-75",
        "plant_latitude": "-10.1", "plant_longitude": "-75.1", "status": "VALIDATED",
    }
    assert validate_rows([row])["crosswalk_status"] == "HOLD"


def test_coes_point_requires_unit_id_and_identifier_evidence():
    row = {
        "source_system": "COES", "source_entity_id": "PT-1", "canonical_plant_id": "P-1",
        "relationship": "coes_point_to_generator_unit", "evidence_reference": "catalogue",
        "method": "exact_official_identifier", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "generator_unit_id": "U-1", "status": "VALIDATED",
    }
    assert validate_rows([row])["crosswalk_status"] == "VALIDATED"
    row["generator_unit_id"] = ""
    assert validate_rows([row])["crosswalk_status"] == "HOLD"


def test_minem_asset_link_requires_identifier_or_documentary_method():
    row = {
        "source_system": "MINEM", "source_entity_id": "MINEM-PLANT-1", "canonical_plant_id": "P-1",
        "relationship": "minem_plant_to_canonical", "evidence_reference": "official-register",
        "method": "official_register_identifier", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "status": "VALIDATED",
    }
    assert validate_rows([row])["crosswalk_status"] == "VALIDATED"
    row["method"] = "normalized_name_only"
    assert validate_rows([row])["crosswalk_status"] == "HOLD"


def test_empty_crosswalk_remains_hold():
    assert validate_rows([])["crosswalk_status"] == "HOLD"


def test_station_basin_and_basin_plant_are_separate_auditable_edges():
    station = {
        "source_system": "ANA", "source_entity_id": "ST-ANA-9",
        "relationship": "ana_station_to_basin", "evidence_reference": "station-sheet",
        "method": "official_basin_membership", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "basin_id": "UH-9", "hydrographic_evidence_reference": "snirh-map",
        "source_latitude": "-10.0", "source_longitude": "-75.0", "status": "VALIDATED",
    }
    basin = {
        "source_system": "ANA", "source_entity_id": "UH-9", "canonical_plant_id": "P-9",
        "relationship": "basin_to_plant", "evidence_reference": "hydrography-report",
        "method": "river_network_connectivity", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
        "basin_id": "UH-9", "hydrographic_evidence_reference": "hydrography-report#map",
        "status": "VALIDATED",
    }
    assert validate_rows([station, basin])["crosswalk_status"] == "VALIDATED"
