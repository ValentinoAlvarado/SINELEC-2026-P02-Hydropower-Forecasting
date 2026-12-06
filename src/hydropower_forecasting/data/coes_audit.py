"""Structural COES audit for CDispatch H1-H48 profiles; no physical inference."""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import pandas as pd

SLOTS = [f"h{i}" for i in range(1, 49)]
POINTS = ("151", "152", "153")
RECORD_KEYS = ("data", "records", "items", "result", "results", "mediciones")

class CoesAuditError(ValueError):
    """Raised when measurement records cannot be interpreted safely."""

def _measurement_records(payload):
    """Extract measurement rows from list, record, or common API envelope."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict) and "Ptomedicodi" in item]
    if isinstance(payload, dict):
        if "Ptomedicodi" in payload:
            return [payload]
        for key in RECORD_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict) and "Ptomedicodi" in item]
    return []

def load_point_records(raw_dir, point_codes=POINTS):
    root = Path(raw_dir)
    if not root.is_dir():
        raise FileNotFoundError(root)
    rows = []
    wanted = set(map(str, point_codes))
    skipped = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CoesAuditError(f"Invalid JSON {path.name}: {exc}") from exc
        file_rows = _measurement_records(payload)
        if not file_rows:
            skipped.append(path.name)
            continue
        for record in file_rows:
            if str(record.get("Ptomedicodi")) in wanted:
                row = dict(record)
                row["_source_file"] = path.name
                rows.append(row)
    if skipped:
        warnings.warn(
            "Ignored auxiliary JSON files without COES measurement rows: " + ", ".join(skipped),
            RuntimeWarning, stacklevel=2,
        )
    if not rows:
        raise CoesAuditError("No requested point records found")
    frame = pd.DataFrame(rows)
    required = {"Ptomedicodi", "Medifecha", "Tipoinfoabrev", *SLOTS}
    missing = required - set(frame.columns)
    if missing:
        raise CoesAuditError(f"Missing fields: {sorted(missing)}")
    frame["point_code"] = frame.Ptomedicodi.astype(str)
    frame["date"] = pd.to_datetime(frame.Medifecha, errors="coerce").dt.strftime("%Y-%m-%d")
    if frame.date.isna().any():
        raise CoesAuditError("Invalid Medifecha")
    frame["measurement_type"] = frame.Tipoinfoabrev.astype(str).str.upper()
    return frame

def _values(frame):
    values = frame[SLOTS].apply(pd.to_numeric, errors="coerce")
    if values.isna().any().any():
        raise CoesAuditError("Missing or non-numeric H1-H48 values")
    return values

def numeric_profiles(records, measurement_type="MW"):
    subset = records.loc[records.measurement_type == measurement_type.upper()].copy()
    if subset.empty:
        raise CoesAuditError(f"No {measurement_type} profiles")
    if subset.duplicated(["date", "point_code"]).any():
        raise CoesAuditError("Duplicate daily profile for date and point")
    values = _values(subset)
    return pd.DataFrame({
        "date": subset.date.to_numpy(), "point_code": subset.point_code.to_numpy(),
        "zero_slots": values.eq(0).sum(axis=1).to_numpy(),
        "positive_slots": values.gt(0).sum(axis=1).to_numpy(),
        "negative_slots": values.lt(0).sum(axis=1).to_numpy(),
        "mean_mw": values.mean(axis=1).round(6).to_numpy(),
        "min_mw": values.min(axis=1).to_numpy(), "max_mw": values.max(axis=1).to_numpy(),
    }).sort_values(["point_code", "date"]).reset_index(drop=True)

def summarize_points(daily):
    return daily.groupby("point_code", as_index=False).agg(
        days=("date", "nunique"),
        days_with_zeros=("zero_slots", lambda s: int(s.gt(0).sum())),
        days_with_48_zeros=("zero_slots", lambda s: int(s.eq(48).sum())),
        total_zero_slots=("zero_slots", "sum"),
        mean_zero_slots_per_day=("zero_slots", "mean"),
    ).assign(mean_zero_slots_per_day=lambda d: d.mean_zero_slots_per_day.round(4))

def slot_zero_frequency(records, point_code="152"):
    subset = records.loc[(records.point_code == str(point_code)) & (records.measurement_type == "MW")]
    if subset.empty:
        raise CoesAuditError(f"No MW profiles for {point_code}")
    values = _values(subset)
    return pd.DataFrame({
        "slot": [f"H{i}" for i in range(1, 49)],
        "zero_days": [int(values[f"h{i}"].eq(0).sum()) for i in range(1, 49)],
        "total_days": len(subset),
    })

def point_identity(records):
    fields = [c for c in ("Ptomedicodi","NombreEquipo","CodigoEquipo","CodigoEmpresa",
        "NombreEmpresa","CodigoUbicacion","NombreUbicacion","Tipoinfoabrev") if c in records]
    return records[fields].drop_duplicates().sort_values(["Ptomedicodi","Tipoinfoabrev"]).reset_index(drop=True)

def compare_critical_dates(records, dates=("2025-01-22","2025-02-05","2025-02-07",
        "2025-03-10","2025-05-07","2025-10-09","2025-11-09","2025-11-10")):
    subset = records.loc[records.date.isin(dates) & records.measurement_type.isin(["MW","MVAR"])]
    rows = []
    for _, record in subset.iterrows():
        values = pd.to_numeric(record[SLOTS], errors="coerce")
        if values.isna().any():
            raise CoesAuditError("Invalid critical-date profile")
        rows.append({"date":record.date,"point_code":record.point_code,
            "measurement_type":record.measurement_type,"mean":round(float(values.mean()),3),
            "min":float(values.min()),"max":float(values.max()),
            "zero_slots":int(values.eq(0).sum())})
    return pd.DataFrame(rows).sort_values(["date","point_code","measurement_type"]).reset_index(drop=True)

def run_audit(raw_dir, output_dir):
    output = Path(output_dir); output.mkdir(parents=True, exist_ok=True)
    records = load_point_records(raw_dir)
    daily = numeric_profiles(records)
    frames = {"daily":daily,"summary":summarize_points(daily),
        "slots":slot_zero_frequency(records),"identity":point_identity(records),
        "critical":compare_critical_dates(records)}
    names = {"daily":"charcani_151_152_153_daily_audit.csv",
        "summary":"charcani_151_152_153_summary.csv","slots":"charcani_152_slot_zero_audit.csv",
        "identity":"charcani_151_152_153_identity.csv",
        "critical":"charcani_151_152_153_critical_dates.csv"}
    paths = {}
    for key, frame in frames.items():
        path = output / names[key]
        frame.to_csv(path, index=False, encoding="utf-8")
        paths[key] = path
    return paths
