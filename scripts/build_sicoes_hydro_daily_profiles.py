"""Build date-resolved COES SICOES daily profiles without inventing interval semantics.

Input is the source-native long staging CSV emitted by prepare_sicoes_hydro_intervals.py.
Output is one row per date/measurement-point identity with the 96 displayed slots,
the portal-reported daily total, and completeness diagnostics. No MW/MWh conversion,
plant identity promotion, or training authorization is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ["measurement_date", "measurement_point", "company", "central", "unit"]


def _numeric(series: pd.Series) -> pd.Series:
    text = series.astype("string").str.strip().str.replace(",", ".", regex=False)
    return pd.to_numeric(text.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA}), errors="coerce")


def build_daily_profiles(staging: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    required = set(IDENTITY + [
        "interval_label", "raw_interval_value", "source_row_number",
        "source_column_number", "source_file", "source_sha256",
        "total_energy_active_mwh",
    ])
    missing = sorted(required - set(staging.columns))
    if missing:
        raise ValueError(f"Staging CSV is missing required columns: {missing}")
    frame = staging.copy()
    frame["measurement_date"] = pd.to_datetime(
        frame["measurement_date"], dayfirst=True, errors="coerce"
    ).dt.strftime("%Y-%m-%d")
    if frame["measurement_date"].isna().any() or frame["measurement_date"].eq("0001-01-01").any():
        bad = frame.loc[frame["measurement_date"].isna(), "measurement_date"].index.tolist()[:10]
        raise ValueError(f"Unparseable or sentinel measurement dates at staging rows: {bad}")
    for column in IDENTITY[1:]:
        frame[column] = frame[column].fillna("").astype(str).str.strip()
    if frame["measurement_point"].eq("").any():
        raise ValueError("Blank measurement_point values are not admissible.")
    frame["interval_label"] = frame["interval_label"].astype(str).str.strip()
    if frame["interval_label"].eq("").any():
        raise ValueError("Blank interval labels are not admissible.")
    frame["raw_interval_value"] = _numeric(frame["raw_interval_value"])
    frame["reported_total_energy_active_mwh"] = _numeric(frame["total_energy_active_mwh"])
    frame["source_column_number"] = pd.to_numeric(
        frame["source_column_number"], errors="raise"
    ).astype(int)

    group_keys = IDENTITY
    duplicate_key = group_keys + ["interval_label"]
    duplicates = frame.duplicated(duplicate_key, keep=False)
    if duplicates.any():
        sample = frame.loc[duplicates, duplicate_key].head(10).to_dict("records")
        raise ValueError(f"Duplicate date/point/interval observations detected: {sample}")

    # The portal's displayed column order is retained as slot order. Labels are
    # preserved verbatim; this deliberately avoids assuming interval start/end.
    label_order = (
        frame[["interval_label", "source_column_number"]]
        .drop_duplicates()
        .sort_values("source_column_number")
    )
    if label_order["interval_label"].duplicated().any():
        raise ValueError("An interval label maps to multiple source columns.")
    labels = label_order["interval_label"].tolist()
    if len(labels) != 96:
        raise ValueError(f"Expected 96 distinct displayed interval labels; found {len(labels)}")
    slot_names = [f"source_slot_{i:02d}" for i in range(1, 97)]
    slot_map = dict(zip(labels, slot_names, strict=True))
    frame["source_slot"] = frame["interval_label"].map(slot_map)

    metadata_columns = [
        "reported_total_energy_active_mwh", "source_file", "source_sha256",
    ]
    total_counts = frame.groupby(group_keys, dropna=False)["reported_total_energy_active_mwh"].nunique(dropna=False)\n    if total_counts.gt(1).any():\n        raise ValueError("Portal-reported daily total changes within a date/point source row.")\n    metadata = frame.groupby(group_keys, dropna=False).agg(
        reported_total_energy_active_mwh=("reported_total_energy_active_mwh", "first"),
        source_files=("source_file", lambda s: "|".join(sorted(set(s.astype(str))))),
        source_sha256s=("source_sha256", lambda s: "|".join(sorted(set(s.astype(str))))),
        source_rows=("source_row_number", "nunique"),
        interval_count=("interval_label", "nunique"),
        valid_interval_count=("raw_interval_value", "count"),
    ).reset_index()
    wide = frame.pivot(index=group_keys, columns="source_slot", values="raw_interval_value").reset_index()
    for slot in slot_names:
        if slot not in wide:
            wide[slot] = pd.NA
    result = metadata.merge(wide, on=group_keys, how="one_to_one", validate="one_to_one")
    result["missing_interval_count"] = 96 - result["interval_count"]
    result["missing_value_count"] = 96 - result["valid_interval_count"]
    result["profile_complete"] = (
        result["interval_count"].eq(96) & result["valid_interval_count"].eq(96)
    )
    result = result.sort_values(["measurement_date", "company", "central", "unit", "measurement_point"])
    result = result.reset_index(drop=True)

    report = {
        "dataset_id": "COES_SICOES_HYDRO_DAILY_SOURCE_PROFILES",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "status": "SOURCE_NATIVE_DAILY_PROFILES_BUILT",
        "rows": int(len(result)),
        "measurement_points": int(result["measurement_point"].nunique()),
        "date_min": result["measurement_date"].min(),
        "date_max": result["measurement_date"].max(),
        "profile_complete_rows": int(result["profile_complete"].sum()),
        "profile_incomplete_rows": int((~result["profile_complete"]).sum()),\n        "reported_daily_total_missing_rows": int(result["reported_total_energy_active_mwh"].isna().sum()),
        "interval_labels_in_source_order": labels,
        "slot_mapping": slot_map,
        "target_semantics": "UNVERIFIED_SOURCE_NATIVE_VALUES",
        "reported_total_semantics": "PORTAL_COLUMN_LABELLED_MWH_NOT_INDEPENDENTLY_VERIFIED",
        "plant_identity_status": "UNVERIFIED",
        "training_authorized": False,
        "prohibited_interpretations": [
            "Do not label source_slot values as MW or MWh.",
            "Do not integrate source_slot values into daily MWh.",
            "Do not treat measurement_point as an approved plant identity.",
            "Do not use reported_total_energy_active_mwh as the study target until its definition and boundary are verified.",
        ],
    }
    return result, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/interim/coes/sicoes_meter_intervals_raw.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "data/interim/coes/sicoes_hydro_daily_profiles.csv")
    args = parser.parse_args()
    source = args.input if args.input.is_absolute() else ROOT / args.input
    destination = args.output if args.output.is_absolute() else ROOT / args.output
    frame = pd.read_csv(source, dtype={"measurement_point": "string"})
    profiles, report = build_daily_profiles(frame)
    destination.parent.mkdir(parents=True, exist_ok=True)
    profiles.to_csv(destination, index=False)
    raw_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    output_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
    report.update({
        "input_file": str(source.relative_to(ROOT) if source.is_relative_to(ROOT) else source),
        "input_sha256": raw_hash,
        "output_file": str(destination.relative_to(ROOT) if destination.is_relative_to(ROOT) else destination),
        "output_sha256": output_hash,
    })
    manifest = destination.with_suffix(".manifest.json")
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
