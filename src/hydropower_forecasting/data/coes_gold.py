"""Gold builder for official daily MWh targets only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from hydropower_forecasting.data.coes_static_dimension import validate_static_dimension

GOLD_COLUMNS = [
    "date", "company_id", "plant_id", "unit_id", "canonical_unit_id",
    "canonical_plant_id", "basin_id", "generation_energy_mwh", "energy_unit", "target_source_unit", "quality_flag", "target_source",
    "source_file", "source_sha256", "observed_at", "available_at",
    "measurement_boundary", "identity_crosswalk_ref",
    "static_attributes_json", "external_covariates_status",
]
REQUIRED = {
    "date", "company_id", "plant_id", "unit_id", "canonical_unit_id",
    "canonical_plant_id", "generation_energy_mwh", "energy_unit", "source_file", "source_sha256", "observed_at", "available_at",
    "measurement_boundary", "measurement_boundary_status",
    "measurement_boundary_source_ref", "identity_crosswalk_ref",
    "target_definition_source_ref", "unit_source_ref",
    "identity_status", "unit_status", "target_definition_status", "validation_status",
}


def _all_timezone_aware(values: pd.Series) -> bool:
    try:
        return bool(values.notna().all()) and all(
            pd.Timestamp(value).tzinfo is not None for value in values
        )
    except (TypeError, ValueError):
        return False


def _static_attributes_for_row(row: pd.Series, static: pd.DataFrame) -> str:
    if static.empty:
        return "{}"
    day = pd.Timestamp(row["date"]).normalize()
    candidates = static.loc[
        static["company_id"].astype(str).eq(str(row["company_id"]))
        & static["plant_id"].astype(str).eq(str(row["plant_id"]))
        & static["unit_id"].astype(str).eq(str(row["unit_id"]))
        & static["valid_from"].le(day)
        & static["valid_to"].ge(day)
    ]
    attrs = {}
    for _, item in candidates.iterrows():
        name = str(item["attribute"])
        if name in attrs:
            raise ValueError(
                f"Overlapping static vintages for {row['company_id']}/{row['plant_id']}/"
                f"{row['unit_id']} attribute={name} date={day.date()}"
            )
        attrs[name] = {
            "value": item["value"],
            "unit": item["unit"],
            "source_ref": item["source_ref"],
            "reference_date": str(item["reference_date"].date()),
            "available_at": item["available_at"].isoformat(),
            "valid_from": str(item["valid_from"].date()),
            "valid_to": str(item["valid_to"].date()),
            "confidence": item["confidence"],
        }
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True, default=str)


def _energy_scale(unit: str) -> float:
    normalized = str(unit).strip().upper().replace(" ", "")
    scales = {"MWH": 1.0, "MWH/DAY": 1.0, "KWH": 1e-3, "WH": 1e-6}
    if normalized not in scales:
        raise ValueError(f"Unsupported official daily energy unit: {unit!r}")
    return scales[normalized]


def build_gold_daily(
    official_daily_csv: str | Path,
    output_csv: str | Path,
    status_json: str | Path,
    *,
    static_csv: str | Path | None = None,
) -> dict:
    source = Path(official_daily_csv)
    out = Path(output_csv)
    out.parent.mkdir(parents=True, exist_ok=True)
    blockers: list[str] = []
    if not source.is_file():
        blockers.append("official_daily_energy_source_missing")
        frame = pd.DataFrame()
    else:
        frame = pd.read_csv(source, dtype={
            "company_id": "string", "plant_id": "string", "unit_id": "string",
            "canonical_unit_id": "string", "canonical_plant_id": "string",
            "basin_id": "string",
        })
        if frame.empty:
            blockers.append("official_daily_energy_source_empty")
        else:
            missing = REQUIRED - set(frame.columns)
            if missing:
                blockers.append(f"official_daily_energy_schema_missing:{','.join(sorted(missing))}")
            else:
                for field in [
                    "company_id", "plant_id", "unit_id",
                    "canonical_unit_id", "canonical_plant_id",
                ]:
                    if frame[field].isna().any() or frame[field].astype(str).str.strip().eq("").any():
                        blockers.append(f"{field}_missing")
                # Basin linkage is not guessed. Unresolved units keep a null basin_id
                # and simply receive no basin-level covariates in the later feature panel.
                if "basin_id" not in frame.columns:
                    frame["basin_id"] = pd.NA
                else:
                    frame["basin_id"] = frame["basin_id"].astype("string").str.strip()
                    frame.loc[frame["basin_id"].eq(""), "basin_id"] = pd.NA
                if frame["energy_unit"].isna().any() or frame["energy_unit"].astype(str).str.strip().eq("").any():
                    blockers.append("target_energy_unit_missing")
                units = frame["energy_unit"].dropna().astype(str).unique()
                scales = {}
                for unit in units:
                    try:
                        scales[unit] = _energy_scale(unit)
                    except ValueError:
                        blockers.append("target_energy_unit_unrecognized")
                if len(scales) != len(units):
                    blockers.append("target_energy_unit_unrecognized")
                for field in [
                    "identity_status", "unit_status", "target_definition_status",
                    "measurement_boundary_status", "validation_status",
                ]:
                    if not frame[field].astype(str).str.upper().eq("VERIFIED").all():
                        blockers.append(f"{field}_not_verified")
                if frame.duplicated(["date", "company_id", "plant_id", "unit_id"]).any():
                    blockers.append("duplicate_entity_date_target")
                if frame.duplicated(["date", "canonical_unit_id"]).any():
                    blockers.append("duplicate_canonical_unit_date_target")
                dates = pd.to_datetime(frame["date"], errors="coerce")
                values = pd.to_numeric(frame["generation_energy_mwh"], errors="coerce")
                if dates.isna().any():
                    blockers.append("target_date_missing_or_invalid")
                if values.isna().any() or (values < 0).any():
                    blockers.append("target_has_missing_or_negative_values")
                for field in ["observed_at", "available_at"]:
                    if not _all_timezone_aware(frame[field]):
                        blockers.append(f"{field}_must_be_timezone_aware")
                for field in [
                    "measurement_boundary", "measurement_boundary_source_ref",
                    "identity_crosswalk_ref", "target_definition_source_ref",
                    "unit_source_ref", "source_sha256", "source_file",
                ]:
                    if frame[field].isna().any() or frame[field].astype(str).str.strip().eq("").any():
                        blockers.append(f"{field}_missing")
                for source_name, expected_hash in frame[
                    ["source_file", "source_sha256"]
                ].drop_duplicates().itertuples(index=False, name=None):
                    source_path = Path(str(source_name))
                    if (
                        not source_path.is_file()
                        or hashlib.sha256(source_path.read_bytes()).hexdigest().lower()
                        != str(expected_hash).lower()
                    ):
                        blockers.append("target_source_file_missing_or_sha256_mismatch")
                        break
    static = pd.DataFrame()
    static_unverified = 0
    if static_csv and Path(static_csv).is_file():
        static = pd.read_csv(static_csv)
        if not static.empty:
            try:
                static = validate_static_dimension(static)
            except (ValueError, KeyError) as exc:
                blockers.append(f"static_dimension_invalid:{exc}")
                static = pd.DataFrame()
            else:
                static_unverified = int((~static["attribute_verified"]).sum())
                static = static.loc[static["attribute_verified"]].copy()
    if not blockers and not frame.empty:
        gold = frame.copy()
        gold["date"] = pd.to_datetime(gold["date"]).dt.strftime("%Y-%m-%d")
        gold["generation_energy_mwh"] = [
            float(value) * _energy_scale(unit)
            for value, unit in zip(gold["generation_energy_mwh"], gold["energy_unit"], strict=True)
        ]
        gold["target_source_unit"] = gold["energy_unit"].astype(str)
        gold["energy_unit"] = "MWh/day"
        gold["target_source"] = "COES_OFFICIAL_DAILY_ENERGY"
        gold["quality_flag"] = "VERIFIED"
        try:
            gold["static_attributes_json"] = [
                _static_attributes_for_row(row, static) for _, row in gold.iterrows()
            ]
        except ValueError as exc:
            blockers.append(f"static_dimension_overlap:{exc}")
            gold = pd.DataFrame(columns=GOLD_COLUMNS)
        else:
            gold["external_covariates_status"] = "NOT_INTEGRATED"
            gold = gold[GOLD_COLUMNS]
            status = "BUILT"
    else:
        gold = pd.DataFrame(columns=GOLD_COLUMNS)
    if blockers:
        gold = pd.DataFrame(columns=GOLD_COLUMNS)
        status = "HOLD"
    elif not frame.empty:
        status = "BUILT"
    gold.to_csv(out, index=False)
    report = {
        "dataset_id": "P02_COES_GOLD_DAILY_GENERATION",
        "status": status,
        "rows_written": len(gold),
        "target": "generation_energy_mwh",
        "target_unit": "MWh/day",
        "target_source": "OFFICIAL_DAILY_COES_ONLY",
        "accepted_source_units": ["Wh", "kWh", "MWh"],
        "wide_15min_source_substitution": False,
        "static_attribute_rows_verified": len(static),
        "static_attribute_rows_not_promoted": static_unverified,
        "gold_output_bytes": out.stat().st_size,
        "gold_output_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "external_sources_integrated": [],
        "blockers": sorted(set(blockers)),
        "training_authorized": status == "BUILT" and not gold.empty,
    }
    Path(status_json).parent.mkdir(parents=True, exist_ok=True)
    Path(status_json).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report
