"""Build a conservative COES temporal-series to generating-unit ficha bridge.

A match attaches unit-level ficha attributes as candidates only. It does not
identify the physical meter, point of measurement, or measurement boundary.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


IDENTITY_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "matched_candidate_group",
    "matched_rule_ids",
    "technology_candidate",
}
CENTRAL_BRIDGE_REQUIRED = {
    "source_series_id",
    "static_bridge_status",
    "candidate_central_element_id",
    "static_central_name",
}
UNIT_CATALOG_REQUIRED = {
    "unit_ficha_id",
    "unit_element_id",
    "unit_name",
    "unit_abbreviation",
}
UNIT_STATIC_REQUIRED = {
    "entity_type",
    "entity_id",
    "central_id",
    "central_ids",
    "company",
    "ficha_id",
    "source_file",
    "source_sha256",
}
METADATA_REQUIRED = {
    "entity_type",
    "entity_id",
    "central_id",
    "central_ids",
    "entity_name",
    "company",
    "ficha_id",
    "source_file",
    "source_sha256",
}
EQUIPMENT_REQUIRED = {
    "entity_type",
    "entity_id",
    "collection",
    "source_sha256",
    "Equicodi",
    "Equipadre",
    "Equiabrev",
    "Equinomb",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_csv(path: str | Path, required: set[str], label: str) -> pd.DataFrame:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Missing {label}: {source}")
    frame = pd.read_csv(source, low_memory=False, keep_default_na=False)
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")
    return frame


def _normalise(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def _parse_list(value: Any) -> list[str]:
    if value is None or str(value).strip() == "":
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if str(item).strip()]
    text = str(value).strip()
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError:
        return [text]
    if isinstance(decoded, list):
        return [str(item) for item in decoded if item is not None and str(item).strip()]
    if decoded is None:
        return []
    return [str(decoded)]


def _as_int(value: Any, field: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer in {field}: {value!r}") from exc


def _suffix(label: str) -> str:
    return label.rsplit("-", 1)[-1].strip().upper() if "-" in label else ""


def _load_mappings(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path).expanduser().resolve()
    config = yaml.safe_load(source.read_text(encoding="utf-8"))
    mappings = config.get("mappings") if isinstance(config, dict) else None
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("Unit bridge config must contain a nonempty mappings list.")

    seen_rules: set[str] = set()
    for row in mappings:
        for key in ("rule_id", "candidate_group", "central_element_id",
                    "expected_company_tokens", "series_to_unit_alias"):
            if key not in row:
                raise ValueError(f"Unit bridge mapping missing {key}: {row!r}")
        rule_id = str(row["rule_id"])
        if rule_id in seen_rules:
            raise ValueError(f"Duplicate unit bridge rule_id: {rule_id}")
        seen_rules.add(rule_id)
        _as_int(row["central_element_id"], "central_element_id")
        if not isinstance(row["series_to_unit_alias"], list):
            raise ValueError(f"series_to_unit_alias must be a list: {rule_id}")

        seen_suffixes: set[str] = set()
        for alias in row["series_to_unit_alias"]:
            if not alias.get("series_suffix") or not alias.get("unit_alias"):
                raise ValueError(f"Incomplete unit alias entry in {rule_id}: {alias!r}")
            suffix_key = _normalise(alias["series_suffix"])
            if suffix_key in seen_suffixes:
                raise ValueError(f"Duplicate series suffix alias in {rule_id}: {suffix_key}")
            seen_suffixes.add(suffix_key)
    return mappings


def build_series_unit_static_bridge(
    identity_path: str | Path,
    central_bridge_path: str | Path,
    unit_catalog_path: str | Path,
    unit_static_path: str | Path,
    fiche_metadata_path: str | Path,
    central_equipment_path: str | Path,
    mapping_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Attach unit ficha candidates after exact alias and source-integrity checks."""
    input_paths = {
        "identity_review": Path(identity_path).expanduser().resolve(),
        "central_bridge": Path(central_bridge_path).expanduser().resolve(),
        "unit_catalog": Path(unit_catalog_path).expanduser().resolve(),
        "unit_static": Path(unit_static_path).expanduser().resolve(),
        "fiche_metadata": Path(fiche_metadata_path).expanduser().resolve(),
        "central_equipment": Path(central_equipment_path).expanduser().resolve(),
        "mapping": Path(mapping_path).expanduser().resolve(),
    }
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    identity = _read_csv(input_paths["identity_review"], IDENTITY_REQUIRED, "identity review")
    central_bridge = _read_csv(
        input_paths["central_bridge"], CENTRAL_BRIDGE_REQUIRED, "central static bridge"
    )
    catalog = _read_csv(
        input_paths["unit_catalog"], UNIT_CATALOG_REQUIRED, "COES unit catalog"
    )
    unit_static = _read_csv(
        input_paths["unit_static"], UNIT_STATIC_REQUIRED, "COES unit static wide"
    )
    metadata = _read_csv(
        input_paths["fiche_metadata"], METADATA_REQUIRED, "COES ficha metadata"
    )
    equipment = _read_csv(
        input_paths["central_equipment"], EQUIPMENT_REQUIRED, "COES central equipment"
    )
    mappings = _load_mappings(input_paths["mapping"])

    for frame, key, label in (
        (identity, "source_series_id", "identity review"),
        (central_bridge, "source_series_id", "central bridge"),
    ):
        if frame[key].astype(str).duplicated().any():
            raise ValueError(f"{label} contains duplicate {key} values.")

    identity_ids = set(identity["source_series_id"].astype(str))
    bridge_ids = set(central_bridge["source_series_id"].astype(str))
    if identity_ids != bridge_ids:
        raise ValueError(
            "Identity review and central bridge series populations differ: "
            f"missing bridge={sorted(identity_ids - bridge_ids)[:10]}, "
            f"extra bridge={sorted(bridge_ids - identity_ids)[:10]}"
        )

    # The extraction stage currently serializes a compact catalog with
    # central_ids=[...], while older acquisition outputs may carry central_id.
    # Expand either representation without manufacturing an equipment code:
    # Equicodi and Equipadre are validated below against ListaEquipo.
    expanded_catalog_rows: list[dict[str, Any]] = []
    for catalog_row in catalog.to_dict("records"):
        parent_ids = _parse_list(catalog_row.get("central_ids"))
        direct_parent = str(catalog_row.get("central_id", "")).strip()
        if not parent_ids and direct_parent:
            parent_ids = [direct_parent]
        if not parent_ids:
            raise ValueError(
                "COES unit catalog must contain central_id or central_ids "
                "to scope every unit under its parent central."
            )
        normalized_parent_ids = sorted({
            _as_int(value, "unit_catalog.central_ids")
            for value in parent_ids
        })
        for parent_id in normalized_parent_ids:
            expanded_row = dict(catalog_row)
            expanded_row["central_id"] = parent_id
            expanded_catalog_rows.append(expanded_row)

    catalog = pd.DataFrame(expanded_catalog_rows)
    catalog["central_id_int"] = catalog["central_id"].map(
        lambda value: _as_int(value, "unit_catalog.central_id")
    )
    catalog["unit_id_int"] = catalog["unit_element_id"].map(
        lambda value: _as_int(value, "unit_catalog.unit_element_id")
    )
    catalog["unit_ficha_id_int"] = catalog["unit_ficha_id"].map(
        lambda value: _as_int(value, "unit_catalog.unit_ficha_id")
    )
    if catalog.duplicated(["central_id_int", "unit_id_int", "unit_ficha_id_int"]).any():
        raise ValueError("COES unit catalog contains duplicate central/unit/ficha triples.")

    if not unit_static["entity_type"].astype(str).str.casefold().eq("unit").all():
        raise ValueError("Unit static wide contains non-unit entity rows.")
    unit_static["entity_id_int"] = unit_static["entity_id"].map(
        lambda value: _as_int(value, "unit_static.entity_id")
    )
    unit_metadata = metadata.loc[
        metadata["entity_type"].astype(str).str.casefold().eq("unit")
    ].copy()
    unit_metadata["entity_id_int"] = unit_metadata["entity_id"].map(
        lambda value: _as_int(value, "unit_metadata.entity_id")
    )
    central_metadata = metadata.loc[
        metadata["entity_type"].astype(str).str.casefold().eq("central")
    ].copy()
    central_metadata["entity_id_int"] = central_metadata["entity_id"].map(
        lambda value: _as_int(value, "central_metadata.entity_id")
    )
    if central_metadata["entity_id_int"].duplicated().any():
        raise ValueError("COES central ficha metadata contains duplicate entity IDs.")
    central_metadata_by_id = {
        int(row["entity_id_int"]): row
        for row in central_metadata.to_dict("records")
    }

    if unit_static["entity_id_int"].duplicated().any():
        raise ValueError("Unit static wide contains duplicate entity IDs.")
    if unit_metadata["entity_id_int"].duplicated().any():
        raise ValueError("Unit fiche metadata contains duplicate entity IDs.")

    static_by_id = {
        int(row["entity_id_int"]): row
        for row in unit_static.to_dict("records")
    }
    metadata_by_id = {
        int(row["entity_id_int"]): row
        for row in unit_metadata.to_dict("records")
    }

    # Every catalog unit must resolve to a real ListaEquipo row from its parent RAW.
    equipment_units = equipment.loc[
        equipment["entity_type"].astype(str).str.casefold().eq("central")
        & equipment["collection"].astype(str).eq("ListaEquipo")
    ].copy()
    equipment_units["central_id_int"] = equipment_units["entity_id"].map(
        lambda value: _as_int(value, "equipment.entity_id")
    )
    equipment_units["equicodi_int"] = equipment_units["Equicodi"].map(
        lambda value: _as_int(value, "equipment.Equicodi")
    )
    equipment_units["parent_int"] = equipment_units["Equipadre"].map(
        lambda value: _as_int(value, "equipment.Equipadre")
    )
    equipment_lookup: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for row in equipment_units.to_dict("records"):
        key = (int(row["central_id_int"]), int(row["equicodi_int"]))
        equipment_lookup.setdefault(key, []).append(row)

    central_by_series = {
        str(row["source_series_id"]): row
        for row in central_bridge.to_dict("records")
    }
    mapping_by_rule = {str(row["rule_id"]): row for row in mappings}

    rows: list[dict[str, Any]] = []
    accepted_catalog_rows: list[dict[str, Any]] = []
    for series in identity.to_dict("records"):
        source_id = str(series["source_series_id"])
        label = str(series["source_series_label_candidate"])
        rule_ids = [
            item.strip() for item in str(series["matched_rule_ids"]).split(";") if item.strip()
        ]
        technology = str(series["technology_candidate"]).upper()
        central_row = central_by_series[source_id]
        status = "HOLD_NO_EXACT_UNIT_ALIAS_MAPPING"
        reason = "No exact rule-specific series-suffix to COES unit alias mapping."
        candidate_central_id = ""
        candidate_unit_id = ""
        candidate_ficha_id = ""
        candidate_unit_name = ""
        candidate_unit_alias = ""
        candidate_unit_company = ""
        candidate_unit_source_file = ""
        candidate_unit_source_sha256 = ""
        candidate_unit_ficha_name = ""
        candidate_unit_ficha_status = ""
        candidate_unit_ficha_modified_raw = ""
        candidate_unit_ficha_validity_raw = ""
        candidate_equicodi = ""
        candidate_equiabrev = ""
        candidate_equinomb = ""
        candidate_grupocodi = ""
        candidate_famcodi = ""
        candidate_osinergcodi = ""
        candidate_effective_power = ""
        failed_checks: list[str] = []
        check_values: dict[str, bool] = {}

        if technology == "BESS" or any(rule_id == "YARUCAYA_BESS" for rule_id in rule_ids):
            status = "EXCLUDED_BESS_NO_HYDRO_UNIT_STATIC_JOIN"
            reason = "BESS remains separate and receives no hydro unit static attributes."
        elif len(rule_ids) != 1 or rule_ids[0] not in mapping_by_rule:
            status = "HOLD_NO_UNIQUE_CONFIGURED_UNIT_RULE"
            reason = "Series must have exactly one rule configured for unit-level matching."
        else:
            rule = mapping_by_rule[rule_ids[0]]
            expected_central_id = _as_int(rule["central_element_id"], "mapping.central_element_id")
            suffix = _suffix(label)
            alias_rows = [
                alias for alias in rule["series_to_unit_alias"]
                if _normalise(alias["series_suffix"]) == _normalise(suffix)
            ]
            if str(series["matched_candidate_group"]) != str(rule["candidate_group"]):
                status = "HOLD_RULE_GROUP_CONFLICT"
                reason = "Matched identity rule and unit mapping candidate group disagree."
            elif len(alias_rows) != 1:
                status = "HOLD_SERIES_SUFFIX_NOT_CONFIGURED"
                reason = f"Expected one configured alias for suffix {suffix!r}; found {len(alias_rows)}."
            elif str(central_row["static_bridge_status"]) != (
                "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
            ) or _as_int(
                central_row["candidate_central_element_id"], "central_bridge.candidate_central_element_id"
            ) != expected_central_id or not str(central_row["static_central_name"]).strip():
                status = "HOLD_CENTRAL_BRIDGE_NOT_ATTACHED"
                reason = (
                    "Unit association requires the validated central static bridge "
                    "with a non-empty documentary central name."
                )
            else:
                alias = str(alias_rows[0]["unit_alias"])
                candidate_central_id = expected_central_id
                scoped = catalog.loc[catalog["central_id_int"].eq(expected_central_id)].copy()
                alias_key = _normalise(alias)

                def catalog_aliases(row: pd.Series) -> set[str]:
                    return {
                        _normalise(row.get(field, ""))
                        for field in ("unit_name", "unit_abbreviation", "unit_coes_abbreviation")
                        if _normalise(row.get(field, ""))
                    }

                matches = [
                    row for _, row in scoped.iterrows()
                    if alias_key in catalog_aliases(row)
                ]
                if not matches:
                    status = "HOLD_UNIT_ALIAS_NOT_FOUND"
                    reason = (
                        f"Configured COES unit alias {alias!r} not found under central "
                        f"{expected_central_id}."
                    )
                elif len(matches) > 1:
                    status = "HOLD_AMBIGUOUS_UNIT_ALIAS"
                    reason = f"Configured COES unit alias {alias!r} matched {len(matches)} catalog rows."
                else:
                    unit_row = matches[0].to_dict()
                    unit_id = int(unit_row["unit_id_int"])
                    unit_ficha_id = int(unit_row["unit_ficha_id_int"])
                    catalog_equipment_rows = equipment_lookup.get((expected_central_id, unit_id), [])
                    static_row = static_by_id.get(unit_id)
                    metadata_row = metadata_by_id.get(unit_id)
                    source_equipment = (
                        catalog_equipment_rows[0]
                        if len(catalog_equipment_rows) == 1 else {}
                    )
                    unit_central_ids = {
                        _as_int(value, "unit_catalog.source central ID")
                        for value in _parse_list(unit_row.get("central_ids"))
                    } or {expected_central_id}
                    central_metadata_row = central_metadata_by_id.get(expected_central_id)

                    check_values = {
                        "catalog_parent_matches_central": (
                            int(unit_row["central_id_int"]) == expected_central_id
                            and bool(source_equipment)
                            and int(source_equipment.get("parent_int", -1)) == expected_central_id
                        ),
                        "catalog_ficha_is_unit_32": unit_ficha_id == 32,
                        "catalog_equicodi_matches_unit_id": (
                            bool(source_equipment)
                            and int(source_equipment.get("equicodi_int", -1)) == unit_id
                        ),
                        "central_lista_equipo_unique": len(catalog_equipment_rows) == 1,
                        "central_lista_equipo_parent_matches": (
                            bool(source_equipment)
                            and int(source_equipment.get("parent_int", -1)) == expected_central_id
                        ),
                        "central_lista_equipo_hash_matches_central_metadata": (
                            bool(source_equipment)
                            and central_metadata_row is not None
                            and str(source_equipment.get("source_sha256", ""))
                            == str(central_metadata_row.get("source_sha256", ""))
                        ),
                        "central_source_metadata_provenance_present": (
                            central_metadata_row is not None
                            and bool(str(central_metadata_row.get("source_file", "")).strip())
                            and bool(re.fullmatch(
                                r"[0-9a-fA-F]{64}",
                                str(central_metadata_row.get("source_sha256", "")),
                            ))
                        ),
                        "unit_static_row_exists": static_row is not None,
                        "unit_metadata_row_exists": metadata_row is not None,
                        "unit_static_ficha_is_32": (
                            static_row is not None
                            and _as_int(static_row["ficha_id"], "unit_static.ficha_id") == 32
                        ),
                        "unit_metadata_ficha_is_32": (
                            metadata_row is not None
                            and _as_int(metadata_row["ficha_id"], "unit_metadata.ficha_id") == 32
                        ),
                        "unit_metadata_parent_matches": (
                            metadata_row is not None
                            and _as_int(metadata_row["central_id"], "unit_metadata.central_id") == expected_central_id
                            and expected_central_id in {
                                _as_int(value, "unit_metadata.central_ids")
                                for value in _parse_list(metadata_row["central_ids"])
                            }
                        ),
                        "unit_static_parent_matches": (
                            static_row is not None
                            and _as_int(static_row["central_id"], "unit_static.central_id") == expected_central_id
                            and expected_central_id in {
                                _as_int(value, "unit_static.central_ids")
                                for value in _parse_list(static_row["central_ids"])
                            }
                        ),
                        "unit_source_hash_agrees": (
                            static_row is not None and metadata_row is not None
                            and str(static_row["source_sha256"]) == str(metadata_row["source_sha256"])
                        ),
                        "unit_source_file_agrees": (
                            static_row is not None and metadata_row is not None
                            and str(static_row["source_file"]) == str(metadata_row["source_file"])
                        ),
                        "unit_company_matches_expected": (
                            static_row is not None and metadata_row is not None
                            and all(
                                _normalise(token) in _normalise(static_row["company"])
                                and _normalise(token) in _normalise(metadata_row["company"])
                                for token in rule["expected_company_tokens"]
                            )
                        ),
                        "unit_metadata_name_matches_catalog": (
                            metadata_row is not None
                            and _normalise(metadata_row["entity_name"])
                            == _normalise(unit_row["unit_name"])
                        ),
                        "catalog_central_scope_present": (
                            expected_central_id in unit_central_ids
                        ),
                    }
                    failed_checks = [key for key, passed in check_values.items() if not passed]
                    if failed_checks:
                        status = "HOLD_UNIT_SOURCE_VALIDATION"
                        reason = "Unit source validation failed: " + ", ".join(failed_checks)
                    else:
                        status = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
                        reason = (
                            "Exact configured temporal suffix-to-COES unit alias, central parent, "
                            "ListaEquipo RAW hash, unit ficha 32 identity and unit metadata validated. "
                            "Physical metering point and measurement boundary remain unresolved."
                        )
                        candidate_unit_id = unit_id
                        candidate_ficha_id = unit_ficha_id
                        candidate_unit_name = str(unit_row["unit_name"])
                        candidate_unit_alias = alias
                        candidate_unit_company = str(metadata_row["company"])
                        candidate_unit_source_file = str(static_row["source_file"])
                        candidate_unit_source_sha256 = str(static_row["source_sha256"])
                        candidate_unit_ficha_name = str(metadata_row.get("ficha_name", ""))
                        candidate_unit_ficha_status = str(metadata_row.get("ficha_status", ""))
                        candidate_unit_ficha_modified_raw = str(metadata_row.get("ficha_modified_raw", ""))
                        candidate_unit_ficha_validity_raw = str(metadata_row.get("ficha_validity_raw", ""))
                        candidate_equicodi = unit_id
                        candidate_equiabrev = str(source_equipment.get("Equiabrev", ""))
                        candidate_equinomb = str(source_equipment.get("Equinomb", ""))
                        candidate_grupocodi = str(source_equipment.get("Grupocodi", ""))
                        candidate_famcodi = str(source_equipment.get("Famcodi", ""))
                        candidate_osinergcodi = str(source_equipment.get("Osinergcodi", ""))
                        candidate_effective_power = str(source_equipment.get("Equipot", ""))
                        accepted_catalog_rows.append(unit_row)

        out = dict(series)
        out.update({
            "unit_static_bridge_status": status,
            "unit_static_bridge_reason": reason,
            # Carry the central name already validated by the central bridge.
            # The SICOES candidate stage needs it for exact company/central/unit
            # matching; it must not infer it from a unit label or central ID.
            "static_central_name": str(central_row.get("static_central_name", "")).strip(),
            "candidate_central_element_id": candidate_central_id,
            "candidate_unit_element_id": candidate_unit_id,
            "candidate_unit_ficha_id": candidate_ficha_id,
            "candidate_unit_name": candidate_unit_name,
            "candidate_unit_alias": candidate_unit_alias,
            "candidate_unit_company": candidate_unit_company,
            "candidate_unit_source_file": candidate_unit_source_file,
            "candidate_unit_source_sha256": candidate_unit_source_sha256,
            "candidate_unit_ficha_name": candidate_unit_ficha_name,
            "candidate_unit_ficha_status": candidate_unit_ficha_status,
            "candidate_unit_ficha_modified_raw": candidate_unit_ficha_modified_raw,
            "candidate_unit_ficha_validity_raw": candidate_unit_ficha_validity_raw,
            "candidate_equicodi": candidate_equicodi,
            "candidate_equiabrev": candidate_equiabrev,
            "candidate_equinomb": candidate_equinomb,
            "candidate_grupocodi": candidate_grupocodi,
            "candidate_famcodi": candidate_famcodi,
            "candidate_osinergcodi": candidate_osinergcodi,
            "candidate_unit_effective_power_raw": candidate_effective_power,
            "unit_validation_failed_checks": ";".join(failed_checks),
            **{f"unit_check__{key}": value for key, value in check_values.items()},
        })

        if candidate_unit_id != "":
            unit_id = int(candidate_unit_id)
            static_row = static_by_id[unit_id]
            for column in unit_static.columns:
                if column not in UNIT_STATIC_REQUIRED and column not in {
                    "entity_id_int", "entity_type"
                }:
                    out[f"unit_static_attribute__{column}"] = static_row.get(column, "")
        rows.append(out)

    bridge = pd.DataFrame(rows)
    bridge_path = output / "P02_COES_series_unit_static_bridge.csv"
    bridge.to_csv(bridge_path, index=False, encoding="utf-8-sig")

    inventory = pd.DataFrame(accepted_catalog_rows)
    inventory_path = output / "P02_COES_unit_static_match_inventory.csv"
    inventory.to_csv(inventory_path, index=False, encoding="utf-8-sig")

    status_counts = {
        str(key): int(value)
        for key, value in bridge["unit_static_bridge_status"].value_counts().items()
    }
    validation_failure_counts: dict[str, int] = {}
    for value in bridge["unit_validation_failed_checks"].astype(str):
        for check in (item for item in value.split(";") if item):
            validation_failure_counts[check] = validation_failure_counts.get(check, 0) + 1

    attached = bridge.loc[
        bridge["unit_static_bridge_status"].eq(
            "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
        )
    ]
    group_summary_rows = []
    for rule in mappings:
        selected = attached.loc[
            attached["matched_rule_ids"].astype(str).eq(str(rule["rule_id"]))
        ]
        group_summary_rows.append({
            "rule_id": rule["rule_id"],
            "candidate_group": rule["candidate_group"],
            "central_element_id": int(rule["central_element_id"]),
            "series_with_unit_static_candidate": int(len(selected)),
            "unique_units_matched": int(selected["candidate_unit_element_id"].nunique()),
        })
    group_summary = pd.DataFrame(group_summary_rows)
    group_summary_path = output / "P02_COES_series_unit_static_group_summary.csv"
    group_summary.to_csv(group_summary_path, index=False, encoding="utf-8-sig")

    manifest = {
        "dataset_id": "P02_COES_SERIES_UNIT_STATIC_BRIDGE",
        "status": (
            "UNIT_STATIC_CANDIDATES_ATTACHED_POINT_AND_METER_IDENTITY_UNRESOLVED"
            if len(attached) else "NO_UNIT_STATIC_CANDIDATES_ATTACHED"
        ),
        "series_count": int(len(bridge)),
        "series_with_unit_static_candidate": int(len(attached)),
        "series_without_unit_static_join": int(len(bridge) - len(attached)),
        "unique_units_matched": int(attached["candidate_unit_element_id"].nunique()),
        "bess_excluded_from_hydro_unit_static_join": int(
            bridge["unit_static_bridge_status"].eq("EXCLUDED_BESS_NO_HYDRO_UNIT_STATIC_JOIN").sum()
        ),
        "unit_ficha_id_required": 32,
        "unit_ficha_source_rows": int(len(unit_static)),
        "static_unit_predictors_authorized": False,
        "physical_meter_identity_verified": False,
        "measurement_point_identity_verified": False,
        "measurement_boundary_verified": False,
        "engineering_unit_verified": False,
        "interval_statistic_verified": False,
        "daily_energy_derived": False,
        "gold_authorized": False,
        "training_authorized": False,
        "matching_policy": (
            "EXACT_RULE_PLUS_CENTRAL_PARENT_PLUS_EXPLICIT_SERIES_SUFFIX_TO_UNIT_ALIAS; "
            "UNIT_FICHA_32_AND_RAW_SOURCE_INTEGRITY_VALIDATION; NO_FUZZY_MATCHING"
        ),
        "status_counts": status_counts,
        "validation_failure_counts": validation_failure_counts,
        "input_files": {
            name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in input_paths.items()
        },
        "output_files": {
            name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in (
                ("P02_COES_series_unit_static_bridge.csv", bridge_path),
                ("P02_COES_unit_static_match_inventory.csv", inventory_path),
                ("P02_COES_series_unit_static_group_summary.csv", group_summary_path),
            )
        },
        "limitations": [
            "Configured suffix-to-unit aliases are explicit candidate crosswalks; they do not identify a physical meter.",
            "COES unit ficha IDs, parent relationships and RAW source hashes are checked before static attributes are attached.",
            "No Ptomedicodi/measurement point, meter boundary, interval statistic or engineering unit is inferred.",
            "Static unit predictors, daily target, Gold and AutoGluon training remain unauthorized.",
        ],
    }
    manifest_path = output / "P02_COES_series_unit_static_bridge_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_lines = [
        "# P02 — Puente de series COES a fichas técnicas de unidad",
        "",
        f"**Estado:** {manifest['status']}",
        f"**Series revisadas:** {manifest['series_count']}",
        f"**Series con ficha de unidad estática candidata:** {manifest['series_with_unit_static_candidate']}",
        f"**Unidades COES únicas asociadas:** {manifest['unique_units_matched']}",
        f"**BESS excluido:** {manifest['bess_excluded_from_hydro_unit_static_join']}",
        "",
        "| Regla | Grupo | ID central | Series asociadas | Unidades únicas |",
        "|---|---|---:|---:|---:|",
        *[
            f"| {row['rule_id']} | {row['candidate_group']} | {row['central_element_id']} | "
            f"{row['series_with_unit_static_candidate']} | {row['unique_units_matched']} |"
            for row in group_summary_rows
        ],
        "",
        "## Validaciones",
        "",
        "Se exige coincidencia exacta del alias configurado dentro del catálogo de la central,",
        "relación Equipadre/Equicodi en ListaEquipo, ficha de unidad 32, metadata y hashes RAW.",
        "La asociación serie-unidad sigue siendo candidata; el punto físico de medición no está resuelto.",
        "",
        "Gold, target MWh/día y entrenamiento permanecen HOLD.",
    ]
    report_path = output / "P02_COES_series_unit_static_bridge_report.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    manifest["output_files"]["report"] = {
        "path": str(report_path),
        "bytes": report_path.stat().st_size,
        "sha256": _sha256(report_path),
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "output_dir": str(output),
        "manifest_path": str(manifest_path),
        "report_path": str(report_path),
    }
