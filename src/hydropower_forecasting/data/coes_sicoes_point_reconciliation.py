"""Reconcile SICOES November 2026 point IDs with the current COES point catalogue.

The official point catalogue is a current snapshot. Exact Ptomedicodi joins are
used to expose Equicodi, while SICOES names are retained as evidence. Exact
composite-label aliases against historical wide headers are candidate matches
only; they do not validate a historical meter, metering boundary or target.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from typing import Any

import pandas as pd

POINT_CATALOG_ENDPOINT = "https://appserver.coes.org.pe/waMediciones/api/Mediciones"
SLOT_COLUMNS = ["source_slot_01", "source_slot_02", "source_slot_03", "source_slot_04", "source_slot_05", "source_slot_06", "source_slot_07", "source_slot_08", "source_slot_09", "source_slot_10", "source_slot_11", "source_slot_12", "source_slot_13", "source_slot_14", "source_slot_15", "source_slot_16", "source_slot_17", "source_slot_18", "source_slot_19", "source_slot_20", "source_slot_21", "source_slot_22", "source_slot_23", "source_slot_24", "source_slot_25", "source_slot_26", "source_slot_27", "source_slot_28", "source_slot_29", "source_slot_30", "source_slot_31", "source_slot_32", "source_slot_33", "source_slot_34", "source_slot_35", "source_slot_36", "source_slot_37", "source_slot_38", "source_slot_39", "source_slot_40", "source_slot_41", "source_slot_42", "source_slot_43", "source_slot_44", "source_slot_45", "source_slot_46", "source_slot_47", "source_slot_48", "source_slot_49", "source_slot_50", "source_slot_51", "source_slot_52", "source_slot_53", "source_slot_54", "source_slot_55", "source_slot_56", "source_slot_57", "source_slot_58", "source_slot_59", "source_slot_60", "source_slot_61", "source_slot_62", "source_slot_63", "source_slot_64", "source_slot_65", "source_slot_66", "source_slot_67", "source_slot_68", "source_slot_69", "source_slot_70", "source_slot_71", "source_slot_72", "source_slot_73", "source_slot_74", "source_slot_75", "source_slot_76", "source_slot_77", "source_slot_78", "source_slot_79", "source_slot_80", "source_slot_81", "source_slot_82", "source_slot_83", "source_slot_84", "source_slot_85", "source_slot_86", "source_slot_87", "source_slot_88", "source_slot_89", "source_slot_90", "source_slot_91", "source_slot_92", "source_slot_93", "source_slot_94", "source_slot_95", "source_slot_96"]
PROFILE_REQUIRED = {
    "measurement_date", "measurement_point", "company", "central", "unit",
    "interval_count", "valid_interval_count", "missing_interval_count",
    "missing_value_count", "profile_complete", "reported_total_energy_active_mwh",
    *SLOT_COLUMNS,
}
SILVER_REQUIRED = {"source_series_id", "source_series_label_candidate"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalise_key(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _field(record: dict[str, Any], *names: str) -> Any:
    lookup = {str(key).casefold(): value for key, value in record.items()}
    for name in names:
        if name.casefold() in lookup:
            return lookup[name.casefold()]
    return None


def _positive_int(value: Any, field_name: str) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} is not numeric: {value!r}") from exc
    if not number.is_integer() or number <= 0:
        raise ValueError(f"{field_name} must be a positive integer: {value!r}")
    return int(number)


def _unwrap_values(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        if "$values" in payload:
            payload = payload["$values"]
        elif "d" in payload:
            payload = payload["d"]
        elif "value" in payload and isinstance(payload["value"], list):
            payload = payload["value"]
    if not isinstance(payload, list):
        raise ValueError("COES point-catalogue JSON must contain a list of records.")
    references: dict[str, dict[str, Any]] = {}
    for item in payload:
        if isinstance(item, dict) and item.get("$id") is not None:
            references[str(item["$id"])] = item
    records: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if "$ref" in item:
            target = references.get(str(item["$ref"]))
            if target is None:
                raise ValueError(f"Unresolved JSON reference: {item['$ref']}")
            records.append({
                key: value for key, value in target.items()
                if key not in {"$id", "$ref"}
            })
        else:
            records.append({
                key: value for key, value in item.items()
                if key not in {"$id", "$ref"}
            })
    return records


def normalise_point_catalogue(payload: Any) -> pd.DataFrame:
    records = _unwrap_values(payload)
    rows = []
    for record in records:
        point_id = _positive_int(
            _field(record, "Ptomedicodi", "PTOMEDICODI"), "Ptomedicodi"
        )
        if point_id is None:
            continue
        equipment_id = _positive_int(
            _field(record, "Equicodi", "EQUICODI"), "Equicodi"
        )
        rows.append({
            "measurement_point_id": point_id,
            "equipment_unit_id": equipment_id,
            "point_name_official": str(
                _field(record, "Ptomedielenomb", "PTOMEDIELENOMB") or ""
            ).strip(),
            "point_description_official": str(
                _field(record, "Ptomedidesc", "PTOMEDIDESC") or ""
            ).strip(),
            "catalog_last_modified": str(
                _field(record, "Lastdate", "LASTDATE") or ""
            ).strip(),
        })
    if not rows:
        raise ValueError("COES point catalogue contains no Ptomedicodi records.")
    return pd.DataFrame(rows)


def _safe_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"true", "1", "yes", "y"}


def _parse_dates(series: pd.Series) -> pd.Series:
    try:
        return pd.to_datetime(series, format="mixed", dayfirst=True, errors="coerce")
    except (TypeError, ValueError):
        return pd.to_datetime(series, dayfirst=True, errors="coerce")


def _profile_aliases(company: str, central: str, unit: str) -> list[tuple[str, str]]:
    company, central, unit = [value.strip() for value in (company, central, unit)]
    candidates = []
    if company and unit:
        candidates.append(("COMPANY_UNIT_EXACT", f"{company} {unit}"))
    if company and central and unit:
        candidates.append(("COMPANY_CENTRAL_UNIT_EXACT", f"{company} {central} {unit}"))
    if central and unit:
        candidates.append(("CENTRAL_UNIT_EXACT", f"{central} {unit}"))
    deduplicated = {}
    for basis, value in candidates:
        key = _normalise_key(value)
        if key:
            deduplicated.setdefault(key, basis)
    return [(basis, key) for key, basis in deduplicated.items()]


def _catalogue_equipment_map(catalogue: pd.DataFrame) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for point_id, group in catalogue.groupby("measurement_point_id", sort=True):
        equipment_ids = sorted({
            int(value) for value in group["equipment_unit_id"].dropna().tolist()
        })
        result[int(point_id)] = {
            "equipment_ids": equipment_ids,
            "record_count": int(len(group)),
            "point_names": sorted({
                str(value) for value in group["point_name_official"].tolist()
                if str(value).strip()
            }),
            "point_descriptions": sorted({
                str(value) for value in group["point_description_official"].tolist()
                if str(value).strip()
            }),
            "last_modified_values": sorted({
                str(value) for value in group["catalog_last_modified"].tolist()
                if str(value).strip()
            }),
        }
    return result


def audit_sicoes_point_catalogue(
    profiles_path: str | Path,
    probe_report_path: str | Path,
    point_catalogue_path: str | Path,
    silver_catalog_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    profiles_file = Path(profiles_path).expanduser().resolve()
    probe_file = Path(probe_report_path).expanduser().resolve()
    catalogue_file = Path(point_catalogue_path).expanduser().resolve()
    silver_file = Path(silver_catalog_path).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    for path in (profiles_file, probe_file, catalogue_file, silver_file):
        if not path.is_file():
            raise FileNotFoundError(f"Required SICOES reconciliation input missing: {path}")

    profiles = pd.read_csv(profiles_file, dtype=str, keep_default_na=False)
    silver = pd.read_csv(silver_file, dtype=str, keep_default_na=False)
    probe = json.loads(probe_file.read_text(encoding="utf-8"))
    payload = json.loads(catalogue_file.read_text(encoding="utf-8-sig"))
    catalogue = normalise_point_catalogue(payload)

    missing_profile_columns = sorted(PROFILE_REQUIRED - set(profiles.columns))
    missing_silver_columns = sorted(SILVER_REQUIRED - set(silver.columns))
    if missing_profile_columns:
        raise ValueError(f"SICOES profiles lack required fields: {missing_profile_columns}")
    if missing_silver_columns:
        raise ValueError(f"Silver series catalogue lacks required fields: {missing_silver_columns}")
    if silver["source_series_id"].duplicated().any():
        raise ValueError("Silver catalogue contains duplicate source_series_id values.")

    profiles["measurement_point_id"] = pd.to_numeric(
        profiles["measurement_point"], errors="coerce"
    )
    profiles["measurement_date_parsed"] = _parse_dates(profiles["measurement_date"])
    invalid_point_ids = int(profiles["measurement_point_id"].isna().sum())
    invalid_dates = int(profiles["measurement_date_parsed"].isna().sum())
    if invalid_point_ids or invalid_dates:
        raise ValueError(
            "SICOES daily profiles contain invalid point/date values: "
            f"point_ids={invalid_point_ids}, dates={invalid_dates}"
        )
    if (profiles["measurement_point_id"] <= 0).any():
        raise ValueError("SICOES measurement_point values must be positive integers.")
    if not (profiles["measurement_point_id"] % 1 == 0).all():
        raise ValueError("SICOES measurement_point values must be integral.")
    profiles["measurement_point_id"] = profiles["measurement_point_id"].astype(int)
    profiles["date_key"] = profiles["measurement_date_parsed"].dt.strftime("%Y-%m-%d")
    profile_duplicates = int(
        profiles.duplicated(["measurement_point_id", "date_key"]).sum()
    )

    # Arithmetic corroboration only: compare 0.25 x sum(source slots) with
    # the portal-labelled daily total. This does not assign units to source slots.
    slot_values = profiles[SLOT_COLUMNS].apply(pd.to_numeric, errors="coerce")
    slot_numeric_counts = slot_values.notna().sum(axis=1)
    slot_sum = slot_values.sum(axis=1, min_count=96)
    slot_integral_candidate = slot_sum * 0.25
    reported_total_numeric = pd.to_numeric(
        profiles["reported_total_energy_active_mwh"], errors="coerce"
    )
    slot_total_comparable = (
        (slot_numeric_counts == 96) & reported_total_numeric.notna()
    )
    slot_total_abs_difference = (
        slot_integral_candidate - reported_total_numeric
    ).abs().where(slot_total_comparable)
    slot_total_audit_frame = pd.DataFrame({
        "measurement_date": profiles["measurement_date"],
        "measurement_point_id": profiles["measurement_point_id"],
        "company": profiles["company"],
        "central": profiles["central"],
        "unit": profiles["unit"],
        "reported_total_energy_active_mwh_source_label": reported_total_numeric,
        "numeric_source_slot_count": slot_numeric_counts,
        "source_slot_sum_raw": slot_sum,
        "quarter_hour_integral_candidate_0_25_times_sum": slot_integral_candidate,
        "absolute_difference_in_reported_total_numeric_units": slot_total_abs_difference,
        "comparison_available": slot_total_comparable,
        "slot_unit_semantics_verified": False,
    })
    comparable_differences = slot_total_abs_difference.dropna()
    slot_total_comparison_summary = {
        "status": (
            "COMPUTED_CANDIDATE_ARITHMETIC_COMPARISON"
            if len(comparable_differences) else "HOLD_NO_COMPARABLE_REPORTED_TOTALS"
        ),
        "profile_rows": int(len(profiles)),
        "rows_with_96_numeric_slots": int((slot_numeric_counts == 96).sum()),
        "rows_with_incomplete_numeric_slots": int((slot_numeric_counts != 96).sum()),
        "reported_total_rows_present": int(reported_total_numeric.notna().sum()),
        "reported_total_rows_missing": int(reported_total_numeric.isna().sum()),
        "comparable_rows": int(len(comparable_differences)),
        "absolute_difference_median": (
            float(comparable_differences.median()) if len(comparable_differences) else None
        ),
        "absolute_difference_mean": (
            float(comparable_differences.mean()) if len(comparable_differences) else None
        ),
        "absolute_difference_p95": (
            float(comparable_differences.quantile(0.95)) if len(comparable_differences) else None
        ),
        "absolute_difference_max": (
            float(comparable_differences.max()) if len(comparable_differences) else None
        ),
        "rows_with_abs_difference_le_0_001": int((comparable_differences <= 0.001).sum()),
        "rows_with_abs_difference_le_0_005": int((comparable_differences <= 0.005).sum()),
        "rows_with_abs_difference_le_0_01": int((comparable_differences <= 0.01).sum()),
        "candidate_integral_factor_hours": 0.25,
        "slot_unit_semantics_verified": False,
        "daily_total_semantics_verified": False,
        "interpretation": (
            "This is an arithmetic comparison against the portal-labelled daily total only. "
            "It does not identify source-slot units, interval statistic or measurement boundary."
        ),
    }

    daily_report = probe.get("daily_profile") or {}
    expected_rows = int(daily_report.get("rows") or 0)
    expected_points = int(daily_report.get("measurement_points") or 0)
    expected_dates = (
        pd.date_range(
            pd.Timestamp(daily_report["date_min"]),
            pd.Timestamp(daily_report["date_max"]),
            freq="D",
        )
        if daily_report.get("date_min") and daily_report.get("date_max")
        else pd.DatetimeIndex([])
    )
    expected_date_count = len(expected_dates)
    actual_point_ids = sorted(profiles["measurement_point_id"].unique().tolist())
    actual_profile_rows = int(len(profiles))
    catalogue_map = _catalogue_equipment_map(catalogue)

    profile_quality_rows = []
    point_rows = []
    for point_id, frame in profiles.groupby("measurement_point_id", sort=True):
        company_values = sorted({str(v).strip() for v in frame["company"] if str(v).strip()})
        central_values = sorted({str(v).strip() for v in frame["central"] if str(v).strip()})
        unit_values = sorted({str(v).strip() for v in frame["unit"] if str(v).strip()})
        dates = sorted(frame["date_key"].unique().tolist())
        interval_counts = pd.to_numeric(frame["interval_count"], errors="coerce")
        valid_counts = pd.to_numeric(frame["valid_interval_count"], errors="coerce")
        missing_intervals = pd.to_numeric(frame["missing_interval_count"], errors="coerce")
        missing_values = pd.to_numeric(frame["missing_value_count"], errors="coerce")
        complete_flags = frame["profile_complete"].map(_safe_bool)
        totals = pd.to_numeric(frame["reported_total_energy_active_mwh"], errors="coerce")
        quality = {
            "measurement_point_id": int(point_id),
            "profile_rows": int(len(frame)),
            "unique_profile_dates": len(dates),
            "expected_profile_dates": expected_date_count,
            "date_min": min(dates) if dates else "",
            "date_max": max(dates) if dates else "",
            "company_values": " || ".join(company_values),
            "central_values": " || ".join(central_values),
            "unit_values": " || ".join(unit_values),
            "company_value_count": len(company_values),
            "central_value_count": len(central_values),
            "unit_value_count": len(unit_values),
            "reported_daily_total_missing_rows": int(totals.isna().sum()),
            "interval_rows_96": int((interval_counts == 96).sum()),
            "valid_interval_rows_96": int((valid_counts == 96).sum()),
            "rows_with_missing_intervals": int((missing_intervals.fillna(1) > 0).sum()),
            "rows_with_missing_values": int((missing_values.fillna(1) > 0).sum()),
            "profile_complete_rows": int(complete_flags.sum()),
            "profile_incomplete_rows": int((~complete_flags).sum()),
            "duplicate_point_date_rows": int(
                frame.duplicated(["measurement_point_id", "date_key"]).sum()
            ),
            "profile_metadata_stable": (
                len(company_values) == 1 and len(central_values) == 1 and len(unit_values) == 1
            ),
        }
        profile_quality_rows.append(quality)

        official = catalogue_map.get(int(point_id))
        if official is None:
            equipment_ids: list[int] = []
            point_status = "POINT_NOT_IN_CURRENT_OFFICIAL_CATALOGUE"
        elif len(official["equipment_ids"]) == 0:
            equipment_ids = []
            point_status = "POINT_HAS_NO_EQUICODI_IN_CURRENT_CATALOGUE"
        elif len(official["equipment_ids"]) > 1:
            equipment_ids = official["equipment_ids"]
            point_status = "AMBIGUOUS_POINT_TO_EQUIPMENT_RELATION"
        else:
            equipment_ids = official["equipment_ids"]
            point_status = "MATCHED_UNIQUE_CURRENT_POINT_TO_EQUIPMENT"

        point_rows.append({
            "measurement_point_id": int(point_id),
            "company_sicoes": quality["company_values"],
            "central_sicoes": quality["central_values"],
            "unit_sicoes": quality["unit_values"],
            "profile_rows": quality["profile_rows"],
            "profile_dates": quality["unique_profile_dates"],
            "reported_daily_total_missing_rows": quality["reported_daily_total_missing_rows"],
            "profile_metadata_stable": quality["profile_metadata_stable"],
            "official_equicodi_candidates": ";".join(str(value) for value in equipment_ids),
            "official_equicodi_candidate_count": len(equipment_ids),
            "official_point_names": " || ".join(official["point_names"]) if official else "",
            "official_point_descriptions": " || ".join(official["point_descriptions"]) if official else "",
            "catalog_last_modified": " || ".join(official["last_modified_values"]) if official else "",
            "official_catalog_record_count": official["record_count"] if official else 0,
            "point_to_equipment_status": point_status,
            "historical_validity": "NOT_ESTABLISHED_CURRENT_SNAPSHOT_ONLY",
            "metering_boundary_verified": False,
            "identity_validation": "CANDIDATE_ONLY",
        })

    point_profile_frame = pd.DataFrame(point_rows)
    profile_quality_frame = pd.DataFrame(profile_quality_rows)
    official_point_ids = set(catalogue_map)
    sicoes_point_id_set = set(actual_point_ids)
    unmatched_point_ids = sorted(sicoes_point_id_set - official_point_ids)
    duplicate_conflict_points = int(
        (point_profile_frame["point_to_equipment_status"] == "AMBIGUOUS_POINT_TO_EQUIPMENT_RELATION").sum()
    )
    unique_relation_points = int(
        (point_profile_frame["point_to_equipment_status"] == "MATCHED_UNIQUE_CURRENT_POINT_TO_EQUIPMENT").sum()
    )
    point_catalogue_coverage = unique_relation_points / len(actual_point_ids) if actual_point_ids else 0.0
    stable_profile_points = int(profile_quality_frame["profile_metadata_stable"].sum())
    complete_profile_points = int(
        (
            (profile_quality_frame["profile_incomplete_rows"] == 0)
            & (profile_quality_frame["rows_with_missing_intervals"] == 0)
            & (profile_quality_frame["rows_with_missing_values"] == 0)
            & (profile_quality_frame["profile_rows"] == expected_date_count)
        ).sum()
    )

    alias_to_points: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in point_rows:
        if not row["profile_metadata_stable"]:
            continue
        for basis, alias in _profile_aliases(
            row["company_sicoes"], row["central_sicoes"], row["unit_sicoes"]
        ):
            alias_to_points[alias].append({
                "measurement_point_id": row["measurement_point_id"],
                "company": row["company_sicoes"],
                "central": row["central_sicoes"],
                "unit": row["unit_sicoes"],
                "equipment_unit_ids": row["official_equicodi_candidates"],
                "point_to_equipment_status": row["point_to_equipment_status"],
                "alias_basis": basis,
            })

    candidate_rows = []
    for series in silver.to_dict("records"):
        series_id = str(series["source_series_id"])
        label = str(series["source_series_label_candidate"])
        key = _normalise_key(label)
        matches = alias_to_points.get(key, [])
        deduped = {}
        for match in matches:
            point_id = int(match["measurement_point_id"])
            current = deduped.setdefault(point_id, match)
            if current["alias_basis"] != match["alias_basis"]:
                current["alias_basis"] = "MULTIPLE_EXACT_COMPOSITE_ALIASES"
        if not deduped:
            candidate_rows.append({
                "source_series_id": series_id,
                "source_series_label_candidate": label,
                "measurement_point_id_candidate": "",
                "equipment_unit_id_candidate": "",
                "company_sicoes": "",
                "central_sicoes": "",
                "unit_sicoes": "",
                "exact_alias_basis": "",
                "candidate_match_status": "NO_EXACT_COMPOSITE_LABEL_MATCH",
                "identity_validated": False,
            })
        else:
            status = (
                "ONE_EXACT_LABEL_ALIAS_CANDIDATE"
                if len(deduped) == 1
                else "MULTIPLE_EXACT_LABEL_ALIAS_CANDIDATES"
            )
            for point_id, match in sorted(deduped.items()):
                candidate_rows.append({
                    "source_series_id": series_id,
                    "source_series_label_candidate": label,
                    "measurement_point_id_candidate": point_id,
                    "equipment_unit_id_candidate": match["equipment_unit_ids"],
                    "company_sicoes": match["company"],
                    "central_sicoes": match["central"],
                    "unit_sicoes": match["unit"],
                    "exact_alias_basis": match["alias_basis"],
                    "candidate_match_status": status,
                    "identity_validated": False,
                })

    candidate_frame = pd.DataFrame(candidate_rows)
    matched_rows = candidate_frame.loc[
        candidate_frame["measurement_point_id_candidate"].astype(str).ne("")
    ]
    matched_series_ids = set(matched_rows["source_series_id"].astype(str))
    matched_points_per_series = matched_rows.groupby("source_series_id")[
        "measurement_point_id_candidate"
    ].nunique()
    multi_candidate_series = int((matched_points_per_series > 1).sum())
    exact_single_series = int((matched_points_per_series == 1).sum())
    candidate_series_total = int(silver["source_series_id"].nunique())
    no_exact_alias = candidate_series_total - len(matched_series_ids)
    parsed_interval_rows = int(probe.get("parsed_interval_rows") or 0)
    expected_interval_rows = actual_profile_rows * 96
    expected_rows_match = bool(expected_rows) and actual_profile_rows == expected_rows
    expected_points_match = bool(expected_points) and len(actual_point_ids) == expected_points
    daily_interval_count_contract = (
        actual_profile_rows * 96 == parsed_interval_rows
        if parsed_interval_rows else False
    )
    profile_structure_pass = (
        expected_rows_match
        and expected_points_match
        and profile_duplicates == 0
        and int(profile_quality_frame["profile_incomplete_rows"].sum()) == 0
        and int(profile_quality_frame["rows_with_missing_intervals"].sum()) == 0
        and int(profile_quality_frame["rows_with_missing_values"].sum()) == 0
        and complete_profile_points == len(actual_point_ids)
        and stable_profile_points == len(actual_point_ids)
        and daily_interval_count_contract
    )
    point_catalogue_pass = (
        bool(actual_point_ids)
        and len(unmatched_point_ids) == 0
        and duplicate_conflict_points == 0
        and unique_relation_points == len(actual_point_ids)
    )
    if not profile_structure_pass:
        status = "HOLD_SICOES_DAILY_PROFILE_STRUCTURE"
    elif not point_catalogue_pass:
        status = "HOLD_SICOES_POINT_CATALOGUE_RECONCILIATION"
    else:
        status = "PASS_CURRENT_POINT_TO_EQUIPMENT_CATALOGUE_ONLY"

    output.mkdir(parents=True, exist_ok=True)
    point_profile_path = output / "sicoes_point_current_catalog_reconciliation.csv"
    profile_quality_path = output / "sicoes_point_profile_quality.csv"
    candidate_path = output / "sicoes_wide_exact_label_alias_candidates.csv"
    slot_total_path = output / "sicoes_daily_total_vs_slot_sum.csv"
    point_profile_frame.to_csv(point_profile_path, index=False, encoding="utf-8-sig")
    profile_quality_frame.to_csv(profile_quality_path, index=False, encoding="utf-8-sig")
    candidate_frame.to_csv(candidate_path, index=False, encoding="utf-8-sig")
    slot_total_audit_frame.to_csv(slot_total_path, index=False, encoding="utf-8-sig")

    input_paths = [profiles_file, probe_file, catalogue_file, silver_file]
    output_paths = [point_profile_path, profile_quality_path, candidate_path, slot_total_path]
    report = {
        "dataset_id": "P02_COES_SICOES_NOV2026_POINT_CATALOGUE_RECONCILIATION",
        "status": status,
        "probe_status": probe.get("status"),
        "probe_pagination_completeness": probe.get("acquisition", {}).get("pagination_completeness"),
        "probe_empty_terminal_page": probe.get("acquisition", {}).get("empty_terminating_page"),
        "independent_total_count_verification": False,
        "profile_date_min": daily_report.get("date_min"),
        "profile_date_max": daily_report.get("date_max"),
        "expected_daily_profile_rows": expected_rows,
        "actual_daily_profile_rows": actual_profile_rows,
        "expected_measurement_points": expected_points,
        "actual_measurement_points": len(actual_point_ids),
        "parsed_interval_rows": parsed_interval_rows,
        "expected_interval_rows_from_daily_profiles": expected_interval_rows,
        "daily_interval_count_contract": daily_interval_count_contract,
        "duplicate_point_date_rows": profile_duplicates,
        "profile_structure_pass": profile_structure_pass,
        "profile_points_with_complete_96_slot_rows": complete_profile_points,
        "profile_points_with_stable_company_central_unit_labels": stable_profile_points,
        "reported_daily_total_missing_rows": int(
            reported_total_numeric.isna().sum()
        ),
        "sicoes_daily_total_vs_slot_sum": slot_total_comparison_summary,
        "current_point_catalogue_records": int(len(catalogue)),
        "current_point_catalogue_unique_ptomedicodi": int(catalogue["measurement_point_id"].nunique()),
        "sicoes_points_found_in_current_catalogue": unique_relation_points,
        "sicoes_points_not_found_in_current_catalogue": unmatched_point_ids,
        "sicoes_points_with_ambiguous_equicodi": duplicate_conflict_points,
        "sicoes_point_catalogue_unique_relation_coverage": point_catalogue_coverage,
        "candidate_wide_series_total": candidate_series_total,
        "candidate_series_with_exact_composite_alias_match": len(matched_series_ids),
        "candidate_series_without_exact_composite_alias_match": no_exact_alias,
        "candidate_series_with_multiple_exact_point_candidates": multi_candidate_series,
        "candidate_series_with_one_exact_point_candidate": exact_single_series,
        "source_series_alias_matches_are_candidates_only": True,
        "official_catalog_scope": "CURRENT_POINT_CATALOGUE_SNAPSHOT",
        "historical_point_equipment_validity": "NOT_ESTABLISHED",
        "measurement_boundary_verified": False,
        "measurement_unit_verified": False,
        "interval_statistic_verified": False,
        "gold_authorized": False,
        "training_authorized": False,
        "input_fingerprints": {
            path.name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in input_paths
        },
        "outputs": {
            path.name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in output_paths
        },
        "interpretation": (
            "This audit joins the November SICOES measurement_point values to the current official "
            "COES Ptomedicodi/Equicodi catalogue by exact integer Ptomedicodi. Exact composite "
            "company/central/unit aliases against historical wide headers are only candidate matches. "
            "A current catalogue relation does not establish historical validity, metering boundary, "
            "measurement unit, interval statistic or target availability."
        ),
        "limitations": [
            "The SICOES probe uses an empty terminal page as pagination stop evidence, not an independent total-count control.",
            "November 2026 is one monthly snapshot and does not prove 2018-2026 identity validity.",
            "A Ptomedicodi-to-Equicodi relation is not a point-to-time-series identity without source-field and temporal evidence.",
            "A composite text alias is not an approved identity crosswalk; no fuzzy matching or automatic validation is performed.",
            "Missing reported daily totals are retained; no totals are imputed from slots.",
        ],
    }
    report_path = output / "sicoes_point_catalogue_reconciliation.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def acquire_current_point_catalogue(
    raw_dir: str | Path,
    *,
    refresh: bool = False,
    timeout_seconds: int = 45,
) -> tuple[Path, dict[str, Any]]:
    import requests

    raw = Path(raw_dir).expanduser().resolve()
    raw.mkdir(parents=True, exist_ok=True)
    cached = sorted(
        raw.glob("coes_measurement_points_*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not refresh:
        for path in cached:
            manifest_path = path.with_suffix(".manifest.json")
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if (
                manifest.get("source_url") == POINT_CATALOG_ENDPOINT
                and manifest.get("sha256") == sha256_file(path)
            ):
                return path, {
                    "status": "REUSED_VALID_CACHE",
                    "source_url": POINT_CATALOG_ENDPOINT,
                    "raw_path": str(path),
                    "sha256": manifest["sha256"],
                    "bytes": manifest["bytes"],
                    "fetched_at_utc": manifest.get("fetched_at_utc"),
                }

    response = requests.get(
        POINT_CATALOG_ENDPOINT,
        headers={
            "Accept": "application/json",
            "User-Agent": "SINELEC-P02-COES-Audit/1.0",
        },
        timeout=(10, timeout_seconds),
    )
    response.raise_for_status()
    content = response.content
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("COES point catalogue endpoint did not return valid JSON.") from exc
    normalise_point_catalogue(payload)
    digest = hashlib.sha256(content).hexdigest()
    fetched_at = datetime.now(timezone.utc).isoformat()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = raw / f"coes_measurement_points_{stamp}_{digest[:12]}.json"
    path.write_bytes(content)
    manifest = {
        "dataset_id": "COES_CURRENT_MEASUREMENT_POINT_CATALOGUE",
        "source_url": POINT_CATALOG_ENDPOINT,
        "fetched_at_utc": fetched_at,
        "http_status": int(response.status_code),
        "content_type": response.headers.get("Content-Type", ""),
        "bytes": len(content),
        "sha256": digest,
        "record_count_after_normalisation": int(len(normalise_point_catalogue(payload))),
        "snapshot_scope": "CURRENT_ONLY",
        "historical_validity_established": False,
    }
    path.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path, {
        "status": "ACQUIRED",
        "source_url": POINT_CATALOG_ENDPOINT,
        "raw_path": str(path),
        "sha256": digest,
        "bytes": len(content),
        "fetched_at_utc": fetched_at,
    }
