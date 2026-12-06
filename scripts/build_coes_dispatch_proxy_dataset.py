"""Build a clearly labelled daily COES executed-dispatch proxy dataset.

This is NOT plant-metered generation and NOT an energy (MWh) target. The target is
the arithmetic mean of the 48 source-native H1-H48 MW-labelled slots per daily
COES record, retained as dispatch_mean_mw. No interval timestamps or MWh are inferred.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data/raw/coes/dispatch_year"
OUT_DIR = ROOT / "data/interim/coes_dispatch_proxy"
POINTS = {"151": "C.H. CHARCANI III", "152": "C.H. CHARCANI IV", "153": "C.H. CHARCANI V"}
SLOTS = [f"H{i}" for i in range(1, 49)]


def _field(row: dict[str, Any], name: str) -> Any:
    return next((v for k, v in row.items() if str(k).casefold() == name.casefold()), None)


def _rows(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        payload = payload.get("data", payload.get("Data", []))
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected JSON array")
    return [r for r in payload if isinstance(r, dict) and "$ref" not in r]


def build_dataset(raw_dir: Path = RAW_DIR) -> tuple[pd.DataFrame, dict[str, Any]]:
    audits = sorted(raw_dir.glob("coes_dispatch_lect6_annual_audit.json"))
    if not audits:
        raise FileNotFoundError("No COES lectcodi=6 annual audit manifest found.")
    audit_path = audits[-1]
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    if audit.get("lectcodi") != 6:
        raise ValueError("Only COES executed dispatch (lectcodi=6) is admitted.")
    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    record_counts: dict[tuple[str, str], int] = defaultdict(int)
    source_hashes = []
    raw_record_count = 0
    for chunk in audit.get("chunks", []):
        path = ROOT / chunk["raw_file"]
        if not path.is_file():
            raise FileNotFoundError(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
        if digest != str(chunk["sha256"]).upper():
            raise ValueError(f"SHA-256 mismatch: {path}")
        rows = _rows(path)
        if len(rows) != int(chunk["record_count"]):
            raise ValueError(f"Record count mismatch: {path}")
        raw_record_count += len(rows)
        source_hashes.append({"path": chunk["raw_file"], "sha256": digest})
        for row in rows:
            point = str(_field(row, "Ptomedicodi") or "").strip()
            measure = str(_field(row, "Tipoinfoabrev") or "").strip().upper()
            day = str(_field(row, "Medifecha") or "").strip()[:10]
            if point not in POINTS or measure != "MW" or not day:
                continue
            try:
                pd.Timestamp(day)
            except ValueError:
                continue
            values = []
            for slot in SLOTS:
                raw = _field(row, slot)
                try:
                    value = float(str(raw).replace(",", ".")) if raw not in (None, "") else math.nan
                except (TypeError, ValueError):
                    value = math.nan
                if math.isfinite(value):
                    values.append(value)
            # Require at least 80% of the expected slots; retain missingness as metadata.
            if len(values) < 39:
                continue
            grouped[(point, day)].extend(values)
            record_counts[(point, day)] += 1
    duplicate_daily_records = {key: count for key, count in record_counts.items() if count != 1}
    if duplicate_daily_records:
        preview = list(duplicate_daily_records.items())[:10]
        raise ValueError(f"Multiple MW records for the same point/day; refusing implicit aggregation: {preview}")
    records = []
    for (point, day), values in sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1])):
        records.append({
            "entity_id": f"coes_dispatch_point_{point}",
            "entity_label": POINTS[point],
            "observed_at": pd.Timestamp(day, tz="America/Lima"),
            "dispatch_mean_mw": sum(values) / len(values),
            "valid_slot_count": len(values),
            "expected_slot_count": 48,
            "slot_coverage": len(values) / 48,
            "source_id": "COES_CDISPATCH_EXECUTED_2025",
            "target_semantics": "daily arithmetic mean of source-native H1-H48 MW-labelled executed-dispatch slots",
        })
    frame = pd.DataFrame(records)
    if frame.empty:
        raise ValueError("No usable daily rows for candidate points 151/152/153.")
    frame = frame.sort_values(["entity_id", "observed_at"]).reset_index(drop=True)
    manifest = {
        "dataset_id": "COES_EXECUTED_DISPATCH_DAILY_PROXY_CHARCANI_151_153",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "status": "PROVISIONAL_PROXY_NOT_PLANT_METERED_GENERATION",
        "training_target": "dispatch_mean_mw",
        "target_unit": "MW (source-native label; formal endpoint unit semantics still pending)",
        "target_definition": "Arithmetic mean of available finite H1-H48 values within each daily COES record; at least 39/48 slots required.",
        "entities": POINTS,
        "row_count": len(frame),
        "date_min": str(frame["observed_at"].min()),
        "date_max": str(frame["observed_at"].max()),
        "raw_record_count": raw_record_count,
        "input_audit": str(audit_path.relative_to(ROOT)) if audit_path.is_relative_to(ROOT) else str(audit_path),
        "input_chunks": source_hashes,
        "limitations": [
            "COES executed dispatch is not asserted to be metered plant generation.",
            "Point names are source metadata; plant boundary and unit aggregation remain unverified.",
            "H1-H48 slot timing and statistic remain unverified.",
            "The target is MW-labelled daily mean dispatch, never MWh.",
            "This proxy experiment cannot support conclusions about physical hydropower generation.",
        ],
        "approved_for_official_paper_results": False,
    }
    return frame, manifest


def main() -> int:
    frame, manifest = build_dataset()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dataset_path = OUT_DIR / "coes_dispatch_daily_proxy.csv"
    manifest_path = OUT_DIR / "dataset_manifest.json"
    frame.to_csv(dataset_path, index=False)
    manifest["dataset_path"] = str(dataset_path.relative_to(ROOT))
    manifest["dataset_sha256"] = hashlib.sha256(dataset_path.read_bytes()).hexdigest().upper()
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
