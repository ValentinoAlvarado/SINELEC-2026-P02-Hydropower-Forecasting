"""Profile and conservatively assess COES generating-unit technical-sheet fields.

This module audits the 21 unit fichas attached by the series/unit bridge. It
does not approve predictors, aggregate unit attributes to a plant, derive the
generation target, or authorize model training.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

MISSING_TOKENS = {
    "", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"
}
UNIT_WIDE_REQUIRED = {
    "entity_type", "entity_id", "central_id", "central_ids", "entity_name",
    "company", "ficha_id", "source_file", "source_sha256",
}
DICTIONARY_REQUIRED = {"feature_key", "entity_types"}
LONG_REQUIRED = {
    "entity_type", "entity_id", "property_id", "section_path",
    "property_label_raw", "value_clean", "unit_raw",
}
METADATA_REQUIRED = {
    "entity_type", "entity_id", "central_id", "central_ids", "entity_name",
    "company", "ficha_id", "source_file", "source_sha256",
}
BRIDGE_REQUIRED = {
    "source_series_id", "unit_static_bridge_status",
    "candidate_central_element_id", "candidate_unit_element_id",
    "candidate_unit_ficha_id",
}
UNIT_METADATA_COLUMNS = UNIT_WIDE_REQUIRED


def read_csv(path: Path, required: set[str] | None = None) -> tuple[list[dict[str, str]], list[str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Required CSV does not exist: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")
        columns = list(reader.fieldnames)
        missing = sorted((required or set()) - set(columns))
        if missing:
            raise ValueError(f"{path.name} missing required columns: {missing}")
        return list(reader), columns


def parse_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None and str(item).strip()]
    raw = str(value).strip()
    if not raw:
        return []
    try:
        decoded = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return [raw]
    if isinstance(decoded, list):
        return [str(item) for item in decoded if item is not None and str(item).strip()]
    if decoded is None:
        return []
    return [str(decoded)]


def is_missing(value: Any) -> bool:
    return value is None or str(value).strip().casefold() in MISSING_TOKENS


def normalise(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().casefold()


def slug(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower() or "unnamed"


def parse_integer(value: Any, field: str) -> int:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer in {field}: {value!r}") from exc
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError(f"Invalid integer in {field}: {value!r}")
    return int(number)


def numeric_candidate(value: Any) -> float | None:
    if is_missing(value):
        return None
    text = str(value).strip().replace(" ", "")
    if "," in text and "." in text:
        return None
    text = text.replace(",", ".")
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def explode_cell(value: Any) -> list[str]:
    """Expand JSON arrays emitted for repeated COES properties; keep scalars intact."""
    if is_missing(value):
        return []
    raw = str(value).strip()
    if raw.startswith("[") and raw.endswith("]"):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return [raw]
        if isinstance(decoded, list):
            return [str(item).strip() for item in decoded if not is_missing(item)]
    return [raw]


def feature_key_from_long(row: dict[str, str]) -> str:
    property_id = str(row.get("property_id") or "").strip()
    if property_id not in {"", "0"}:
        return f"property_{property_id}"
    section = str(row.get("section_path") or "").strip()
    label = str(row.get("property_label_raw") or "").strip()
    return "label_" + slug(section + "_" + label)


def coverage_band(coverage_pct: float) -> str:
    if coverage_pct >= 100.0:
        return "COMPLETE"
    if coverage_pct >= 90.0:
        return "HIGH"
    if coverage_pct >= 70.0:
        return "MODERATE"
    if coverage_pct >= 30.0:
        return "LOW"
    if coverage_pct > 0.0:
        return "SPARSE"
    return "NO_DATA"


def section_group(section_paths: list[str]) -> str:
    text = " ".join(section_paths).casefold()
    if "general" in text or "identificacion" in text:
        return "GENERAL"
    if any(term in text for term in ("hidraulic", "hidrolog", "turbina", "caudal")):
        return "HYDRAULIC"
    if any(term in text for term in ("electric", "generador", "alternador", "transformador")):
        return "ELECTRICAL"
    if any(term in text for term in ("mecan", "turbina", "rodete")):
        return "MECHANICAL"
    if any(term in text for term in ("operacion", "operativ", "mantenimiento")):
        return "OPERATIONAL"
    if any(term in text for term in ("unidad", "equipo", "maquina", "caracteristica")):
        return "UNIT_CONFIGURATION"
    return "OTHER"


def _unit_ids(rows: list[dict[str, str]], id_field: str, label: str) -> tuple[list[int], list[int]]:
    raw_ids = [str(row.get(id_field) or "").strip() for row in rows]
    ids = [parse_integer(value, f"{label}.{id_field}") for value in raw_ids if value]
    counts = Counter(ids)
    duplicates = sorted(value for value, count in counts.items() if count > 1)
    return ids, duplicates


def _load_and_audit(
    wide_rows: list[dict[str, str]],
    wide_columns: list[str],
    dictionary_rows: list[dict[str, str]],
    long_rows: list[dict[str, str]],
    metadata_rows: list[dict[str, str]],
    bridge_rows: list[dict[str, str]],
    expected_units: int | None,
) -> tuple[list[str], dict[str, Any]]:
    if not wide_rows:
        raise ValueError("Unit static wide CSV is empty.")
    if not dictionary_rows:
        raise ValueError("Static candidate dictionary is empty.")

    unit_rows = [
        row for row in wide_rows
        if str(row.get("entity_type", "")).strip().casefold() == "unit"
    ]
    non_unit_rows = len(wide_rows) - len(unit_rows)
    if non_unit_rows:
        raise ValueError(f"Unit static wide contains {non_unit_rows} non-unit rows.")

    ids, duplicate_ids = _unit_ids(unit_rows, "entity_id", "unit_static_wide")
    unit_id_set = set(ids)
    if len(unit_id_set) != len(ids):
        duplicate_ids = sorted(set(duplicate_ids) | {
            value for value, count in Counter(ids).items() if count > 1
        })

    dictionary_by_key: dict[str, dict[str, str]] = {}
    for row in dictionary_rows:
        key = str(row.get("feature_key") or "").strip()
        if not key:
            continue
        if key in dictionary_by_key:
            raise ValueError(f"Duplicate feature_key in static dictionary: {key}")
        if "unit" in {item.casefold() for item in parse_list(row.get("entity_types"))}:
            dictionary_by_key[key] = row

    variable_keys = [
        key for key in wide_columns
        if key not in UNIT_METADATA_COLUMNS and key in dictionary_by_key
    ]
    wide_feature_keys = {
        key for key in wide_columns if key not in UNIT_METADATA_COLUMNS
    }
    dictionary_feature_keys = set(dictionary_by_key)
    missing_dictionary = sorted(wide_feature_keys - dictionary_feature_keys)
    dictionary_not_wide = sorted(dictionary_feature_keys - wide_feature_keys)

    unit_long_rows = [
        row for row in long_rows
        if str(row.get("entity_type", "")).strip().casefold() == "unit"
    ]
    long_ids: set[int] = set()
    long_keys: set[str] = set()
    long_values: dict[tuple[str, int], list[str]] = defaultdict(list)
    for row in unit_long_rows:
        entity_id = parse_integer(row.get("entity_id"), "unit_long.entity_id")
        key = feature_key_from_long(row)
        long_ids.add(entity_id)
        long_keys.add(key)
        value = row.get("value_clean", "")
        if not is_missing(value):
            long_values[(key, entity_id)].append(str(value).strip())

    missing_long_keys = sorted(wide_feature_keys - long_keys)
    unexpected_long_keys = sorted(long_keys - wide_feature_keys)
    missing_long_units = sorted(unit_id_set - long_ids)
    unexpected_long_units = sorted(long_ids - unit_id_set)

    wide_by_id = {
        parse_integer(row["entity_id"], "unit_static_wide.entity_id"): row
        for row in unit_rows
    }
    long_wide_disagreements: dict[str, int] = {}
    for key in sorted(wide_feature_keys):
        disagreements = 0
        for unit_id, wide_row in wide_by_id.items():
            wide_values = sorted(normalise(value) for value in explode_cell(wide_row.get(key)))
            long_cell_values = sorted(
                normalise(value) for value in long_values.get((key, unit_id), [])
            )
            if wide_values != long_cell_values:
                disagreements += 1
        if disagreements:
            long_wide_disagreements[key] = disagreements

    unit_metadata = [
        row for row in metadata_rows
        if str(row.get("entity_type", "")).strip().casefold() == "unit"
    ]
    metadata_ids, metadata_duplicate_ids = _unit_ids(
        unit_metadata, "entity_id", "unit_ficha_metadata"
    )
    metadata_by_id = {
        parse_integer(row["entity_id"], "unit_ficha_metadata.entity_id"): row
        for row in unit_metadata
    }
    metadata_mismatches: dict[str, list[str]] = {}
    for unit_id, wide_row in wide_by_id.items():
        metadata_row = metadata_by_id.get(unit_id)
        failed: list[str] = []
        if metadata_row is None:
            failed.append("metadata_row_missing")
        else:
            if parse_integer(metadata_row.get("ficha_id"), "unit_metadata.ficha_id") != 32:
                failed.append("metadata_ficha_id_not_32")
            if str(metadata_row.get("source_file", "")) != str(wide_row.get("source_file", "")):
                failed.append("source_file_mismatch")
            if str(metadata_row.get("source_sha256", "")) != str(wide_row.get("source_sha256", "")):
                failed.append("source_sha256_mismatch")
            if normalise(metadata_row.get("entity_name")) != normalise(wide_row.get("entity_name")):
                failed.append("entity_name_mismatch")
            if normalise(metadata_row.get("company")) != normalise(wide_row.get("company")):
                failed.append("company_mismatch")
            wide_parents = {
                parse_integer(value, "unit_static_wide.central_ids")
                for value in parse_list(wide_row.get("central_ids"))
            }
            metadata_parents = {
                parse_integer(value, "unit_metadata.central_ids")
                for value in parse_list(metadata_row.get("central_ids"))
            }
            if wide_parents != metadata_parents:
                failed.append("central_ids_mismatch")
        if failed:
            metadata_mismatches[str(unit_id)] = failed

    bridge_attached = [
        row for row in bridge_rows
        if str(row.get("unit_static_bridge_status", "")) ==
        "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
    ]
    bridge_ids = [
        parse_integer(row.get("candidate_unit_element_id"), "unit_bridge.candidate_unit_element_id")
        for row in bridge_attached
    ]
    bridge_duplicate_ids = sorted(
        value for value, count in Counter(bridge_ids).items() if count > 1
    )
    bridge_wrong_ficha = [
        str(row.get("source_series_id", ""))
        for row in bridge_attached
        if parse_integer(row.get("candidate_unit_ficha_id"), "unit_bridge.candidate_unit_ficha_id") != 32
    ]
    bridge_parent_mismatches = []
    for row in bridge_attached:
        unit_id = parse_integer(
            row.get("candidate_unit_element_id"), "unit_bridge.candidate_unit_element_id"
        )
        central_id = parse_integer(
            row.get("candidate_central_element_id"), "unit_bridge.candidate_central_element_id"
        )
        wide_row = wide_by_id.get(unit_id)
        parent_ids = {
            parse_integer(value, "unit_static_wide.central_ids")
            for value in parse_list(wide_row.get("central_ids"))
        } if wide_row is not None else set()
        if central_id not in parent_ids:
            bridge_parent_mismatches.append(str(row.get("source_series_id", "")))
    bridge_source_series = [str(row.get("source_series_id", "")) for row in bridge_attached]
    duplicate_bridge_series = sorted(
        key for key, count in Counter(bridge_source_series).items() if count > 1
    )
    bridge_id_set = set(bridge_ids)
    bridge_only_ids = sorted(bridge_id_set - unit_id_set)
    wide_only_ids = sorted(unit_id_set - bridge_id_set)

    issues: list[str] = []
    if duplicate_ids:
        issues.append("duplicate_unit_ids")
    if metadata_duplicate_ids:
        issues.append("duplicate_unit_metadata_ids")
    if missing_dictionary or dictionary_not_wide:
        issues.append("dictionary_wide_key_mismatch")
    if missing_long_keys or unexpected_long_keys:
        issues.append("long_wide_feature_key_mismatch")
    if missing_long_units or unexpected_long_units:
        issues.append("long_wide_unit_population_mismatch")
    if long_wide_disagreements:
        issues.append("long_wide_value_disagreement")
    if metadata_mismatches:
        issues.append("unit_metadata_integrity_mismatch")
    if (
        bridge_duplicate_ids or bridge_wrong_ficha or bridge_only_ids or wide_only_ids
        or bridge_parent_mismatches or duplicate_bridge_series
    ):
        issues.append("series_unit_bridge_population_mismatch")
    if expected_units is not None and len(unit_rows) != expected_units:
        issues.append("unit_row_count_mismatch")

    population_status = (
        "MATCHES_EXPECTED"
        if expected_units is None or len(unit_rows) == expected_units
        else "ROW_COUNT_MISMATCH"
    )
    audit = {
        "unit_rows": len(unit_rows),
        "unique_unit_ids": len(unit_id_set),
        "expected_units": expected_units,
        "population_status": population_status,
        "duplicate_unit_ids": duplicate_ids,
        "unit_dictionary_features": len(dictionary_feature_keys),
        "unit_wide_features": len(wide_feature_keys),
        "features_profiled": len(variable_keys),
        "dictionary_keys_missing_from_wide": dictionary_not_wide,
        "wide_keys_missing_from_dictionary": missing_dictionary,
        "unit_long_rows": len(unit_long_rows),
        "unit_long_unique_units": len(long_ids),
        "unit_long_feature_keys": len(long_keys),
        "long_keys_missing_from_wide": missing_long_keys,
        "long_keys_unexpected_for_wide": unexpected_long_keys,
        "long_units_missing_from_wide": missing_long_units,
        "long_units_unexpected_for_wide": unexpected_long_units,
        "long_wide_disagreement_units_by_feature": long_wide_disagreements,
        "unit_metadata_rows": len(unit_metadata),
        "unit_metadata_unique_ids": len(set(metadata_ids)),
        "duplicate_unit_metadata_ids": metadata_duplicate_ids,
        "unit_metadata_mismatches": metadata_mismatches,
        "bridge_attached_series": len(bridge_attached),
        "bridge_unique_units": len(bridge_id_set),
        "bridge_duplicate_unit_ids": bridge_duplicate_ids,
        "bridge_wrong_ficha_series_ids": bridge_wrong_ficha,
        "bridge_parent_mismatches": bridge_parent_mismatches,
        "duplicate_bridge_source_series_ids": duplicate_bridge_series,
        "bridge_units_missing_from_wide": bridge_only_ids,
        "wide_units_missing_from_bridge": wide_only_ids,
        "blocking_issues": issues,
        "integrity_status": "PASS" if not issues else "REQUIRES_REVIEW",
    }
    return variable_keys, audit


def build_coverage_profile(
    wide_rows: list[dict[str, str]],
    wide_columns: list[str],
    dictionary_rows: list[dict[str, str]],
    long_rows: list[dict[str, str]],
    metadata_rows: list[dict[str, str]],
    bridge_rows: list[dict[str, str]],
    expected_units: int | None = 21,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    variable_keys, audit = _load_and_audit(
        wide_rows, wide_columns, dictionary_rows, long_rows,
        metadata_rows, bridge_rows, expected_units,
    )
    dictionary = {
        str(row.get("feature_key") or "").strip(): row
        for row in dictionary_rows
        if "unit" in {item.casefold() for item in parse_list(row.get("entity_types"))}
    }
    unit_long_rows = [
        row for row in long_rows
        if str(row.get("entity_type", "")).strip().casefold() == "unit"
    ]
    long_by_key: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in unit_long_rows:
        long_by_key[feature_key_from_long(row)].append(row)

    output_rows: list[dict[str, Any]] = []
    for key in variable_keys:
        cells = [explode_cell(row.get(key)) for row in wide_rows]
        observed_cells = [cell for cell in cells if cell]
        atoms = [value for cell in cells for value in cell]
        numeric_values = [
            parsed for value in atoms
            if (parsed := numeric_candidate(value)) is not None
        ]
        text_values = [
            value for value in atoms if numeric_candidate(value) is None
        ]
        meta = dictionary.get(key, {})
        long_meta = long_by_key.get(key, [])
        labels = sorted({
            str(row.get("property_label_raw") or "").strip()
            for row in long_meta if str(row.get("property_label_raw") or "").strip()
        })
        sections = sorted({
            str(row.get("section_path") or "").strip()
            for row in long_meta if str(row.get("section_path") or "").strip()
        })
        units = sorted({
            str(row.get("unit_raw") or "").strip()
            for row in long_meta if not is_missing(row.get("unit_raw"))
        })
        if not labels:
            labels = parse_list(meta.get("property_labels"))
        if not sections:
            sections = parse_list(meta.get("section_path_examples"))
        if not units:
            units = parse_list(meta.get("declared_units"))
        property_id = str(meta.get("property_id") or "").strip()
        unique_atoms = sorted({normalise(value) for value in atoms})
        coverage_pct = 100.0 * len(observed_cells) / len(wide_rows) if wide_rows else 0.0
        output_rows.append({
            "field_key": key,
            "property_id": property_id,
            "variable_label": " | ".join(labels),
            "section_group": section_group(sections),
            "section_paths": " | ".join(sections),
            "declared_units": " | ".join(units),
            "n_units": len(wide_rows),
            "n_nonmissing": len(observed_cells),
            "n_missing": len(wide_rows) - len(observed_cells),
            "coverage_pct": round(coverage_pct, 2),
            "coverage_band": coverage_band(coverage_pct),
            "n_numeric_candidates": len(numeric_values),
            "n_text_values": len(text_values),
            "n_zero_values": sum(value == 0.0 for value in numeric_values),
            "n_unique_nonmissing": len(unique_atoms),
            "n_compound_cells": sum(len(cell) > 1 for cell in cells),
            "numeric_min_candidate": min(numeric_values) if numeric_values else None,
            "numeric_max_candidate": max(numeric_values) if numeric_values else None,
            "dictionary_n_units_present": meta.get("n_units_present", ""),
            "model_role": "UNIT_STATIC_CANDIDATE_REQUIRES_ENGINEERING_REVIEW",
        })
    output_rows.sort(
        key=lambda row: (
            -float(row["coverage_pct"]), str(row["section_group"]), str(row["field_key"])
        )
    )
    summary = {
        "dataset_id": "P02_COES_UNIT_FICHA_COVERAGE_PROFILE",
        "status": (
            "PROFILED_REQUIRES_ENGINEERING_REVIEW"
            if audit["integrity_status"] == "PASS"
            else "PROFILED_WITH_ARTIFACT_HOLDS"
        ),
        "source": "COES SICOES generating-unit technical fichas, ficha idFicha=32",
        "population": audit,
        "coverage_bands": dict(Counter(row["coverage_band"] for row in output_rows)),
        "features_with_100pct_coverage": sum(
            row["coverage_pct"] == 100.0 for row in output_rows
        ),
        "features_with_zero_values": sum(row["n_zero_values"] > 0 for row in output_rows),
        "features_with_mixed_numeric_and_text": sum(
            row["n_numeric_candidates"] > 0 and row["n_text_values"] > 0
            for row in output_rows
        ),
        "feature_count": len(output_rows),
        "static_predictors_authorized": False,
        "unit_to_central_aggregation_verified": False,
        "target_status": "TARGET_HOLD",
        "training_authorized": False,
        "note": (
            "Coverage is calculated over the unit-ficha population. Numeric parsing, "
            "literal zero and declared units are descriptive candidates only. They do "
            "not establish engineering semantics, forecast-time availability, or "
            "aggregation from unit attributes to a central-level generation target."
        ),
        "outputs": [
            "coes_hydro_unit_ficha_coverage.csv",
            "coes_hydro_unit_ficha_profile_summary.json",
        ],
    }
    return output_rows, summary


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"No rows to write: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _load_inputs(
    input_dir: Path,
    bridge_path: Path,
) -> tuple[
    list[dict[str, str]], list[str], list[dict[str, str]],
    list[dict[str, str]], list[dict[str, str]], list[dict[str, str]],
]:
    wide, wide_columns = read_csv(
        input_dir / "coes_hydro_unit_static_candidates_wide.csv",
        UNIT_WIDE_REQUIRED,
    )
    dictionary, _ = read_csv(
        input_dir / "coes_hydro_static_candidate_dictionary.csv",
        DICTIONARY_REQUIRED,
    )
    long_rows, _ = read_csv(input_dir / "coes_hydro_technical_items_long.csv", LONG_REQUIRED)
    metadata, _ = read_csv(
        input_dir / "coes_hydro_ficha_metadata.csv",
        METADATA_REQUIRED,
    )
    bridge, _ = read_csv(bridge_path, BRIDGE_REQUIRED)
    return wide, wide_columns, dictionary, long_rows, metadata, bridge


def profile_files(
    input_dir: Path,
    output_dir: Path,
    bridge_path: Path,
    expected_units: int | None = 21,
) -> dict[str, Any]:
    wide, columns, dictionary, long_rows, metadata, bridge = _load_inputs(
        input_dir, bridge_path
    )
    coverage, summary = build_coverage_profile(
        wide, columns, dictionary, long_rows, metadata, bridge, expected_units
    )
    write_csv(output_dir / "coes_hydro_unit_ficha_coverage.csv", coverage)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "coes_hydro_unit_ficha_profile_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def classify_unit_feature(
    field_key: str,
    label_raw: str,
    section_group_raw: str,
    declared_units: str,
    n_nonmissing: int,
    n_numeric: int,
    n_text: int,
) -> dict[str, str]:
    """Classify unit attributes; all observed physical fields remain on HOLD."""
    label = normalise(label_raw or field_key.replace("_", " "))
    section = normalise(section_group_raw)
    result = {
        "physical_group": "OTHER_OR_UNCLASSIFIED",
        "physical_relevance": "UNRESOLVED",
        "predictor_role": "NOT_ELIGIBLE_PENDING_ENGINEERING_REVIEW",
        "decision": "REQUIRES_ENGINEERING_REVIEW" if n_nonmissing else "EXCLUDE_FROM_MODEL",
        "recommended_scope": (
            "HOLD_UNIT_TO_CENTRAL_AGGREGATION_AND_VINTAGE"
            if n_nonmissing else "NOT_FOR_MODEL"
        ),
        "decision_reason": (
            "Etiqueta no reconocida. Revisar ficha COES, definición física, "
            "unidad declarada, aplicabilidad y vigencia."
            if n_nonmissing else "No hay valores observados en la población de unidades."
        ),
    }

    identity_terms = (
        "codigo", "abreviatura", "nombre", "empresa", "titular", "fabricante",
        "marca", "modelo", "serie", "estado", "fecha", "vigencia", "osiner",
        "familia", "grupocodi", "equipocodi", "ubicacion", "coordenada",
        "latitud", "longitud", "direccion",
    )
    if any(term in label for term in identity_terms):
        result.update({
            "physical_group": "UNIT_IDENTITY_OR_METADATA",
            "physical_relevance": "INDIRECT",
            "predictor_role": "JOIN_KEY_OR_DOCUMENTATION_ONLY",
            "decision": "METADATA_ONLY" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "JOIN_KEY_OR_DOCUMENTATION_ONLY" if n_nonmissing else "NOT_FOR_MODEL",
            "decision_reason": (
                "Atributo de identificación, inventario, estado o referencia documental; "
                "no usar como predictor físico sin una transformación y un contrato temporal explícitos."
                if n_nonmissing else "No hay valores observados."
            ),
        })
        return result

    if any(term in label for term in ("rendimiento", "eficiencia")):
        result.update({
            "physical_group": "UNIT_CONVERSION_OR_EFFICIENCY",
            "physical_relevance": "POTENTIALLY_HIGH",
            "decision_reason": (
                "No asumir eficiencia física: identificar fórmula, numerador, denominador, "
                "punto de operación, unidad y condición de ensayo antes de cualquier uso."
            ),
        })
    elif any(term in label for term in ("caudal", "salto", "altura", "nivel", "volumen", "embalse", "reservorio")):
        result.update({
            "physical_group": "UNIT_HYDRAULIC",
            "physical_relevance": "HIGH",
            "decision_reason": (
                "Parámetro hidráulico candidato. Verificar definición, unidad, punto de medición, "
                "régimen hidráulico y aplicabilidad a la unidad."
            ),
        })
    elif any(term in label for term in ("potencia", "capacidad", "mw", "mva", "kw")):
        result.update({
            "physical_group": "UNIT_GENERATION_CAPACITY",
            "physical_relevance": "HIGH",
            "decision_reason": (
                "Capacidad o potencia candidata. Distinguir efectiva, instalada, nominal y aparente; "
                "confirmar MW/MVA, condiciones de referencia, restricciones y vintage."
            ),
        })
    elif any(term in label for term in (
        "tension", "voltaje", "corriente", "frecuencia", "factor de potencia",
        "reactiva", "generador", "alternador", "transformador", "polos", "velocidad", "rpm",
    )):
        result.update({
            "physical_group": "UNIT_ELECTRICAL_OR_MACHINE",
            "physical_relevance": "HIGH",
            "decision_reason": (
                "Parámetro eléctrico o de máquina. Verificar régimen nominal, lado del equipo, "
                "unidad, conexión y compatibilidad con la granularidad del objetivo."
            ),
        })
    elif any(term in label for term in ("turbina", "rodete", "inyector", "valvula", "compuerta")):
        result.update({
            "physical_group": "UNIT_MECHANICAL_CONFIGURATION",
            "physical_relevance": "MEDIUM",
            "decision_reason": (
                "Configuración electromecánica de la unidad. Confirmar categoría, modelo, "
                "vigencia y relación con condiciones operativas antes de usar."
            ),
        })
    elif section in {"general", "unit_configuration"} and n_text > 0 and n_numeric == 0:
        result.update({
            "physical_group": "UNIT_CONFIGURATION_METADATA",
            "physical_relevance": "INDIRECT",
            "predictor_role": "DOCUMENTATION_OR_CROSSWALK_ONLY",
            "decision": "METADATA_ONLY",
            "recommended_scope": "JOIN_KEY_OR_DOCUMENTATION_ONLY",
            "decision_reason": (
                "Categoría textual de configuración. Requiere codificación documentada y "
                "validación de estabilidad temporal; no usar el texto bruto como predictor."
            ),
        })

    if n_nonmissing == 0:
        result["physical_relevance"] = "NONE"
        result["predictor_role"] = "NOT_ELIGIBLE"
        result["decision"] = "EXCLUDE_FROM_MODEL"
        result["recommended_scope"] = "NOT_FOR_MODEL"
        result["decision_reason"] = "No hay observaciones en las fichas de unidad disponibles."
    elif n_numeric > 0 and n_text > 0 and result["decision"] != "METADATA_ONLY":
        result["decision_reason"] += (
            " Se observan valores numéricos y textuales: revisar codificación y heterogeneidad."
        )
    if n_nonmissing and result["decision"] == "REQUIRES_ENGINEERING_REVIEW":
        result["recommended_scope"] = "HOLD_UNIT_TO_CENTRAL_AGGREGATION_AND_VINTAGE"
    return result


def build_assessment(
    coverage_rows: list[dict[str, str]],
    wide_rows: list[dict[str, str]],
    wide_columns: list[str],
    dictionary_rows: list[dict[str, str]],
    long_rows: list[dict[str, str]],
    metadata_rows: list[dict[str, str]],
    bridge_rows: list[dict[str, str]],
    expected_units: int | None = 21,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    expected_coverage, profile_summary = build_coverage_profile(
        wide_rows, wide_columns, dictionary_rows, long_rows,
        metadata_rows, bridge_rows, expected_units,
    )
    stored = {str(row.get("field_key") or ""): row for row in coverage_rows}
    recomputed = {str(row["field_key"]): row for row in expected_coverage}
    coverage_mismatches: dict[str, list[str]] = {}
    metric_fields = (
        "property_id", "n_units", "n_nonmissing", "n_missing", "coverage_pct",
        "n_numeric_candidates", "n_text_values", "n_zero_values", "n_unique_nonmissing",
    )
    for key, expected in recomputed.items():
        actual = stored.get(key)
        if actual is None:
            coverage_mismatches[key] = ["missing_profile_row"]
            continue
        failed = []
        for field in metric_fields:
            left = str(actual.get(field, "")).strip()
            right = str(expected.get(field, "")).strip()
            if field == "coverage_pct":
                try:
                    matches = abs(float(left) - float(right)) < 0.011
                except (TypeError, ValueError):
                    matches = False
            else:
                matches = left == right
            if not matches:
                failed.append(field)
        if failed:
            coverage_mismatches[key] = failed
    for key in sorted(set(stored) - set(recomputed)):
        coverage_mismatches[key] = ["unexpected_profile_row"]
    if coverage_mismatches:
        raise ValueError(
            "Unit coverage profile is stale or inconsistent with wide/dictionary/long: "
            + json.dumps(coverage_mismatches, ensure_ascii=False)
            + ". Re-run profile_coes_unit_ficha.py."
        )

    _, audit = _load_and_audit(
        wide_rows, wide_columns, dictionary_rows, long_rows,
        metadata_rows, bridge_rows, expected_units,
    )
    long_disagreements = audit["long_wide_disagreement_units_by_feature"]
    assessments: list[dict[str, Any]] = []
    for row in expected_coverage:
        key = str(row["field_key"])
        classified = classify_unit_feature(
            key,
            str(row.get("variable_label") or ""),
            str(row.get("section_group") or ""),
            str(row.get("declared_units") or ""),
            int(row["n_nonmissing"]),
            int(row["n_numeric_candidates"]),
            int(row["n_text_values"]),
        )
        disagreement_count = int(long_disagreements.get(key, 0))
        if disagreement_count and classified["decision"] == "METADATA_ONLY":
            classified["decision_reason"] += (
                " Además, hay discrepancias entre wide y long que deben resolverse."
            )
        elif disagreement_count and classified["decision"] != "EXCLUDE_FROM_MODEL":
            classified["decision"] = "REQUIRES_ENGINEERING_REVIEW"
            classified["recommended_scope"] = "HOLD_LONG_WIDE_MISMATCH"
            classified["decision_reason"] = (
                f"Hay discrepancias wide/long en {disagreement_count} unidades; "
                "resolver la trazabilidad antes de cualquier uso."
            )
        assessments.append({
            "field_key": key,
            "property_id": row.get("property_id", ""),
            "variable_label": row.get("variable_label", ""),
            "section_group_source": row.get("section_group", ""),
            "physical_group": classified["physical_group"],
            "declared_units": row.get("declared_units", ""),
            "n_units": row.get("n_units", len(wide_rows)),
            "n_nonmissing": row.get("n_nonmissing", ""),
            "n_missing": row.get("n_missing", ""),
            "coverage_pct": row.get("coverage_pct", ""),
            "coverage_band": row.get("coverage_band", ""),
            "n_numeric_candidates": row.get("n_numeric_candidates", ""),
            "n_text_values": row.get("n_text_values", ""),
            "n_zero_values": row.get("n_zero_values", ""),
            "n_unique_nonmissing": row.get("n_unique_nonmissing", ""),
            "n_compound_cells": row.get("n_compound_cells", ""),
            "long_wide_disagreement_units": disagreement_count,
            "numeric_min_candidate": row.get("numeric_min_candidate", ""),
            "numeric_max_candidate": row.get("numeric_max_candidate", ""),
            "physical_relevance": classified["physical_relevance"],
            "predictor_role": classified["predictor_role"],
            "decision": classified["decision"],
            "recommended_scope": classified["recommended_scope"],
            "decision_reason": classified["decision_reason"],
            "model_authorization": "NOT_AUTHORIZED",
            "availability_contract": (
                "Require metadata_available_at <= forecast_origin and a validity interval "
                "covering the target date; COES ficha vintage is not yet validated."
            ),
            "aggregation_contract": (
                "Unit-to-central aggregation and alignment with the generation target are not verified."
            ),
        })

    review_queue = [
        row for row in assessments if row["decision"] == "REQUIRES_ENGINEERING_REVIEW"
    ]
    summary = {
        "dataset_id": "P02_COES_UNIT_STATIC_FEATURE_ASSESSMENT",
        "status": (
            "UNIT_FEATURES_PROFILED_REQUIRES_ENGINEERING_REVIEW"
            if audit["integrity_status"] == "PASS"
            else "UNIT_FEATURE_ASSESSMENT_HAS_SOURCE_HOLDS"
        ),
        "population": profile_summary["population"],
        "features_assessed": len(assessments),
        "decisions": dict(Counter(row["decision"] for row in assessments)),
        "physical_groups": dict(Counter(row["physical_group"] for row in assessments)),
        "engineering_review_queue": len(review_queue),
        "metadata_only": sum(row["decision"] == "METADATA_ONLY" for row in assessments),
        "excluded": sum(row["decision"] == "EXCLUDE_FROM_MODEL" for row in assessments),
        "approved_candidates": 0,
        "static_predictors_authorized": False,
        "unit_to_central_aggregation_verified": False,
        "target_granularity_alignment_verified": False,
        "ficha_vintage_and_availability_verified": False,
        "target_status": "TARGET_HOLD",
        "training_authorized": False,
        "source_artifact_audit": audit,
        "limitations": [
            "All unit attributes remain descriptive candidates; none is an approved predictor.",
            "Unit-to-central aggregation is not defined or validated.",
            "The ficha version and information availability at each forecast origin are unresolved.",
            "Physical measurement identity, measurement boundary and daily energy target remain unresolved.",
            "No target, Gold table or AutoGluon training is authorized.",
        ],
    }
    assessments.sort(
        key=lambda row: (
            {
                "REQUIRES_ENGINEERING_REVIEW": 0,
                "METADATA_ONLY": 1,
                "EXCLUDE_FROM_MODEL": 2,
            }.get(row["decision"], 3),
            -float(row["coverage_pct"] or 0),
            row["physical_group"],
            row["field_key"],
        )
    )
    review_queue = [
        row for row in assessments if row["decision"] == "REQUIRES_ENGINEERING_REVIEW"
    ]
    return assessments, review_queue, summary


def assess_files(
    input_dir: Path,
    output_dir: Path,
    bridge_path: Path,
    expected_units: int | None = 21,
) -> dict[str, Any]:
    wide, columns, dictionary, long_rows, metadata, bridge = _load_inputs(
        input_dir, bridge_path
    )
    coverage, _ = read_csv(
        input_dir / "coes_hydro_unit_ficha_coverage.csv",
        {"field_key", "coverage_pct", "n_nonmissing"},
    )
    assessments, review_queue, summary = build_assessment(
        coverage, wide, columns, dictionary, long_rows, metadata, bridge, expected_units
    )
    write_csv(output_dir / "coes_hydro_unit_ficha_assessment.csv", assessments)
    write_csv(
        output_dir / "coes_hydro_unit_static_feature_review_queue.csv",
        review_queue or [{
            "field_key": "",
            "decision": "NO_ENGINEERING_REVIEW_CANDIDATES",
            "decision_reason": "No observed physical candidates require manual review.",
        }],
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "coes_hydro_unit_static_assessment_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main_profile() -> int:
    parser = argparse.ArgumentParser(description="Profile COES unit technical-sheet coverage.")
    parser.add_argument("--input-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument(
        "--bridge-path",
        type=Path,
        default=Path(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_unit_static_bridge.csv"
        ),
    )
    parser.add_argument("--expected-units", type=int, default=21)
    args = parser.parse_args()
    summary = profile_files(args.input_dir, args.output_dir, args.bridge_path, args.expected_units)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (
        summary["population"]["population_status"] == "MATCHES_EXPECTED"
        and summary["population"]["integrity_status"] == "PASS"
    ) else 1


def main_assess() -> int:
    parser = argparse.ArgumentParser(description="Assess COES unit static attributes conservatively.")
    parser.add_argument("--input-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument(
        "--bridge-path",
        type=Path,
        default=Path(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_series_unit_static_bridge.csv"
        ),
    )
    parser.add_argument("--expected-units", type=int, default=21)
    args = parser.parse_args()
    summary = assess_files(args.input_dir, args.output_dir, args.bridge_path, args.expected_units)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (
        summary["population"]["population_status"] == "MATCHES_EXPECTED"
        and summary["population"]["integrity_status"] == "PASS"
    ) else 1
