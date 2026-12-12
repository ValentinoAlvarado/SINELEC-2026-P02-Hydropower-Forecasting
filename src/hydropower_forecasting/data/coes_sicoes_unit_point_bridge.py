"""Build conservative COES temporal-series to SICOES meter-point candidates.

This module compares exact documentary company/central/unit identities already
attached by the COES unit-ficha bridge with the local SICOES daily-profile
inventory. The SICOES source column is retained as a candidate identifier only:
this output is not a verified Ptomedicodi crosswalk and never authorizes Gold.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd


ATTACHED_STATUS = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"
UNIT_BRIDGE_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "technology_candidate",
    "unit_static_bridge_status",
    "candidate_central_element_id",
    "candidate_unit_element_id",
    "candidate_unit_name",
    "candidate_unit_alias",
    "candidate_unit_company",
}
SICOES_REQUIRED = {
    "measurement_date",
    "measurement_point",
    "company",
    "central",
    "unit",
    "reported_total_energy_active_mwh",
    "source_files",
    "source_sha256s",
    "interval_count",
    "valid_interval_count",
    "profile_complete",
    *{f"source_slot_{index:02d}" for index in range(1, 97)},
}


class SicoesPointCandidateError(ValueError):
    """The local candidate bridge inputs do not satisfy the expected contract."""


def normalize_identity(value: Any) -> str:
    """Normalize a token for exact equality only; this is not fuzzy matching."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required SICOES candidate input is missing: {path}")
    return {
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _read_csv(path: Path, required: set[str], label: str) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Required {label} does not exist: {path}")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, low_memory=False)
    missing = sorted(required - set(frame.columns))
    if missing:
        raise SicoesPointCandidateError(
            f"{label} misses required columns: {missing}"
        )
    return frame


def _truthy(value: Any) -> bool:
    return str(value).strip().casefold() in {"true", "1", "yes", "y"}


def _identity_key(company: Any, central: Any, unit: Any) -> tuple[str, str, str]:
    return (
        normalize_identity(company),
        normalize_identity(central),
        normalize_identity(unit),
    )


def _safe_positive_point(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text or not re.fullmatch(r"\d+(?:\.0+)?", text):
        return None
    numeric = int(float(text))
    if numeric <= 0:
        return None
    return str(numeric)


def _summarize_profiles(group: pd.DataFrame) -> dict[str, Any]:
    dates = pd.to_datetime(group["measurement_date"], errors="coerce")
    totals = pd.to_numeric(
        group["reported_total_energy_active_mwh"], errors="coerce"
    )
    interval_count = pd.to_numeric(group["interval_count"], errors="coerce")
    valid_count = pd.to_numeric(group["valid_interval_count"], errors="coerce")
    points = sorted({
        point for point in (
            _safe_positive_point(value) for value in group["measurement_point"]
        ) if point is not None
    })
    source_headers = sorted({
        str(value).strip()
        for value in group.get(
            "measurement_point_source_header",
            pd.Series(["LEGACY_HEADER_NOT_PRESERVED"] * len(group), index=group.index),
        )
        if str(value).strip()
    })
    identifier_types = sorted({
        str(value).strip()
        for value in group.get(
            "measurement_point_identifier_type",
            pd.Series(["UNVERIFIED_LEGACY_PROFILE_SCHEMA"] * len(group), index=group.index),
        )
        if str(value).strip()
    })
    source_header = source_headers[0] if len(source_headers) == 1 else "MIXED_SOURCE_HEADERS"
    identifier_type = (
        identifier_types[0] if len(identifier_types) == 1 else "MIXED_IDENTIFIER_TYPES"
    )
    source_files = sorted({
        item.strip()
        for value in group["source_files"].astype(str)
        for item in value.split(";")
        if item.strip()
    })
    source_hashes = sorted({
        item.strip().lower()
        for value in group["source_sha256s"].astype(str)
        for item in value.split(";")
        if re.fullmatch(r"[0-9a-fA-F]{64}", item.strip())
    })
    complete = group["profile_complete"].map(_truthy)

    return {
        "sicoes_measurement_point_source_header": source_header,
        "sicoes_measurement_point_identifier_type": identifier_type,
        "sicoes_measurement_point_values_json": json.dumps(points, separators=(",", ":")),
        "sicoes_measurement_point_count": str(len(points)),
        "sicoes_profile_rows": str(int(len(group))),
        "sicoes_distinct_profile_dates": str(int(dates.nunique())),
        "sicoes_profile_start": (
            dates.min().date().isoformat() if dates.notna().any() else ""
        ),
        "sicoes_profile_end": (
            dates.max().date().isoformat() if dates.notna().any() else ""
        ),
        "sicoes_complete_96_slot_profiles": str(
            int(((interval_count == 96) & (valid_count == 96)).sum())
        ),
        "sicoes_profile_complete_rows": str(int(complete.sum())),
        "sicoes_reported_total_missing_rows": str(int(totals.isna().sum())),
        "sicoes_reported_total_zero_rows": str(int(totals.eq(0).sum())),
        "sicoes_reported_total_positive_rows": str(int(totals.gt(0).sum())),
        "sicoes_reported_total_negative_rows": str(int(totals.lt(0).sum())),
        "sicoes_source_files_json": json.dumps(source_files, ensure_ascii=False),
        "sicoes_source_sha256s_json": json.dumps(source_hashes),
    }


def build_sicoes_unit_point_candidates(
    unit_bridge_path: str | Path,
    sicoes_profiles_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    unit_path = Path(unit_bridge_path).expanduser().resolve()
    profiles_path = Path(sicoes_profiles_path).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    unit = _read_csv(unit_path, UNIT_BRIDGE_REQUIRED, "COES unit-ficha bridge")
    # The producer's real output carries the parent-ficha label as
    # static_central_name. Accept the explicit normalized field too for
    # compatibility with standalone fixtures/older hand-built inputs.
    if not {
        "candidate_central_name",
        "static_central_name",
    }.intersection(unit.columns):
        raise SicoesPointCandidateError(
            "COES unit-ficha bridge requires one central-name field: "
            "'static_central_name' (producer schema) or "
            "'candidate_central_name' (normalized schema)."
        )
    if "static_central_name" in unit.columns:
        static_name = unit["static_central_name"].astype(str).str.strip()
        if "candidate_central_name" not in unit.columns:
            unit["candidate_central_name"] = static_name
        else:
            candidate_name = unit["candidate_central_name"].astype(str).str.strip()
            unit["candidate_central_name"] = candidate_name.mask(
                candidate_name.eq(""), static_name
            )
    profiles = _read_csv(sicoes_profiles_path, SICOES_REQUIRED, "SICOES recovered daily profiles")

    if unit["source_series_id"].astype(str).duplicated().any():
        raise SicoesPointCandidateError("COES unit bridge contains duplicate source_series_id.")
    if profiles.empty:
        raise SicoesPointCandidateError("SICOES profile file contains no rows.")

    profiles = profiles.copy()
    profiles["_identity_key"] = [
        _identity_key(company, central, unit_name)
        for company, central, unit_name in zip(
            profiles["company"], profiles["central"], profiles["unit"]
        )
    ]
    profile_groups: dict[tuple[str, str, str], pd.DataFrame] = {
        key: group.copy()
        for key, group in profiles.groupby("_identity_key", sort=True)
    }

    candidate_groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    candidate_keys: dict[str, tuple[str, str, str]] = {}
    for row in unit.to_dict("records"):
        if str(row["unit_static_bridge_status"]).strip() != ATTACHED_STATUS:
            continue
        if str(row["technology_candidate"]).strip().upper() != "HYDRO":
            continue
        # Only the explicitly configured unit alias is used for the exact join.
        key = _identity_key(
            row["candidate_unit_company"],
            row["candidate_central_name"],
            row["candidate_unit_alias"],
        )
        candidate_keys[str(row["source_series_id"])] = key
        candidate_groups[key].append(str(row["source_series_id"]))

    rows: list[dict[str, Any]] = []
    for source in unit.to_dict("records"):
        source_id = str(source["source_series_id"])
        status = "HOLD_NO_UNIT_STATIC_CANDIDATE"
        reason = "No exact COES unit-ficha candidate is attached to this series."
        profile_summary: dict[str, Any] = {
            "sicoes_measurement_point_source_header": "",
            "sicoes_measurement_point_identifier_type": "",
            "sicoes_measurement_point_values_json": "",
            "sicoes_measurement_point_count": "",
            "sicoes_profile_rows": "",
            "sicoes_distinct_profile_dates": "",
            "sicoes_profile_start": "",
            "sicoes_profile_end": "",
            "sicoes_complete_96_slot_profiles": "",
            "sicoes_profile_complete_rows": "",
            "sicoes_reported_total_missing_rows": "",
            "sicoes_reported_total_zero_rows": "",
            "sicoes_reported_total_positive_rows": "",
            "sicoes_reported_total_negative_rows": "",
            "sicoes_source_files_json": "",
            "sicoes_source_sha256s_json": "",
        }
        measurement_point = ""
        matched_profile_company = ""
        matched_profile_central = ""
        matched_profile_unit = ""

        if str(source["unit_static_bridge_status"]).strip() == ATTACHED_STATUS:
            if str(source["technology_candidate"]).strip().upper() != "HYDRO":
                status = "EXCLUDED_NON_HYDRO_TECHNOLOGY"
                reason = "The unit-ficha candidate is not classified as HYDRO."
            else:
                key = candidate_keys.get(source_id)
                group = profile_groups.get(key) if key is not None else None
                competing_series = candidate_groups.get(key, []) if key is not None else []
                if group is None or group.empty:
                    status = "HOLD_NO_EXACT_SICOES_COMPANY_CENTRAL_UNIT_MATCH"
                    reason = (
                        "No SICOES profile has the exact normalized company, central "
                        "and configured unit alias."
                    )
                elif len(competing_series) != 1:
                    status = "HOLD_MULTIPLE_COES_SERIES_FOR_SICOES_IDENTITY"
                    reason = (
                        "More than one COES temporal series resolves to this exact "
                        "company/central/unit identity."
                    )
                    profile_summary = _summarize_profiles(group)
                else:
                    profile_summary = _summarize_profiles(group)
                    points_json = json.loads(
                        profile_summary["sicoes_measurement_point_values_json"]
                    )
                    if len(points_json) == 1:
                        measurement_point = points_json[0]
                        status = "MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED"
                        reason = (
                            "One SICOES source measurement-point value is associated "
                            "with the exact company/central/unit tuple and one COES "
                            "unit-ficha candidate. The source field is not promoted "
                            "to a verified Ptomedicodi or physical meter boundary."
                        )
                    elif len(points_json) > 1:
                        status = "HOLD_MULTIPLE_SICOES_POINTS_FOR_EXACT_TRIPLE"
                        reason = (
                            "The exact SICOES company/central/unit tuple contains "
                            "multiple measurement-point values."
                        )
                    else:
                        status = "HOLD_SICOES_POINT_CODE_INVALID_OR_MISSING"
                        reason = (
                            "The exact SICOES tuple exists, but its measurement-point "
                            "field is not a positive numeric code."
                        )
                    matched_profile_company = str(group.iloc[0]["company"])
                    matched_profile_central = str(group.iloc[0]["central"])
                    matched_profile_unit = str(group.iloc[0]["unit"])

        out = {
            "source_series_id": source_id,
            "source_series_label_candidate": source["source_series_label_candidate"],
            "technology_candidate": source["technology_candidate"],
            "candidate_central_element_id": source["candidate_central_element_id"],
            "candidate_central_name": source["candidate_central_name"],
            "candidate_unit_element_id": source["candidate_unit_element_id"],
            "candidate_unit_name": source["candidate_unit_name"],
            "candidate_unit_alias": source["candidate_unit_alias"],
            "candidate_company": source["candidate_unit_company"],
            "matched_sicoes_company": matched_profile_company,
            "matched_sicoes_central": matched_profile_central,
            "matched_sicoes_unit": matched_profile_unit,
            "sicoes_measurement_point_source_value": measurement_point,
            "sicoes_measurement_point_source_header": profile_summary.get(
                "sicoes_measurement_point_source_header", ""
            ),
            "sicoes_measurement_point_identifier_type": profile_summary.get(
                "sicoes_measurement_point_identifier_type", ""
            ),
            "candidate_status": status,
            "candidate_reason": reason,
            "measurement_point_identity_verified": False,
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "ptomedicodi_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
            **profile_summary,
        }
        rows.append(out)

    candidate_frame = pd.DataFrame(rows)
    output.mkdir(parents=True, exist_ok=True)
    input_fingerprints = {
        "unit_ficha_bridge": fingerprint(unit_path),
        "sicoes_daily_profiles": fingerprint(profiles_path),
    }
    signature = hashlib.sha256(
        json.dumps(input_fingerprints, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]

    candidate_path = output / f"P02_COES_SICOES_unit_point_candidates_{signature}.csv"
    manifest_path = output / f"P02_COES_SICOES_unit_point_candidates_{signature}.json"
    report_path = output / f"P02_COES_SICOES_unit_point_candidates_{signature}.md"

    candidate_frame.to_csv(candidate_path, index=False, encoding="utf-8-sig")
    status_counts = {
        str(key): int(value)
        for key, value in candidate_frame["candidate_status"].value_counts().items()
    }
    manifest = {
        "dataset_id": "P02_COES_SICOES_UNIT_POINT_CANDIDATES",
        "status": "CANDIDATE_CROSSWALK_BUILT_POINT_AND_BOUNDARY_UNVERIFIED",
        "candidate_series_rows": int(len(candidate_frame)),
        "series_with_exact_sicoes_point_candidate": int(
            candidate_frame["candidate_status"].eq(
                "MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED"
            ).sum()
        ),
        "unique_sicoes_point_values": int(
            candidate_frame.loc[
                candidate_frame["sicoes_measurement_point_source_value"].ne(""),
                "sicoes_measurement_point_source_value",
            ].nunique()
        ),
        "status_counts": status_counts,
        "input_fingerprints": input_fingerprints,
        "output": {
            "path": str(candidate_path),
            "bytes": candidate_path.stat().st_size,
            "sha256": sha256_file(candidate_path),
        },
        "measurement_point_identity_verified": False,
        "physical_meter_identity_verified": False,
        "measurement_boundary_verified": False,
        "ptomedicodi_verified": False,
        "gold_authorized": False,
        "training_authorized": False,
        "matching_policy": (
            "EXACT_NORMALIZED_COMPANY_CENTRAL_AND_CONFIGURED_UNIT_ALIAS; "
            "NO_FUZZY_MATCHING; ONE_SERIES_AND_ONE_SICOES_POINT_REQUIRED; "
            "SOURCE_POINT_HEADER_AND_IDENTIFIER_TYPE_PRESERVED"
        ),
        "limitations": [
            "SICOES measurement_point is retained as a source value candidate and is not asserted to be Ptomedicodi.",
            "This is an identity candidate based on company/central/unit tuple, not a dated official crosswalk.",
            "The SICOES profiles cover only the dates in the local recovered export and do not establish historical validity for 2018-2026.",
            "Interval unit/statistic, meter physical boundary, source availability/vintages, Gold and training remain unresolved.",
        ],
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_lines = [
        "# P02 — COES temporal series ↔ SICOES point candidates",
        "",
        f"- Candidate series reviewed: {manifest['candidate_series_rows']}",
        f"- Exact company/central/unit candidates with one SICOES point: {manifest['series_with_exact_sicoes_point_candidate']}",
        f"- Unique SICOES measurement-point source values: {manifest['unique_sicoes_point_values']}",
        "- Ptomedicodi verified: false",
        "- Physical meter boundary verified: false",
        "- Gold/training authorized: false",
        "",
        "| Status | Rows |",
        "|---|---:|",
    ]
    report_lines.extend(
        f"| {key} | {value} |" for key, value in sorted(status_counts.items())
    )
    report_lines.extend([
        "",
        "The bridge is a review queue. It does not promote a source measurement-point value "
        "to Ptomedicodi and does not use fuzzy labels or substitute a parent central point.",
    ])
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    manifest["report_path"] = str(report_path)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {**manifest, "manifest_path": str(manifest_path), "report_path": str(report_path)}
