"""Build daily energy candidates only after explicit COES semantics are verified.

Without a reviewed semantics manifest, complete 96-slot days remain HOLD and no
MWh value is calculated. Energy registers are summed after unit conversion;
interval-average active power is integrated over 0.25 hours. This script never
authorizes Gold or training and never assigns an official entity identity.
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
import yaml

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


def _load_verified_semantics(path: str | Path | None) -> dict[str, Any] | None:
    """Load a human-reviewed source semantics contract; never infer defaults."""
    if path is None:
        return None
    semantics_path = Path(path).expanduser().resolve()
    if not semantics_path.is_file():
        raise FileNotFoundError(f"COES semantics manifest does not exist: {semantics_path}")
    payload = yaml.safe_load(semantics_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("COES semantics manifest must be a YAML/JSON object.")

    required = (
        "review_status", "parameter_id", "parameter_label", "information_type",
        "parameter_class", "quantity_unit", "interval_minutes", "intervals_per_day",
        "timestamp_timezone", "timestamp_semantics", "operating_day_rule",
        "parameter_evidence_ref", "unit_evidence_ref", "measurement_boundary",
        "measurement_boundary_status", "measurement_boundary_evidence_ref",
        "reviewer", "reviewed_at",
    )
    missing = [name for name in required if payload.get(name) in (None, "")]
    if missing:
        raise ValueError("COES semantics manifest is incomplete; missing: " + ", ".join(missing))
    review_status = str(payload["review_status"]).strip().upper()
    if review_status not in {"VERIFIED", "CORROBORATED_CANDIDATE"}:
        raise ValueError(
            "COES semantics manifest must have review_status=VERIFIED or CORROBORATED_CANDIDATE."
        )
    if str(payload["information_type"]).strip().casefold() not in {"active", "activa"}:
        raise ValueError("Only an explicitly selected active-information parameter can define generation.")
    parameter_class = str(payload["parameter_class"]).strip().upper()
    unit = str(payload["quantity_unit"]).strip()
    allowed = {
        "ACTIVE_ENERGY_DELIVERED": {"Wh", "kWh", "MWh"},
        "AVERAGE_ACTIVE_POWER_DELIVERED": {"kW", "MW"},
        "AVERAGE_ACTIVE_POWER_CANDIDATE": {"kW", "MW"},
    }
    if parameter_class not in allowed or unit not in allowed[parameter_class]:
        raise ValueError(
            f"Incompatible parameter_class/quantity_unit: {parameter_class!r}/{unit!r}."
        )
    if int(payload["interval_minutes"]) != 15 or int(payload["intervals_per_day"]) != 96:
        raise ValueError("The approved COES target contract requires 96 unique 15-minute intervals.")
    if str(payload["timestamp_timezone"]) != "America/Lima":
        raise ValueError("COES timestamp_timezone candidate must be America/Lima.")
    if str(payload["timestamp_semantics"]).upper() != "END_OF_INTERVAL":
        raise ValueError("COES timestamp_semantics candidate must be END_OF_INTERVAL.")
    if str(payload["operating_day_rule"]) != "interval_end_minus_15min_calendar_date":
        raise ValueError("operating_day_rule must be interval_end_minus_15min_calendar_date.")

    temporal_status_fields = {
        "timestamp_timezone_status": payload.get(
            "timestamp_timezone_status",
            "VERIFIED" if review_status == "VERIFIED" else "UNVERIFIED",
        ),
        "timestamp_semantics_status": payload.get(
            "timestamp_semantics_status",
            "VERIFIED" if review_status == "VERIFIED" else "UNVERIFIED",
        ),
        "operating_day_rule_status": payload.get(
            "operating_day_rule_status",
            "VERIFIED" if review_status == "VERIFIED" else "UNVERIFIED",
        ),
    }
    if review_status == "VERIFIED":
        invalid_temporal = [
            name for name, value in temporal_status_fields.items()
            if str(value).strip().upper() != "VERIFIED"
        ]
        if invalid_temporal:
            raise ValueError(
                "A VERIFIED semantics manifest requires VERIFIED temporal fields: "
                + ", ".join(invalid_temporal)
            )
    else:
        invalid_temporal = [
            name for name, value in temporal_status_fields.items()
            if str(value).strip().upper() != "CANDIDATE_NOT_VERIFIED"
        ]
        if invalid_temporal:
            raise ValueError(
                "A CORROBORATED_CANDIDATE manifest must label temporal assignment "
                "as CANDIDATE_NOT_VERIFIED: " + ", ".join(invalid_temporal)
            )
    boundary_status = str(payload["measurement_boundary_status"]).strip().upper()
    evidence_fields = ["parameter_evidence_ref", "unit_evidence_ref"]
    if review_status == "VERIFIED":
        if boundary_status != "VERIFIED":
            raise ValueError("A VERIFIED semantics manifest requires a VERIFIED measurement boundary.")
        evidence_fields.append("measurement_boundary_evidence_ref")
    else:
        if boundary_status not in {"UNRESOLVED", "CANDIDATE"}:
            raise ValueError(
                "A CORROBORATED_CANDIDATE manifest must preserve boundary status UNRESOLVED or CANDIDATE."
            )
        if parameter_class != "AVERAGE_ACTIVE_POWER_CANDIDATE":
            raise ValueError(
                "CORROBORATED_CANDIDATE requires parameter_class=AVERAGE_ACTIVE_POWER_CANDIDATE."
            )
        if str(payload["parameter_id"]).strip() != "1":
            raise ValueError("Current portal corroboration only covers parameter_id=1 (Potencia Activa).")
        if unit != "MW":
            raise ValueError("Current portal reconciliation only corroborates parameter unit MW.")
        evidence_fields.extend([
            "interval_statistic_evidence_ref",
            "daily_energy_reconciliation_evidence_ref",
            "timestamp_evidence_ref",
            "regulatory_metering_evidence_ref",
            "source_selection_provenance_ref",
        ])
        reconciliation = payload.get("empirical_reconciliation") or {}
        expected_reconciliation = {
            "rows_examined": 118,
            "rows_with_96_numeric_slots": 118,
            "median_abs_difference_mwh": 0.00025,
            "max_abs_difference_mwh": 0.0035,
        }
        for key, expected in expected_reconciliation.items():
            if reconciliation.get(key) != expected:
                raise ValueError(
                    f"empirical_reconciliation.{key} must equal {expected!r} "
                    "for this corroborated candidate contract."
                )
    for name in evidence_fields:
        if not str(payload.get(name, "")).strip():
            raise ValueError(f"{name} must point to primary or reproducible project evidence.")
    try:
        reviewed_at = pd.Timestamp(payload["reviewed_at"])
    except (TypeError, ValueError) as exc:
        raise ValueError("reviewed_at must be an ISO-8601 timestamp with a UTC offset.") from exc
    if reviewed_at.tzinfo is None:
        raise ValueError("reviewed_at must include an explicit UTC offset.")
    payload["_temporal_status_fields"] = temporal_status_fields
    payload["_semantics_path"] = str(semantics_path)
    payload["_semantics_sha256"] = sha256_file(semantics_path)
    return payload


def _energy_to_mwh_factor(semantics: dict[str, Any]) -> float:
    if semantics["parameter_class"] == "ACTIVE_ENERGY_DELIVERED":
        return {"MWh": 1.0, "kWh": 1e-3, "Wh": 1e-6}[semantics["quantity_unit"]]
    return {"MW": 0.25, "kW": 0.00025}[semantics["quantity_unit"]]


def _candidate_cache_valid(
    output_path: Path, manifest_path: Path, input_hashes: dict[str, str]
) -> bool:
    if not output_path.is_file() or not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return (
            manifest.get("input_sha256") == input_hashes
            and manifest.get("derivation_contract") == "P02_COES_DAILY_ENERGY_CANDIDATE_V2"
            and _artifact_is_valid(output_path.parent, manifest.get("output", {}))
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def build_daily_energy_candidates(
    silver_dir: str | Path = ROOT / SILVER_DEFAULT,
    output_dir: str | Path | None = None,
    force: bool = False,
    semantics_manifest: str | Path | None = None,
) -> dict[str, Any]:
    silver_dir = Path(silver_dir).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve() if output_dir else silver_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    panel_path, daily_path, silver_manifest = _read_verified_silver(silver_dir)

    semantics = _load_verified_semantics(semantics_manifest)
    input_hashes = {
        panel_path.name: sha256_file(panel_path),
        daily_path.name: sha256_file(daily_path),
        "silver_manifest.json": sha256_file(silver_dir / "silver_manifest.json"),
        "semantics_manifest": (
            semantics["_semantics_sha256"] if semantics is not None else "NOT_PROVIDED"
        ),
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
        if is_complete and n_negative == 0 and semantics is not None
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
        elif semantics is None:
            status = "HOLD_SOURCE_SEMANTICS_NOT_VERIFIED"
        elif interval_count != 96:
            status = "HOLD_PANEL_COUNT_MISMATCH"
        else:
            energy = sums[key] * _energy_to_mwh_factor(semantics)
            status = (
                "DERIVED_CANDIDATE_FROM_CORROBORATED_PORTAL_SEMANTICS"
                if semantics["review_status"] == "CORROBORATED_CANDIDATE"
                else "DERIVED_CANDIDATE_FROM_VERIFIED_INTERVAL_SEMANTICS"
            )
        records.append({
            "candidate_entity_id": key[0],
            "source_series_id": key[0],
            "source_series_label_candidate": row["source_series_label_candidate"],
            "date": key[1],
            "operating_date_status": (
                semantics["_temporal_status_fields"]["operating_day_rule_status"] if semantics
                else "UNVERIFIED"
            ),
            "generation_energy_mwh_candidate": energy,
            "valid_interval_count_in_panel": interval_count,
            "negative_intervals": n_negative,
            "complete_96_unique_regular_valid_intervals": bool(is_complete),
            "derivation_status": status,
            "parameter_id": semantics.get("parameter_id") if semantics else "",
            "parameter_label": semantics.get("parameter_label") if semantics else "",
            "parameter_class": semantics.get("parameter_class") if semantics else "UNVERIFIED",
            "source_quantity_unit": semantics.get("quantity_unit") if semantics else "UNVERIFIED",
            "measurement_boundary": semantics.get("measurement_boundary") if semantics else "UNVERIFIED",
            "formula": (
                "sum(interval_active_energy) with unit conversion"
                if semantics and semantics["parameter_class"] == "ACTIVE_ENERGY_DELIVERED"
                else (
                    "0.25 * sum(interval_average_power_MW)"
                    if semantics else "NOT_DERIVED"
                )
            ),
            "entity_identity_status": "UNMAPPED_CANDIDATE_SERIES",
            "measurement_boundary_status": (
                semantics.get("measurement_boundary_status", "UNVERIFIED")
                if semantics else "UNVERIFIED"
            ),
            "semantics_review_status": semantics.get("review_status", "HOLD") if semantics else "HOLD",
            "source_selection_status": semantics.get("source_selection_status", "NOT_ESTABLISHED") if semantics else "NOT_ESTABLISHED",
            "timestamp_timezone_status": semantics.get("timestamp_timezone_status", "UNVERIFIED") if semantics else "UNVERIFIED",
            "timestamp_semantics_status": semantics.get("timestamp_semantics_status", "UNVERIFIED") if semantics else "UNVERIFIED",
            "operating_day_rule_status": semantics.get("operating_day_rule_status", "UNVERIFIED") if semantics else "UNVERIFIED",
            "temporal_availability_status": semantics.get("temporal_availability_status", "NOT_ESTABLISHED") if semantics else "NOT_ESTABLISHED",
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
        "dataset_id": "P02_COES_DAILY_ENERGY_CANDIDATES",
        "derivation_contract": "P02_COES_DAILY_ENERGY_CANDIDATE_V2",
        "created_from_existing_silver": True,
        "rows": len(frame),
        "derived_rows": derived_rows,
        "held_rows": len(frame) - derived_rows,
        "semantics_status": (
            semantics.get("review_status", "HOLD") if semantics
            else "HOLD_SOURCE_SEMANTICS_NOT_VERIFIED"
        ),
        "source_selection_status": (
            semantics.get("source_selection_status", "NOT_ESTABLISHED")
            if semantics else "NOT_ESTABLISHED"
        ),
        "measurement_boundary_status": (
            semantics.get("measurement_boundary_status", "UNVERIFIED")
            if semantics else "UNVERIFIED"
        ),
        "temporal_availability_status": (
            semantics.get("temporal_availability_status", "NOT_ESTABLISHED")
            if semantics else "NOT_ESTABLISHED"
        ),
        "timestamp_timezone_status": (
            semantics["_temporal_status_fields"]["timestamp_timezone_status"] if semantics else "UNVERIFIED"
        ),
        "timestamp_semantics_status": (
            semantics["_temporal_status_fields"]["timestamp_semantics_status"] if semantics else "UNVERIFIED"
        ),
        "operating_day_rule_status": (
            semantics["_temporal_status_fields"]["operating_day_rule_status"] if semantics else "UNVERIFIED"
        ),
        "derivation": (
            {
                "parameter_id": semantics["parameter_id"],
                "parameter_label": semantics["parameter_label"],
                "parameter_class": semantics["parameter_class"],
                "quantity_unit": semantics["quantity_unit"],
                "timezone": semantics["timestamp_timezone"],
                "timestamp_timezone_status": semantics["_temporal_status_fields"]["timestamp_timezone_status"],
                "timestamp_semantics": semantics["timestamp_semantics"],
                "timestamp_semantics_status": semantics["_temporal_status_fields"]["timestamp_semantics_status"],
                "operating_day_rule": semantics["operating_day_rule"],
                "operating_day_rule_status": semantics["_temporal_status_fields"]["operating_day_rule_status"],
                "measurement_boundary": semantics["measurement_boundary"],
                "evidence_refs": {
                    "parameter": semantics["parameter_evidence_ref"],
                    "unit": semantics["unit_evidence_ref"],
                    "measurement_boundary": semantics["measurement_boundary_evidence_ref"],
                },
                "semantics_manifest_sha256": semantics["_semantics_sha256"],
                "review_status": semantics["review_status"],
                "source_selection_status": semantics.get("source_selection_status"),
                "empirical_reconciliation": semantics.get("empirical_reconciliation"),
                "measurement_boundary_status": semantics["measurement_boundary_status"],
                "temporal_availability_status": semantics.get("temporal_availability_status", "NOT_ESTABLISHED"),
                "evidence_refs": {
                    name: semantics.get(name)
                    for name in (
                        "parameter_evidence_ref", "unit_evidence_ref",
                        "interval_statistic_evidence_ref", "daily_energy_reconciliation_evidence_ref",
                        "timestamp_evidence_ref", "regulatory_metering_evidence_ref",
                        "source_selection_provenance_ref", "measurement_boundary_evidence_ref",
                    )
                    if semantics.get(name)
                },
                "formula": (
                    "sum(interval_active_energy) with unit conversion"
                    if semantics["parameter_class"] == "ACTIVE_ENERGY_DELIVERED"
                    else "0.25 * sum(interval_average_power_MW)"
                ),
            } if semantics else None
        ),
        "interval_completeness": "96 unique regular numeric intervals required; no partial sums or imputation.",
        "identity_status": "UNMAPPED_CANDIDATE_SERIES",
        "available_at_status": "NOT_ESTABLISHED",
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
    parser.add_argument(
        "--semantics-manifest",
        type=Path,
        default=None,
        help="Human-reviewed YAML/JSON contract. Without it, values are not converted to MWh.",
    )
    args = parser.parse_args()
    result = build_daily_energy_candidates(
        args.silver_dir, args.output_dir, force=args.force,
        semantics_manifest=args.semantics_manifest,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
