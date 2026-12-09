"""Build daily energy candidates from an existing COES 15-minute Silver panel.

The script never reacquires or rebuilds RAW/BRONZE/SILVER. It reads the existing
Silver panel and derives a candidate daily MWh value only for complete 96-slot
days, using the project formula E_D = 0.25 * sum(P_i). The assumption that each
P_i is interval-average MW is recorded explicitly; entity identity and boundary
remain unapproved.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SILVER_DEFAULT = Path("data/processed/coes_interval_silver_2018_2026")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact_is_valid(base: Path, record: dict[str, Any]) -> bool:
    name = str(record.get("path", ""))
    if not name or Path(name).name != name:
        return False
    path = base / name
    return (
        path.is_file()
        and path.stat().st_size == int(record.get("bytes", -1))
        and sha256_file(path) == record.get("sha256")
    )


def _read_verified_silver(silver_dir: Path) -> tuple[Path, Path, dict[str, Any]]:
    manifest_path = silver_dir / "silver_manifest.json"
    panel_path = silver_dir / "silver_coes_15min_panel.csv.gz"
    daily_path = silver_dir / "silver_coes_daily_quality.csv"
    if not all(path.is_file() for path in (manifest_path, panel_path, daily_path)):
        raise FileNotFoundError(
            "Faltan Silver outputs. Ejecuta RAW → BRONZE → SILVER una sola vez."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    outputs = manifest.get("outputs", [])
    interval_count = int(manifest.get("zero_run_review_threshold_intervals", 0) or 0)
    threshold_minutes = float(manifest.get("zero_run_review_threshold_minutes", 0) or 0)
    inferred_interval_minutes = threshold_minutes / interval_count if interval_count else 0
    if inferred_interval_minutes != 15:
        raise ValueError(
            "The supplied formula is specific to 15-minute intervals; "
            f"Silver manifest indicates {inferred_interval_minutes} minutes."
        )
    required = {panel_path.name, daily_path.name}
    recorded = {str(item.get("path")) for item in outputs}
    if not required.issubset(recorded):
        raise ValueError("El manifiesto Silver no registra el panel y la calidad diaria.")
    for item in outputs:
        if not _artifact_is_valid(silver_dir, item):
            raise ValueError(f"Artefacto Silver ausente o checksum incorrecto: {item.get('path')}")
    return panel_path, daily_path, manifest


def _candidate_cache_valid(
    output_path: Path, manifest_path: Path, input_hashes: dict[str, str]
) -> bool:
    if not output_path.is_file() or not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return (
            manifest.get("input_sha256") == input_hashes
            and manifest.get("formula") == "generation_energy_mwh_candidate = 0.25 * sum(96 interval-average MW values)"
            and _artifact_is_valid(output_path.parent, manifest.get("output", {}))
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def build_daily_energy_candidates(
    silver_dir: str | Path = ROOT / SILVER_DEFAULT,
    output_dir: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    silver_dir = Path(silver_dir).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve() if output_dir else silver_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    panel_path, daily_path, silver_manifest = _read_verified_silver(silver_dir)

    input_hashes = {
        panel_path.name: sha256_file(panel_path),
        daily_path.name: sha256_file(daily_path),
        "silver_manifest.json": sha256_file(silver_dir / "silver_manifest.json"),
    }
    output_path = output_dir / "coes_daily_energy_candidates.csv"
    manifest_path = output_dir / "coes_daily_energy_candidates_manifest.json"

    if not force and _candidate_cache_valid(output_path, manifest_path, input_hashes):
        cached = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {
            "status": "REUSED",
            "output": str(output_path),
            "rows": cached.get("rows"),
            "derived_rows": cached.get("derived_rows"),
            "manifest": str(manifest_path),
        }

    daily = pd.read_csv(daily_path, low_memory=False)
    required_columns = {
        "source_series_id",
        "source_series_label_candidate",
        "operating_date_candidate",
        "negative_intervals",
        "complete_96_unique_regular_valid_intervals",
    }
    missing = sorted(required_columns - set(daily.columns))
    if missing:
        raise ValueError(f"Silver daily QC missing columns: {missing}")
    if daily.duplicated(["source_series_id", "operating_date_candidate"]).any():
        raise ValueError("Silver daily QC has duplicate series/date keys.")

    complete = daily["complete_96_unique_regular_valid_intervals"].astype("string").str.casefold().isin(
        {"true", "1", "yes"}
    )
    negative = pd.to_numeric(daily["negative_intervals"], errors="coerce").fillna(0).astype(int)
    keys = list(zip(
        daily["source_series_id"].astype(str),
        daily["operating_date_candidate"].astype(str),
    ))
    eligible = {
        key for key, is_complete, n_negative in zip(keys, complete, negative)
        if is_complete and n_negative == 0
    }
    sums: dict[tuple[str, str], float] = {key: 0.0 for key in eligible}
    counts: dict[tuple[str, str], int] = {key: 0 for key in eligible}

    with gzip.open(panel_path, "rt", encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, None)
        if not header or len(header) < 6:
            raise ValueError("Silver panel has no measurement columns.")
        if header[:5] != [
            "interval_end_timestamp_source",
            "interval_start_timestamp_candidate",
            "operating_date_candidate",
            "source_file",
            "timestamp_sequence_flag",
        ]:
            raise ValueError("Silver panel schema does not match the expected 5 metadata columns.")
        eligible_series_ids = {key[0] for key in eligible}
        series_positions = [
            (header[position], position)
            for position in range(5, len(header))
            if header[position] in eligible_series_ids
        ]
        if series_positions:
            for line_number, row in enumerate(reader, start=2):
                if len(row) != len(header):
                    raise ValueError(f"Silver panel row {line_number} has an invalid field count.")
                day = row[2]
                for series_id, position in series_positions:
                    key = (series_id, day)
                    if key not in eligible:
                        continue
                    value = row[position].strip()
                    if value == "":
                        continue
                    number = float(value)
                    if math.isfinite(number):
                        sums[key] += number
                        counts[key] += 1

    records: list[dict[str, Any]] = []
    for row, key, is_complete, n_negative in zip(daily.to_dict("records"), keys, complete, negative):
        interval_count = counts.get(key, 0)
        energy: float | None = None
        if not is_complete:
            status = "HOLD_INCOMPLETE_96_INTERVAL_DAY"
        elif n_negative > 0:
            status = "HOLD_NEGATIVE_INTERVAL_REVIEW"
        elif interval_count != 96:
            status = "HOLD_PANEL_COUNT_MISMATCH"
        else:
            energy = sums[key] * 0.25
            status = "FORMULA_APPLIED_96_INTERVAL_AVERAGE_MW_ASSUMPTION"
        records.append({
            "candidate_entity_id": key[0],
            "source_series_id": key[0],
            "source_series_label_candidate": row["source_series_label_candidate"],
            "date": key[1],
            "generation_energy_mwh_candidate": energy,
            "valid_interval_count_in_panel": interval_count,
            "negative_intervals": n_negative,
            "complete_96_unique_regular_valid_intervals": bool(is_complete),
            "derivation_status": status,
            "formula": "0.25 * sum(P_i)",
            "interval_statistic_assumption": "P_i is interval-average active power in MW over 15 minutes",
            "entity_identity_status": "UNMAPPED_CANDIDATE_SERIES",
            "measurement_boundary_status": "UNVERIFIED",
            "gold_authorized": False,
            "training_authorized": False,
        })

    frame = pd.DataFrame.from_records(records)
    frame.to_csv(output_path, index=False, na_rep="")
    derived_rows = int(frame["generation_energy_mwh_candidate"].notna().sum())
    output_record = {
        "path": output_path.name,
        "bytes": output_path.stat().st_size,
        "sha256": sha256_file(output_path),
    }
    result = {
        "dataset_id": "P02_COES_DAILY_ENERGY_FORMULA_CANDIDATES",
        "created_from_existing_silver": True,
        "rows": len(frame),
        "derived_rows": derived_rows,
        "held_rows": len(frame) - derived_rows,
        "formula": "generation_energy_mwh_candidate = 0.25 * sum(96 interval-average MW values)",
        "assumption": "Each source value is interval-average active power in MW over an exact 15-minute interval.",
        "interval_completeness": "96 unique regular numeric intervals required; no partial sums or imputation.",
        "identity_status": "UNMAPPED_CANDIDATE_SERIES",
        "measurement_boundary_status": "UNVERIFIED",
        "gold_authorized": False,
        "training_authorized": False,
        "input_sha256": input_hashes,
        "output": output_record,
    }
    manifest_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"status": "BUILT", "output": str(output_path), "manifest": str(manifest_path),
            "rows": len(frame), "derived_rows": derived_rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-dir", default=str(SILVER_DEFAULT))
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--force", action="store_true", help="Rebuild even when the candidate cache is valid.")
    args = parser.parse_args()
    result = build_daily_energy_candidates(args.silver_dir, args.output_dir, force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
