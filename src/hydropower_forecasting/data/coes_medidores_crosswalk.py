"""Conservative structural crosswalk for COES MedidoresGeneracion exports."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

METER_KEYS = ("data", "records", "items", "result", "results", "mediciones")
IDENTITY_FIELDS = (
    "Ptomedicodi", "Ptomedielenomb", "Central", "Equicodi", "Equipadre",
    "Equinomb", "Emprcodi", "Emprnomb", "Emprabrev", "Tipoinfocodi",
    "Tipoptomedicodi", "TptoMediCodi", "Lectcodi", "Lectocodi", "Origlectcodi",
)
CANDIDATE_POINTS = ("151", "152", "153")


class MeterCrosswalkError(ValueError):
    """Invalid or incomplete COES meter export."""


def _records(payload):
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        if any(k in payload for k in ("Medifecha", "medifecha")):
            return [payload]
        for key in METER_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return []


def _read_export(path: Path) -> tuple[pd.DataFrame, bytes]:
    raw = path.read_bytes()
    if path.suffix.lower() == ".csv":
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    elif path.suffix.lower() == ".json":
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MeterCrosswalkError(f"Invalid JSON export: {exc}") from exc
        rows = _records(payload)
        if not rows:
            raise MeterCrosswalkError("No meter records found in JSON payload/envelope")
        frame = pd.DataFrame(rows)
    else:
        raise MeterCrosswalkError("Input must be .json or .csv")
    if frame.empty:
        raise MeterCrosswalkError("Meter export is empty")
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame, raw


def _column(frame: pd.DataFrame, name: str) -> str | None:
    return next((c for c in frame.columns if c.casefold() == name.casefold()), None)


def _normalize(frame: pd.DataFrame, slots: int) -> pd.DataFrame:
    date_col = _column(frame, "Medifecha")
    point_col = _column(frame, "Ptomedicodi")
    if not date_col or not point_col:
        raise MeterCrosswalkError("Required identity fields missing: Medifecha, Ptomedicodi")
    out = frame.copy()
    out["__date"] = pd.to_datetime(out[date_col], errors="coerce").dt.strftime("%Y-%m-%d")
    out["__point"] = out[point_col].astype(str).str.strip()
    if out["__date"].isna().any() or out["__point"].eq("").any():
        raise MeterCrosswalkError("Invalid or blank Medifecha/Ptomedicodi values")
    slot_cols = []
    for i in range(1, slots + 1):
        col = _column(out, f"H{i}")
        if col is None:
            raise MeterCrosswalkError(f"Missing native slot H{i}; expected H1-H{slots}")
        slot_cols.append(col)
    out["__valid_slot_count"] = out[slot_cols].apply(
        lambda col: pd.to_numeric(col, errors="coerce").notna().sum(), axis=1
    )
    return out


def _identity_table(frame: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in IDENTITY_FIELDS if _column(frame, c)]
    if not cols:
        raise MeterCrosswalkError("No documented meter identity metadata found")
    return frame[[_column(frame, c) for c in cols]].drop_duplicates().reset_index(drop=True)


def run_crosswalk(meter_path, dispatch_dir, output_dir):
    """Write evidence tables; never upgrades a candidate to VERIFIED automatically."""
    meter_path, dispatch_dir, output_dir = map(Path, (meter_path, dispatch_dir, output_dir))
    if not meter_path.is_file():
        raise FileNotFoundError(meter_path)
    meter_raw, raw_bytes = _read_export(meter_path)
    meter = _normalize(meter_raw, 96)

    # Existing CDispatch loader retains the original fields and filters only exact point codes.
    from hydropower_forecasting.data.coes_audit import load_point_records
    dispatch = load_point_records(dispatch_dir, point_codes=CANDIDATE_POINTS)
    dispatch = dispatch.copy()
    dispatch["__date"] = dispatch["date"]
    dispatch["__point"] = dispatch["point_code"]

    meter_points = set(meter["__point"])
    dispatch_points = set(dispatch["__point"])
    identity = _identity_table(meter)
    coverage = (
        meter.groupby(["__point"], as_index=False)
        .agg(records=("__date", "size"), first_date=("__date", "min"),
             last_date=("__date", "max"), distinct_dates=("__date", "nunique"),
             complete_96_slot_rows=("__valid_slot_count", lambda s: int(s.eq(96).sum())))
        .rename(columns={"__point": "Ptomedicodi"})
    )

    rows = []
    for point in CANDIDATE_POINTS:
        d = dispatch.loc[dispatch["__point"].eq(point)]
        m = meter.loc[meter["__point"].eq(point)]
        common_dates = sorted(set(d["__date"]) & set(m["__date"]))
        status = "HOLD_UNVERIFIED"
        reason = []
        if m.empty:
            reason.append("No exact Ptomedicodi match in meter export")
        if d.empty:
            reason.append("No CDispatch rows for candidate point")
        if common_dates:
            reason.append("Exact point/date overlap exists; identity and measurement semantics remain unverified")
        else:
            reason.append("No exact point/date overlap")
        rows.append({
            "cdispatch_ptomedicodi": point,
            "meter_ptomedicodi_exact_match": not m.empty,
            "cdispatch_rows": len(d),
            "meter_rows": len(m),
            "common_dates": len(common_dates),
            "first_common_date": common_dates[0] if common_dates else "",
            "last_common_date": common_dates[-1] if common_dates else "",
            "status": status,
            "reason": "; ".join(reason),
        })
    crosswalk = pd.DataFrame(rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    identity.to_csv(output_dir / "medidores_generation_identity.csv", index=False)
    coverage.to_csv(output_dir / "medidores_generation_coverage.csv", index=False)
    crosswalk.to_csv(output_dir / "medidores_generation_charcani_crosswalk.csv", index=False)

    schema = sorted(map(str, meter_raw.columns))
    manifest = {
        "source_file": meter_path.name,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_endpoint": "NOT_RECORDED; populate from COES retrieval log",
        "query_parameters": "NOT_RECORDED; preserve original request separately",
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "bytes": len(raw_bytes),
        "records": len(meter_raw),
        "schema_sha256": hashlib.sha256("\n".join(schema).encode()).hexdigest(),
        "columns": schema,
        "native_slot_count": 96,
        "candidate_points": list(CANDIDATE_POINTS),
        "crosswalk_status": "HOLD_UNVERIFIED",
        "limitations": [
            "No unit, aggregation, boundary, or settlement meaning inferred from field names.",
            "Exact point/date overlap is a candidate link, not proof of equivalence.",
            "No fuzzy name matching, MW/MWh conversion, slot resampling, or zero imputation.",
            "Manual review of dated official catalogue and measurement semantics is required.",
        ],
    }
    (output_dir / "medidores_generation_raw_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = [
        "# COES MedidoresGeneracion crosswalk run",
        "",
        f"- Input: `{meter_path.name}`",
        f"- Records: {len(meter_raw)}",
        f"- SHA-256: `{manifest['sha256']}`",
        "- Result: **HOLD / UNVERIFIED** for points 151, 152 and 153.",
        "",
        "Exact point/date overlap is reported only as a candidate association. This run does not establish",
        "measurement identity, units, interval semantics, measurement boundary, or permission for research use.",
        "No conversion, resampling, fuzzy join, zero imputation, or model training is performed.",
        "",
        "| " + " | ".join(crosswalk.columns) + " |",
        "| " + " | ".join(["---"] * len(crosswalk.columns)) + " |",
        *["| " + " | ".join(str(v) for v in row) + " |" for row in crosswalk.itertuples(index=False, name=None)],
    ]
    (output_dir / "medidores_generation_semantics_report.md").write_text(
        "\n".join(report) + "\n", encoding="utf-8"
    )
    return crosswalk
