"""Normalize one CSV/TXT station variable into Silver without inferring units or availability."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from hydropower_forecasting.sources.local_import import sha256_file

ROOT = Path(__file__).resolve().parents[1]
FREQUENCY_ALIASES = {
    "daily": "D", "day": "D", "d": "D",
    "hourly": "h", "hour": "h", "h": "h",
    "15min": "15min", "15-minute": "15min",
    "30min": "30min", "30-minute": "30min",
}


def _timestamps(values: pd.Series, timezone: str, label: str) -> pd.Series:
    converted = []
    for index, value in values.items():
        try:
            stamp = pd.Timestamp(value)
            if pd.isna(stamp):
                raise ValueError("null")
            if stamp.tzinfo is None:
                stamp = stamp.tz_localize(timezone, ambiguous="raise", nonexistent="raise")
            converted.append(stamp.tz_convert("UTC"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid {label} at source row {index + 2}: {value!r}") from exc
    return pd.Series(converted, index=values.index, dtype="datetime64[ns, UTC]")


def normalize_export(
    manifest_path: str | Path,
    *,
    observed_at_column: str,
    available_at_column: str | None,
    value_column: str,
    source_timezone: str | None = None,
    trace_code: str | None = None,
    missing_codes: tuple[str, ...] = ("",),
    output_root: str | Path | None = None,
    repo_root: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(repo_root) if repo_root is not None else ROOT
    manifest_file = Path(manifest_path)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    raw_relative = manifest.get("raw", {}).get("relative_path")
    if not raw_relative:
        raise ValueError("Manifest has no raw.relative_path; legacy or malformed records cannot be normalized.")
    raw_path = root / raw_relative
    if not raw_path.is_file():
        raise FileNotFoundError(f"Bronze original is missing: {raw_path}")
    raw_hash = sha256_file(raw_path)
    if raw_hash != manifest["raw"]["sha256"]:
        raise ValueError("Bronze SHA-256 mismatch; refusing to normalize altered source bytes.")
    if raw_path.suffix.lower() not in {".csv", ".txt"}:
        raise ValueError("Only CSV/TXT are supported by this normalizer; XLSX/NetCDF need a source-specific parser.")
    timezone = source_timezone or manifest["measurement"].get("source_timezone")
    if not timezone:
        raise ValueError("An explicit IANA source timezone is required.")

    source = pd.read_csv(
        raw_path, sep=None, engine="python", dtype=str,
        keep_default_na=False, encoding="utf-8-sig",
    )
    needed = {observed_at_column, value_column}
    if available_at_column:
        needed.add(available_at_column)
    missing_columns = needed - set(source.columns)
    if missing_columns:
        raise ValueError(f"Source columns not found: {sorted(missing_columns)}")
    if source.empty:
        raise ValueError("Source CSV/TXT contains no data records.")

    observed = _timestamps(source[observed_at_column], timezone, observed_at_column)
    available = (
        _timestamps(source[available_at_column], timezone, available_at_column)
        if available_at_column
        else pd.Series(pd.NaT, index=source.index, dtype="datetime64[ns, UTC]")
    )
    raw_values = source[value_column].astype(str).str.strip()
    trace_mask = pd.Series(False, index=source.index)
    if trace_code is not None:
        trace_mask = raw_values.str.casefold().eq(trace_code.casefold())
    absent_mask = raw_values.isin(set(missing_codes)) | trace_mask
    numeric = pd.to_numeric(raw_values.where(~absent_mask), errors="coerce")
    invalid = ~absent_mask & numeric.isna()
    if invalid.any():
        samples = raw_values.loc[invalid].head(5).tolist()
        raise ValueError(f"Non-numeric source values need an explicit parser: {samples}")
    if observed.duplicated().any():
        duplicated = observed[observed.duplicated(keep=False)].astype(str).tolist()[:10]
        raise ValueError(f"Duplicate observation timestamps require source review: {duplicated}")

    quality = pd.Series("OK", index=source.index, dtype=str)
    quality.loc[absent_mask & ~trace_mask] = "SOURCE_MISSING"
    quality.loc[trace_mask] = "TRACE_NOT_ZERO"
    if "quality_flag" in source.columns:
        quality = source["quality_flag"].astype(str).where(
            source["quality_flag"].astype(str).str.strip().ne(""), quality
        )

    frequency_label = str(manifest["measurement"]["declared_frequency"]).strip().casefold()
    frequency = FREQUENCY_ALIASES.get(frequency_label)
    gap_count = None
    if frequency:
        expected = pd.date_range(observed.min(), observed.max(), freq=frequency)
        gap_count = max(0, len(expected) - observed.nunique())

    station_id = str(manifest["request"]["station_id"])
    variable = str(manifest["measurement"]["declared_variable"])
    unit = str(manifest["measurement"]["declared_unit"])
    silver = pd.DataFrame({
        "entity_id": station_id,
        "station_id": station_id,
        "basin_id": manifest["request"].get("basin_id"),
        "variable": variable,
        "value": numeric,
        "unit": unit,
        "observed_at": observed.map(lambda value: value.isoformat()),
        "available_at": available.map(
            lambda value: value.isoformat() if pd.notna(value) else ""
        ),
        "source_id": manifest["source_id"],
        "quality_flag": quality,
        "source_record_number": range(2, len(source) + 2),
        "source_sha256": raw_hash,
    })
    base = Path(output_root) if output_root else ROOT / "data" / "interim" / "multisource"
    directory = base / str(manifest["source_id"]) / station_id
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{variable}_{raw_hash[:12]}"
    output_path = directory / f"{stem}.csv"
    sidecar_path = directory / f"{stem}.manifest.json"
    if output_path.exists() or sidecar_path.exists():
        raise FileExistsError("Silver output exists; refusing to overwrite a prior normalization.")
    silver.to_csv(output_path, index=False)
    resolved_output = output_path.resolve()
    try:
        output_reference = resolved_output.relative_to(root.resolve()).as_posix()
    except ValueError:
        output_reference = str(resolved_output)
    quality_status = (
        "HOLD_DATA_QUALITY"
        if gap_count not in (None, 0) or numeric.isna().any()
        else "HOLD_AVAILABILITY_NOT_ESTABLISHED"
        if not available_at_column
        else "PENDING_CROSSWALK_AND_RIGHTS"
    )
    report = {
        "normalization_status": "NORMALIZED",
        "quality_status": quality_status,
        "availability_status": "EXPLICIT_COLUMN_NORMALIZED" if available_at_column else "NOT_ESTABLISHED",
        "source_id": manifest["source_id"],
        "station_id": station_id,
        "basin_id": manifest["request"].get("basin_id"),
        "variable": variable,
        "unit": unit,
        "frequency": frequency_label,
        "timezone_used": timezone,
        "raw_sha256": raw_hash,
        "source_rows": len(source),
        "normalized_rows": len(silver),
        "observed_period_utc": {
            "start": observed.min().isoformat(),
            "end": observed.max().isoformat(),
        },
        "available_at_column": available_at_column,
        "duplicate_observation_timestamps": int(observed.duplicated().sum()),
        "missing_numeric_values": int(numeric.isna().sum()),
        "trace_values_not_converted_to_zero": int(trace_mask.sum()),
        "expected_frequency_gap_count": gap_count,
        "unit_conversions_applied": False,
        "imputation_applied": False,
        "output": output_reference,
        "training_authorized": False,
    }
    sidecar_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--observed-at-column", required=True)
    parser.add_argument(
        "--available-at-column",
        help="Verified source publication/availability timestamp column; omit when not supplied by source.",
    )
    parser.add_argument("--value-column", required=True)
    parser.add_argument("--source-timezone")
    parser.add_argument("--trace-code")
    parser.add_argument("--missing-code", action="append", default=[""])
    args = parser.parse_args(argv)
    report = normalize_export(
        args.manifest,
        observed_at_column=args.observed_at_column,
        available_at_column=args.available_at_column,
        value_column=args.value_column,
        source_timezone=args.source_timezone,
        trace_code=args.trace_code,
        missing_codes=tuple(args.missing_code),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
