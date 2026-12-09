"""Build unit-grain daily MWh candidate rows from explicit COES ficha bridges.

This promotes only the *association level* from series-header candidate to a
COES unit-ficha candidate. It does not identify Ptomedicodi, physical metering
boundary, historical target availability, or authorize the canonical Gold fact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ATTACHED_STATUS = "ATTACHED_CENTRAL_AND_UNIT_STATIC_CANDIDATES_POINT_METER_UNVERIFIED"


class UnitTargetCandidateError(ValueError):
    """The candidate target and its COES unit-ficha bridge are not consistent."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required input does not exist: {path}")
    return {
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _verify_record(path: Path, record: dict[str, Any], label: str) -> None:
    actual = _fingerprint(path)
    if actual["bytes"] != int(record.get("bytes", -1)) or actual["sha256"] != record.get("sha256"):
        raise UnitTargetCandidateError(f"{label} does not match its recorded byte count/SHA-256.")


def _verify_daily_candidate_manifest(
    daily_path: Path,
    manifest_path: Path,
    semantics_manifest_path: Path | None,
) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Daily candidate manifest is missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("dataset_id") != "P02_COES_DAILY_ENERGY_CANDIDATES":
        raise UnitTargetCandidateError("Unexpected daily candidate dataset_id.")
    if manifest.get("derivation_contract") != "P02_COES_DAILY_ENERGY_CANDIDATE_V2":
        raise UnitTargetCandidateError("Unsupported daily candidate derivation contract.")
    output_record = manifest.get("output") or {}
    _verify_record(daily_path, output_record, "Daily candidate CSV")
    if manifest.get("derived_rows", 0) <= 0:
        raise UnitTargetCandidateError("Daily candidate manifest has no derived MWh candidate rows.")
    derivation = manifest.get("derivation") or {}
    review_status = str(derivation.get("review_status") or manifest.get("semantics_status") or "")
    if review_status not in {"CORROBORATED_CANDIDATE", "VERIFIED"}:
        raise UnitTargetCandidateError(
            f"Daily candidate semantics are not admitted for unit-candidate export: {review_status!r}."
        )
    if semantics_manifest_path is not None:
        semantics = _fingerprint(semantics_manifest_path)
        expected_hash = derivation.get("semantics_manifest_sha256")
        if expected_hash != semantics["sha256"]:
            raise UnitTargetCandidateError("Semantics manifest SHA-256 differs from daily candidate derivation.")
    elif review_status == "CORROBORATED_CANDIDATE":
        raise UnitTargetCandidateError(
            "Pass --semantics-manifest so the corroborated evidence contract can be fingerprinted."
        )
    return manifest


def _verify_static_bridge_manifest(
    crosswalk_path: Path,
    manifest_path: Path,
) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Static-temporal manifest is missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("dataset_id") != "P02_COES_STATIC_TEMPORAL_CANDIDATE_PANEL":
        raise UnitTargetCandidateError("Unexpected static-temporal bridge dataset_id.")
    output_records = {
        str(item.get("path")): item for item in manifest.get("outputs", [])
    }
    record = output_records.get(crosswalk_path.name)
    if record is None:
        raise UnitTargetCandidateError("Static-temporal manifest does not register the unit crosswalk CSV.")
    _verify_record(crosswalk_path, record, "Unit crosswalk CSV")
    if manifest.get("physical_meter_identity_verified") is not False:
        raise UnitTargetCandidateError(
            "Static-temporal bridge unexpectedly claims physical meter identity; review its contract."
        )
    if manifest.get("gold_authorized") is not False or manifest.get("training_authorized") is not False:
        raise UnitTargetCandidateError("Static bridge must remain a candidate-only artifact.")

    input_records = manifest.get("input_files")
    if not isinstance(input_records, list):
        raise UnitTargetCandidateError(
            "Static-temporal manifest must preserve the input file list."
        )
    unit_record = next(
        (item for item in input_records if item.get("name") == "unit_identity_bridge"),
        None,
    )
    if unit_record is None:
        raise UnitTargetCandidateError(
            "Static-temporal build did not consume the exact COES unit identity bridge. "
            "Rebuild it after generating P02_COES_series_unit_static_bridge.csv."
        )
    unit_bridge_path = Path(str(unit_record.get("path", ""))).expanduser().resolve()
    _verify_record(unit_bridge_path, unit_record, "Exact COES unit identity bridge input")

    unit_manifest_path = unit_bridge_path.with_name(
        "P02_COES_series_unit_static_bridge_manifest.json"
    )
    if not unit_manifest_path.is_file():
        raise FileNotFoundError(
            f"Unit bridge manifest is missing: {unit_manifest_path}"
        )
    unit_manifest = json.loads(unit_manifest_path.read_text(encoding="utf-8"))
    if unit_manifest.get("dataset_id") != "P02_COES_SERIES_UNIT_STATIC_BRIDGE":
        raise UnitTargetCandidateError("Unexpected exact COES unit bridge dataset_id.")
    if int(unit_manifest.get("unit_ficha_id_required", -1)) != 32:
        raise UnitTargetCandidateError("Exact COES unit bridge did not require unit ficha ID 32.")
    if unit_manifest.get("physical_meter_identity_verified") is not False:
        raise UnitTargetCandidateError(
            "Exact unit bridge must keep physical meter identity unverified."
        )
    bridge_outputs = unit_manifest.get("output_files") or {}
    bridge_output = bridge_outputs.get(unit_bridge_path.name)
    if bridge_output is None:
        raise UnitTargetCandidateError(
            "Exact unit bridge manifest does not register its series bridge CSV."
        )
    _verify_record(unit_bridge_path, bridge_output, "Exact COES unit bridge CSV")
    return manifest, unit_bridge_path, unit_manifest


def _verify_exact_unit_associations(
    crosswalk: pd.DataFrame,
    unit_bridge_path: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    bridge = pd.read_csv(
        unit_bridge_path, low_memory=False, keep_default_na=False, encoding="utf-8-sig"
    )
    required = {
        "source_series_id",
        "unit_static_bridge_status",
        "candidate_central_element_id",
        "candidate_unit_element_id",
        "unit_validation_failed_checks",
        "candidate_unit_ficha_id",
    }
    missing = sorted(required - set(bridge.columns))
    if missing:
        raise UnitTargetCandidateError(
            f"Exact unit identity bridge is missing required validation fields: {missing}"
        )
    if bridge["source_series_id"].astype(str).duplicated().any():
        raise UnitTargetCandidateError("Exact unit identity bridge has duplicate series IDs.")
    crosswalk_ids = set(crosswalk["source_series_id"].astype(str))
    bridge_ids = set(bridge["source_series_id"].astype(str))
    if crosswalk_ids != bridge_ids:
        raise UnitTargetCandidateError(
            "Static crosswalk and exact unit identity bridge populations differ: "
            f"crosswalk_only={sorted(crosswalk_ids - bridge_ids)[:10]}, "
            f"bridge_only={sorted(bridge_ids - crosswalk_ids)[:10]}"
        )

    required_checks = [
        "unit_check__catalog_parent_matches_central",
        "unit_check__catalog_ficha_is_unit_32",
        "unit_check__catalog_equicodi_matches_unit_id",
        "unit_check__central_lista_equipo_unique",
        "unit_check__central_lista_equipo_parent_matches",
        "unit_check__central_lista_equipo_hash_matches_central_metadata",
        "unit_check__central_source_metadata_provenance_present",
        "unit_check__unit_static_row_exists",
        "unit_check__unit_metadata_row_exists",
        "unit_check__unit_static_ficha_is_32",
        "unit_check__unit_metadata_ficha_is_32",
        "unit_check__unit_metadata_parent_matches",
        "unit_check__unit_static_parent_matches",
        "unit_check__unit_source_hash_agrees",
        "unit_check__unit_source_file_agrees",
        "unit_check__unit_company_matches_expected",
        "unit_check__unit_metadata_name_matches_catalog",
        "unit_check__catalog_central_scope_present",
    ]
    absent_checks = sorted(set(required_checks) - set(bridge.columns))
    if absent_checks:
        raise UnitTargetCandidateError(
            "Exact unit identity bridge lacks its ficha/parent/hash check columns: "
            + ", ".join(absent_checks)
        )

    indexed = bridge.set_index(bridge["source_series_id"].astype(str), drop=False)
    crosswalk_indexed = crosswalk.set_index(crosswalk["source_series_id"].astype(str), drop=False)
    attached_ids = set(
        crosswalk.loc[
            crosswalk["static_bridge_status"].astype(str).eq(ATTACHED_STATUS),
            "source_series_id",
        ].astype(str)
    )
    verified_ids: set[str] = set()
    for series_id in sorted(attached_ids):
        unit_row = indexed.loc[series_id]
        static_row = crosswalk_indexed.loc[series_id]
        if str(unit_row["unit_static_bridge_status"]) != (
            "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
        ):
            raise UnitTargetCandidateError(
                f"Static-temporal crosswalk marks {series_id} attached, but exact unit bridge does not."
            )
        if str(unit_row["unit_validation_failed_checks"]).strip():
            raise UnitTargetCandidateError(
                f"Exact unit bridge has failed ficha/parent/hash checks for {series_id}: "
                f"{unit_row['unit_validation_failed_checks']}"
            )
        for check in required_checks:
            if str(unit_row[check]).strip().casefold() not in {"true", "1", "yes"}:
                raise UnitTargetCandidateError(
                    f"Exact unit bridge check {check} is not true for {series_id}."
                )
        if str(unit_row["candidate_unit_ficha_id"]).strip() != "32":
            raise UnitTargetCandidateError(
                f"Exact unit bridge ficha ID is not 32 for {series_id}."
            )
        for field in ("candidate_central_element_id", "candidate_unit_element_id"):
            if str(unit_row[field]).strip() != str(static_row[field]).strip():
                raise UnitTargetCandidateError(
                    f"COES {field} mismatch between static-temporal and exact unit bridge for {series_id}."
                )
        verified_ids.add(series_id)

    return bridge, {
        "exact_unit_bridge_path": str(unit_bridge_path),
        "series_population": len(bridge),
        "unit_ficha_id_required": 32,
        "series_with_exact_ficha_parent_hash_validation": len(verified_ids),
        "validated_series_ids": sorted(verified_ids),
        "matching_policy": "EXACT_SERIES_RULE_ALIAS_CENTRAL_PARENT_EQUICODI_FICHA32_METADATA_AND_RAW_SHA256",
    }


def build_unit_target_candidates(
    daily_candidates_path: str | Path,
    daily_manifest_path: str | Path,
    unit_crosswalk_path: str | Path,
    static_manifest_path: str | Path,
    output_dir: str | Path,
    semantics_manifest_path: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    daily_path = Path(daily_candidates_path).expanduser().resolve()
    daily_manifest_file = Path(daily_manifest_path).expanduser().resolve()
    crosswalk_path = Path(unit_crosswalk_path).expanduser().resolve()
    static_manifest_file = Path(static_manifest_path).expanduser().resolve()
    semantics_path = (
        Path(semantics_manifest_path).expanduser().resolve()
        if semantics_manifest_path is not None else None
    )
    destination = Path(output_dir).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)

    daily_manifest = _verify_daily_candidate_manifest(
        daily_path, daily_manifest_file, semantics_path
    )
    static_manifest, unit_bridge_path, unit_bridge_manifest = _verify_static_bridge_manifest(
        crosswalk_path, static_manifest_file
    )
    daily = pd.read_csv(daily_path, low_memory=False, keep_default_na=False, encoding="utf-8-sig")
    crosswalk = pd.read_csv(
        crosswalk_path, low_memory=False, keep_default_na=False, encoding="utf-8-sig"
    )
    unit_bridge, exact_unit_bridge_audit = _verify_exact_unit_associations(
        crosswalk, unit_bridge_path
    )

    required_daily = {
        "source_series_id", "source_series_label_candidate", "date",
        "generation_energy_mwh_candidate", "derivation_status",
        "gold_authorized", "training_authorized",
    }
    required_crosswalk = {
        "source_series_id", "source_series_label_candidate", "static_bridge_status",
        "candidate_central_element_id", "candidate_unit_element_id",
        "candidate_central_name", "candidate_unit_name", "candidate_unit_code",
        "candidate_company", "matched_rule_ids", "technology_candidate",
        "measurement_point_id", "physical_meter_identity_verified",
        "measurement_boundary_verified", "gold_authorized", "training_authorized",
    }
    missing_daily = sorted(required_daily - set(daily.columns))
    missing_crosswalk = sorted(required_crosswalk - set(crosswalk.columns))
    if missing_daily:
        raise UnitTargetCandidateError(f"Daily candidate CSV missing columns: {missing_daily}")
    if missing_crosswalk:
        raise UnitTargetCandidateError(f"Unit crosswalk CSV missing columns: {missing_crosswalk}")
    if daily.duplicated(["source_series_id", "date"]).any():
        raise UnitTargetCandidateError("Daily candidate CSV has duplicate source_series_id/date keys.")
    if crosswalk["source_series_id"].astype(str).duplicated().any():
        raise UnitTargetCandidateError("Static crosswalk has duplicate source_series_id keys.")

    daily_ids = set(daily["source_series_id"].astype(str))
    crosswalk_ids = set(crosswalk["source_series_id"].astype(str))
    if daily_ids != crosswalk_ids:
        raise UnitTargetCandidateError(
            "Daily candidate and unit-crosswalk populations differ: "
            f"daily_only={sorted(daily_ids - crosswalk_ids)[:10]}, "
            f"crosswalk_only={sorted(crosswalk_ids - daily_ids)[:10]}"
        )

    attached = crosswalk.loc[
        crosswalk["static_bridge_status"].astype(str).eq(ATTACHED_STATUS)
    ].copy()
    if attached.empty:
        raise UnitTargetCandidateError("No exact COES unit-ficha associations are available.")
    attached_ids = set(attached["source_series_id"].astype(str))
    if attached_ids != set(exact_unit_bridge_audit["validated_series_ids"]):
        raise UnitTargetCandidateError(
            "Not every attached static-temporal unit association was validated by the exact unit bridge."
        )
    if not attached["technology_candidate"].astype(str).str.upper().eq("HYDRO").all():
        raise UnitTargetCandidateError("Only HYDRO technology candidates may enter the unit target panel.")
    if not attached["measurement_point_id"].astype(str).str.strip().eq("").all():
        raise UnitTargetCandidateError(
            "The current bridge unexpectedly contains measurement point IDs; use a point-specific review path."
        )
    for field in ("physical_meter_identity_verified", "measurement_boundary_verified",
                  "gold_authorized", "training_authorized"):
        values = attached[field].astype(str).str.casefold()
        if not values.isin({"false", "0", "no"}).all():
            raise UnitTargetCandidateError(
                f"Attached unit crosswalk must preserve {field}=false; observed {sorted(values.unique())}."
            )

    for column in ("candidate_unit_element_id", "candidate_central_element_id"):
        numeric = pd.to_numeric(attached[column], errors="coerce")
        if numeric.isna().any() or numeric.le(0).any():
            raise UnitTargetCandidateError(f"Attached unit crosswalk contains invalid {column}.")
        attached[column] = numeric.astype("int64")

    duplicated_units = attached.loc[
        attached["candidate_unit_element_id"].duplicated(keep=False),
        ["source_series_id", "candidate_unit_element_id", "candidate_unit_name"],
    ]
    if not duplicated_units.empty:
        raise UnitTargetCandidateError(
            "More than one candidate series maps to the same COES unit. "
            "Resolve duplicate meter/boundary or aggregation before creating a unit target panel: "
            + duplicated_units.head(12).to_json(orient="records")
        )

    selected = daily.merge(
        attached,
        on="source_series_id",
        how="inner",
        suffixes=("_daily", "_crosswalk"),
        validate="many_to_one",
    )
    if selected.empty:
        raise UnitTargetCandidateError("No daily candidate rows intersect the exact unit bridge.")
    selected["generation_energy_mwh_candidate"] = pd.to_numeric(
        selected["generation_energy_mwh_candidate"], errors="coerce"
    )
    selected["candidate_unit_element_id"] = pd.to_numeric(
        selected["candidate_unit_element_id"], errors="raise"
    ).astype("int64")
    selected["candidate_central_element_id"] = pd.to_numeric(
        selected["candidate_central_element_id"], errors="raise"
    ).astype("int64")
    selected["canonical_unit_id"] = ""
    selected["canonical_plant_id"] = ""
    selected["measurement_point_id"] = ""
    selected["measurement_point_identity_status"] = "UNRESOLVED_POINT_SPECIFIC"
    selected["physical_measurement_boundary_status"] = "UNRESOLVED_PER_POINT"
    selected["unit_ficha_identity_status"] = "EXACT_SUFFIX_ALIAS_PARENT_FICHA32_HASH_VALIDATED_CANDIDATE"
    selected["target_semantics_status"] = daily_manifest.get("semantics_status", "CORROBORATED_CANDIDATE")
    selected["target_available_at"] = ""
    selected["target_available_at_status"] = "NOT_ESTABLISHED"
    selected["source_interval_unit"] = "MW"
    selected["target_unit_candidate"] = "MWh/day"
    selected["gold_authorized"] = False
    selected["training_authorized"] = False
    selected["admission_status"] = selected["generation_energy_mwh_candidate"].notna().map(
        lambda value: (
            "UNIT_GRAIN_MWH_CANDIDATE_POINT_BOUNDARY_AVAILABILITY_HOLD"
            if value else "HOLD_DAILY_INTERVAL_QUALITY_OR_COMPLETENESS"
        )
    )

    preferred = [
        "date", "operating_date_status", "source_series_id", "source_series_label_candidate_daily",
        "candidate_company", "candidate_central_element_id", "candidate_central_name",
        "candidate_unit_element_id", "candidate_unit_name", "candidate_unit_code",
        "matched_rule_ids", "generation_energy_mwh_candidate",
        "valid_interval_count_in_panel", "negative_intervals",
        "complete_96_unique_regular_valid_intervals", "derivation_status",
        "candidate_unit_source_file", "candidate_unit_source_sha256",
        "candidate_equicodi", "canonical_plant_id", "canonical_unit_id",
        "measurement_point_id", "measurement_point_identity_status",
        "physical_measurement_boundary_status", "unit_ficha_identity_status",
        "target_semantics_status", "target_available_at", "target_available_at_status",
        "source_interval_unit", "target_unit_candidate", "admission_status",
        "gold_authorized", "training_authorized",
    ]
    available_columns = [column for column in preferred if column in selected.columns]
    result_frame = selected[available_columns].copy()
    if "source_series_label_candidate_daily" in result_frame.columns:
        result_frame = result_frame.rename(
            columns={"source_series_label_candidate_daily": "source_series_label_candidate"}
        )
    result_frame = result_frame.sort_values(
        ["candidate_unit_element_id", "date"], kind="stable"
    ).reset_index(drop=True)
    output_path = destination / "coes_unit_daily_energy_candidates.csv"
    manifest_path = destination / "coes_unit_daily_energy_candidates_manifest.json"
    unit_bridge_manifest_path = unit_bridge_path.with_name(
        "P02_COES_series_unit_static_bridge_manifest.json"
    )
    input_records = {
        "daily_candidates": _fingerprint(daily_path),
        "daily_candidate_manifest": _fingerprint(daily_manifest_file),
        "unit_crosswalk": _fingerprint(crosswalk_path),
        "static_temporal_manifest": _fingerprint(static_manifest_file),
        "unit_identity_bridge": _fingerprint(unit_bridge_path),
        "unit_identity_bridge_manifest": _fingerprint(unit_bridge_manifest_path),
        **({"semantics_manifest": _fingerprint(semantics_path)} if semantics_path else {}),
    }
    if output_path.exists() or manifest_path.exists():
        if output_path.is_file() and manifest_path.is_file() and not force:
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
            output_record = cached.get("output") or {}
            if (
                cached.get("input_files") == input_records
                and output_path.stat().st_size == int(output_record.get("bytes", -1))
                and sha256_file(output_path) == output_record.get("sha256")
            ):
                cached["status"] = "REUSED_VALID_CACHE"
                cached["output_path"] = str(output_path)
                cached["manifest_path"] = str(manifest_path)
                return cached
        if not force:
            raise FileExistsError(
                "Unit candidate output exists but its inputs/output checksums changed; "
                "preserve it and rerun with --force after reviewing."
            )
    result_frame.to_csv(output_path, index=False, na_rep="", encoding="utf-8-sig")
    output_record = {
        "path": output_path.name,
        "bytes": output_path.stat().st_size,
        "sha256": sha256_file(output_path),
    }
    result = {
        "dataset_id": "P02_COES_UNIT_DAILY_ENERGY_CANDIDATES",
        "status": "UNIT_GRAIN_MWH_CANDIDATES_BUILT_GOLD_HOLD",
        "rows": int(len(result_frame)),
        "derived_rows": int(result_frame["generation_energy_mwh_candidate"].notna().sum()),
        "held_rows": int(result_frame["generation_energy_mwh_candidate"].isna().sum()),
        "series_count": int(result_frame["source_series_id"].nunique()),
        "unique_coes_units": int(result_frame["candidate_unit_element_id"].nunique()),
        "unique_coes_centrals": int(result_frame["candidate_central_element_id"].nunique()),
        "candidate_dates": {
            "start": str(result_frame["date"].min()),
            "end": str(result_frame["date"].max()),
        },
        "measurement_point_identity_verified": False,
        "measurement_boundary_verified": False,
        "target_available_at_established": False,
        "gold_authorized": False,
        "training_authorized": False,
        "input_files": input_records,
        "upstream_semantics": {
            "review_status": daily_manifest.get("semantics_status"),
            "derivation": daily_manifest.get("derivation"),
        },
        "upstream_unit_bridge": {
            "series_count": static_manifest.get("series_count"),
            "series_with_unit_static_candidate": static_manifest.get("unit_static_candidate_series"),
            "unique_units_joined": static_manifest.get("unique_units_joined"),
            **exact_unit_bridge_audit,
            "unit_bridge_manifest_sha256": sha256_file(unit_bridge_manifest_path),
            "unit_bridge_manifest_path": str(unit_bridge_manifest_path),
            "matching_policy": exact_unit_bridge_audit["matching_policy"],
        },
        "output": output_record,
        "limitations": [
            "Series-to-unit candidate identity is admitted only when the separate exact unit bridge records ficha 32, COES Equicodi/Equipadre parentage, metadata consistency and source RAW SHA-256 checks. The static-temporal crosswalk is compared to those exact unit/central IDs. This still does not identify Ptomedicodi.",
            "The 15-minute interval-power to MWh/day conversion is an empirically corroborated portal candidate, not a point-specific metrological certificate.",
            "PR-20 defines several possible physical metering locations; the selected point/boundary for each row is unresolved.",
            "No historical target availability timestamp or revision-vintage policy is established.",
            "No unit rows are promoted to canonical Gold or model training.",
        ],
    }
    manifest_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        **result,
        "output_path": str(output_path),
        "manifest_path": str(manifest_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--daily-candidates",
        type=Path,
        default=Path("data/processed/coes_interval_silver_2018_2026/coes_daily_energy_candidates.csv"),
    )
    parser.add_argument(
        "--daily-manifest",
        type=Path,
        default=Path("data/processed/coes_interval_silver_2018_2026/coes_daily_energy_candidates_manifest.json"),
    )
    parser.add_argument(
        "--unit-crosswalk",
        type=Path,
        default=Path("data/processed/coes_static_temporal_bridge_2018_2026/P02_COES_series_static_candidate_crosswalk.csv"),
    )
    parser.add_argument(
        "--static-manifest",
        type=Path,
        default=Path("data/processed/coes_static_temporal_bridge_2018_2026/P02_COES_static_temporal_candidate_manifest.json"),
    )
    parser.add_argument(
        "--semantics-manifest",
        type=Path,
        default=Path("configs/coes_interval_semantics.corroborated.yaml"),
    )
    parser.add_argument("--force", action="store_true", help="Rebuild even when output hashes match.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/processed/coes_unit_target_candidates_2018_2026"),
    )
    args = parser.parse_args(argv)
    report = build_unit_target_candidates(
        args.daily_candidates,
        args.daily_manifest,
        args.unit_crosswalk,
        args.static_manifest,
        args.output_dir,
        args.semantics_manifest,
        force=args.force,
    )
    print(json.dumps({
        "status": report["status"],
        "rows": report["rows"],
        "derived_rows": report["derived_rows"],
        "held_rows": report["held_rows"],
        "series_count": report["series_count"],
        "unique_coes_units": report["unique_coes_units"],
        "unique_coes_centrals": report["unique_coes_centrals"],
        "output": report["output_path"],
        "manifest": report["manifest_path"],
        "measurement_point_identity_verified": report["measurement_point_identity_verified"],
        "measurement_boundary_verified": report["measurement_boundary_verified"],
        "target_available_at_established": report["target_available_at_established"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
