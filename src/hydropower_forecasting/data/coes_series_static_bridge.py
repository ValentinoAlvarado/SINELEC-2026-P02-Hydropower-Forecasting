"""Attach COES central static ficha candidates to documentary series candidates.

This is a central-level join only. It does not resolve generating units, measurement
points, meter boundaries, units/statistics, or authorize a daily-energy target.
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
    "review_cohort",
    "complete_day_share",
    "negative_intervals",
}
STATIC_REQUIRED = {
    "central_id", "central_name", "company", "ficha_id", "source_file", "source_sha256",
}
METADATA_REQUIRED = {
    "entity_type", "entity_id", "entity_name", "company", "ficha_name",
    "source_file", "source_sha256",
}
EQUIPMENT_REQUIRED = {
    "entity_type", "entity_id", "central_id", "collection", "source_sha256",
}
EQUIPMENT_OPTIONAL = {
    "row_index", "Equicodi", "Equiabrev", "Equinomb", "Equipadre", "Famcodi",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_csv(path: Path, required: set[str], label: str) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    try:
        frame = pd.read_csv(path, low_memory=False, keep_default_na=False)
    except pd.errors.EmptyDataError:
        if label != "central equipment":
            raise
        frame = pd.DataFrame(columns=sorted(required | EQUIPMENT_OPTIONAL))
    absent = sorted(required - set(frame.columns))
    if absent:
        raise ValueError(f"{label} missing required columns: {absent}")
    if label == "central equipment":
        for column in EQUIPMENT_OPTIONAL:
            if column not in frame.columns:
                frame[column] = ""
    return frame


def _normalise(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.upper().strip().split())


def _tokens(value: Any) -> set[str]:
    return set(re.findall(r"[A-Z0-9]+", _normalise(value)))


def _has_expected_tokens(value: Any, expected: list[str]) -> bool:
    observed = _tokens(value)
    return all(_tokens(token) <= observed for token in expected)


def _as_int(value: Any, field: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer in {field}: {value!r}") from exc


def _load_mapping(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing central bridge mapping: {path}")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    mappings = config.get("mappings") if isinstance(config, dict) else None
    if not isinstance(mappings, list):
        raise ValueError("Central bridge config must contain a mappings list.")
    seen_rules: set[str] = set()
    for row in mappings:
        for key in (
            "rule_id", "candidate_group", "technology_candidate",
            "central_element_id", "expected_central_tokens", "expected_company_tokens",
        ):
            if key not in row:
                raise ValueError(f"Central bridge mapping missing {key}: {row!r}")
        rule_id = str(row["rule_id"])
        if rule_id in seen_rules:
            raise ValueError(f"Duplicate central bridge rule_id: {rule_id}")
        seen_rules.add(rule_id)
        if str(row["technology_candidate"]).upper() != "HYDRO":
            raise ValueError(f"Only HYDRO mappings may receive hydro static attributes: {rule_id}")
        _as_int(row["central_element_id"], "central_element_id")
    return mappings


def _match_equipment_suffix(suffix: str, *values: Any) -> bool:
    suffix_tokens = _tokens(suffix)
    if len(suffix_tokens) != 1:
        return False
    target = next(iter(suffix_tokens))
    return any(target in _tokens(value) for value in values if str(value).strip())


def _series_suffix(label: str) -> str:
    # Candidate alias only; never treated as an official unit identifier.
    return label.rsplit("-", 1)[-1].strip().upper() if "-" in label else ""


def build_series_static_bridge(
    identity_path: str | Path,
    central_static_path: str | Path,
    fiche_metadata_path: str | Path,
    equipment_path: str | Path,
    mapping_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Join series candidates to central ficha candidates and inspect equipment labels."""
    input_paths = {
        "identity_review": Path(identity_path).expanduser().resolve(),
        "central_static": Path(central_static_path).expanduser().resolve(),
        "fiche_metadata": Path(fiche_metadata_path).expanduser().resolve(),
        "equipment": Path(equipment_path).expanduser().resolve(),
        "mapping": Path(mapping_path).expanduser().resolve(),
    }
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    identity = _read_csv(input_paths["identity_review"], IDENTITY_REQUIRED, "identity review")
    static = _read_csv(input_paths["central_static"], STATIC_REQUIRED, "central static fichas")
    metadata = _read_csv(input_paths["fiche_metadata"], METADATA_REQUIRED, "ficha metadata")
    equipment = _read_csv(input_paths["equipment"], EQUIPMENT_REQUIRED, "central equipment")
    mappings = _load_mapping(input_paths["mapping"])

    if identity["source_series_id"].duplicated().any():
        raise ValueError("Identity review contains duplicate source_series_id values.")
    static_ids = static["central_id"].map(lambda x: _as_int(x, "central_id"))
    if static_ids.duplicated().any():
        raise ValueError("Central static ficha table contains duplicate central_id values.")
    static = static.assign(_central_id_int=static_ids)

    central_metadata = metadata.loc[metadata["entity_type"].astype(str).str.casefold().eq("central")].copy()
    central_metadata["_entity_id_int"] = central_metadata["entity_id"].map(
        lambda x: _as_int(x, "metadata.entity_id")
    )
    if central_metadata["_entity_id_int"].duplicated().any():
        raise ValueError("Central ficha metadata contains duplicate entity_id values.")

    static_by_id = {int(row["_central_id_int"]): row for row in static.to_dict("records")}
    metadata_by_id = {
        int(row["_entity_id_int"]): row for row in central_metadata.to_dict("records")
    }

    mapping_by_rule = {str(row["rule_id"]): row for row in mappings}
    mapped_central_ids = {
        _as_int(row["central_element_id"], "central_element_id") for row in mappings
    }
    group_to_rules: dict[str, list[str]] = {}
    for rule in mappings:
        group_to_rules.setdefault(str(rule["candidate_group"]), []).append(str(rule["rule_id"]))

    bridge_rows: list[dict[str, Any]] = []
    series_to_mapping: dict[str, dict[str, Any]] = {}
    for row in identity.to_dict("records"):
        rule_ids = {
            value.strip() for value in str(row["matched_rule_ids"]).split(";") if value.strip()
        }
        matched = [mapping_by_rule[rule_id] for rule_id in sorted(rule_ids) if rule_id in mapping_by_rule]
        candidate_group = str(row["matched_candidate_group"])
        technology = str(row["technology_candidate"]).upper()
        mapping = None
        status = "HOLD_NO_DOCUMENTARY_CENTRAL_MAPPING"
        reason = "No configured exact rule-to-central mapping."
        validation_checks: dict[str, bool] = {}
        failed_validation_checks: list[str] = []

        if technology == "BESS" or any(rule_id == "YARUCAYA_BESS" for rule_id in rule_ids):
            status = "EXCLUDED_BESS_NO_HYDRO_STATIC_JOIN"
            reason = "BESS is kept separate; Yarucaya hydro-central attributes are not attached."
        elif len(matched) == 1:
            mapping = matched[0]
            if candidate_group != str(mapping["candidate_group"]):
                status = "HOLD_RULE_GROUP_CONFLICT"
                reason = "Matched rule ID and documentary candidate_group disagree."
                mapping = None
            elif technology != "HYDRO":
                status = "HOLD_TECHNOLOGY_CONFLICT"
                reason = "Candidate technology is not HYDRO."
                mapping = None
            else:
                central_id = _as_int(mapping["central_element_id"], "central_element_id")
                static_row = static_by_id.get(central_id)
                metadata_row = metadata_by_id.get(central_id)
                if static_row is None or metadata_row is None:
                    status = "HOLD_STATIC_CENTRAL_RECORD_MISSING"
                    reason = "Central static row or source ficha metadata is missing."
                else:
                    expected_central = list(mapping["expected_central_tokens"])
                    expected_company = list(mapping["expected_company_tokens"])
                    validation_checks = {
                        "static_central_name": _has_expected_tokens(static_row["central_name"], expected_central),
                        # Fteqnombre is the ficha/template title, not necessarily the plant name.
                        # The catalog entity_name is the actual central identity carried by metadata.
                        "metadata_entity_name": _has_expected_tokens(metadata_row["entity_name"], expected_central),
                        "static_company": _has_expected_tokens(static_row["company"], expected_company),
                        "metadata_company": _has_expected_tokens(metadata_row["company"], expected_company),
                        "source_hash_agrees": str(static_row["source_sha256"]) == str(metadata_row["source_sha256"]),
                        "source_file_agrees": str(static_row["source_file"]) == str(metadata_row["source_file"]),
                    }
                    failed_validation_checks = [
                        key for key, passed in validation_checks.items() if not passed
                    ]
                    if failed_validation_checks:
                        status = "HOLD_STATIC_IDENTITY_VALIDATION"
                        reason = "Central ficha consistency checks failed: " + ", ".join(failed_validation_checks)
                    else:
                        status = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
                        reason = (
                            "Exact configured documentary group-to-central ficha ID; static values "
                            "are central-level candidates only. Unit and measurement point remain unresolved."
                        )
                        series_to_mapping[str(row["source_series_id"])] = mapping
        elif len(matched) > 1:
            status = "HOLD_MULTIPLE_CENTRAL_MAPPINGS"
            reason = "More than one configured central mapping matched this series."

        out_row = dict(row)
        out_row.update({
            "static_bridge_status": status,
            "static_bridge_reason": reason,
            "candidate_central_element_id": (
                _as_int(mapping["central_element_id"], "central_element_id")
                if mapping is not None and status == "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
                else ""
            ),
            "static_central_name": "",
            "static_company": "",
            "static_ficha_id": "",
            "static_ficha_name": "",
            "static_source_file": "",
            "static_source_sha256": "",
            "static_ficha_status": "",
            "static_ficha_modified_raw": "",
            "static_ficha_validity_raw": "",
            "static_retrieved_at_utc": "",
            "static_validation_failed_checks": ";".join(failed_validation_checks),
            **{
                f"static_check__{key}": value
                for key, value in validation_checks.items()
            },
        })
        if out_row["candidate_central_element_id"] != "":
            central_id = int(out_row["candidate_central_element_id"])
            static_row = static_by_id[central_id]
            metadata_row = metadata_by_id[central_id]
            out_row.update({
                "static_central_name": static_row["central_name"],
                "static_company": static_row["company"],
                "static_ficha_id": static_row["ficha_id"],
                "static_ficha_name": metadata_row["ficha_name"],
                "static_source_file": static_row["source_file"],
                "static_source_sha256": static_row["source_sha256"],
                "static_ficha_status": metadata_row.get("ficha_status", ""),
                "static_ficha_modified_raw": metadata_row.get("ficha_modified_raw", ""),
                "static_ficha_validity_raw": metadata_row.get("ficha_validity_raw", ""),
                "static_retrieved_at_utc": metadata_row.get("retrieved_at_utc", ""),
            })
            for column in static.columns:
                if column not in STATIC_REQUIRED and column != "_central_id_int":
                    out_row[f"static_attribute__{column}"] = static_row[column]
        bridge_rows.append(out_row)

    bridge = pd.DataFrame(bridge_rows)
    bridge.to_csv(
        output / "P02_COES_series_central_static_bridge.csv",
        index=False,
        encoding="utf-8-sig",
    )

    # Keep the complete ListaEquipo/ListaGrupo records for the six candidate centrals.
    equipment_centrals = equipment.loc[
        equipment["entity_type"].astype(str).str.casefold().eq("central")
        & equipment["entity_id"].map(lambda x: _as_int(x, "equipment.entity_id")).isin(mapped_central_ids)
    ].copy()
    equipment_inventory_rows = []
    for row in equipment_centrals.to_dict("records"):
        item = dict(row)
        item["central_candidate_group"] = ""
        for group, rule_ids in group_to_rules.items():
            candidate_mapping = next(
                (mapping_by_rule[rule_id] for rule_id in rule_ids if rule_id in mapping_by_rule),
                None,
            )
            if candidate_mapping and _as_int(candidate_mapping["central_element_id"], "central_element_id") == _as_int(row["entity_id"], "equipment.entity_id"):
                item["central_candidate_group"] = group
                break
        equipment_inventory_rows.append(item)
    equipment_inventory = pd.DataFrame(equipment_inventory_rows)
    equipment_inventory.to_csv(
        output / "P02_COES_series_static_equipment_inventory.csv",
        index=False,
        encoding="utf-8-sig",
    )

    # Exact token hits only: candidate aliases are not promoted to official unit IDs.
    equipment_candidate_rows: list[dict[str, Any]] = []
    for series in identity.to_dict("records"):
        mapping = series_to_mapping.get(str(series["source_series_id"]))
        if mapping is None:
            continue
        central_id = _as_int(mapping["central_element_id"], "central_element_id")
        suffix = _series_suffix(str(series["source_series_label_candidate"]))
        if not suffix:
            continue
        candidates = equipment_centrals.loc[
            equipment_centrals["entity_id"].map(lambda x: _as_int(x, "equipment.entity_id")).eq(central_id)
        ]
        for equipment_row in candidates.to_dict("records"):
            if _match_equipment_suffix(suffix, equipment_row.get("Equiabrev"), equipment_row.get("Equinomb")):
                equipment_candidate_rows.append({
                    "source_series_id": series["source_series_id"],
                    "source_series_label_candidate": series["source_series_label_candidate"],
                    "candidate_suffix_alias": suffix,
                    "candidate_group": series["matched_candidate_group"],
                    "candidate_central_element_id": central_id,
                    "equipment_collection": equipment_row.get("collection", ""),
                    "equipment_row_index": equipment_row.get("row_index", ""),
                    "candidate_equicodi": equipment_row.get("Equicodi", ""),
                    "candidate_equiabrev": equipment_row.get("Equiabrev", ""),
                    "candidate_equinomb": equipment_row.get("Equinomb", ""),
                    "candidate_equipadre": equipment_row.get("Equipadre", ""),
                    "candidate_famcodi": equipment_row.get("Famcodi", ""),
                    "equipment_source_sha256": equipment_row.get("source_sha256", ""),
                    "status": "EXACT_LABEL_TOKEN_CANDIDATE_NOT_METER_VERIFIED",
                })
    equipment_candidates = pd.DataFrame(equipment_candidate_rows, columns=[
        "source_series_id", "source_series_label_candidate", "candidate_suffix_alias",
        "candidate_group", "candidate_central_element_id", "equipment_collection",
        "equipment_row_index", "candidate_equicodi", "candidate_equiabrev",
        "candidate_equinomb", "candidate_equipadre", "candidate_famcodi",
        "equipment_source_sha256", "status",
    ])
    equipment_candidates.to_csv(
        output / "P02_COES_series_equipment_label_candidates.csv",
        index=False,
        encoding="utf-8-sig",
    )

    status_counts = {
        str(key): int(value)
        for key, value in bridge["static_bridge_status"].value_counts().items()
    }
    validation_failure_counts: dict[str, int] = {}
    for value in bridge["static_validation_failed_checks"].astype(str):
        for check_name in (item for item in value.split(";") if item):
            validation_failure_counts[check_name] = validation_failure_counts.get(check_name, 0) + 1
    attached = bridge.loc[
        bridge["static_bridge_status"].eq("ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED")
    ]
    group_records = []
    for mapping in mappings:
        selected = attached.loc[
            attached["matched_rule_ids"].astype(str).str.split(";").map(
                lambda values: str(mapping["rule_id"]) in [v.strip() for v in values]
            )
        ]
        group_records.append({
            "rule_id": mapping["rule_id"],
            "candidate_group": mapping["candidate_group"],
            "central_element_id": _as_int(mapping["central_element_id"], "central_element_id"),
            "attached_series_count": int(len(selected)),
            "equipment_records": int(
                equipment_centrals["entity_id"].map(lambda x: _as_int(x, "equipment.entity_id"))
                .eq(_as_int(mapping["central_element_id"], "central_element_id")).sum()
            ),
            "exact_equipment_label_candidate_count": int(
                equipment_candidates["source_series_id"].isin(selected["source_series_id"]).sum()
            ),
        })
    group_summary = pd.DataFrame(group_records)
    group_summary.to_csv(
        output / "P02_COES_series_static_group_summary.csv",
        index=False,
        encoding="utf-8-sig",
    )

    manifest = {
        "dataset_id": "P02_COES_SERIES_CENTRAL_STATIC_BRIDGE",
        "status": (
            "CENTRAL_STATIC_CANDIDATES_ATTACHED_UNIT_AND_METER_IDENTITY_UNRESOLVED"
            if len(attached) else "NO_CENTRAL_STATIC_CANDIDATES_ATTACHED"
        ),
        "series_count": int(len(bridge)),
        "series_with_central_static_candidate": int(len(attached)),
        "series_without_central_static_join": int(len(bridge) - len(attached)),
        "bess_excluded_from_hydro_static_join": int(
            bridge["static_bridge_status"].eq("EXCLUDED_BESS_NO_HYDRO_STATIC_JOIN").sum()
        ),
        "static_centrals_with_equipment_rows": int(
            equipment_centrals["entity_id"].nunique()
        ),
        "central_equipment_rows": int(len(equipment_centrals)),
        "exact_equipment_label_token_candidate_rows": int(len(equipment_candidates)),
        "series_with_exact_equipment_label_candidate": int(
            equipment_candidates["source_series_id"].nunique()
        ),
        "generating_unit_identity_verified": False,
        "measurement_point_identity_verified": False,
        "measurement_boundary_verified": False,
        "engineering_unit_verified": False,
        "interval_statistic_verified": False,
        "daily_energy_derived": False,
        "static_predictors_authorized": False,
        "gold_authorized": False,
        "training_authorized": False,
        "matching_policy": "EXACT_CONFIGURED_GROUP_TO_CENTRAL_ID_PLUS_SOURCE_FICHA_VALIDATION; EQUIPMENT_LABEL_EXACT_TOKEN_ONLY",
        "status_counts": status_counts,
        "static_validation_failure_counts": validation_failure_counts,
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
                "path": str(output / name),
                "bytes": (output / name).stat().st_size,
                "sha256": _sha256(output / name),
            }
            for name in (
                "P02_COES_series_central_static_bridge.csv",
                "P02_COES_series_static_equipment_inventory.csv",
                "P02_COES_series_equipment_label_candidates.csv",
                "P02_COES_series_static_group_summary.csv",
            )
        },
        "limitations": [
            "Central-level static attributes are attached only as candidates; this is not a unit-level join.",
            "A series suffix is compared to equipment labels only as an exact token; no fuzzy matching is used.",
            "An equipment label candidate does not prove that the equipment is the physical meter or measurement boundary.",
            "The BESS series is not assigned hydro central static attributes.",
            "No MW-to-MWh conversion, daily target construction, Gold promotion or model training is authorized.",
        ],
    }
    manifest_path = output / "P02_COES_series_static_bridge_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_lines = [
        "# P02 — Cruce de series COES con fichas estáticas centrales",
        "",
        f"**Estado:** {manifest['status']}",
        f"**Series temporales revisadas:** {manifest['series_count']}",
        f"**Series con atributos estáticos centrales candidatos:** {manifest['series_with_central_static_candidate']}",
        f"**BESS excluido del cruce hidroeléctrico:** {manifest['bess_excluded_from_hydro_static_join']}",
        f"**Filas de equipos declaradas por COES en las fichas centrales:** {manifest['central_equipment_rows']}",
        f"**Candidatos por coincidencia exacta de sufijo en etiquetas de equipo:** {manifest['exact_equipment_label_token_candidate_rows']}",
        "",
        "## Diagnóstico de validación estática",
        "",
        "| Comprobación fallida | Registros afectados |",
        "|---|---:|",
        *(
            f"| {name} | {count} |"
            for name, count in sorted(validation_failure_counts.items())
        ),
        "",
        "| Regla | Grupo | ID ficha central candidato | Series adjuntadas | Filas ListaEquipo/ListaGrupo | Coincidencias exactas de etiqueta |",
        "|---|---|---:|---:|---:|---:|",
    ]
    report_lines.extend(
        f"| {r['rule_id']} | {r['candidate_group']} | {r['central_element_id']} | "
        f"{r['attached_series_count']} | {r['equipment_records']} | "
        f"{r['exact_equipment_label_candidate_count']} |"
        for r in group_records
    )
    report_lines.extend([
        "",
        "## Interpretación",
        "",
        "Los atributos estáticos se adjuntan a nivel de central mediante una regla documental explícita,",
        "validación de ID/nombre/empresa de ficha y concordancia SHA-256 entre tabla wide y metadata.",
        "No se asigna un ID oficial de unidad ni un punto de medición a la serie.",
        "",
        "Las coincidencias exactas de sufijo en Equiabrev/Equinomb son candidatos de revisión, no",
        "prueba de identidad de medidor. No se emplea fuzzy matching.",
        "",
        "BESS-YARUCAYA permanece separado y no recibe los atributos estáticos de la central hidroeléctrica.",
        "",
        "La unidad generadora, Ptomedicodi, frontera de medición, unidad física, estadístico,",
        "semántica temporal, target MWh/día, Gold y entrenamiento permanecen HOLD.",
    ])
    report_path = output / "P02_COES_series_static_bridge_report.md"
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
