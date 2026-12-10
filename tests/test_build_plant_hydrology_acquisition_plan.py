from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

from scripts.build_plant_hydrology_acquisition_plan import (
    build_plan, classify_station_candidate, name_key, technical_signals,
)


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
    write_csv(ana / "hydrographic_units/ana_hydrographic_units_idep_candidate_catalog.csv", [{
        "source_dataset_id": "ana_pfafstetter_hydrographic_units_2008",
        "source_layer_id": "7",
        "source_layer_name": "Unidades Hidrográficas — jerarquía Pfafstetter",
        "source_object_id": "15",
        "source_feature_id": "idep_ana_7_15",
        "source_hydrographic_unit_code": "1375",
        "source_hydrographic_unit_name": "Cuenca Mantaro",
        "level_1": "1", "level_2": "13", "level_3": "137", "level_4": "1375",
        "level_5": "", "level_6": "", "level_7": "",
        "area_km2": "50000", "order": "30", "aoi_id": "ana_pfafstetter_l7_1375_15",
        "crosswalk_status": "CANDIDATE_NOT_LINKED_TO_COES",
    }])
    senamhi = tmp_path / "senamhi"
    write_csv(senamhi / "senamhi_station_candidates_20261209.csv", [{
        "source_layer": "stations:station_points", "source_feature_id": "station.9",
        "station_code_candidate": "SEN-9", "station_name_candidate": "",
        "latitude_wgs84": "-12.1", "longitude_wgs84": "-75.1",
        "source_properties_json": "{\"rio\":\"Mantaro\",\"nombre\":\"Estación Mantaro\",\"estacion\":\"TAMBO MANTARO\",\"categoria\":\"Hidrológica Limnigráfica\",\"condicion\":\"Funcionando\"}",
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



def write_sicoes_profiles(path: Path, manifest_path: Path) -> None:
    rows = []
    for point, unit in (("8001", "MANTARO G1"), ("8002", "MANTARO G2")):
        for day in ("2026-11-01", "2026-11-02", "2026-11-03"):
            rows.append({
                "measurement_date": day,
                "measurement_point": point,
                "company": "ELECTROPERU",
                "central": "C.H. MANTARO",
                "unit": unit,
                "reported_total_energy_active_mwh": "" if point == "8002" and day == "2026-11-02" else "120.5",
                "interval_count": "96",
                "valid_interval_count": "96",
                "profile_complete": "True",
                "missing_interval_count": "0",
                "missing_value_count": "0",
                "source_files": "sicoes_page_01.html",
                "source_sha256s": "a" * 64,
                **{f"source_slot_{index:02d}": "1.0" for index in range(1, 97)},
            })
    write_csv(path, rows)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps({
        "dataset_id": "COES_SICOES_HYDRO_DAILY_SOURCE_PROFILES",
        "rows": len(rows),
        "measurement_points": 2,
        "date_min": "2026-11-01",
        "date_max": "2026-11-03",
        "reported_daily_total_missing_rows": 1,
        "target_semantics": "UNVERIFIED_SOURCE_NATIVE_VALUES",
        "reported_total_semantics": "PORTAL_COLUMN_LABELLED_MWH_NOT_INDEPENDENTLY_VERIFIED",
        "plant_identity_status": "UNVERIFIED",
        "training_authorized": False,
        "output_sha256": digest,
    }, indent=2), encoding="utf-8")

def run(tmp_path: Path, crosswalk=None):
    catalog, technical, hydro, ana, senamhi, crosswalk_path = fixture(tmp_path, crosswalk=crosswalk)
    sicoes_path = tmp_path / "sicoes_profiles.csv"
    sicoes_manifest = tmp_path / "sicoes_profiles.manifest.json"
    write_sicoes_profiles(sicoes_path, sicoes_manifest)
    return build_plan(
        catalog_path=catalog,
        technical_path=technical,
        hydro_dir=hydro,
        ana_dir=ana,
        senamhi_dir=senamhi,
        ana_basin_catalog_path=ana / "hydrographic_units/ana_hydrographic_units_idep_candidate_catalog.csv",
        crosswalk_path=crosswalk_path,
        sicoes_profiles_path=sicoes_path,
        sicoes_profiles_manifest_path=sicoes_manifest,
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


def test_name_key_preserves_ch_mch_and_pch_central_identity():
    assert name_key("C.H. CERRO DEL AGUILA") == "cerro del aguila"
    assert name_key("M.C.H. CERRO DEL AGUILA") == "mch cerro del aguila"
    assert name_key("C.H. CHAGLLA") == "chaglla"
    assert name_key("P.C.H. CHAGLLA") == "pch chaglla"


def test_sicoes_profiles_add_point_candidates_but_keep_target_on_hold(tmp_path: Path):
    report = run(tmp_path)
    matrix = list(csv.DictReader((tmp_path / "out/central_acquisition_matrix.csv").open(encoding="utf-8-sig")))
    requirements = list(csv.DictReader((tmp_path / "out/central_series_requirements.csv").open(encoding="utf-8-sig")))
    candidates = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    mantaro = next(row for row in matrix if row["central_id"] == "277")
    target = next(row for row in requirements if row["central_id"] == "277" and row["variable_id"] == "target_daily_generation_mwh")
    point_rows = [row for row in candidates if row["source_system"] == "COES_SICOES_GENERATION"]
    assert mantaro["sicoes_generation_point_candidates"] == "2"
    assert mantaro["sicoes_generation_profile_days"] == "6"
    assert mantaro["sicoes_generation_profile_complete_days"] == "6"
    assert mantaro["sicoes_generation_missing_daily_total_days"] == "1"
    assert mantaro["target_generation_status"] == "SICOES_TARGET_CANDIDATE_AVAILABLE_SEMANTICS_IDENTITY_AVAILABLE_AT_HOLD"
    assert target["candidate_count"] == "2"
    assert target["central_specific_status"] == "SOURCE_NATIVE_PROFILE_CANDIDATE_PRESENT_SEMANTICS_AND_IDENTITY_HOLD"
    assert len(point_rows) == 2
    assert all(row["candidate_status"] == "CANDIDATE_NOT_LINKED" for row in point_rows)
    assert all(row["target_semantics_status"] == "UNVERIFIED_SOURCE_NATIVE_VALUES" for row in point_rows)
    assert report["training_authorized"] is False
    assert report["sicoes_generation_profile_rows"] == 6
    assert report["sicoes_generation_profile_complete_rows"] == 6
    assert report["sicoes_generation_rows_with_96_of_96_populated_slots"] == 6
    assert report["sicoes_seed_centrals_with_profile_candidates"] == 1
    assert report["sicoes_seed_centrals_without_profile_candidates"] == 1


def test_sicoes_profiles_with_missing_or_invalid_manifest_are_rejected(tmp_path: Path):
    catalog, technical, hydro, ana, senamhi, crosswalk_path = fixture(tmp_path)
    profile_path = tmp_path / "profiles.csv"
    manifest_path = tmp_path / "profiles.manifest.json"
    write_sicoes_profiles(profile_path, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = build_plan(
        catalog_path=catalog, technical_path=technical, hydro_dir=hydro,
        ana_dir=ana, senamhi_dir=senamhi, crosswalk_path=crosswalk_path,
        sicoes_profiles_path=profile_path, sicoes_profiles_manifest_path=manifest_path,
        output_dir=tmp_path / "rejected",
    )
    assert report["sicoes_generation_profile_status"] == "HOLD_SHA256_MISMATCH"
    assert report["sicoes_generation_measurement_points"] == 0
    rows = list(csv.DictReader((tmp_path / "rejected/central_series_requirements.csv").open(encoding="utf-8-sig")))
    target = next(row for row in rows if row["central_id"] == "277" and row["variable_id"] == "target_daily_generation_mwh")
    assert target["candidate_count"] == "0"


def test_sicoes_company_conflict_is_held_even_with_exact_central_label(tmp_path: Path):
    catalog, technical, hydro, ana, senamhi, crosswalk = fixture(tmp_path)
    profile_path = tmp_path / "profiles.csv"
    manifest_path = tmp_path / "profiles.manifest.json"
    write_sicoes_profiles(profile_path, manifest_path)
    profile_rows = list(csv.DictReader(profile_path.open(encoding="utf-8-sig")))
    for row in profile_rows:
        row["company"] = "OTHER OPERATOR"
    write_csv(profile_path, profile_rows)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"] = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = build_plan(
        catalog_path=catalog, technical_path=technical, hydro_dir=hydro,
        ana_dir=ana, senamhi_dir=senamhi, crosswalk_path=crosswalk,
        sicoes_profiles_path=profile_path, sicoes_profiles_manifest_path=manifest_path,
        output_dir=tmp_path / "company-conflict",
    )
    candidates = list(csv.DictReader((tmp_path / "company-conflict/source_candidates.csv").open(encoding="utf-8-sig")))
    points = [row for row in candidates if row["source_system"] == "COES_SICOES_GENERATION"]
    assert len(points) == 2
    assert all(row["company_match_status"] == "COMPANY_MISMATCH" for row in points)
    assert all(row["candidate_status"] == "HOLD_COMPANY_IDENTITY_CONFLICT" for row in points)
    assert report["sicoes_generation_company_conflict_candidates"] == 2
    assert report["centrals_with_validated_links"] == 0


def test_unmatched_sicoes_source_central_label_is_retained_without_seed_assignment(tmp_path: Path):
    catalog, technical, hydro, ana, senamhi, crosswalk = fixture(tmp_path)
    profile_path = tmp_path / "profiles.csv"
    manifest_path = tmp_path / "profiles.manifest.json"
    write_sicoes_profiles(profile_path, manifest_path)
    profile_rows = list(csv.DictReader(profile_path.open(encoding="utf-8-sig")))
    for day in ("2026-11-01", "2026-11-02", "2026-11-03"):
        profile_rows.append({
            "measurement_date": day, "measurement_point": "9900", "company": "BESS OPERATOR",
            "central": "BESS-8DEAGOSTO", "unit": "BATTERY SYSTEM", "reported_total_energy_active_mwh": "",
            "interval_count": "96", "valid_interval_count": "96", "profile_complete": "True",
            "missing_interval_count": "0", "missing_value_count": "0", "source_files": "sicoes_page_01.html",
            "source_sha256s": "b" * 64,
            **{f"source_slot_{index:02d}": "1.0" for index in range(1, 97)},
        })
    write_csv(profile_path, profile_rows)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["rows"] = len(profile_rows)
    manifest["measurement_points"] = 3
    manifest["reported_daily_total_missing_rows"] = 4
    manifest["output_sha256"] = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = build_plan(
        catalog_path=catalog, technical_path=technical, hydro_dir=hydro,
        ana_dir=ana, senamhi_dir=senamhi, crosswalk_path=crosswalk,
        sicoes_profiles_path=profile_path, sicoes_profiles_manifest_path=manifest_path,
        output_dir=tmp_path / "unmatched",
    )
    candidates = list(csv.DictReader((tmp_path / "unmatched/source_candidates.csv").open(encoding="utf-8-sig")))
    bess = next(row for row in candidates if row["source_entity_id"] == "9900" and row["source_system"] == "COES_SICOES_GENERATION")
    assert bess["central_id"] == ""
    assert bess["candidate_status"] == "UNMATCHED_OR_AMBIGUOUS_CENTRAL_LABEL"
    assert report["sicoes_generation_groups_unmatched_or_ambiguous"] == 1
    assert report["sicoes_generation_unmatched_central_labels"] == ["BESS-8DEAGOSTO"]


def test_senamhi_source_properties_recover_station_name_category_and_service_status(tmp_path: Path):
    report = run(tmp_path)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    station = next(row for row in rows if row["source_system"] == "SENAMHI")
    assert station["source_entity_name"] == "TAMBO MANTARO"
    assert station["variable_candidate"] == "river_level_station_type_candidate"
    assert station["source_service_status"] == "condicion=Funcionando"
    assert station["source_station_category"] == "Hidrológica Limnigráfica"
    assert report["training_authorized"] is False


def test_river_level_station_is_not_mislabelled_as_reservoir_level(tmp_path: Path):
    report = run(tmp_path)
    matrix = list(csv.DictReader((tmp_path / "out/central_acquisition_matrix.csv").open(encoding="utf-8-sig")))
    requirements = list(csv.DictReader((tmp_path / "out/central_series_requirements.csv").open(encoding="utf-8-sig")))
    mantaro = next(row for row in matrix if row["central_id"] == "277")
    reservoir_level = next(row for row in requirements if row["central_id"] == "277" and row["variable_id"] == "reservoir_level_daily")
    assert mantaro["senamhi_hydrometric_or_level_station_type_candidates"] == "1"
    assert mantaro["river_level_station_type_candidates"] == "1"
    assert mantaro["reservoir_level_station_type_candidates"] == "0"
    assert reservoir_level["candidate_count"] == "0"
    assert reservoir_level["central_specific_status"] == "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"


def test_ana_pfafstetter_basin_aois_are_exact_name_candidates_only(tmp_path: Path):
    report = run(tmp_path)
    rows = list(csv.DictReader((tmp_path / "out/source_candidates.csv").open(encoding="utf-8-sig")))
    basin = next(row for row in rows if row["source_system"] == "ANA_PFAFSTETTER_IDEP")
    assert basin["source_entity_id"] == "1375"
    assert basin["aoi_id"] == "ana_pfafstetter_l7_1375_15"
    assert basin["candidate_status"] == "CANDIDATE_NOT_LINKED"
    assert report["ana_pfafstetter_basin_aoi_rows"] == 1
    assert report["centrals_with_ana_basin_aoi_candidates"] == 1


def test_station_classification_reads_senamhi_categoria_and_reservoir_label():
    assert classify_station_candidate({"source_properties_json": json.dumps({"categoria": "Hidrológica Limnigráfica"})}, "SENAMHI") == "river_level_station_type_candidate"
    assert classify_station_candidate({"source_properties_json": json.dumps({"categoria": "Hidrológica Limnimétrica"})}, "SENAMHI") == "river_level_station_type_candidate"
    assert classify_station_candidate({"source_properties_json": json.dumps({"categoria": "Nivel de embalse"})}, "SENAMHI") == "reservoir_level_station_type_candidate"
    assert classify_station_candidate({"source_properties_json": json.dumps({"categoria": "Pluviográfica"})}, "SENAMHI") == "pluviometric"


def test_empty_reservoir_schema_and_hydraulic_pdf_link_are_not_configuration_evidence():
    profile = technical_signals([
        {
            "property_label_raw": "Reservorio de regulación anual_Nombre",
            "node_label_raw": "Nombre",
            "section_path": "DATOS HIDRAULICOS > Reservorio de regulación anual > Nombre",
            "value_clean": "",
            "value_raw": "",
            "item_type_raw": "CARACTER",
            "property_type_raw": "CARACTER",
        },
        {
            "property_label_raw": "Esquema hidráulica",
            "node_label_raw": "Esquema hidráulico de la cuenca con sus datos principales",
            "section_path": "DATOS HIDRAULICOS > Esquema hidráulico de la cuenca",
            "value_clean": "https://coes.example/hydraulic-scheme.pdf",
            "value_raw": "https://coes.example/hydraulic-scheme.pdf",
            "item_type_raw": "ARCHIVO",
            "property_type_raw": "ARCHIVO",
        },
    ])
    assert profile["hydraulic_profile"] == "HYDRAULIC_CONFIGURATION_NOT_RESOLVED"
    assert profile["reservoir_evidence_count"] == 0
    assert profile["basin_candidates"] == []
    assert profile["river_candidates"] == []


def test_reservoir_names_and_volumes_are_extracted_without_false_river_matches():
    profile = technical_signals([
        {
            "property_label_raw": "Reservorio de regulación diario/horario_Nombre",
            "node_label_raw": "Nombre",
            "section_path": "DATOS HIDRAULICOS > Reservorio de regulación diario/horario > Nombre",
            "value_clean": "Tablachaca",
            "value_raw": "Tablachaca",
            "item_type_raw": "CARACTER",
            "property_type_raw": "CARACTER",
        },
        {
            "property_label_raw": "Reservorio de regulación diario/horario_Volumen máximo de operación",
            "node_label_raw": "Volumen máximo de operación",
            "section_path": "DATOS HIDRAULICOS > Reservorio de regulación diario/horario > Volumen máximo de operación",
            "value_clean": "6.761",
            "value_raw": "6.761",
            "unit_raw": "[hm3]",
            "item_type_raw": "DECIMAL",
            "property_type_raw": "DECIMAL",
        },
    ])
    assert profile["hydraulic_profile"] == "RESERVOIR_CONFIGURATION_INDICATED"
    assert profile["reservoir_name_candidates"] == ["Tablachaca"]
    assert profile["reservoir_max_volume_candidates_hm3"] == ["6.761"]
    assert profile["river_candidates"] == []
    assert profile["basin_candidates"] == []


def test_explicit_basin_and_river_fields_are_retained_but_reservoir_word_is_not_river():
    profile = technical_signals([
        {
            "property_label_raw": "Cuenca",
            "node_label_raw": "Cuenca",
            "value_clean": "Mantaro",
            "item_type_raw": "CARACTER",
        },
        {
            "property_label_raw": "Río",
            "node_label_raw": "Río",
            "value_clean": "Mantaro",
            "item_type_raw": "CARACTER",
        },
        {
            "property_label_raw": "Reservorio de regulación diario/horario_Nombre",
            "node_label_raw": "Nombre",
            "value_clean": "Tablachaca",
            "item_type_raw": "CARACTER",
        },
    ])
    assert profile["basin_candidates"] == ["Mantaro"]
    assert profile["river_candidates"] == ["Mantaro"]
    assert profile["reservoir_name_candidates"] == ["Tablachaca"]
