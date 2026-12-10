from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path

from scripts.build_plant_hydrology_acquisition_plan import build_plan, classify_station_candidate, find_station_candidates


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else ["empty"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_gzip_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else ["empty"]
    with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def fixture(tmp_path: Path, *, crosswalk: list[dict[str, str]] | None = None):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({
        "elements": [
            {"id_elemento": 277, "name": "C.H. MANTARO", "company": "ELECTROPERU"},
            {"id_elemento": 1191, "name": "C.H. CHIMAY", "company": "CHINANGO S.A.C."},
        ]
    }), encoding="utf-8")

    technical = tmp_path / "technical.csv"
    write_csv(technical, [
        {"element_id": "277", "property_label_raw": "Cuenca", "value_clean": "Mantaro",
         "unit_raw": "", "section_path": "Hidrología", "source_file": "coes_hydro_277.json"},
        {"element_id": "277", "property_label_raw": "Río", "value_clean": "Mantaro",
         "unit_raw": "", "section_path": "Hidrología", "source_file": "coes_hydro_277.json"},
        {"element_id": "277", "property_label_raw": "Volumen de embalse", "value_clean": "Hm3",
         "unit_raw": "Hm3", "section_path": "Embalse", "source_file": "coes_hydro_277.json"},
    ])

    hydro = tmp_path / "hydro"
    write_gzip_csv(hydro / "coes_hydrology_caudal_daily_long.csv.gz", [
        {"measurement_variable": "caudal", "observation_date": "2020-01-01",
         "measurement_point_code": "40163", "measurement_point_name": "MANTARO - Presa",
         "basin": "MANTARO", "company": "ELECTROPERU", "resource": "EMB", "equipment": "PRESA",
         "measurement_type": "CAUDAL", "unit": "m3/s", "source_filename": "caudal.xlsx",
         "source_row_number": "12"},
    ])
    write_gzip_csv(hydro / "coes_hydrology_volumen_daily_long.csv.gz", [
        {"measurement_variable": "volumen", "observation_date": "2020-01-01",
         "measurement_point_code": "40164", "measurement_point_name": "MANTARO - Embalse",
         "basin": "MANTARO", "company": "ELECTROPERU", "resource": "EMB", "equipment": "PRESA",
         "measurement_type": "VOLUMEN", "unit": "Hm3", "source_filename": "volumen.xlsx",
         "source_row_number": "12"},
    ])

    ana = tmp_path / "ana"
    write_csv(ana / "ana_station_candidates_20261209.csv", [{
        "source_id": "ana_idep_hydrometeorological_candidates",
        "source_objectid": "10", "station_code_candidate": "ANA-10",
        "station_name_candidate": "Estación Río Mantaro", "river_candidate": "Mantaro",
        "basin_candidate": "Mantaro", "latitude_wgs84": "-12.0", "longitude_wgs84": "-75.0",
        "source_properties_json": "{\"RIO\":\"Mantaro\",\"CUENCA\":\"Mantaro\"}",
    }])
    senamhi = tmp_path / "senamhi"
    write_csv(senamhi / "senamhi_station_candidates_20261209.csv", [{
        "source_layer": "stations:station_points", "source_feature_id": "station.9",
        "station_code_candidate": "SEN-9", "station_name_candidate": "Estación Mantaro",
        "latitude_wgs84": "-12.1", "longitude_wgs84": "-75.1",
        "source_properties_json": "{\"rio\":\"Mantaro\",\"nombre\":\"Estación Mantaro\"}",
    }])

    crosswalk_path = tmp_path / "crosswalk.csv"
    if crosswalk:
        write_csv(crosswalk_path, crosswalk)
    else:
        crosswalk_path.write_text(
            "source_system,source_entity_id,source_entity_name,canonical_unit_id,generator_unit_id,"
            "canonical_plant_id,canonical_plant_name,relationship,basin_id,crosswalk_id,"
            "crosswalk_version,source_latitude,source_longitude,plant_latitude,plant_longitude,"
            "distance_m,method,evidence_reference,hydrographic_evidence_reference,valid_from,"
            "valid_to,reviewer,reviewed_at,status,notes\n",
            encoding="utf-8",
        )
    return catalog, technical, hydro, ana, senamhi, crosswalk_path


def run(tmp_path: Path, crosswalk=None):
    catalog, technical, hydro, ana, senamhi, crosswalk_path = fixture(tmp_path, crosswalk=crosswalk)
    return build_plan(
        catalog_path=catalog,
        technical_path=technical,
        hydro_dir=hydro,
        ana_dir=ana,
        senamhi_dir=senamhi,
        crosswalk_path=crosswalk_path,
        output_dir=tmp_path / "out",
    )


def test_builds_central_matrix_and_variable_requirements_for_entire_seed_catalog(tmp_path: Path):
    report = run(tmp_path)
    assert report["central_count"] == 2
    assert report["series_requirement_rows"] == 12
    assert report["catalogue_is_approved_cohort"] is False
    assert report["training_authorized"] is False
    assert Path(report["summary_path"]).is_file()


def test_exact_metadata_candidates_are_not_promoted_without_crosswalk(tmp_path: Path):
    report = run(tmp_path)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    assert any(row["source_system"] == "COES_SICOES" and row["source_entity_id"] == "40163" for row in rows)
    assert any(row["source_system"] == "ANA" for row in rows)
    assert any(row["source_system"] == "SENAMHI" for row in rows)
    assert all(row["candidate_status"] == "CANDIDATE_NOT_LINKED" for row in rows)
    assert report["centrals_with_candidates"] == 1
    assert report["centrals_with_validated_links"] == 0


def test_company_only_does_not_create_a_coes_meter_candidate(tmp_path: Path):
    catalog, technical, hydro, ana, senamhi, crosswalk = fixture(tmp_path)
    # Remove Mantaro-specific technical basin evidence and point-name overlap.
    write_csv(technical, [{
        "element_id": "1191", "property_label_raw": "Potencia instalada",
        "value_clean": "100", "unit_raw": "MW", "section_path": "General",
        "source_file": "coes_hydro_1191.json",
    }])
    write_gzip_csv(hydro / "coes_hydrology_caudal_daily_long.csv.gz", [{
        "measurement_variable": "caudal", "observation_date": "2020-01-01",
        "measurement_point_code": "999", "measurement_point_name": "Central distinta",
        "basin": "Otra cuenca", "company": "CHINANGO S.A.C.", "resource": "RIO",
        "equipment": "CAPTACION", "measurement_type": "CAUDAL", "unit": "m3/s",
        "source_filename": "caudal.xlsx", "source_row_number": "12",
    }])
    report = build_plan(catalog_path=catalog, technical_path=technical, hydro_dir=hydro,
                        ana_dir=ana, senamhi_dir=senamhi, crosswalk_path=crosswalk,
                        output_dir=tmp_path / "out2")
    rows = list(csv.DictReader((tmp_path / "out2/source_candidates.csv").open(encoding="utf-8-sig")))
    assert not any(row["central_id"] == "1191" and row["source_system"] == "COES_SICOES" for row in rows)
    assert report["training_authorized"] is False


def test_validated_coes_identifier_crosswalk_promotes_exact_candidate_only(tmp_path: Path):
    valid = [
        {
            "source_system": "COES", "source_entity_id": "40163",
            "source_entity_name": "MANTARO - Presa", "canonical_unit_id": "",
            "generator_unit_id": "GEN-277-1", "canonical_plant_id": "",
            "canonical_plant_name": "", "relationship": "coes_point_to_generator_unit",
            "basin_id": "MANTARO", "crosswalk_id": "CW-COES-POINT-UNIT", "crosswalk_version": "1.0",
            "source_latitude": "", "source_longitude": "", "plant_latitude": "", "plant_longitude": "",
            "distance_m": "", "method": "exact_official_identifier",
            "evidence_reference": "COES medidor a unidad generadora",
            "hydrographic_evidence_reference": "", "valid_from": "", "valid_to": "",
            "reviewer": "reviewer", "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
        {
            "source_system": "COES", "source_entity_id": "GEN-277-1",
            "source_entity_name": "Unidad generadora Mantaro", "canonical_unit_id": "",
            "generator_unit_id": "GEN-277-1", "canonical_plant_id": "277",
            "canonical_plant_name": "C.H. MANTARO", "relationship": "generator_unit_to_plant",
            "basin_id": "MANTARO", "crosswalk_id": "CW-COES-UNIT-PLANT", "crosswalk_version": "1.0",
            "source_latitude": "", "source_longitude": "", "plant_latitude": "", "plant_longitude": "",
            "distance_m": "", "method": "documented_parent_unit_mapping",
            "evidence_reference": "COES ficha de unidad y central",
            "hydrographic_evidence_reference": "", "valid_from": "", "valid_to": "",
            "reviewer": "reviewer", "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
    ]
    report = run(tmp_path, crosswalk=valid)
    assert report["centrals_with_validated_links"] == 1
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    match = next(row for row in rows if row["source_system"] == "COES_SICOES")
    assert match["candidate_status"] == "VALIDATED_CROSSWALK"
    assert "CW-COES-POINT-UNIT" in match["crosswalk_id"]
    assert "CW-COES-UNIT-PLANT" in match["crosswalk_id"]


def test_company_does_not_become_an_approved_crosswalk(tmp_path: Path):
    invalid = [{
        "source_system": "COES", "source_entity_id": "40163",
        "canonical_plant_id": "277", "relationship": "coes_point_to_generator_unit",
        "generator_unit_id": "GEN-1", "method": "normalized_name_only",
        "evidence_reference": "company name only", "crosswalk_id": "CW-X",
        "crosswalk_version": "1", "reviewer": "reviewer", "reviewed_at": "2026-12-10",
        "status": "VALIDATED",
    }]
    report = run(tmp_path, crosswalk=invalid)
    assert report["institutional_crosswalk_validated_rows"] == 0
    assert report["centrals_with_validated_links"] == 0


def test_station_to_central_link_requires_validated_station_basin_and_basin_plant_edges(tmp_path: Path):
    valid = [
        {
            "source_system": "ANA", "source_entity_id": "ANA-10",
            "source_entity_name": "Estación Río Mantaro", "canonical_unit_id": "",
            "generator_unit_id": "", "canonical_plant_id": "",
            "canonical_plant_name": "", "relationship": "ana_station_to_basin",
            "basin_id": "Mantaro", "crosswalk_id": "CW-ANA-ST-1", "crosswalk_version": "1.0",
            "source_latitude": "-12.0", "source_longitude": "-75.0",
            "plant_latitude": "", "plant_longitude": "", "distance_m": "",
            "method": "official_basin_membership", "evidence_reference": "ANA station register",
            "hydrographic_evidence_reference": "ANA basin map", "valid_from": "", "valid_to": "",
            "reviewer": "reviewer", "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
        {
            "source_system": "ANA", "source_entity_id": "Mantaro",
            "source_entity_name": "Cuenca Mantaro", "canonical_unit_id": "",
            "generator_unit_id": "", "canonical_plant_id": "277",
            "canonical_plant_name": "C.H. MANTARO", "relationship": "basin_to_plant",
            "basin_id": "Mantaro", "crosswalk_id": "CW-ANA-BASIN-1", "crosswalk_version": "1.0",
            "source_latitude": "", "source_longitude": "", "plant_latitude": "", "plant_longitude": "",
            "distance_m": "", "method": "river_network_connectivity",
            "evidence_reference": "hydrographic engineering report",
            "hydrographic_evidence_reference": "hydrographic engineering report#map",
            "valid_from": "", "valid_to": "", "reviewer": "reviewer",
            "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
    ]
    report = run(tmp_path, crosswalk=valid)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    ana = next(row for row in rows if row["source_system"] == "ANA")
    assert ana["candidate_status"] == "VALIDATED_CROSSWALK"
    assert report["centrals_with_validated_links"] == 1


def test_station_inventory_match_without_variable_class_is_not_called_hydrometric(tmp_path: Path):
    report = run(tmp_path)
    rows = list(csv.DictReader((tmp_path / "out/central_series_requirements.csv").open(encoding="utf-8-sig")))
    level = next(row for row in rows if row["central_id"] == "277" and row["variable_id"] == "reservoir_level_daily")
    assert level["candidate_count"] == "0"
    assert level["central_specific_status"] == "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"


def test_station_crosswalk_chain_cannot_link_station_to_a_different_plant(tmp_path: Path):
    wrong_plant = [
        {
            "source_system": "ANA", "source_entity_id": "ANA-10",
            "source_entity_name": "Estación Río Mantaro", "canonical_unit_id": "",
            "generator_unit_id": "", "canonical_plant_id": "",
            "canonical_plant_name": "", "relationship": "ana_station_to_basin",
            "basin_id": "Mantaro", "crosswalk_id": "CW-ANA-ST-1", "crosswalk_version": "1.0",
            "source_latitude": "-12.0", "source_longitude": "-75.0",
            "plant_latitude": "", "plant_longitude": "", "distance_m": "",
            "method": "official_basin_membership", "evidence_reference": "ANA station register",
            "hydrographic_evidence_reference": "ANA basin map", "valid_from": "", "valid_to": "",
            "reviewer": "reviewer", "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
        {
            "source_system": "ANA", "source_entity_id": "Mantaro",
            "source_entity_name": "Cuenca Mantaro", "canonical_unit_id": "",
            "generator_unit_id": "", "canonical_plant_id": "1191",
            "canonical_plant_name": "C.H. CHIMAY", "relationship": "basin_to_plant",
            "basin_id": "Mantaro", "crosswalk_id": "CW-ANA-BASIN-CHIMAY", "crosswalk_version": "1.0",
            "source_latitude": "", "source_longitude": "", "plant_latitude": "", "plant_longitude": "",
            "distance_m": "", "method": "river_network_connectivity",
            "evidence_reference": "hydrographic engineering report",
            "hydrographic_evidence_reference": "hydrographic engineering report#map",
            "valid_from": "", "valid_to": "", "reviewer": "reviewer",
            "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
        },
    ]
    report = run(tmp_path, crosswalk=wrong_plant)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    ana = next(row for row in rows if row["source_system"] == "ANA")
    assert ana["candidate_status"] == "CANDIDATE_NOT_LINKED"
    assert report["centrals_with_validated_links"] == 0


def test_coes_point_to_unit_requires_validated_unit_to_plant_edge(tmp_path: Path):
    point_only = [{
        "source_system": "COES", "source_entity_id": "40163",
        "source_entity_name": "MANTARO - Presa", "canonical_unit_id": "",
        "generator_unit_id": "GEN-277-1", "canonical_plant_id": "",
        "canonical_plant_name": "", "relationship": "coes_point_to_generator_unit",
        "basin_id": "MANTARO", "crosswalk_id": "CW-COES-POINT-UNIT",
        "crosswalk_version": "1.0", "source_latitude": "", "source_longitude": "",
        "plant_latitude": "", "plant_longitude": "", "distance_m": "",
        "method": "exact_official_identifier", "evidence_reference": "COES meter ID",
        "hydrographic_evidence_reference": "", "valid_from": "", "valid_to": "",
        "reviewer": "reviewer", "reviewed_at": "2026-12-10", "status": "VALIDATED", "notes": "",
    }]
    report = run(tmp_path, crosswalk=point_only)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    meter = next(row for row in rows if row["source_system"] == "COES_SICOES")
    assert meter["candidate_status"] == "CANDIDATE_NOT_LINKED"
    assert report["centrals_with_validated_links"] == 0


def test_station_names_alone_do_not_establish_basin_or_river_membership():
    station = {
        "station_name_candidate": "Estación Mantaro",
        "station_code_candidate": "SEN-10",
        "source_properties_json": "{\"nombre_estacion\":\"Estación Mantaro\",\"departamento\":\"Junín\"}",
    }
    from scripts.build_plant_hydrology_acquisition_plan import station_hydrographic_metadata_text
    assert station_hydrographic_metadata_text(station, "SENAMHI") == ""


def test_station_type_classification_does_not_conflate_flow_level_rain_and_temperature():
    assert classify_station_candidate({"source_station_subtype": "AFORO"}, "ANA") == "streamflow_station_type_candidate"
    assert classify_station_candidate({"source_station_subtype": "LIMNIMETRICA"}, "ANA") == "river_level_station_type_candidate"
    assert classify_station_candidate({"source_station_type": "HIDROMETRICA"}, "ANA") == "hydrometric_station_type_unresolved"
    assert classify_station_candidate({"source_station_subtype": "PLUVIOMETRICA"}, "ANA") == "pluviometric"
    assert classify_station_candidate({"source_station_type": "CLIMATICA"}, "ANA") == "meteorological_station_type_candidate"
