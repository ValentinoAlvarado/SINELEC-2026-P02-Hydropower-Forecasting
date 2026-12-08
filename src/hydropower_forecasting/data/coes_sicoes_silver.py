"""Normalize COES SICOES daily meter exports into source-native Silver rows.

The module intentionally does not promote portal-reported energy to the
canonical generation_energy_mwh target. Meter-to-unit/plant identity,
measurement boundary and available_at remain explicit gates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


class CoesSicoesSilverError(ValueError):
    """Raised when a COES source-native Silver input fails a gate."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_coes_sicoes_silver(
    *,
    profile_csv: str | Path,
    probe_report_json: str | Path,
    raw_dir: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    profile_path = Path(profile_csv)
    report_path = Path(probe_report_json)
    raw_root = Path(raw_dir)
    out = Path(output_dir)
    if not profile_path.is_file() or not report_path.is_file():
        raise CoesSicoesSilverError("COES source profile CSV or probe report is missing.")

    probe = json.loads(report_path.read_text(encoding="utf-8"))
    if probe.get("status") != "SOURCE_NATIVE_PROFILE_BUILT":
        raise CoesSicoesSilverError(
            f"Expected SOURCE_NATIVE_PROFILE_BUILT, got {probe.get('status')!r}."
        )
    acquisition = probe.get("acquisition") or {}
    if acquisition.get("status") != "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE":
        raise CoesSicoesSilverError(
            "Pagination did not terminate on a recognized aggregate-only page; completeness is not certified."
        )
    raw_pages = probe.get("raw_pages") or []
    if len(raw_pages) < 2:
        raise CoesSicoesSilverError("Expected at least one data page and one terminal-page evidence file.")
    verified_raw = []
    for page in raw_pages:
        path = raw_root / str(page["file"])
        if not path.is_file():
            raise CoesSicoesSilverError(f"Raw COES page is missing: {path.name}")
        if path.stat().st_size != int(page["bytes"]):
            raise CoesSicoesSilverError(f"Raw COES byte-size mismatch: {path.name}")
        actual = _sha256(path)
        if actual.lower() != str(page["sha256"]).lower():
            raise CoesSicoesSilverError(f"Raw COES SHA-256 mismatch: {path.name}")
        verified_raw.append({"file": path.name, "bytes": path.stat().st_size, "sha256": actual, "page": page.get("page")})

    expected_profile = (probe.get("daily_profile") or {}).get("output_sha256")
    actual_profile = _sha256(profile_path)
    if expected_profile and actual_profile.lower() != str(expected_profile).lower():
        raise CoesSicoesSilverError("Daily profile SHA-256 does not match the probe report.")

    frame = pd.read_csv(profile_path, dtype={
        "measurement_date": "string",
        "measurement_point": "string",
        "company": "string",
        "central": "string",
        "unit": "string",
    })
    required = {
        "measurement_date", "measurement_point", "company", "central", "unit",
        "reported_total_energy_active_mwh", "interval_count", "valid_interval_count",
        "missing_interval_count", "profile_complete", "source_files", "source_sha256s",
    }
    missing = required - set(frame.columns)
    if missing:
        raise CoesSicoesSilverError(f"COES profile missing required columns: {sorted(missing)}")
    slot_columns = [f"source_slot_{i:02d}" for i in range(1, 97)]
    missing_slots = set(slot_columns) - set(frame.columns)
    if missing_slots:
        raise CoesSicoesSilverError(f"COES profile missing 96-slot fields: {sorted(missing_slots)}")

    dates = pd.to_datetime(frame["measurement_date"], errors="coerce")
    if dates.isna().any():
        raise CoesSicoesSilverError("Invalid or missing COES measurement date.")
    frame["measurement_date"] = dates.dt.strftime("%Y-%m-%d")
    for col in ["measurement_point", "company", "central", "unit"]:
        if frame[col].isna().any() or frame[col].astype("string").str.strip().eq("").any():
            raise CoesSicoesSilverError(f"COES source identity field is missing: {col}")

    if frame.duplicated(["measurement_date", "measurement_point"]).any():
        raise CoesSicoesSilverError("Duplicate measurement_point × measurement_date rows.")
    slot_values = frame[slot_columns].apply(pd.to_numeric, errors="coerce")
    if slot_values.isna().any().any():
        raise CoesSicoesSilverError("Source profile has missing or nonnumeric values in its 96 interval slots.")
    interval_count = pd.to_numeric(frame["interval_count"], errors="coerce")
    valid_interval_count = pd.to_numeric(frame["valid_interval_count"], errors="coerce")
    if not interval_count.eq(96).all() or not valid_interval_count.eq(96).all():
        raise CoesSicoesSilverError("Every source profile must retain exactly 96 numeric slots.")

    reported = pd.to_numeric(frame["reported_total_energy_active_mwh"], errors="coerce")
    central_upper = frame["central"].astype("string").str.upper()
    unit_upper = frame["unit"].astype("string").str.upper()
    is_bess = central_upper.str.contains("BESS", na=False) | unit_upper.str.contains("BESS", na=False)
    value_state = pd.Series("POSITIVE", index=frame.index, dtype="string")
    value_state.loc[reported.isna()] = "MISSING_SOURCE_VALUE"
    value_state.loc[reported.eq(0)] = "ZERO_RETAINED"
    value_state.loc[reported.lt(0)] = "NEGATIVE_SOURCE_VALUE"

    out_frame = pd.DataFrame({
        "date": frame["measurement_date"],
        "observed_at_date": frame["measurement_date"],
        "available_at": pd.Series(pd.NA, index=frame.index, dtype="string"),
        "company_id": pd.Series(pd.NA, index=frame.index, dtype="string"),
        "plant_id": pd.Series(pd.NA, index=frame.index, dtype="string"),
        "unit_id": pd.Series(pd.NA, index=frame.index, dtype="string"),
        "measurement_point_source_id": frame["measurement_point"].astype("string"),
        "company_name_source": frame["company"].astype("string"),
        "plant_name_source": frame["central"].astype("string"),
        "unit_name_source": frame["unit"].astype("string"),
        "reported_daily_energy_source_value": reported,
        "reported_daily_energy_source_unit_label": "MWh (portal field label; semantics not admitted)",
        "reported_daily_energy_value_state": value_state,
        "source_generation_type_id": "1",
        "source_generation_type_label": "HIDROELÉCTRICA (portal selector)",
        "nonhydro_storage_candidate": is_bess,
        "interval_count": interval_count.astype("Int64"),
        "valid_interval_count": valid_interval_count.astype("Int64"),
        "profile_complete": frame["profile_complete"].astype("boolean"),
        "identity_status": "UNVERIFIED",
        "measurement_boundary_status": "HOLD_NOT_LINKED_TO_EXACT_VTER_METER_DEFINITION",
        "target_definition_status": "HOLD_PORTAL_TOTAL_LABEL_NOT_FORMALLY_RECONCILED",
        "available_at_status": "UNKNOWN_NO_PUBLICATION_TIMESTAMP_IN_EXPORT",
        "interval_semantics_status": "HOLD_PARAMETER_UNIT_AND_STATISTIC_NOT_RECONCILED",
        "cohort_status": is_bess.map({True: "EXCLUDE_NONHYDRO_STORAGE_CANDIDATE", False: "CANDIDATE_HYDRO_FILTER_ONLY"}),
        "target_admission_status": "HOLD",
        "source_files": frame["source_files"],
        "source_sha256s": frame["source_sha256s"],
    })
    for column in slot_columns:
        out_frame[column] = slot_values[column]

    out.mkdir(parents=True, exist_ok=True)
    silver_path = out / "silver_coes_sicoes_daily_source_profiles.csv"
    out_frame.to_csv(silver_path, index=False)

    non_bess = out_frame.loc[~out_frame["nonhydro_storage_candidate"]].copy()
    energy_non_bess = pd.to_numeric(non_bess["reported_daily_energy_source_value"], errors="coerce")
    points_coverage = out_frame.groupby("measurement_point_source_id")["date"].nunique()
    rows_by_date = out_frame.groupby("date").size()
    point_metadata_changes = out_frame.groupby("measurement_point_source_id").agg(
        company_count=("company_name_source", "nunique"),
        plant_count=("plant_name_source", "nunique"),
        unit_count=("unit_name_source", "nunique"),
    )
    quality = {
        "status": "SILVER_SOURCE_NATIVE_BUILT_SEMANTIC_HOLD",
        "source_id": "COES_SICOES_GENERATION_METERS",
        "requested_window": probe.get("requested_window"),
        "pagination_status": acquisition.get("status"),
        "pagination_completeness": acquisition.get("pagination_completeness"),
        "raw_pages_verified": len(verified_raw),
        "raw_pages": verified_raw,
        "source_profile_file": profile_path.name,
        "source_profile_sha256": actual_profile,
        "silver_file": silver_path.name,
        "silver_bytes": silver_path.stat().st_size,
        "silver_sha256": _sha256(silver_path),
        "rows": int(len(out_frame)),
        "measurement_points": int(out_frame["measurement_point_source_id"].nunique()),
        "source_company_labels": int(out_frame["company_name_source"].nunique()),
        "source_central_labels_including_storage": int(out_frame["plant_name_source"].nunique()),
        "source_unit_labels_including_storage": int(out_frame["unit_name_source"].nunique()),
        "date_min": str(out_frame["date"].min()),
        "date_max": str(out_frame["date"].max()),
        "unique_dates": int(out_frame["date"].nunique()),
        "rows_per_date_min": int(rows_by_date.min()),
        "rows_per_date_max": int(rows_by_date.max()),
        "duplicate_point_date_rows": int(out_frame.duplicated(["date", "measurement_point_source_id"]).sum()),
        "interval_slots_per_row": 96,
        "numeric_interval_values": int(slot_values.notna().sum().sum()),
        "expected_numeric_interval_values": int(len(out_frame) * 96),
        "complete_profiles": int(out_frame["profile_complete"].sum()),
        "source_reported_daily_energy_missing": int(reported.isna().sum()),
        "source_reported_daily_energy_zero_retained": int(reported.eq(0).sum()),
        "source_reported_daily_energy_negative": int(reported.lt(0).sum()),
        "source_reported_daily_energy_positive": int(reported.gt(0).sum()),
        "bess_storage_candidate_rows": int(is_bess.sum()),
        "bess_storage_candidate_measurement_points": int(out_frame.loc[is_bess, "measurement_point_source_id"].nunique()),
        "hydro_filter_candidate_rows_excluding_bess": int(len(non_bess)),
        "hydro_filter_candidate_measurement_points_excluding_bess": int(non_bess["measurement_point_source_id"].nunique()),
        "hydro_filter_candidate_central_labels_excluding_bess": int(non_bess["plant_name_source"].nunique()),
        "hydro_filter_candidate_unit_labels_excluding_bess": int(non_bess["unit_name_source"].nunique()),
        "hydro_filter_missing_energy_rows_excluding_bess": int(energy_non_bess.isna().sum()),
        "hydro_filter_zero_energy_rows_excluding_bess": int(energy_non_bess.eq(0).sum()),
        "hydro_filter_negative_energy_rows_excluding_bess": int(energy_non_bess.lt(0).sum()),
        "hydro_filter_positive_energy_rows_excluding_bess": int(energy_non_bess.gt(0).sum()),
        "measurement_point_metadata_changes": int(((point_metadata_changes > 1).any(axis=1)).sum()),
        "measurement_points_missing_any_day_in_window": int((points_coverage < out_frame["date"].nunique()).sum()),
        "identity_status": "UNVERIFIED_SOURCE_LABELS_AND_MEASUREMENT_POINT_ONLY",
        "measurement_boundary_status": "HOLD",
        "available_at_status": "UNKNOWN",
        "gold_status": "HOLD",
        "training_authorized": False,
        "reason_gold_hold": [
            "No formally reconciled definition/boundary for the portal daily MWh total.",
            "Measurement-point-to-company/plant/unit identity is not backed by a dated COES technical mapping.",
            "No available_at/publication timestamp is provided by the export, so causal predictor availability cannot be audited.",
            f"Only {int(out_frame['date'].nunique())} unique daily dates are acquired; the configured minimum training window is 365 days.",
            "The portal hydro filter returned two BESS storage candidates which must be excluded from hydropower target cohort.",
        ],
    }
    quality_path = out / "silver_coes_sicoes_quality_report.json"
    quality_path.write_text(json.dumps(quality, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    outputs = []
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "silver_coes_sicoes_manifest.json":
            outputs.append({"file": path.name, "bytes": path.stat().st_size, "sha256": _sha256(path)})
    manifest = {
        "generated_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "input_profile_file": profile_path.name,
        "input_profile_sha256": actual_profile,
        "probe_report_file": report_path.name,
        "raw_files_verified": verified_raw,
        "outputs": outputs,
        "gold_status": "HOLD",
        "training_authorized": False,
    }
    (out / "silver_coes_sicoes_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return quality
