"""Join COES static ficha snapshots to documented temporal-series candidates.

Joins are by configured COES central/unit IDs. No fuzzy label matching is used.
The output is a research candidate panel; current fiche snapshots are not promoted
as historically available predictors, and series IDs are not treated as meter IDs.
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
    "source_series_id", "source_series_label_candidate", "matched_candidate_group",
    "matched_rule_ids", "technology_candidate",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def _read_csv(path: Path, required: set[str], label: str) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    frame = pd.read_csv(path, low_memory=False, keep_default_na=False, encoding="utf-8-sig")
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")
    return frame


def _read_yaml(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid YAML mapping: {path}")
    return payload


def _parse_rule_ids(value: Any) -> list[str]:
    return sorted({item.strip() for item in str(value or "").split(";") if item.strip()})


def _suffix(label: str) -> str:
    return label.rsplit("-", 1)[-1].strip().upper() if "-" in label else ""


def _cache_valid(manifest_path: Path, output_dir: Path, input_records: list[dict[str, Any]]) -> bool:
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("input_files") != input_records:
            return False
        for item in manifest.get("outputs", []):
            path = output_dir / item["path"]
            if (not path.is_file() or path.stat().st_size != item["bytes"]
                    or sha256_file(path) != item["sha256"]):
                return False
        return bool(manifest.get("outputs"))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False


def _input_record(name: str, path: Path) -> dict[str, Any]:
    return {"name": name, "path": str(path), "bytes": path.stat().st_size,
            "sha256": sha256_file(path)}


def build_static_temporal_candidate_panel(
    identity_review_path: str | Path,
    central_dimension_path: str | Path,
    unit_dimension_path: str | Path,
    central_mapping_path: str | Path,
    unit_mapping_path: str | Path,
    output_dir: str | Path,
    daily_target_path: str | Path | None = None,
    unit_identity_bridge_path: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Attach central/unit ficha attributes to series and daily target candidates."""
    repository_root = Path(__file__).resolve().parents[3]
    paths = {
        "identity_review": Path(identity_review_path).expanduser().resolve(),
        "central_dimension": Path(central_dimension_path).expanduser().resolve(),
        "unit_dimension": Path(unit_dimension_path).expanduser().resolve(),
        "central_mapping": Path(central_mapping_path).expanduser().resolve(),
        "unit_mapping": Path(unit_mapping_path).expanduser().resolve(),
        "builder_module": Path(__file__).resolve(),
        "builder_cli": repository_root / "scripts/build_coes_static_temporal_bridge.py",
    }
    if daily_target_path:
        target = Path(daily_target_path).expanduser().resolve()
        if target.is_file():
            paths["daily_target"] = target
    if unit_identity_bridge_path:
        unit_bridge_path = Path(unit_identity_bridge_path).expanduser().resolve()
        if unit_bridge_path.is_file():
            paths["unit_identity_bridge"] = unit_bridge_path
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "P02_COES_static_temporal_candidate_manifest.json"
    inputs = [_input_record(name, path) for name, path in paths.items()]
    if not force and _cache_valid(manifest_path, output, inputs):
        cached = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {**cached, "status": "REUSED_VALID_CACHE", "cache_hit": True,
                "output_dir": str(output)}

    identity = _read_csv(paths["identity_review"], IDENTITY_REQUIRED, "identity review")
    centrals = _read_csv(paths["central_dimension"], {"central_element_id", "central_name", "company", "consultation_datetime"}, "central dimension")
    units = _read_csv(paths["unit_dimension"], {"unit_element_id", "central_element_id", "unit_name", "unit_code_candidate", "consultation_datetime"}, "unit dimension")
    if identity["source_series_id"].astype(str).duplicated().any():
        raise ValueError("Identity review contains duplicate source_series_id values.")
    if centrals["central_element_id"].astype(str).duplicated().any():
        raise ValueError("Central dimension contains duplicate central_element_id values.")
    if units["unit_element_id"].astype(str).duplicated().any():
        raise ValueError("Unit dimension contains duplicate unit_element_id values.")
    centrals["central_element_id_int"] = pd.to_numeric(centrals["central_element_id"], errors="raise").astype(int)
    units["central_element_id_int"] = pd.to_numeric(units["central_element_id"], errors="raise").astype(int)
    units["unit_element_id_int"] = pd.to_numeric(units["unit_element_id"], errors="raise").astype(int)

    central_config = _read_yaml(paths["central_mapping"])
    unit_config = _read_yaml(paths["unit_mapping"])
    central_rules = {str(item["rule_id"]): item for item in central_config.get("mappings", [])}
    unit_rules = {str(item["rule_id"]): item for item in unit_config.get("mappings", [])}
    if set(central_rules) != set(unit_rules):
        raise ValueError("Central and unit mapping rule IDs must match exactly.")
    central_by_id = {int(row["central_element_id_int"]): row for row in centrals.to_dict("records")}
    central_feature_cols = [col for col in centrals.columns if col.startswith("central__")]
    unit_feature_cols = [col for col in units.columns if col.startswith("unit__")]
    unit_by_central: dict[int, list[dict[str, Any]]] = {}
    for row in units.to_dict("records"):
        unit_by_central.setdefault(int(row["central_element_id_int"]), []).append(row)
    unit_bridge_by_series: dict[str, dict[str, Any]] = {}
    if "unit_identity_bridge" in paths:
        unit_bridge = _read_csv(
            paths["unit_identity_bridge"],
            {"source_series_id", "source_series_label_candidate", "matched_candidate_group", "matched_rule_ids",
             "unit_static_bridge_status", "candidate_central_element_id", "candidate_unit_element_id"},
            "existing COES unit identity bridge",
        )
        if unit_bridge["source_series_id"].astype(str).duplicated().any():
            raise ValueError("Existing COES unit identity bridge contains duplicate series IDs.")
        identity_ids = set(identity["source_series_id"].astype(str))
        bridge_ids = set(unit_bridge["source_series_id"].astype(str))
        if not bridge_ids.issubset(identity_ids):
            raise ValueError("Existing COES unit identity bridge contains series absent from identity review.")
        identity_by_series = {
            str(row["source_series_id"]): row
            for row in identity.to_dict("records")
        }
        unit_bridge_by_series = {}
        for bridge_row in unit_bridge.to_dict("records"):
            series_id = str(bridge_row["source_series_id"])
            identity_row = identity_by_series[series_id]
            for field in ("source_series_label_candidate", "matched_candidate_group", "matched_rule_ids"):
                if str(bridge_row.get(field, "")) != str(identity_row.get(field, "")):
                    raise ValueError(
                        f"Stale unit identity bridge for {series_id}: {field} differs from current identity review."
                    )
            unit_bridge_by_series[series_id] = bridge_row

    crosswalk_rows: list[dict[str, Any]] = []
    feature_rows: list[dict[str, Any]] = []
    for series in identity.to_dict("records"):
        series_id = str(series["source_series_id"])
        label = str(series["source_series_label_candidate"])
        rule_ids = _parse_rule_ids(series["matched_rule_ids"])
        technology = str(series["technology_candidate"]).upper()
        group = str(series["matched_candidate_group"])
        status = "HOLD_NO_UNIQUE_DOCUMENTARY_RULE"
        reason = "No unique explicit documentary series rule."
        central_id: int | None = None
        unit_id: int | None = None
        central_row: dict[str, Any] = {}
        unit_row: dict[str, Any] = {}
        alias = ""

        if technology == "BESS" or "YARUCAYA_BESS" in rule_ids:
            status = "EXCLUDED_BESS_NO_HYDRO_STATIC_JOIN"
            reason = "BESS is kept outside the hydro static dimension."
        elif len(rule_ids) == 1 and rule_ids[0] in central_rules:
            rule_id = rule_ids[0]
            central_rule = central_rules[rule_id]
            unit_rule = unit_rules[rule_id]
            expected_group = str(central_rule["candidate_group"])
            expected_id = int(central_rule["central_element_id"])
            if group != expected_group or str(unit_rule["candidate_group"]) != expected_group:
                status = "HOLD_RULE_GROUP_CONFLICT"
                reason = "Series group differs from the explicit central/unit mapping."
            elif expected_id not in central_by_id:
                status = "HOLD_CENTRAL_ID_NOT_IN_STATIC_CSV"
                reason = f"Mapped central element ID {expected_id} is absent from the CSV dimension."
            else:
                candidate_central = central_by_id[expected_id]
                company_norm = normalize(candidate_central.get("company", ""))
                name_norm = normalize(candidate_central.get("central_name", ""))
                expected_company_tokens = [normalize(token) for token in central_rule.get("expected_company_tokens", [])]
                expected_central_tokens = [normalize(token) for token in central_rule.get("expected_central_tokens", [])]
                metadata_ok = all(token in company_norm for token in expected_company_tokens) and all(token in name_norm for token in expected_central_tokens)
                if not metadata_ok:
                    status = "HOLD_CENTRAL_METADATA_CONFLICT"
                    reason = "CSV central name/company does not satisfy configured identity tokens."
                else:
                    central_id = expected_id
                    central_row = candidate_central
                    status = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_UNRESOLVED"
                    reason = "Central ID, ficha name and company match the explicit rule; unit remains unresolved."
                    if technology == "HYDRO":
                        existing = unit_bridge_by_series.get(series_id, {})
                        existing_status = str(existing.get("unit_static_bridge_status", ""))
                        if existing_status == "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED":
                            existing_central = int(existing["candidate_central_element_id"])
                            existing_unit = int(existing["candidate_unit_element_id"])
                            exact_matches = [
                                row for row in unit_by_central.get(expected_id, [])
                                if int(row["unit_element_id_int"]) == existing_unit
                            ]
                            if existing_central == expected_id and len(exact_matches) == 1:
                                unit_row = exact_matches[0]
                                unit_id = existing_unit
                                alias = str(existing.get("candidate_unit_alias", unit_row.get("unit_code_candidate", "")))
                                status = "ATTACHED_CENTRAL_AND_UNIT_STATIC_CANDIDATES_POINT_METER_UNVERIFIED"
                                reason = "Previously validated exact COES unit ID/parent bridge joined to the ficha CSV by unit element ID; point/meter/boundary remain unverified."
                            else:
                                status = "HOLD_EXISTING_UNIT_ID_NOT_IN_MATCHED_CENTRAL_CSV"
                                reason = "Existing unit bridge COES ID is not present under the mapped central in the CSV dimension."
                        else:
                            suffix = _suffix(label)
                            aliases = [a for a in unit_rule.get("series_to_unit_alias", []) if normalize(a.get("series_suffix")) == normalize(suffix)]
                            if len(aliases) == 1:
                                alias = str(aliases[0]["unit_alias"])
                                alias_norm = normalize(alias)
                                scoped = unit_by_central.get(expected_id, [])
                                matches = [row for row in scoped if normalize(row.get("unit_code_candidate", "")) == alias_norm]
                                if len(matches) == 1:
                                    unit_row = matches[0]
                                    unit_id = int(unit_row["unit_element_id_int"])
                                    status = "ATTACHED_CENTRAL_AND_UNIT_STATIC_CANDIDATES_POINT_METER_UNVERIFIED"
                                    reason = "Exact configured series suffix, central parent, unit code and COES unit ID matched; point/meter/boundary remain unverified."
                                elif len(matches) > 1:
                                    status = "HOLD_AMBIGUOUS_UNIT_ALIAS_IN_STATIC_CSV"
                                    reason = f"Exact unit alias {alias!r} matched {len(matches)} CSV unit rows."
                                else:
                                    status = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_ALIAS_NOT_FOUND"
                                    reason = f"Central attached; exact unit alias {alias!r} not found under central {expected_id}."
                            else:
                                status = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_SUFFIX_NOT_CONFIGURED"
                                reason = f"Central attached; no unique explicit alias for temporal suffix {suffix!r}."

        base = {
            "source_series_id": series_id,
            "source_series_label_candidate": label,
            "matched_candidate_group": group,
            "matched_rule_ids": ";".join(rule_ids),
            "technology_candidate": technology,
            "static_bridge_status": status,
            "static_bridge_reason": reason,
            "candidate_central_element_id": central_id if central_id is not None else "",
            "candidate_central_name": central_row.get("central_name", ""),
            "candidate_company": central_row.get("company", ""),
            "candidate_unit_element_id": unit_id if unit_id is not None else "",
            "candidate_unit_name": unit_row.get("unit_name", ""),
            "candidate_unit_code": alias,
            "central_static_reference_date": central_row.get("consultation_datetime", ""),
            "unit_static_reference_date": unit_row.get("consultation_datetime", ""),
            "static_snapshot_asof_status": "CURRENT_SNAPSHOT_HISTORICAL_VINTAGE_UNVERIFIED" if central_row or unit_row else "NOT_ATTACHED",
            "static_predictors_authorized": False,
            "measurement_point_id": "",
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "engineering_unit_verified": False,
            "interval_statistic_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        }
        crosswalk_rows.append(base)
        features = dict(base)
        features.update({col: central_row.get(col, "") for col in central_feature_cols})
        features.update({col: unit_row.get(col, "") for col in unit_feature_cols})
        feature_rows.append(features)

    crosswalk = pd.DataFrame(crosswalk_rows)
    features = pd.DataFrame(feature_rows)
    crosswalk_path = output / "P02_COES_series_static_candidate_crosswalk.csv"
    features_path = output / "P02_COES_series_static_candidate_features.csv"
    crosswalk.to_csv(crosswalk_path, index=False, encoding="utf-8-sig")
    features.to_csv(features_path, index=False, encoding="utf-8-sig")
    output_records = []
    for path in (crosswalk_path, features_path):
        output_records.append({"path": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path)})

    target_result: dict[str, Any] = {"status": "SKIPPED_NO_DAILY_TARGET_CANDIDATES"}
    if "daily_target" in paths:
        target_frame = pd.read_csv(paths["daily_target"], low_memory=False, keep_default_na=False, encoding="utf-8-sig")
        required_target = {"source_series_id", "date", "generation_energy_mwh_candidate"}
        missing_target = sorted(required_target - set(target_frame.columns))
        if missing_target:
            raise ValueError(f"Daily target candidate file missing columns: {missing_target}")
        if target_frame.duplicated(["source_series_id", "date"]).any():
            raise ValueError("Daily target candidates contain duplicate source-series/date keys.")
        panel = target_frame.merge(features, on="source_series_id", how="left", validate="many_to_one")
        panel_path = output / "P02_COES_static_target_candidate_panel.csv.gz"
        panel.to_csv(panel_path, index=False, compression="gzip", encoding="utf-8-sig")
        target_result = {
            "status": "CANDIDATE_PANEL_BUILT_NOT_GOLD",
            "rows": int(len(panel)),
            "target_candidate_nonmissing_rows": int(pd.to_numeric(panel["generation_energy_mwh_candidate"], errors="coerce").notna().sum()),
            "series_count": int(panel["source_series_id"].nunique()),
            "central_count": int(panel["candidate_central_element_id"].replace("", pd.NA).nunique()),
            "output": panel_path.name,
        }
        output_records.append({"path": panel_path.name, "bytes": panel_path.stat().st_size, "sha256": sha256_file(panel_path)})

    status_counts = {str(k): int(v) for k, v in crosswalk["static_bridge_status"].value_counts().items()}
    manifest = {
        "dataset_id": "P02_COES_STATIC_TEMPORAL_CANDIDATE_PANEL",
        "status": "STATIC_SNAPSHOT_JOINED_TO_TEMPORAL_CANDIDATES_NOT_GOLD",
        "series_count": int(len(crosswalk)),
        "central_static_candidate_series": int(crosswalk["candidate_central_element_id"].astype(str).ne("").sum()),
        "unit_static_candidate_series": int(crosswalk["candidate_unit_element_id"].astype(str).ne("").sum()),
        "unique_centrals_joined": int(crosswalk["candidate_central_element_id"].replace("", pd.NA).nunique()),
        "unique_units_joined": int(crosswalk["candidate_unit_element_id"].replace("", pd.NA).nunique()),
        "status_counts": status_counts,
        "central_feature_columns": len(central_feature_cols),
        "unit_feature_columns": len(unit_feature_cols),
        "daily_target_panel": target_result,
        "input_files": inputs,
        "outputs": output_records,
        "physical_meter_identity_verified": False,
        "measurement_point_identity_verified": False,
        "measurement_boundary_verified": False,
        "engineering_unit_verified": False,
        "interval_statistic_verified": False,
        "static_predictors_authorized": False,
        "gold_authorized": False,
        "training_authorized": False,
        "policy": "EXACT_CONFIGURED_RULES_AND_COES_ELEMENT_IDS; NO_FUZZY_MATCH; SNAPSHOT_VINTAGE_NOT_PROJECTED_BACKWARD; BESS_EXCLUDED_FROM_HYDRO_STATIC_JOIN",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**manifest, "status": "BUILT", "cache_hit": False, "output_dir": str(output)}
