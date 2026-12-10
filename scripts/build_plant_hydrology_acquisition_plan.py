"""Build a central-by-central hydrology acquisition plan from acquired P02 assets.

This is an evidence-led planning artefact, not a plant/station crosswalk and not a
training-data builder. Candidate discovery is exact and explainable; only rows
backed by validated institutional crosswalk edges are promoted to linked.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
DEFAULT_CATALOG = ROOT / "configs/coes_hydro_technical_sheets.json"
DEFAULT_TECHNICAL = ROOT / "data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv"
DEFAULT_HYDRO = ROOT / "data/interim/coes/hydrology_daily"
DEFAULT_ANA = ROOT / "data/interim/ana"
DEFAULT_ANA_BASIN_CATALOG = DEFAULT_ANA / "hydrographic_units/ana_hydrographic_units_idep_candidate_catalog.csv"
DEFAULT_SENAMHI = ROOT / "data/interim/senamhi"
DEFAULT_CROSSWALK = ROOT / "data/interim/institutional_crosswalk/institutional_crosswalk.csv"
DEFAULT_SICOES_PROFILES = ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"
DEFAULT_SICOES_PROFILES_MANIFEST = ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.manifest.json"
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
        "primary": "COES SICOES generation-meter export and reconciled COES active-generation series",
        "alternatives": "Operator generation logs and independently reconciled official generation records",
        "reason": "The November SICOES artifact contains 96 source slots and an MWh-labelled daily total, but their quantity/statistic and metering boundary are not independently verified. Require point-to-unit-to-plant identity, timestamp semantics and available_at before target use.",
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
    """Normalize COES central labels without collapsing CH, MCH and PCH identities."""
    value = fold(value)
    value = re.sub(r"^m c h\s+", "mch ", value)
    value = re.sub(r"^mch\s+", "mch ", value)
    value = re.sub(r"^p c h\s+", "pch ", value)
    value = re.sub(r"^pch\s+", "pch ", value)
    value = re.sub(r"^c h\s+", "", value)
    value = re.sub(r"^ch\s+", "", value)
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
    """Extract only populated, typed ficha fields; section headings are not data."""
    reservoir_hits: list[dict[str, Any]] = []
    run_of_river_hits: list[dict[str, Any]] = []
    hydraulic_hits: list[dict[str, Any]] = []
    basin_values: list[str] = []
    river_values: list[str] = []
    reservoir_names: list[str] = []
    reservoir_max_volumes: list[str] = []
    reservoir_min_volumes: list[str] = []
    basin_labels = {
        "cuenca", "nombre de cuenca", "subcuenca", "nombre de subcuenca",
        "unidad hidrografica", "nombre de unidad hidrografica",
    }
    river_labels = {
        "rio", "nombre de rio", "nombre del rio", "quebrada",
        "nombre de quebrada", "afluente", "curso de agua",
    }
    for row in rows:
        property_label = fold(row.get("property_label_raw", ""))
        node_label = fold(row.get("node_label_raw", ""))
        field_label = " ".join(value for value in (property_label, node_label) if value)
        value = clean(row.get("value_clean") or row.get("value_raw"))
        item_type = fold(row.get("item_type_raw") or row.get("property_type_raw"))
        unit = clean(row.get("unit_raw"))
        is_url_or_file = value.casefold().startswith(("http://", "https://", "www.")) or item_type in {"archivo", "file"}
        usable_value = bool(value) and not is_url_or_file and value.casefold() not in {"archivo", "s/d", "no aplica"}
        evidence = {
            "property_label": row.get("property_label_raw", ""),
            "value": value,
            "unit": unit,
            "section_path": row.get("section_path", ""),
            "source_file": row.get("source_file", ""),
            "item_type": row.get("item_type_raw") or row.get("property_type_raw", ""),
        }

        has_reservoir_term = any(contains_exact_phrase(field_label, fold(term)) for term in RESERVOIR_TERMS)
        if has_reservoir_term and usable_value:
            reservoir_hits.append(evidence)
            if node_label == "nombre" or property_label.endswith(" nombre"):
                if not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", value):
                    reservoir_names.append(value)
            if "volumen maximo" in property_label or "volumen maximo" in node_label:
                reservoir_max_volumes.append(value)
            if "volumen minimo" in property_label or "volumen minimo" in node_label:
                reservoir_min_volumes.append(value)

        has_run_of_river_term = any(
            contains_exact_phrase(field_label, fold(term)) for term in RUN_OF_RIVER_TERMS
        )
        is_configuration_field = any(
            contains_exact_phrase(field_label, term)
            for term in ("tipo de central", "tipo de aprovechamiento", "configuracion hidraulica")
        )
        if usable_value and (
            has_run_of_river_term
            or (is_configuration_field and any(contains_exact_phrase(value, fold(term)) for term in RUN_OF_RIVER_TERMS))
        ):
            run_of_river_hits.append(evidence)

        if usable_value and any(
            contains_exact_phrase(field_label, fold(term)) for term in HYDRAULIC_TERMS
        ):
            hydraulic_hits.append(evidence)

        # Basin/river names must be explicit character fields. A PDF link under
        # "Esquema hidráulico de la cuenca" is not a basin name.
        if usable_value and property_label in basin_labels | river_labels:
            if item_type and item_type not in {"caracter", "string", "texto", "varchar"}:
                continue
            if property_label in basin_labels:
                basin_values.append(value)
            elif property_label in river_labels:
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
        "reservoir_name_candidates": sorted(set(reservoir_names), key=str.casefold),
        "reservoir_max_volume_candidates_hm3": sorted(set(reservoir_max_volumes), key=str.casefold),
        "reservoir_min_volume_candidates_hm3": sorted(set(reservoir_min_volumes), key=str.casefold),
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



def to_int(value: Any) -> int | None:
    text = clean(value)
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError, OverflowError):
        return None


def load_sicoes_generation_profiles(
    path: Path,
    manifest_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Load verified-raw source-native 96-slot profiles as point-level evidence only.

    Numeric interval slots and daily totals are deliberately not exposed to downstream
    features. The manifest SHA-256 and declared record count must match before use.
    """
    notes: list[str] = []
    empty_summary = {
        "rows": 0,
        "measurement_points": 0,
        "central_labels": 0,
        "date_min": "",
        "date_max": "",
        "reported_daily_total_missing_rows": 0,
        "status": "NOT_AVAILABLE",
    }
    if not path.is_file():
        notes.append("COES SICOES daily generation source-profile CSV absent; target candidates remain HOLD.")
        return [], empty_summary, notes
    if not manifest_path.is_file():
        notes.append("COES SICOES source-profile manifest absent; profile candidates rejected pending integrity evidence.")
        empty_summary["status"] = "HOLD_MANIFEST_ABSENT"
        return [], empty_summary, notes
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        notes.append(f"COES SICOES source-profile manifest unreadable: {exc}")
        empty_summary["status"] = "HOLD_MANIFEST_INVALID"
        return [], empty_summary, notes

    expected_hash = clean(manifest.get("output_sha256")).lower()
    actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if not expected_hash or actual_hash != expected_hash:
        notes.append("COES SICOES source-profile SHA-256 mismatch; profile candidates rejected.")
        empty_summary["status"] = "HOLD_SHA256_MISMATCH"
        return [], empty_summary, notes
    if manifest.get("dataset_id") != "COES_SICOES_HYDRO_DAILY_SOURCE_PROFILES":
        notes.append("COES SICOES source-profile dataset_id is not the expected source contract.")
        empty_summary["status"] = "HOLD_WRONG_DATASET_ID"
        return [], empty_summary, notes
    if manifest.get("target_semantics") != "UNVERIFIED_SOURCE_NATIVE_VALUES":
        notes.append("COES SICOES source-profile semantics differ from the expected unverified contract; review manifest.")
        empty_summary["status"] = "HOLD_UNEXPECTED_SEMANTICS"
        return [], empty_summary, notes
    if manifest.get("training_authorized") is not False:
        notes.append("COES SICOES source-profile manifest does not explicitly prohibit training; profile candidates rejected.")
        empty_summary["status"] = "HOLD_TRAINING_GATE_MISSING"
        return [], empty_summary, notes

    rows = read_csv(path)
    required = {
        "measurement_date", "measurement_point", "company", "central", "unit",
        "reported_total_energy_active_mwh", "interval_count", "valid_interval_count",
        "profile_complete", "missing_interval_count", "missing_value_count",
    } | {f"source_slot_{index:02d}" for index in range(1, 97)}
    if rows and not required.issubset(rows[0]):
        missing = sorted(required - set(rows[0]))
        notes.append(f"COES SICOES source-profile CSV missing fields: {', '.join(missing)}.")
        empty_summary["status"] = "HOLD_SCHEMA_MISMATCH"
        return [], empty_summary, notes
    if len(rows) != to_int(manifest.get("rows")):
        notes.append(
            f"COES SICOES source-profile row count mismatch: CSV={len(rows)}, manifest={manifest.get('rows')}."
        )
        empty_summary["status"] = "HOLD_ROW_COUNT_MISMATCH"
        return [], empty_summary, notes
    # The profile export is expected to retain 96 intervals. No slot values are parsed.
    invalid_intervals = sum(
        to_int(row.get("interval_count")) != 96 or to_int(row.get("valid_interval_count")) != 96
        for row in rows
    )
    if invalid_intervals:
        notes.append(
            f"{invalid_intervals} SICOES profile rows do not report 96/96 populated interval slots."
        )

    grouped: dict[tuple[str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        key = (
            clean(row.get("measurement_point")),
            clean(row.get("company")),
            clean(row.get("central")),
            clean(row.get("unit")),
        )
        if all(key):
            grouped[key].append(row)
        else:
            notes.append("SICOES profile row with blank point/company/central/unit was excluded from point grouping.")

    profiles: list[dict[str, Any]] = []
    for (point, company, central, unit), records in sorted(grouped.items()):
        dates = sorted(clean(row.get("measurement_date")) for row in records if clean(row.get("measurement_date")))
        unique_dates = sorted(set(dates))
        date_duplicates = len(dates) - len(unique_dates)
        records_by_date: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in records:
            if clean(row.get("measurement_date")):
                records_by_date[clean(row.get("measurement_date"))].append(row)
        complete_days = sum(
            all(clean(row.get("profile_complete")).casefold() in {"true", "1", "yes"} for row in day_rows)
            for day_rows in records_by_date.values()
        )
        missing_total_days = sum(
            all(not clean(row.get("reported_total_energy_active_mwh")) for row in day_rows)
            for day_rows in records_by_date.values()
        )
        interval_counts = [to_int(row.get("interval_count")) for row in records]
        valid_counts = [to_int(row.get("valid_interval_count")) for row in records]
        profiles.append({
            "measurement_point": point,
            "company": company,
            "central": central,
            "unit": unit,
            "profile_days": len(unique_dates),
            "profile_rows": len(records),
            "unique_profile_dates": len(unique_dates),
            "duplicate_profile_dates": date_duplicates,
            "profile_complete_days": complete_days,
            "reported_daily_total_missing_days": missing_total_days,
            "interval_count_min": min((value for value in interval_counts if value is not None), default=None),
            "interval_count_max": max((value for value in interval_counts if value is not None), default=None),
            "valid_interval_count_min": min((value for value in valid_counts if value is not None), default=None),
            "valid_interval_count_max": max((value for value in valid_counts if value is not None), default=None),
            "observation_start": unique_dates[0] if unique_dates else "",
            "observation_end": unique_dates[-1] if unique_dates else "",
            "source_files": " | ".join(sorted({clean(row.get("source_files")) for row in records if clean(row.get("source_files"))})),
            "source_sha256s": " | ".join(sorted({clean(row.get("source_sha256s")) for row in records if clean(row.get("source_sha256s"))})),
        })
    summary = {
        "rows": len(rows),
        "measurement_points": len({profile["measurement_point"] for profile in profiles}),
        "profile_groups": len(profiles),
        "central_labels": len({profile["central"] for profile in profiles}),
        "date_min": clean(manifest.get("date_min")),
        "date_max": clean(manifest.get("date_max")),
        "reported_daily_total_missing_rows": to_int(manifest.get("reported_daily_total_missing_rows")) or 0,
        "profile_complete_rows": sum(clean(row.get("profile_complete")).casefold() in {"true", "1", "yes"} for row in rows),
        "rows_with_96_of_96_populated_slots": sum(
            to_int(row.get("interval_count")) == 96 and to_int(row.get("valid_interval_count")) == 96
            for row in rows
        ),
        "sha256": actual_hash,
        "manifest_path": str(manifest_path),
        "status": "SOURCE_NATIVE_PROFILE_INVENTORY_VERIFIED_NOT_SEMANTICALLY_VALIDATED",
        "target_semantics": clean(manifest.get("target_semantics")),
        "reported_total_semantics": clean(manifest.get("reported_total_semantics")),
        "plant_identity_status": clean(manifest.get("plant_identity_status")),
        "training_authorized": False,
    }
    return profiles, summary, notes


def find_sicoes_generation_candidates(
    plant: dict[str, Any],
    profiles: list[dict[str, Any]],
    direct: dict[tuple[str, str], list[dict[str, str]]],
    unit_to_plant: dict[str, list[dict[str, str]]],
    unique_catalogue_name_keys: set[str],
) -> list[dict[str, Any]]:
    """Match the portal's explicit central label exactly; keep point identity on HOLD."""
    target_key = name_key(plant.get("name"))
    if target_key not in unique_catalogue_name_keys:
        return []
    candidates = []
    for profile in profiles:
        source_key = name_key(profile.get("central"))
        if not target_key or source_key != target_key:
            continue
        point_id = clean(profile.get("measurement_point"))
        validated = plant_crosswalk_rows(
            plant, direct, unit_to_plant, "COES", [point_id, f"COES:{point_id}" if point_id else ""]
        )
        company_source = clean(profile.get("company"))
        company_expected = clean(plant.get("company"))
        company_status = (
            "EXACT_COMPANY_MATCH" if company_expected and fold(company_expected) == fold(company_source)
            else "COMPANY_MISMATCH" if company_expected and company_source
            else "COMPANY_NOT_COMPARABLE"
        )
        candidates.append({
            "central_id": str(plant["id_elemento"]),
            "central_name": clean(plant.get("name")),
            "source_system": "COES_SICOES_GENERATION",
            "source_entity_id": point_id,
            "source_entity_name": clean(profile.get("unit")),
            "generating_unit_label": clean(profile.get("unit")),
            "central_label_source": clean(profile.get("central")),
            "company_source": company_source,
            "company_match_status": company_status,
            "variable_candidate": "target_generation_profile_candidate_unverified",
            "profile_days": profile["profile_days"],
            "profile_rows": profile["profile_rows"],
            "profile_complete_days": profile["profile_complete_days"],
            "profile_duplicate_dates": profile["duplicate_profile_dates"],
            "profile_missing_daily_total_days": profile["reported_daily_total_missing_days"],
            "interval_count_min": profile["interval_count_min"],
            "interval_count_max": profile["interval_count_max"],
            "valid_interval_count_min": profile["valid_interval_count_min"],
            "valid_interval_count_max": profile["valid_interval_count_max"],
            "observation_start": profile["observation_start"],
            "observation_end": profile["observation_end"],
            "candidate_reason": "EXACT_NORMALIZED_SICOES_CENTRAL_LABEL",
            "candidate_status": (
                "HOLD_COMPANY_IDENTITY_CONFLICT" if company_status == "COMPANY_MISMATCH"
                else "VALIDATED_CROSSWALK" if validated
                else "CANDIDATE_NOT_LINKED"
            ),
            "crosswalk_id": " | ".join(dict.fromkeys(
                clean(edge.get("crosswalk_id")) for edge in validated if clean(edge.get("crosswalk_id"))
            )) if validated else "",
            "target_semantics_status": "UNVERIFIED_SOURCE_NATIVE_VALUES",
            "reported_total_semantics_status": "PORTAL_LABEL_MWH_NOT_INDEPENDENTLY_VERIFIED",
            "source_files": profile["source_files"],
            "source_sha256s": profile["source_sha256s"],
            "evidence_note": (
                "COES SICOES source-native profile candidate. 96 quarter-hour slots and a portal MWh label "
                "are not sufficient to establish quantity semantics, metering boundary, plant identity or available_at. "
                "Do not use source slots or reported totals as target values."
            ),
        })
    return candidates


def basin_name_key(value: Any) -> str:
    value = fold(value)
    for prefix in ("unidad hidrografica", "unidad hidrogeografica", "subcuenca", "cuenca", "intercuenca"):
        if value.startswith(prefix + " "):
            value = value[len(prefix):].strip()
            break
    return value


def load_ana_basin_catalog(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    if not path.is_file():
        return [], [f"ANA Pfafstetter basin catalogue not found: {path}."]
    rows = read_csv(path)
    if not rows:
        return [], [f"ANA Pfafstetter basin catalogue is empty: {path}."]
    # Layer 7 is the Pfafstetter hierarchy; layer 8 duplicates its 231 codes.
    selected = [row for row in rows if clean(row.get("source_layer_id")) == "7"]
    if not selected:
        selected = rows
    unique: dict[str, dict[str, str]] = {}
    for row in selected:
        code = clean(row.get("source_hydrographic_unit_code"))
        if code:
            unique.setdefault(code, row)
    return list(unique.values()), []


def find_ana_basin_aoi_candidates(
    plant: dict[str, Any],
    basin_names: list[str],
    ana_basins: list[dict[str, str]],
) -> list[dict[str, Any]]:
    target_names = {basin_name_key(name) for name in basin_names if basin_name_key(name)}
    if not target_names:
        return []
    matches = [
        row for row in ana_basins
        if basin_name_key(row.get("source_hydrographic_unit_name")) in target_names
    ]
    counts = Counter(basin_name_key(row.get("source_hydrographic_unit_name")) for row in matches)
    output = []
    for row in matches:
        name_key_value = basin_name_key(row.get("source_hydrographic_unit_name"))
        output.append({
            "central_id": str(plant["id_elemento"]),
            "central_name": clean(plant.get("name")),
            "source_system": "ANA_PFAFSTETTER_IDEP",
            "source_entity_id": clean(row.get("source_hydrographic_unit_code")),
            "source_entity_name": clean(row.get("source_hydrographic_unit_name")),
            "variable_candidate": "hydrographic_basin_aoi_candidate",
            "source_feature_id": clean(row.get("source_feature_id")),
            "source_layer_id": clean(row.get("source_layer_id")),
            "aoi_id": clean(row.get("aoi_id")),
            "pfafstetter_order": clean(row.get("order")),
            "area_km2": clean(row.get("area_km2")),
            "basin_name_match": name_key_value,
            "candidate_reason": "EXACT_NORMALIZED_CENTRAL_FICHA_BASIN_NAME",
            "candidate_status": (
                "AMBIGUOUS_BASIN_NAME_REQUIRES_PFAFSTETTER_CODE"
                if counts[name_key_value] > 1 else "CANDIDATE_NOT_LINKED"
            ),
            "crosswalk_id": "",
            "evidence_note": (
                "Official ANA Pfafstetter AOI name candidate only. Exact basin-name equality does not prove "
                "the central intake, reservoir or contributing catchment lies inside this polygon; validate "
                "the Pfafstetter code and hydrological connectivity."
            ),
        })
    return output


def station_display_name(row: dict[str, str]) -> str:
    explicit = clean(row.get("station_name_candidate"))
    if explicit:
        return explicit
    props = parse_json(row.get("source_properties_json"))
    for key in ("estacion", "v_nom_esta", "nom_estacion", "nombre_estacion", "name", "station"):
        value = clean(props.get(key))
        if value:
            return value
    return ""


def station_service_metadata(row: dict[str, str]) -> dict[str, str]:
    props = parse_json(row.get("source_properties_json"))
    return {
        "source_service_status": " | ".join(
            f"{key}={clean(props[key])}" for key in ("condicion", "estado", "v_cod_cond")
            if clean(props.get(key))
        ),
        "source_department": clean(props.get("departamento") or props.get("nom_departamento")),
        "source_province": clean(props.get("provincia") or props.get("nom_provincia")),
        "source_district": clean(props.get("distrito") or props.get("nom_distrito")),
        "source_station_category": clean(props.get("categoria") or props.get("v_clas_esta")),
        "source_station_type": clean(props.get("tipo")),
    }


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
            "variable", "parametro", "elemento", "categoria", "category", "clasificacion",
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
    if any(term in value for term in ("nivel de embalse", "embalse", "reservoir level", "reservoir gauge")):
        return "reservoir_level_station_type_candidate"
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
            station_name = station_display_name(row)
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
                **station_service_metadata(row),
                "evidence_note": "Catalogue match is a discovery hint; training eligibility requires verified series, available_at, rights and basin crosswalk.",
            })
    return output


class ProgressReporter:
    """Emit human-readable progress and durable JSONL events for long-running builds."""

    def __init__(self, log_path: Path | None = None) -> None:
        self.started = time.monotonic()
        self.log_path = log_path
        self._stream = None
        if log_path is not None:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._stream = log_path.open("a", encoding="utf-8", buffering=1)
        self._last_phase = ""

    def emit(
        self,
        event: str,
        *,
        phase: str,
        message: str,
        current: int | None = None,
        total: int | None = None,
    ) -> None:
        elapsed = time.monotonic() - self.started
        percent = round(current / total * 100, 1) if current is not None and total else None
        eta = None
        if current and total and current < total:
            eta = round(elapsed / current * (total - current), 1)
        record = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "event": event,
            "phase": phase,
            "message": message,
            "current": current,
            "total": total,
            "percent": percent,
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": eta,
        }
        print(
            f"[{record['timestamp_utc']}] {phase}: {message}"
            + (f" [{current}/{total} | {percent:.1f}%"
               + (f" | ETA {eta:.0f}s" if eta is not None else "") + "]"
               if current is not None and total else "")
            + f" | elapsed {elapsed:.1f}s",
            file=sys.stderr,
            flush=True,
        )
        if self._stream is not None:
            self._stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._stream.flush()

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()


def build_plan(
    *,
    catalog_path: Path = DEFAULT_CATALOG,
    technical_path: Path = DEFAULT_TECHNICAL,
    hydro_dir: Path = DEFAULT_HYDRO,
    ana_dir: Path = DEFAULT_ANA,
    senamhi_dir: Path = DEFAULT_SENAMHI,
    crosswalk_path: Path = DEFAULT_CROSSWALK,
    sicoes_profiles_path: Path = DEFAULT_SICOES_PROFILES,
    sicoes_profiles_manifest_path: Path = DEFAULT_SICOES_PROFILES_MANIFEST,
    ana_basin_catalog_path: Path = DEFAULT_ANA_BASIN_CATALOG,
    output_dir: Path = DEFAULT_OUTPUT,
    progress: Callable[..., None] | None = None,
) -> dict[str, Any]:
    def report(event: str, phase: str, message: str, current: int | None = None, total: int | None = None) -> None:
        if progress is not None:
            progress(event, phase=phase, message=message, current=current, total=total)

    report("phase_start", "catalogue", f"Reading {catalog_path}")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    elements = catalog.get("elements")
    if not isinstance(elements, list) or not elements:
        raise ValueError("COES technical-sheet seed catalogue has no elements.")
    if len({str(row.get("id_elemento")) for row in elements}) != len(elements):
        raise ValueError("COES central catalogue contains repeated id_elemento values.")

    report("phase_complete", "catalogue", f"Loaded {len(elements)} catalogue entities", len(elements), len(elements))

    report("phase_start", "input_loading", "Loading technical sheets, COES, ANA, SENAMHI and crosswalk inputs")
    technical = read_csv(technical_path)
    tech_by_central: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in technical:
        central_id = clean(row.get("element_id") or row.get("central_id"))
        if central_id:
            tech_by_central[central_id].append(row)

    caudal, volumen, hydro_notes = load_coes_daily(hydro_dir)
    sicoes_profiles, sicoes_summary, sicoes_notes = load_sicoes_generation_profiles(
        sicoes_profiles_path, sicoes_profiles_manifest_path
    )
    ana, senamhi, station_notes = load_station_inventories(ana_dir, senamhi_dir)
    ana_basins, ana_basin_notes = load_ana_basin_catalog(ana_basin_catalog_path)
    crosswalk_rows, crosswalk_notes = read_crosswalk(crosswalk_path)
    valid_edges = valid_crosswalk_rows(crosswalk_rows)
    direct, basin_to_plant, unit_to_plant = link_index(valid_edges)
    report(
        "phase_complete", "input_loading",
        f"Inputs loaded: technical={len(technical)}, COES caudal={len(caudal)}, COES volume={len(volumen)}, "
        f"SICOES profiles={len(sicoes_profiles)}, ANA stations={len(ana)}, SENAMHI stations={len(senamhi)}, "
        f"crosswalk rows={len(crosswalk_rows)}, validated edges={len(valid_edges)}",
    )

    matrix, requirements, source_candidates, signals = [], [], [], []
    report("phase_start", "central_analysis", f"Analyzing {len(elements)} central candidates", 0, len(elements))
    catalogue_name_counts = Counter(name_key(plant.get("name")) for plant in elements)
    unique_catalogue_name_keys = {
        key for key, count in catalogue_name_counts.items() if key and count == 1
    }
    progress_step = max(1, len(elements) // 100)
    for plant_index, plant in enumerate(elements, start=1):
        central_id = str(plant["id_elemento"])
        central_name = str(plant["name"])
        plant_tech = tech_by_central.get(central_id, [])
        profile = technical_signals(plant_tech)
        basins = profile["basin_candidates"]
        rivers = profile["river_candidates"]
        coes = find_coes_candidates(plant, basins, caudal, volumen, direct, unit_to_plant)
        sicoes_generation = find_sicoes_generation_candidates(
            plant, sicoes_profiles, direct, unit_to_plant, unique_catalogue_name_keys
        )
        stations = find_station_candidates(plant, basins, rivers, ana, senamhi, direct, basin_to_plant)
        basin_aois = find_ana_basin_aoi_candidates(plant, basins, ana_basins)
        candidates = coes + sicoes_generation + stations + basin_aois
        source_candidates.extend(candidates)

        caudal_candidates = [row for row in coes if row["variable_candidate"] == "caudal"]
        volume_candidates = [row for row in coes if row["variable_candidate"] == "volumen"]
        ana_candidates = [row for row in stations if row["source_system"] == "ANA"]
        senamhi_candidates = [row for row in stations if row["source_system"] == "SENAMHI"]
        ana_hydrometric_total = sum(row["variable_candidate"] in {
            "streamflow_station_type_candidate", "river_level_station_type_candidate",
            "hydrometric_station_type_unresolved",
        } for row in ana_candidates)
        senamhi_hydrometric_total = sum(row["variable_candidate"] in {
            "streamflow_station_type_candidate", "river_level_station_type_candidate",
            "hydrometric_station_type_unresolved",
        } for row in senamhi_candidates)
        sicoes_point_candidates = len(sicoes_generation)
        sicoes_profile_days = sum(int(row["profile_days"]) for row in sicoes_generation)
        sicoes_profile_complete_days = sum(int(row["profile_complete_days"]) for row in sicoes_generation)
        sicoes_missing_total_days = sum(int(row["profile_missing_daily_total_days"]) for row in sicoes_generation)
        sicoes_dates = sorted(
            date for row in sicoes_generation
            for date in (clean(row["observation_start"]), clean(row["observation_end"])) if date
        )
        sicoes_company_statuses = sorted({row["company_match_status"] for row in sicoes_generation})
        hydrometric_unresolved = [row for row in stations if row["variable_candidate"] == "hydrometric_station_type_unresolved"]
        streamflow_station_candidates = [row for row in stations if row["variable_candidate"] == "streamflow_station_type_candidate"]
        river_level_station_candidates = [row for row in stations if row["variable_candidate"] == "river_level_station_type_candidate"]
        reservoir_level_station_candidates = [row for row in stations if row["variable_candidate"] == "reservoir_level_station_type_candidate"]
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
            "reservoir_evidence_count": profile["reservoir_evidence_count"],
            "reservoir_name_candidates": " | ".join(profile["reservoir_name_candidates"]),
            "reservoir_max_volume_candidates_hm3": " | ".join(profile["reservoir_max_volume_candidates_hm3"]),
            "reservoir_min_volume_candidates_hm3": " | ".join(profile["reservoir_min_volume_candidates_hm3"]),
            "coes_caudal_point_candidates": len(caudal_candidates),
            "coes_volumen_point_candidates": len(volume_candidates),
            "sicoes_generation_point_candidates": sicoes_point_candidates,
            "sicoes_generation_profile_days": sicoes_profile_days,
            "sicoes_generation_profile_complete_days": sicoes_profile_complete_days,
            "sicoes_generation_missing_daily_total_days": sicoes_missing_total_days,
            "sicoes_generation_observation_start": min(sicoes_dates) if sicoes_dates else "",
            "sicoes_generation_observation_end": max(sicoes_dates) if sicoes_dates else "",
            "sicoes_generation_company_identity_status": " | ".join(sicoes_company_statuses) if sicoes_company_statuses else "NO_EXACT_CENTRAL_LABEL_CANDIDATE",
            "ana_station_candidates": len(ana_candidates),
            "senamhi_station_candidates": len(senamhi_candidates),
            "ana_hydrometric_or_level_station_type_candidates": ana_hydrometric_total,
            "senamhi_hydrometric_or_level_station_type_candidates": senamhi_hydrometric_total,
            "ana_pfafstetter_basin_aoi_candidates": len(basin_aois),
            "hydrometric_station_type_unresolved_candidates": len(hydrometric_unresolved),
            "streamflow_station_type_candidates": len(streamflow_station_candidates),
            "river_level_station_type_candidates": len(river_level_station_candidates),
            "reservoir_level_station_type_candidates": len(reservoir_level_station_candidates),
            "meteorological_station_type_candidates": len(meteorological_candidates),
            "pluviometric_station_type_candidates": len(pluviometric_candidates),
            "validated_crosswalk_links_in_candidates": approved_any,
            "approved_station_or_meter_link_present": bool(approved_any),
            "reservoir_volume_required": reservoir_required,
            "reservoir_requirement_unresolved": reservoir_unknown,
            "target_generation_status": (
                "SICOES_TARGET_CANDIDATE_AVAILABLE_SEMANTICS_IDENTITY_AVAILABLE_AT_HOLD"
                if sicoes_generation else "HOLD_COHORT_AND_GENERATION_IDENTITY_CROSSWALK"
            ),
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
            (
                "target_daily_generation_mwh", "REQUIRED", "COES SICOES generation-meter export",
                "SOURCE_NATIVE_PROFILE_CANDIDATE_PRESENT_SEMANTICS_AND_IDENTITY_HOLD"
                if sicoes_generation else "HOLD_COHORT_AND_GENERATION_IDENTITY_CROSSWALK",
            ),
            ("streamflow_daily", "REQUIRED", "ANA + COES SICOES", "CANDIDATE_FOUND" if caudal_candidates or streamflow_station_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
            ("reservoir_volume_daily", "CONDITIONAL" if reservoir_required else "UNRESOLVED" if reservoir_unknown else "NOT_INDICATED_BY_CURRENT_TECHNICAL_FICHA", "COES SICOES + ANA/OPERATOR", "CANDIDATE_FOUND" if volume_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
            ("reservoir_level_daily", "CONDITIONAL" if reservoir_required else "UNRESOLVED" if reservoir_unknown else "NOT_INDICATED_BY_CURRENT_TECHNICAL_FICHA", "ANA/SNIRH + OPERATOR", "RESERVOIR_LEVEL_STATION_TYPE_CANDIDATE_SERIES_NOT_ACQUIRED" if reservoir_level_station_candidates else "HOLD_NO_CENTRAL_SPECIFIC_CANDIDATE"),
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
                    len(sicoes_generation) if variable == "target_daily_generation_mwh" else
                    len(caudal_candidates) + len(streamflow_station_candidates) if variable == "streamflow_daily" else
                    len(volume_candidates) if variable == "reservoir_volume_daily" else
                    len(reservoir_level_station_candidates) if variable == "reservoir_level_daily" else
                    len(pluviometric_candidates) if variable == "precipitation_daily" else
                    len(meteorological_candidates) if variable == "temperature_daily" else 0
                ),
                "acquisition_or_validation_action": (
                    (
                        "Validate every Ptomedicodi against its generating unit and canonical plant using an approved COES crosswalk; "
                        "verify quantity/unit, 96-slot statistic and timestamp boundary, timezone, daily-total semantics, meter boundary "
                        "and available_at. The portal label MWh and 96 source slots are not metrological validation; do not use values yet."
                    )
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

        if plant_index == 1 or plant_index % progress_step == 0 or plant_index == len(elements):
            report(
                "progress", "central_analysis",
                f"Processed central {central_name}",
                plant_index, len(elements),
            )

        for signal in profile["technical_signal_evidence"]:
            signals.append({
                "central_id": central_id,
                "central_name": central_name,
                **signal,
                "interpretation_status": "TECHNICAL_FICHA_SIGNAL_REQUIRES_ENGINEERING_REVIEW",
            })

    report(
        "phase_complete", "central_analysis",
        f"Central analysis complete: {len(matrix)} centrals, {len(source_candidates)} source candidates, "
        f"{len(requirements)} variable requirements, {len(signals)} technical signals",
        len(elements), len(elements),
    )
    report("phase_start", "unmatched_profiles", "Retaining unmatched or ambiguous SICOES identities")

    # Keep every unmatched/ambiguous source-profile identity visible instead of dropping it.
    matched_profile_keys = {
        name_key(plant.get("name")) for plant in elements
        if name_key(plant.get("name")) in unique_catalogue_name_keys
    }
    unmatched_sicoes_groups = [
        profile for profile in sicoes_profiles
        if name_key(profile.get("central")) not in matched_profile_keys
    ]
    for profile in unmatched_sicoes_groups:
        source_candidates.append({
            "central_id": "",
            "central_name": "",
            "source_system": "COES_SICOES_GENERATION",
            "source_entity_id": clean(profile.get("measurement_point")),
            "source_entity_name": clean(profile.get("unit")),
            "generating_unit_label": clean(profile.get("unit")),
            "central_label_source": clean(profile.get("central")),
            "company_source": clean(profile.get("company")),
            "company_match_status": "NOT_EVALUATED_NO_UNIQUE_CATALOGUE_CENTRAL",
            "variable_candidate": "target_generation_profile_candidate_unverified",
            "profile_days": profile["profile_days"],
            "profile_rows": profile["profile_rows"],
            "profile_complete_days": profile["profile_complete_days"],
            "profile_duplicate_dates": profile["duplicate_profile_dates"],
            "profile_missing_daily_total_days": profile["reported_daily_total_missing_days"],
            "interval_count_min": profile["interval_count_min"],
            "interval_count_max": profile["interval_count_max"],
            "valid_interval_count_min": profile["valid_interval_count_min"],
            "valid_interval_count_max": profile["valid_interval_count_max"],
            "observation_start": profile["observation_start"],
            "observation_end": profile["observation_end"],
            "candidate_reason": "SICOES_CENTRAL_LABEL_NOT_UNIQUELY_RESOLVED_IN_SEED_CATALOGUE",
            "candidate_status": "UNMATCHED_OR_AMBIGUOUS_CENTRAL_LABEL",
            "crosswalk_id": "",
            "target_semantics_status": "UNVERIFIED_SOURCE_NATIVE_VALUES",
            "reported_total_semantics_status": "PORTAL_LABEL_MWH_NOT_INDEPENDENTLY_VERIFIED",
            "source_files": profile["source_files"],
            "source_sha256s": profile["source_sha256s"],
            "evidence_note": (
                "Retained as an unmatched source-native point. Do not attach to a seed central by fuzzy name, "
                "company, or manual assumption; reconcile an exact official identifier and engineering crosswalk."
            ),
        })

    report(
        "phase_complete", "unmatched_profiles",
        f"Retained {len(unmatched_sicoes_groups)} unmatched/ambiguous SICOES profile groups",
    )
    report("phase_start", "writing_outputs", f"Writing four CSV artefacts and summary into {output_dir}")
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
        "sicoes_generation_profile_rows": sicoes_summary["rows"],
        "sicoes_generation_measurement_points": sicoes_summary["measurement_points"],
        "sicoes_generation_profile_groups": sicoes_summary.get("profile_groups", 0),
        "sicoes_generation_central_labels": sicoes_summary["central_labels"],
        "sicoes_generation_profile_complete_rows": sicoes_summary.get("profile_complete_rows", 0),
        "sicoes_generation_rows_with_96_of_96_populated_slots": sicoes_summary.get("rows_with_96_of_96_populated_slots", 0),
        "sicoes_seed_centrals_with_profile_candidates": sum(
            row["sicoes_generation_point_candidates"] > 0 for row in matrix
        ),
        "sicoes_seed_centrals_without_profile_candidates": sum(
            row["sicoes_generation_point_candidates"] == 0 for row in matrix
        ),
        "sicoes_generation_company_conflict_candidates": sum(
            row.get("company_match_status") == "COMPANY_MISMATCH"
            for row in source_candidates if row.get("source_system") == "COES_SICOES_GENERATION"
        ),
        "sicoes_generation_groups_matched_to_unique_seed_central": len(sicoes_profiles) - len(unmatched_sicoes_groups),
        "sicoes_generation_groups_unmatched_or_ambiguous": len(unmatched_sicoes_groups),
        "sicoes_generation_unmatched_central_labels": sorted({
            clean(profile.get("central")) for profile in unmatched_sicoes_groups
        }),
        "sicoes_generation_date_min": sicoes_summary["date_min"],
        "sicoes_generation_date_max": sicoes_summary["date_max"],
        "sicoes_generation_reported_total_missing_rows": sicoes_summary["reported_daily_total_missing_rows"],
        "sicoes_generation_profile_status": sicoes_summary["status"],
        "sicoes_generation_profile_sha256": sicoes_summary.get("sha256", ""),
        "sicoes_generation_input_notes": sicoes_notes,
        "ana_station_inventory_rows": len(ana),
        "senamhi_station_inventory_rows": len(senamhi),
        "ana_pfafstetter_basin_aoi_rows": len(ana_basins),
        "ana_pfafstetter_basin_aoi_codes": len({
            clean(row.get("source_hydrographic_unit_code")) for row in ana_basins
        }),
        "centrals_with_ana_basin_aoi_candidates": sum(
            row["ana_pfafstetter_basin_aoi_candidates"] > 0 for row in matrix
        ),
        "institutional_crosswalk_rows": len(crosswalk_rows),
        "institutional_crosswalk_validated_rows": len(valid_edges),
        "central_count": len(matrix),
        "series_requirement_rows": len(requirements),
        "source_candidate_rows": len(source_candidates),
        "centrals_with_candidates": sum(
            row["coes_caudal_point_candidates"] + row["coes_volumen_point_candidates"]
            + row["sicoes_generation_point_candidates"]
            + row["ana_station_candidates"] + row["senamhi_station_candidates"]
            + row["ana_pfafstetter_basin_aoi_candidates"] > 0
            for row in matrix
        ),
        "centrals_with_validated_links": sum(row["approved_station_or_meter_link_present"] for row in matrix),
        "central_link_status_counts": dict(status_counts),
        "hydraulic_profile_counts": dict(profile_counts),
        "input_notes": hydro_notes + sicoes_notes + station_notes + ana_basin_notes + crosswalk_notes,
        "methodology": [
            "COES technical-sheet inventory is a candidate universe, not an approved modelling cohort.",
            "COES SICOES source-native 96-slot profiles are indexed only as target candidates; the slot quantity, unit, daily-total semantics and measurement boundary remain unverified.",
            "Candidate discovery uses exact normalized central-name or exact basin/river metadata evidence only; company alone never establishes a link.",
            "A crosswalk is promoted only when status=VALIDATED, crosswalk_id/version and documentary evidence exist, and the shared institutional validator accepts the row.",
            "ANA and SENAMHI remain separate providers. An ANA/SNIRH record interoperated from SENAMHI must retain provider-native station/record identity and provenance to prevent double counting.",
            "Station inventories are not station observations. WFS/ArcGIS catalogue rows cannot populate the daily feature panel.",
            "ANA Pfafstetter AOI candidates are matched only by exact basin-name labels; they are not approved basin-to-plant relationships or validated contributing catchments.",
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
    report(
        "phase_complete", "writing_outputs",
        "Output generation complete: " + ", ".join(
            f"{name}={details['rows']} rows/{details['bytes']} bytes"
            for name, details in files.items()
        ),
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--technical-items", type=Path, default=DEFAULT_TECHNICAL)
    parser.add_argument("--coes-hydrology-dir", type=Path, default=DEFAULT_HYDRO)
    parser.add_argument("--ana-dir", type=Path, default=DEFAULT_ANA)
    parser.add_argument("--senamhi-dir", type=Path, default=DEFAULT_SENAMHI)
    parser.add_argument("--crosswalk", type=Path, default=DEFAULT_CROSSWALK)
    parser.add_argument("--sicoes-profiles", type=Path, default=DEFAULT_SICOES_PROFILES)
    parser.add_argument("--sicoes-profiles-manifest", type=Path, default=DEFAULT_SICOES_PROFILES_MANIFEST)
    parser.add_argument("--ana-basin-catalog", type=Path, default=DEFAULT_ANA_BASIN_CATALOG)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--progress-log", type=Path, default=None,
        help="Append structured progress events as JSON Lines (default: <output-dir>/build_progress.jsonl).",
    )
    args = parser.parse_args(argv)
    progress_log = args.progress_log or (args.output_dir / "build_progress.jsonl")
    reporter = ProgressReporter(progress_log)
    reporter.emit("run_start", "startup", "Starting central-by-central acquisition plan build")
    try:
        result = build_plan(
            catalog_path=args.catalog,
            technical_path=args.technical_items,
            hydro_dir=args.coes_hydrology_dir,
            ana_dir=args.ana_dir,
            senamhi_dir=args.senamhi_dir,
            crosswalk_path=args.crosswalk,
            sicoes_profiles_path=args.sicoes_profiles,
            sicoes_profiles_manifest_path=args.sicoes_profiles_manifest,
            ana_basin_catalog_path=args.ana_basin_catalog,
            output_dir=args.output_dir,
            progress=reporter.emit,
        )
        reporter.emit("run_complete", "complete", f"Build finished with status={result['status']}")
    finally:
        reporter.close()
    print(json.dumps({
        "status": result["status"],
        "central_count": result["central_count"],
        "series_requirement_rows": result["series_requirement_rows"],
        "source_candidate_rows": result["source_candidate_rows"],
        "sicoes_generation_profile_rows": result["sicoes_generation_profile_rows"],
        "sicoes_generation_measurement_points": result["sicoes_generation_measurement_points"],
        "sicoes_generation_profile_status": result["sicoes_generation_profile_status"],
        "centrals_with_validated_links": result["centrals_with_validated_links"],
        "training_authorized": False,
        "summary_path": result["summary_path"],
        "files": result["files"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
