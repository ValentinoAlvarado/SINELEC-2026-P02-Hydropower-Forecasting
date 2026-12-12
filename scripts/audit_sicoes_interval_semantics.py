"""Audit SICOES 96-slot profiles against portal-reported daily totals."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SLOTS = [f"source_slot_{i:02d}" for i in range(1, 97)]
KEYS = ["measurement_date", "measurement_point", "company", "central", "unit"]

def parse_numeric(series):
    values = series.astype("string").str.strip()
    both = values.str.contains(",", na=False) & values.str.contains(r"\.", na=False)
    comma_only = values.str.contains(",", na=False) & ~values.str.contains(r"\.", na=False)
    values.loc[both] = values.loc[both].str.replace(",", "", regex=False)
    values.loc[comma_only] = values.loc[comma_only].str.replace(",", ".", regex=False)
    return pd.to_numeric(values.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA}), errors="coerce")

def run_audit(source, output, tolerance):
    df = pd.read_csv(source, dtype={"measurement_point": "string"})
    required = KEYS + ["reported_total_energy_active_mwh"] + SLOTS
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    for c in SLOTS + ["reported_total_energy_active_mwh"]:
        df[c] = parse_numeric(df[c])
    df["interval_value_count"] = df[SLOTS].count(axis=1)
    df["interval_sum_source_native"] = df[SLOTS].sum(axis=1, min_count=1)
    total = df["reported_total_energy_active_mwh"]
    interval_sum = df["interval_sum_source_native"]

    # Convert pandas nullable extension arrays to plain NumPy arrays.
    # np.select/np.where require ndarray conditions, not pandas BooleanArray.
    total_values = total.to_numpy(dtype="float64", na_value=np.nan)
    interval_sum_values = interval_sum.to_numpy(dtype="float64", na_value=np.nan)
    total_missing = np.isnan(total_values)
    total_zero = total_values == 0
    total_negative = total_values < 0
    total_positive = total_values > 0

    total_status = np.select(
        [total_missing, total_zero, total_negative, total_positive],
        ["MISSING", "ZERO", "NEGATIVE", "POSITIVE"],
        default="UNCLASSIFIED",
    )
    valid = np.isfinite(total_values) & total_positive & np.isfinite(interval_sum_values)
    ratios = np.full(len(df), np.nan, dtype="float64")
    np.divide(interval_sum_values, total_values, out=ratios, where=valid)
    ratio_near_4 = np.isfinite(ratios) & (np.abs(ratios - 4.0) <= tolerance)
    profile_96_values = df["interval_value_count"].to_numpy(dtype="int64") == 96

    diagnostic_class = np.select(
        [
            ~profile_96_values,
            total_status == "MISSING",
            total_status == "ZERO",
            total_status == "NEGATIVE",
            valid & ratio_near_4,
            valid & ~ratio_near_4,
        ],
        [
            "INCOMPLETE_INTERVAL_VALUES",
            "TOTAL_MISSING",
            "TOTAL_ZERO",
            "TOTAL_NEGATIVE",
            "POSITIVE_TOTAL_RATIO_NEAR_4",
            "POSITIVE_TOTAL_RATIO_OUTLIER",
        ],
        default="UNCLASSIFIED",
    )

    df["reported_total_numeric"] = total_values
    df["reported_total_status"] = total_status
    df["sum_to_reported_total_ratio"] = ratios
    df["ratio_near_4"] = ratio_near_4
    df["profile_96_values"] = profile_96_values
    df["diagnostic_class"] = diagnostic_class
    output.mkdir(parents=True, exist_ok=True)
    profile = output / "sicoes_interval_semantics_profile_audit.csv"
    exceptions = output / "sicoes_interval_semantics_exceptions.csv"
    df.to_csv(profile, index=False)
    df[df["diagnostic_class"].isin(["INCOMPLETE_INTERVAL_VALUES", "TOTAL_MISSING",
        "TOTAL_ZERO", "TOTAL_NEGATIVE", "POSITIVE_TOTAL_RATIO_OUTLIER"])].to_csv(exceptions, index=False)
    ratios = pd.Series(ratios[valid], dtype="float64")
    report = {
        "status": "AUDIT_COMPLETED_DIAGNOSTIC_ONLY", "input_file": str(source), "rows": int(len(df)),
        "profiles_with_96_numeric_interval_values": int(df["profile_96_values"].sum()),
        "reported_total_status_counts": {str(k): int(v) for k,v in df["reported_total_status"].value_counts().items()},
        "diagnostic_class_counts": {str(k): int(v) for k,v in df["diagnostic_class"].value_counts().items()},
        "positive_total_ratio": {
            "count": int(ratios.count()), "mean": float(ratios.mean()) if len(ratios) else None,
            "std": float(ratios.std()) if len(ratios)>1 else None,
            "min": float(ratios.min()) if len(ratios) else None,
            "q25": float(ratios.quantile(.25)) if len(ratios) else None,
            "median": float(ratios.median()) if len(ratios) else None,
            "q75": float(ratios.quantile(.75)) if len(ratios) else None,
            "max": float(ratios.max()) if len(ratios) else None,
            "near_4_tolerance": tolerance,
            "near_4_count": int(ratio_near_4[valid].sum()),
            "outside_tolerance_count": int((~ratio_near_4[valid]).sum())},
        "outputs": {"profile_audit": str(profile), "exceptions": str(exceptions)},
        "interpretation": {"slot_unit": "UNVERIFIED", "slot_statistic": "UNVERIFIED",
            "daily_total_unit_and_boundary": "PORTAL_LABEL_ONLY_NOT_INDEPENDENTLY_VERIFIED",
            "ratio_near_4": "CONSISTENT_WITH_BUT_NOT_PROOF_OF_15_MINUTE_AVERAGE_POWER_VS_DAILY_ENERGY",
            "daily_mwh_reconstruction": "NOT_AUTHORIZED", "training_authorized": False},
        "numeric_parse_policy": {"comma_without_period": "decimal separator",
            "comma_and_period": "comma removed as thousands separator",
            "warning": "Confirm numeric locale against original SICOES export."},
        "engineering_controls": ["Do not label source slots MW or MWh.",
            "Do not multiply values by 0.25 h yet.", "Do not apply Simpson or trapezoidal quadrature before statistic is known.",
            "A ratio near 4 is not proof of units.", "Inspect all exceptions.",
            "Keep Gold and training authorization false."]}
    (output / "sicoes_interval_semantics_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv")
    p.add_argument("--output-dir", type=Path, default=ROOT / "outputs/sicoes_interval_semantics_audit")
    p.add_argument("--ratio-tolerance", type=float, default=0.001)
    a = p.parse_args()
    source = a.input if a.input.is_absolute() else ROOT / a.input
    output = a.output_dir if a.output_dir.is_absolute() else ROOT / a.output_dir
    if not source.is_file():
        raise FileNotFoundError(f"Profile CSV not found: {source}; pass --input.")
    if a.ratio_tolerance < 0:
        p.error("--ratio-tolerance must be non-negative")
    run_audit(source, output, a.ratio_tolerance)

if __name__ == "__main__":
    main()
