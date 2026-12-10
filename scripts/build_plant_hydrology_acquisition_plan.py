"""Build a central-by-central hydrology acquisition plan from acquired P02 assets.

This is an evidence-led planning artefact, not a plant/station crosswalk and not a
training-data builder. Candidate discovery is exact and explainable; only rows
backed by validated institutional crosswalk edges are promoted to linked.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
DEFAULT_CATALOG = ROOT / "configs/coes_hydro_technical_sheets.json"
DEFAULT_TECHNICAL = ROOT / "data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv"
DEFAULT_HYDRO = ROOT / "data/interim/coes/hydrology_daily"
DEFAULT_ANA = ROOT / "data/interim/ana"
DEFAULT_SENAMHI = ROOT / "data/interim/senamhi"
DEFAULT_CROSSWALK = ROOT / "data/interim/institutional_crosswalk/institutional_crosswalk.csv"
DEFAULT_OUTPUT = ROOT / "data/interim/plant_hydrology_acquisition"

MISSING = {"", "na", "n/a", "none", "null", "s/d", "sin dato", "-", "—", "–"}
RESERVOIR_TERMS = ("embalse", "presa", "reservorio", "vaso", "volumen almacenado", "volumen util")
RUN_OF_RIVER_TERMS = ("pasada", "filo de agua", "a filo de agua", "run of river", "derivacion")
RIVER_TERMS = ("rio", "river", "quebrada", "riachuelo", "afluente", "curso de agua")
BASIN_TERMS = ("cuenca", "subcuenca", "unidad hidrografica", "unidad hidrografica")
HYDRAULIC_TERMS = RESERVOIR_TERMS + RUN_OF_RIVER_TERMS + RIVER_TERMS + BASIN_TERMS + (
    "captacion", "toma", "canal", "tunel", "tuberia forzada", "casa de maquinas",
    "caudal", "salto", "turbina", "potencia instalada", "desarenador",
)
SOURCE_SPECS = {
    "target_daily_generation_mwh": {
        "label": "Energía diaria generada",
        "primary": "COES generación activa / series de generación conciliadas",
        "alternatives": "COES SICOES/portal; registros operativos oficiales del titular",
        "reason": "Variable objetivo del pronóstico; exige identidad de unidad/central, MW o MWh, intervalo, límite diario y available_at.",
    },
    "streamflow_daily": {
        "label": "Caudal observado o afluente",
        "primary": "ANA/SNIRH/ONRH (observación de estación) y COES SICOES (punto de medición conciliado)",
        "alternatives": "PISCO-ARNOVIC únicamente como producto hidrológico modelado de sensibilidad; no sustituye aforo",
        "reason": "Determinar caudal aguas arriba, captación o afluente; conservar ubicación, unidad, tipo de caudal y disponibilidad temporal.",
    },
    "reservoir_volume_daily": {
        "label": "Volumen de embalse",
        "primary": "COES SICOES (punto de medición de volumen) y registros operativos del titular",
        "alternatives": "ANA/SNIRH/ONRH si publica volumen/almacenamiento con estación y unidad verificables",
        "reason": "Solo aplica a centrales con embalse o regulación acreditada; validar Hm3, curva cota-volumen y periodo.",
    },
    "reservoir_level_daily": {
        "label": "Nivel de embalse o río",
        "primary": "ANA/SNIRH/ONRH (limnimetría/limnigrafía) y registros operativos",
        "alternatives": "SENAMHI si el tipo de estación y variable lo acreditan",
        "reason": "No equiparar nivel con volumen sin curva de descarga/almacenamiento documentada.",
    },
    "precipitation_daily": {
        "label": "Precipitación",
        "primary": "SENAMHI estaciones pluviométricas/pluviográficas",
        "alternatives": "PISCOp gridded; ERA5-Land como reanálisis de sensibilidad",
        "reason": "Requiere cobertura de cuenca, agregación espacial versionada y available_at compatible con el origen de pronóstico.",
    },
    "temperature_daily": {
        "label": "Temperatura máxima/mínima",
        "primary": "SENAMHI estaciones meteorológicas",
        "alternatives": "ERA5-Land como reanálisis; no presentarlo como pronóstico meteorológico",
        "reason": "Requiere estación/variable/unidad explícitas o extracción areal con manifiesto de versión.",
    },
}


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_gzip_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def latest_csvs(directory: Path, pattern: str) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(directory.glob(pattern), key=lambda p: p.name)


def clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.casefold() in MISSING else text


def fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", clean(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def name_key(value: Any) -> str:
    value = fold(value)
    value = re.sub(r"^(?:c h|ch|m c h|mch|p c h|pch)\s+", "", value)
    return re.sub(r"\s+", " ", value).strip()


def contains_exact_phrase(haystack: str, needle: str) -> bool:
    if not needle or len(needle) < 4:
        return False
    return f" {needle} " in f" {fold(haystack)} "


def parse_json(value: Any) -> dict[str, Any]:
    try:
        result = json.loads(str(value or "{}"))
        return result if isinstance(result, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def words_for(rows: list[dict[str, str]], terms: tuple[str, ...]) -> list[str]:
    found = []
    for row in rows:
        label = fold(row.get("property_label_raw") or row.get("node_label_raw") or row.get("section_path"))
        if any(term in label for term in terms):
            value = clean(row.get("value_clean") or row.get("value_raw"))
            if value:
                found.append(value)
    return sorted(set(found), key=str.casefold)


def technical_signals(rows: list[dict[str, str]]) -> dict[str, Any]:
    reservoir_hits = []
    run_of_river_hits = []
    hydraulic_hits = []
    basin_values = []
    river_values = []
    for row in rows:
        label = fold(" ".join([
            row.get("property_label_raw", ""),
            row.get("node_label_raw", ""),
            row.get("section_path", ""),
        ]))
        value = clean(row.get("value_clean") or row.get("value_raw"))
        evidence = {
            "property_label": row.get("property_label_raw", ""),
            "value": value,
            "unit": row.get("unit_raw", ""),
            "section_path": row.get("section_path", ""),
            "source_file": row.get("source_file", ""),
        }
        if any(term in label for term in RESERVOIR_TERMS):
            reservoir_hits.append(evidence)
        if any(term in label for term in RUN_OF_RIVER_TERMS):
            run_of_river_hits.append(evidence)
        if any(term in label for term in HYDRAULIC_TERMS):
            hydraulic_hits.append(evidence)
        if any(term in label for term in BASIN_TERMS) and value:
            basin_values.append(value)
        if any(term in label for term in RIVER_TERMS) and value:
            river_values.append(value)

    if reservoir_hits and run_of_river_hits:
        hydraulic_profile = "MIXED_OR_CASCADE_CONFIGURATION_INDICATED"
    elif reservoir_hits:
        hydraulic_profile = "RESERVOIR_CONFIGURATION_INDICATED"
    elif run_of_river_hits:
        hydraulic_profile = "RUN_OF_RIVER_CONFIGURATION_INDICATED"
    else:
        hydraulic_profile = "HYDRAULIC_CONFIGURATION_NOT_RESOLVED"
    return {
        "hydraulic_profile": hydraulic_profile,
        "reservoir_evidence_count": len(reservoir_hits),
        "run_of_river_evidence_count": len(run_of_river_hits),
        "hydraulic_signal_count": len(hydraulic_hits),
        "basin_candidates": sorted(set(basin_values), key=str.casefold),
        "river_candidates": sorted(set(river_values), key=str.casefold),
        "technical_signal_evidence": hydraulic_hits,
    }


def load_station_inventories(ana_dir: Path, senamhi_dir: Path) -> tuple[list[dict[str, str]], list[dict[str, str]], list[str]]:
    ana, senamhi, notes = [], [], []
    ana_paths = latest_csvs(ana_dir, "ana_station_candidates*.csv")
    sen_paths = latest_csvs(senamhi_dir, "senamhi_station_candidates*.csv")
    for path in ana_paths:
        try:
            ana.extend(read_csv(path))
        except (OSError, csv.Error) as exc:
            notes.append(f"ANA catalogue could not be read ({path.name}): {exc}")
    for path in sen_paths:
        try:
            senamhi.extend(read_csv(path))
        except (OSError, csv.Error) as exc:
            notes.append(f"SENAMHI catalogue could not be read ({path.name}): {exc}")
    # De-duplicate repeated snapshots by exact provider-native key; never merge ANA/SENAMHI.
    def dedupe(rows: list[dict[str, str]], keys: tuple[str, ...]) -> list[dict[str, str]]:
        kept, seen = [], set()
        for row in rows:
            key = tuple(clean(row.get(field)) for field in keys)
            if not any(key) or key in seen:
                continue
            seen.add(key)
            kept.append(row)
        return kept
    ana = dedupe(ana, ("source_id", "source_objectid"))
    senamhi = dedupe(senamhi, ("source_layer", "source_feature_id"))
    if not ana_paths:
        notes.append("ANA station inventory CSV not found; station links remain HOLD.")
    if not sen_paths:
        notes.append("SENAMHI WFS station inventory CSV not found; station links remain HOLD.")
    return ana, senamhi, notes


def load_coes_daily(hydro_dir: Path) -> tuple[list[dict[str, str]], list[dict[str, str]], list[str]]:
    caudal_path = hydro_dir / "coes_hydrology_caudal_daily_long.csv.gz"
    volumen_path = hydro_dir / "coes_hydrology_volumen_daily_long.csv.gz"
    caudal = read_gzip_csv(caudal_path)
    volumen = read_gzip_csv(volumen_path)
    notes = []
    if not caudal:
        notes.append("COES caudal daily long candidate file not found or empty.")
    if not volumen:
        notes.append("COES volumen daily long candidate file not found or empty.")
    return caudal, volumen, notes


def read_crosswalk(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    rows = read_csv(path)
    notes = []
    if not path.is_file():
        notes.append("Institutional crosswalk absent; zero station/COES links can be promoted.")
    return rows, notes


def valid_crosswalk_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Apply the shared P02 validator plus project-specific version/provenance gates."""
    try:
        from hydropower_forecasting.data.institutional_crosswalk import validate_rows
    except ImportError:
        return []
    valid = []
    for row in rows:
        if clean(row.get("status")).upper() != "VALIDATED":
            continue
        if not all(clean(row.get(field)) for field in (
            "crosswalk_id", "crosswalk_version", "evidence_reference",
            "reviewer", "reviewed_at",
        )):
            continue
        report = validate_rows([row])
        if report.get("crosswalk_status") == "VALIDATED" and report.get("validated_links") == 1:
            valid.append(row)
    return valid


def canonical_plant_id(row: dict[str, str]) -> str:
    return clean(row.get("canonical_plant_id")) or clean(row.get("canonical_unit_id"))


def plant_matches_crosswalk(row: dict[str, str], plant: dict[str, Any]) -> bool:
    """Require the approved edge to terminate at this exact plant, not just its basin."""
    target_id = clean(row.get("canonical_plant_id"))
    target_name = clean(row.get("canonical_plant_name"))
    central_id = str(plant["id_elemento"])
    central_name = clean(plant.get("name"))
    if target_id:
        return target_id == central_id
    return bool(target_name and target_name == central_name)


def link_index(
    valid_rows: list[dict[str, str]],
) -> tuple[
    dict[tuple[str, str], list[dict[str, str]]],
    dict[str, list[dict[str, str]]],
    dict[str, list[dict[str, str]]],
]:
    direct: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    basin_to_plant: dict[str, list[dict[str, str]]] = defaultdict(list)
    unit_to_plant: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in valid_rows:
        system = fold(row.get("source_system")).replace(" ", "_")
        entity = clean(row.get("source_entity_id"))
        relation = clean(row.get("relationship")).lower()
        if relation == "basin_to_plant":
            basin = clean(row.get("basin_id")) or entity
            if basin:
                basin_to_plant[basin].append(row)
        elif relation == "generator_unit_to_plant":
            unit_id = clean(row.get("generator_unit_id")) or entity
            if unit_id:
                unit_to_plant[unit_id].append(row)
            if entity and entity != unit_id:
                unit_to_plant[entity].append(row)
        elif entity:
            direct[(system, entity)].append(row)
    return direct, basin_to_plant, unit_to_plant


def plant_crosswalk_rows(
    plant: dict[str, Any],
    direct: dict[tuple[str, str], list[dict[str, str]]],
    unit_to_plant: dict[str, list[dict[str, str]]],
    source_system: str,
    ids: list[str],
) -> list[dict[str, str]]:
    """Return only a point-to-this-plant edge or a fully resolved point-to-unit-to-plant chain."""
    results: list[dict[str, str]] = []
    system = fold(source_system).replace(" ", "_")
    for source_id in filter(None, ids):
        for row in direct.get((system, source_id), []):
            relation = clean(row.get("relationship")).lower()
            if relation == "coes_point_to_plant" and plant_matches_crosswalk(row, plant):
                results.append(row)
                continue
            if relation != "coes_point_to_generator_unit":
                continue
            unit_id = clean(row.get("generator_unit_id"))
            if not unit_id:
                continue
            for plant_edge in unit_to_plant.get(unit_id, []):
                if clean(plant_edge.get("relationship")).lower() == "generator_unit_to_plant" and plant_matches_crosswalk(plant_edge, plant):
                    results.extend([row, plant_edge])
    return results


def find_coes_candidates(
    plant: dict[str, Any],
    basin_names: list[str],
    caudal: list[dict[str, str]],
    volumen: list[dict[str, str]],
    direct: dict[tuple[str, str], list[dict[str, str]]],
    unit_to_plant: dict[str, list[dict[str, str]]],
) -> list[dict[str, Any]]:
    plant_key = name_key(plant["name"])
    company_key = fold(plant.get("company"))
    basin_keys = {fold(value) for value in basin_names if fold(value)}
    combined = [("caudal", row) for row in caudal] + [("volumen", row) for row in volumen]
    output = []
    for variable, row in combined:
        point_code = clean(row.get("measurement_point_code"))
        text = " ".join(clean(row.get(k)) for k in (
            "measurement_point_name", "resource", "equipment", "measurement_type"
        ))
        point_key = fold(text)
        row_basin = fold(row.get("basin"))
        exact_name = contains_exact_phrase(point_key, plant_key)
        exact_basin = bool(row_basin and row_basin in basin_keys)
        same_company = bool(company_key and company_key == fold(row.get("company")))
        if not exact_name and not (same_company and exact_basin):
            continue
        reason = "EXACT_CENTRAL_NAME_IN_POINT_RESOURCE_OR_EQUIPMENT" if exact_name else "EXACT_COMPANY_AND_BASIN_MATCH"
        ids = [point_code, f"COES:{point_code}" if point_code else ""]
        validated = plant_crosswalk_rows(plant, direct, unit_to_plant, "COES", ids)
        output.append({
            "central_id": str(plant["id_elemento"]),
            "central_name": plant["name"],
            "source_system": "COES_SICOES",
            "source_entity_id": point_code,
            "source_entity_name": clean(row.get("measurement_point_name")),
            "variable_candidate": variable,
            "unit_source": clean(row.get("unit")),
            "basin_source": clean(row.get("basin")),
            "company_source": clean(row.get("company")),
            "observation_start": clean(row.get("observation_date")),
            "observation_end": clean(row.get("observation_date")),
            "candidate_reason": reason,
            "candidate_status": "VALIDATED_CROSSWALK" if validated else "CANDIDATE_NOT_LINKED",
            "crosswalk_id": " | ".join(dict.fromkeys(clean(edge.get("crosswalk_id")) for edge in validated if clean(edge.get("crosswalk_id")))) if validated else "",
            "source_file": clean(row.get("source_filename")),
            "source_row_number": clean(row.get("source_row_number")),
            "evidence_note": "Exact metadata candidate only; not a central link unless a VALIDATED crosswalk exists.",
        })
    # Collapse repeated daily observations to one source-point candidate row per point/variable.
    deduped, seen = [], set()
    for row in output:
        key = (row["central_id"], row["source_entity_id"], row["variable_candidate"])
        if key in seen:
            continue
        seen.add(key)
        matching = [
            item for var, item in combined
            if var == row["variable_candidate"] and clean(item.get("measurement_point_code")) == row["source_entity_id"]
        ]
        dates = sorted(clean(item.get("observation_date")) for item in matching if clean(item.get("observation_date")))
        if dates:
            row["observation_start"], row["observation_end"] = dates[0], dates[-1]
        deduped.append(row)
    return deduped


def station_hydrographic_metadata_text(row: dict[str, str], system: str) -> str:
    """Only use explicit basin/river fields; station name similarity is not basin evidence."""
    values = [clean(row.get("river_candidate")), clean(row.get("basin_candidate"))]
    props = parse_json(row.get("source_properties_json"))
    hydro_keys = (
        "rio", "river", "cuenca", "basin", "subcuenca", "coduh",
        "unidad hidrografica", "unidad hidrogeografica", "hydrographic unit",
    )
    for key, value in props.items():
        key_normalized = fold(key)
        if any(term in key_normalized for term in hydro_keys) and isinstance(value, (str, int, float)):
            values.append(clean(value))
    return " ".join(value for value in values if value)


def classify_station_candidate(row: dict[str, str], system: str) -> str:
    props = parse_json(row.get("source_properties_json"))
    typed_properties = [
        clean(value)
        for key, value in props.items()
        if any(token in fold(key) for token in (
            "tipo", "type", "subtipo", "subtype", "clase", "class",
            "variable", "parametro", "elemento",
        )) or fold(key).startswith("tip ")
        if isinstance(value, (str, int, float))
    ]
    raw = " ".join([
        clean(row.get("station_class_candidate")),
        clean(row.get("source_station_type")),
        clean(row.get("source_station_subtype")),
        " ".join(typed_properties),
    ])
    value = fold(raw)
    if any(term in value for term in ("limnimetric", "limnimetrica", "limnigrafic", "limnigrafica")):
        return "river_level_station_type_candidate"
    if any(term in value for term in ("aforo", "gauging discharge", "discharge gauging")):
        return "streamflow_station_type_candidate"
    if any(term in value for term in ("hydrometric", "hidrometric", "hidrometrica", "hidrologic", "hidrologica")):
        return "hydrometric_station_type_unresolved"
    if any(term in value for term in ("pluviometric", "pluviometr", "pluviografic", "rain gauge", "precipitation station")):
        return "pluviometric"
    if any(term in value for term in ("meteorological", "meteorologica", "climatic", "climatica")):
        return "meteorological_station_type_candidate"
    return "station_type_unresolved"


def find_station_candidates(
    plant: dict[str, Any],
    basin_names: list[str],
    river_names: list[str],
    ana: list[dict[str, str]],
    senamhi: list[dict[str, str]],
    direct: dict[tuple[str, str], list[dict[str, str]]],
    basin_to_plant: dict[str, list[dict[str, str]]],
) -> list[dict[str, Any]]:
    output = []
    basin_keys = {fold(value) for value in basin_names if fold(value)}
    river_keys = {fold(value) for value in river_names if fold(value)}
    for system, stations in (("ANA", ana), ("SENAMHI", senamhi)):
        for row in stations:
            text = station_hydrographic_metadata_text(row, system)
            hits = [value for value in basin_names if fold(value) and contains_exact_phrase(text, fold(value))]
            hits += [value for value in river_names if fold(value) and contains_exact_phrase(text, fold(value))]
            # Also support exact structured ANA fields (which may not be phrase-delimited).
            if system == "ANA":
                b = fold(row.get("basin_candidate"))
                r = fold(row.get("river_candidate"))
                if b in basin_keys and b:
                    hits.append(clean(row.get("basin_candidate")))
                if r in river_keys and r:
                    hits.append(clean(row.get("river_candidate")))
            if not hits:
                continue
            station_ids = [
                clean(row.get("station_code_candidate")),
                clean(row.get("source_objectid")),
                clean(row.get("source_feature_id")),
                clean(row.get("station_code_candidate")),
            ]
            station_ids = [item for item in station_ids if item]
            exact_system_rows = []
            for station_id in station_ids:
                exact_system_rows.extend(direct.get((fold(system).replace(" ", "_"), station_id), []))
            station_basin_edges = [
                edge for edge in exact_system_rows
                if clean(edge.get("relationship")).lower() in {
                    "ana_station_to_basin", "senamhi_station_to_basin"
                }
            ]
            station_basins = {
                clean(edge.get("basin_id")) for edge in station_basin_edges
                if clean(edge.get("basin_id"))
            }
            composite = [
                edge
                for basin in station_basins
                for edge in basin_to_plant.get(basin, [])
                if plant_matches_crosswalk(edge, plant)
            ]
            direct_plant_edges = [
                edge for edge in exact_system_rows
                if clean(edge.get("relationship")).lower() in {
                    "ana_station_to_plant", "senamhi_station_to_plant"
                }
                and plant_matches_crosswalk(edge, plant)
            ]
            linked = bool(composite or direct_plant_edges)
            link_evidence = direct_plant_edges or station_basin_edges + composite
            station_name = clean(row.get("station_name_candidate"))
            entity_id = (
                clean(row.get("station_code_candidate")) or
                clean(row.get("source_objectid")) or
                clean(row.get("source_feature_id"))
            )
            output.append({
                "central_id": str(plant["id_elemento"]),
                "central_name": plant["name"],
                "source_system": system,
                "source_entity_id": entity_id,
                "source_entity_name": station_name,
                "variable_candidate": classify_station_candidate(row, system),
                "basin_or_river_match": " | ".join(sorted(set(hits), key=str.casefold)),
                "candidate_reason": "EXACT_BASIN_OR_RIVER_METADATA_MATCH",
                "candidate_status": "VALIDATED_CROSSWALK" if linked else "CANDIDATE_NOT_LINKED",
                "crosswalk_id": " | ".join(dict.fromkeys(clean(edge.get("crosswalk_id")) for edge in link_evidence if clean(edge.get("crosswalk_id")))) if linked else "",
                "source_layer": clean(row.get("source_layer_name") or row.get("source_layer")),
                "latitude": clean(row.get("latitude_wgs84") or row.get("latitude_wgs84")),
                "longitude": clean(row.get("longitude_wgs84") or row.get("longitude_wgs84")),
                "evidence_note": "Catalogue match is a discovery hint; training eligibility requires verified series, available_at, rights and basin crosswalk.",
            })
    return output


def build_plan(
    *,
    catalog_path: Path = DEFAULT_CATALOG,
    technical_path: Path = DEFAULT_TECHNICAL,
    hydro_dir: Path = DEFAULT_HYDRO,
    ana_dir: Path = DEFAULT_ANA,
    senamhi_dir: Path = DEFAULT_SENAMHI,
    crosswalk_path: Path = DEFAULT_CROSSWALK,
    output_dir: Path = DEFAULT_OUTPUT,
) -> dict[str, Any]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    elements = catalog.get("elements")
    if not isinstance(elements, list) or not elements:
        raise ValueError("COES technical-sheet seed catalogue has no elements.")
    if len({str(row.get("id_elemento")) for row in elements}) != len(elements):
        raise ValueError("COES central catalogue contains repeated id_elemento values.")

    technical = read_csv(technical_path)
    tech_by_central: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in technical:
        central_id = clean(row.get("element_id") or row.get("central_id"))
        if central_id:
            tech_by_central[central_id].append(row)

    caudal, volumen, hydro_notes = load_coes_daily(hydro_dir)
    ana, senamhi, station_notes = load_station_inventories(ana_dir, senamhi_dir)
    crosswalk_rows, crosswalk_notes = read_crosswalk(crosswalk_path)
    valid_edges = valid_crosswalk_rows(crosswalk_rows)
    direct, basin_to_plant, unit_to_plant = link_index(valid_edges)

    matrix, requirements, source_candidates, signals = [], [], [], []
    for plant in elements:
        central_id = str(plant["id_elemento"])
        central_name = str(plant["name"])
        plant_tech = tech_by_central.get(central_id, [])
        profile = technical_signals(plant_tech)
        basins = profile["basin_candidates"]
        rivers = profile["river_candidates"]
        coes = find_coes_candidates(plant, basins, caudal, volumen, direct, unit_to_plant)
        stations = find_station_candidates(plant, basins, rivers, ana, senamhi, direct, basin_to_plant)
        candidates = coes + stations
        source_candidates.extend(candidates)

        caudal_candidates = [row for row in coes if row["variable_candidate"] == "caudal"]
        volume_candidates = [row for row in coes if row["variable_candidate"] == "volumen"]
        ana_candidates = [row for row in stations if row["source_system"] == "ANA"]
        senamhi_candidates = [row for row in stations if row["source_system"] == "SENAMHI"]
        hydrometric_unresolved = [row for row in stations if row["variable_candidate"] == "hydrometric_station_type_unresolved"]
        streamflow_station_candidates = [row for row in stations if row["variable_candidate"] == "streamflow_station_type_candidate"]
        river_level_station_candidates = [row for row in stations if row["variable_candidate"] == "river_level_station_type_candidate"]
        pluviometric_candidates = [row for row in stations if row["variable_candidate"] == "pluviometric"]
        meteorological_candidates = [row for row in stations if row["variable_candidate"] == "meteorological_station_type_candidate"]
        approved_any = sum(row["candidate_status"] == "VALIDATED_CROSSWALK" for row in candidates)
        profile_name = profile["hydraulic_profile"]
        reservoir_required = profile_name in {
            "RESERVOIR_CONFIGURATION_INDICATED",
            "MIXED_OR_CASCADE_CONFIGURATION_INDICATED",
        }
        reservoir_unknown = profile_name == "HYDRAULIC_CONFIGURATION_NOT_RESOLVED"

        matrix.append({
            "central_id": central_id,
            "central_name": central_name,
            "company": clean(plant.get("company")),
            "inventory_source": "COES technical-sheet seed catalogue",
            "inventory_scope_status": "SEED_CANDIDATE_NOT_APPROVED_RESEARCH_COHORT",
            "technical_ficha_rows": len(plant_tech),
            "hydraulic_profile": profile_name,
            "basin_candidates": " | ".join(basins),
            "river_candidates": " | ".join(rivers),
            "technical_signal_count": profile["hydraulic_signal_count"],
            "coes_caudal_point_candidates": len(caudal_candidates),
            "coes_volumen_point_candidates": len(volume_candidates),
            "ana_station_candidates": len(ana_candidates),
            "senamhi_station_candidates": len(senamhi_candidates),
            "hydrometric_station_type_unresolved_candidates": len(hydrometric_unresolved),
            "streamflow_station_type_candidates": len(streamflow_station_candidates),
            "river_level_station_type_candidates": len(river_level_station_candidates),
            "meteorological_station_type_candidates": len(meteorological_candidates),
            "pluviometric_station_type_candidates": len(pluviometric_candidates),
            "validated_crosswalk_links_in_candidates": approved_any,
            "approved_station_or_meter_link_present": bool(approved_any),
            "reservoir_volume_required": reservoir_required,
            "reservoir_requirement_unresolved": reservoir_unknown,
            "target_generation_status": "HOLD_COHORT_AND_GENERATION_IDENTITY_CROSSWALK",
            "validated_source_link_status": "VALIDATED_LINK_PRESENT" if approved_any else "HOLD_NO_VALIDATED_LINK",
            "recommended_next_action": (
                "Review exact COES measurement-point candidates and complete source-native crosswalk."
                if coes else
                "Resolve river/basin membership from engineering documentation or official hydrography; then acquire source series."
                if not basins and not rivers else
                "Inspect basin/river station candidates, confirm series access and document crosswalk."
            ),
            "training_authorized": False,
        })

        requirement_specs = [
            ("target_daily_generation_mwh", "REQUIRED", "COES", "HOLD_COHORT_AND_GENERATION_IDENTITY_CROSSWALK"),
            ("streamflow_daily", "REQUIRED", "ANA + COES SICOES", "CANDIDATE_FOUND" if caudal_candidates or streamflow_station_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
            ("reservoir_volume_daily", "CONDITIONAL" if reservoir_required else "UNRESOLVED" if reservoir_unknown else "NOT_INDICATED_BY_CURRENT_TECHNICAL_FICHA", "COES SICOES + ANA/OPERATOR", "CANDIDATE_FOUND" if volume_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
            ("reservoir_level_daily", "CONDITIONAL" if reservoir_required else "UNRESOLVED" if reservoir_unknown else "NOT_INDICATED_BY_CURRENT_TECHNICAL_FICHA", "ANA/SNIRH + OPERATOR", "STATION_TYPE_CANDIDATE_ONLY" if river_level_station_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
            ("precipitation_daily", "REQUIRED", "SENAMHI + PISCOp", "PLUVIOMETRIC_STATION_TYPE_CANDIDATE_SERIES_NOT_ACQUIRED" if pluviometric_candidates else "HOLD_BASIN_OR_STATION_LINK_REQUIRED"),
            ("temperature_daily", "REQUIRED", "SENAMHI + ERA5-Land", "STATION_TYPE_CANDIDATE_FOUND_SERIES_NOT_ACQUIRED" if meteorological_candidates else "HOLD_BASIN_OR_STATION_LINK_REQUIRED"),
        ]
        for variable, necessity, priority, status in requirement_specs:
            spec = SOURCE_SPECS[variable]
            requirements.append({
                "central_id": central_id,
                "central_name": central_name,
                "hydraulic_profile": profile_name,
                "variable_id": variable,
                "variable_label": spec["label"],
                "necessity": necessity,
                "preferred_sources": spec["primary"],
                "alternative_sources": spec["alternatives"],
                "central_specific_status": status,
                "candidate_count": (
                    len(caudal_candidates) + len(streamflow_station_candidates) if variable == "streamflow_daily" else
                    len(volume_candidates) if variable == "reservoir_volume_daily" else
                    len(river_level_station_candidates) if variable == "reservoir_level_daily" else
                    len(pluviometric_candidates) if variable == "precipitation_daily" else
                    len(meteorological_candidates) if variable == "temperature_daily" else 0
                ),
                "acquisition_or_validation_action": (
                    "Confirm the COES target unit/interval, reconcile generator-unit identity, aggregate [D,D+1) in America/Lima and prove available_at."
                    if variable == "target_daily_generation_mwh" else
                    "Inspect point type and unit; establish basin membership and upstream/downstream role; acquire official observations and publication time."
                    if variable == "streamflow_daily" else
                    "Confirm that the point is a reservoir storage measurement; verify Hm3 and engineering cota-volume relationship."
                    if variable == "reservoir_volume_daily" else
                    "Confirm limnimetric/limnigraphic station and basin membership; do not convert level to volume without a rating curve."
                    if variable == "reservoir_level_daily" else
                    "Choose pluviometric stations inside/upstream contributing basin or PISCOp areal aggregation; verify product vintage and available_at."
                    if variable == "precipitation_daily" else
                    "Acquire Tmax/Tmin from SENAMHI or explicitly extracted ERA5-Land variables; keep analysis/reanalysis separate from forecast covariates."
                ),
                "causal_and_rights_gate": "HOLD_UNTIL_AVAILABLE_AT_LICENSE_QC_AND_ORIGIN_AVAILABILITY_VERIFIED",
                "data_class_warning": "Inventory/catalogue presence is not a historical observation series.",
                "training_authorized": False,
            })

        for signal in profile["technical_signal_evidence"]:
            signals.append({
                "central_id": central_id,
                "central_name": central_name,
                **signal,
                "interpretation_status": "TECHNICAL_FICHA_SIGNAL_REQUIRES_ENGINEERING_REVIEW",
            })

    output_dir.mkdir(parents=True, exist_ok=True)
    matrix_fields = list(matrix[0]) if matrix else []
    requirement_fields = list(requirements[0]) if requirements else []
    candidate_fields = sorted({key for row in source_candidates for key in row})
    signal_fields = sorted({key for row in signals for key in row})

    def write_rows(name: str, rows: list[dict[str, Any]], fields: list[str]) -> dict[str, Any]:
        path = output_dir / name
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return {"path": str(path), "rows": len(rows), "bytes": path.stat().st_size}

    files = {
        "central_acquisition_matrix": write_rows("central_acquisition_matrix.csv", matrix, matrix_fields),
        "central_series_requirements": write_rows("central_series_requirements.csv", requirements, requirement_fields),
        "source_candidates": write_rows("source_candidates.csv", source_candidates, candidate_fields or ["central_id", "central_name", "source_system", "source_entity_id", "candidate_status"]),
        "central_technical_signals": write_rows("central_technical_signals.csv", signals, signal_fields or ["central_id", "central_name", "interpretation_status"]),
    }
    status_counts = Counter(row["validated_source_link_status"] for row in matrix)
    profile_counts = Counter(row["hydraulic_profile"] for row in matrix)
    summary = {
        "schema_version": "1.0.0",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "status": "CENTRAL_SPECIFIC_ACQUISITION_PLAN_BUILT",
        "catalogue_source": str(catalog_path),
        "catalogue_inventory_count": len(elements),
        "catalogue_is_approved_cohort": False,
        "technical_ficha_centrals_with_rows": sum(bool(tech_by_central.get(str(p["id_elemento"]))) for p in elements),
        "technical_ficha_centrals_without_rows": sum(not bool(tech_by_central.get(str(p["id_elemento"]))) for p in elements),
        "coes_caudal_candidate_rows": len(caudal),
        "coes_volumen_candidate_rows": len(volumen),
        "ana_station_inventory_rows": len(ana),
        "senamhi_station_inventory_rows": len(senamhi),
        "institutional_crosswalk_rows": len(crosswalk_rows),
        "institutional_crosswalk_validated_rows": len(valid_edges),
        "central_count": len(matrix),
        "series_requirement_rows": len(requirements),
        "source_candidate_rows": len(source_candidates),
        "centrals_with_candidates": sum(
            row["coes_caudal_point_candidates"] + row["coes_volumen_point_candidates"]
            + row["ana_station_candidates"] + row["senamhi_station_candidates"] > 0
            for row in matrix
        ),
        "centrals_with_validated_links": sum(row["approved_station_or_meter_link_present"] for row in matrix),
        "central_link_status_counts": dict(status_counts),
        "hydraulic_profile_counts": dict(profile_counts),
        "input_notes": hydro_notes + station_notes + crosswalk_notes,
        "methodology": [
            "COES technical-sheet inventory is a candidate universe, not an approved modelling cohort.",
            "Candidate discovery uses exact normalized central-name or exact basin/river metadata evidence only; company alone never establishes a link.",
            "A crosswalk is promoted only when status=VALIDATED, crosswalk_id/version and documentary evidence exist, and the shared institutional validator accepts the row.",
            "ANA and SENAMHI remain separate providers. An ANA/SNIRH record interoperated from SENAMHI must retain provider-native station/record identity and provenance to prevent double counting.",
            "Station inventories are not station observations. WFS/ArcGIS catalogue rows cannot populate the daily feature panel.",
            "PISCO-ARNOVIC is modelled hydrology, not gauged discharge. PISCOp is gridded precipitation. ERA5-Land is reanalysis, not an archived weather forecast.",
            "No spatial nearest-neighbour, fuzzy-name or company-only link is used.",
            "No source candidate or acquisition plan authorizes Silver/Gold promotion or model training.",
        ],
        "files": files,
        "training_authorized": False,
        "gold_authorized": False,
    }
    summary_path = output_dir / "central_hydrology_acquisition_plan.json"
    summary["summary_path"] = str(summary_path)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--technical-items", type=Path, default=DEFAULT_TECHNICAL)
    parser.add_argument("--coes-hydrology-dir", type=Path, default=DEFAULT_HYDRO)
    parser.add_argument("--ana-dir", type=Path, default=DEFAULT_ANA)
    parser.add_argument("--senamhi-dir", type=Path, default=DEFAULT_SENAMHI)
    parser.add_argument("--crosswalk", type=Path, default=DEFAULT_CROSSWALK)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    result = build_plan(
        catalog_path=args.catalog,
        technical_path=args.technical_items,
        hydro_dir=args.coes_hydrology_dir,
        ana_dir=args.ana_dir,
        senamhi_dir=args.senamhi_dir,
        crosswalk_path=args.crosswalk,
        output_dir=args.output_dir,
    )
    print(json.dumps({
        "status": result["status"],
        "central_count": result["central_count"],
        "series_requirement_rows": result["series_requirement_rows"],
        "source_candidate_rows": result["source_candidate_rows"],
        "centrals_with_validated_links": result["centrals_with_validated_links"],
        "training_authorized": False,
        "summary_path": result["summary_path"],
        "files": result["files"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
