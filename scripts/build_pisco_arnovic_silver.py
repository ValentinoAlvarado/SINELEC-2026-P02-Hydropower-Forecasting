"""Build an auditable, year-partitioned Parquet Silver for PISCO-ARNOVIC v1.1.

The source is modelled discharge, not observed gauge flow. Negative values are
preserved and tagged; no clipping, filling, COMID-to-plant mapping or training
admission is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATASET_ID = "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow"
NETCDF_NAME = "PISCO_ARNOVIC_v1.1.nc"
EXPECTED_TIME_COUNT = 16_436
EXPECTED_COMID_COUNT = 11_913
QUALITY_CODES = {
    "0": "VALID_MODELLED_FLOW",
    "1": "NEGATIVE_MODEL_OUTPUT_PRESERVED",
    "2": "MISSING_OR_NONFINITE_SOURCE_VALUE",
}


class PiscoArnovicSilverError(ValueError):
    """The PISCO-ARNOVIC NetCDF does not satisfy the versioned Silver contract."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_manifest(manifest_path: Path, raw_dir: Path) -> tuple[dict[str, Any], Path]:
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("dataset_id") != DATASET_ID:
        raise PiscoArnovicSilverError(
            f"Unexpected PISCO-ARNOVIC dataset_id: {manifest.get('dataset_id')!r}"
        )
    if manifest.get("hydrology_product_class") != "HYDROLOGICAL_MODEL_SIMULATION":
        raise PiscoArnovicSilverError("Source manifest does not declare a hydrological model simulation.")
    component = (manifest.get("components") or {}).get(NETCDF_NAME)
    if not component:
        raise PiscoArnovicSilverError(f"Source manifest has no {NETCDF_NAME!r} component.")
    candidate = Path(str(component.get("path") or ""))
    # CI artifact paths retain the runner's absolute path; resolve by the stable basename locally.
    if not candidate.is_absolute() or not candidate.is_file():
        candidate = raw_dir / NETCDF_NAME
    if not candidate.is_file():
        raise FileNotFoundError(
            f"NetCDF component was not found at its manifest path or {candidate}."
        )
    expected_size = int(component.get("bytes", -1))
    expected_sha = str(component.get("sha256") or "").lower()
    if candidate.stat().st_size != expected_size:
        raise PiscoArnovicSilverError(
            f"NetCDF byte-size mismatch: expected {expected_size}, received {candidate.stat().st_size}."
        )
    actual_sha = sha256_file(candidate)
    if actual_sha != expected_sha:
        raise PiscoArnovicSilverError(
            f"NetCDF SHA-256 mismatch: expected {expected_sha}, received {actual_sha}."
        )
    return manifest, candidate


def _decode_daily_times(
    time_variable: Any,
    *,
    expected_start: str = "1981-01-01",
    expected_end: str = "2025-12-31",
) -> pd.DatetimeIndex:
    try:
        from netCDF4 import num2date
    except ImportError as exc:
        raise PiscoArnovicSilverError("Install netCDF4 through the hydromet extra.") from exc
    units = str(getattr(time_variable, "units", "") or "").strip()
    calendar = str(getattr(time_variable, "calendar", "standard") or "standard")
    if not units:
        raise PiscoArnovicSilverError("PISCO-ARNOVIC time coordinate has no CF units.")
    decoded = num2date(
        np.asarray(time_variable[:]),
        units=units,
        calendar=calendar,
        only_use_cftime_datetimes=False,
        only_use_python_datetimes=True,
    )
    timestamps = []
    for value in decoded:
        timestamps.append(
            f"{int(value.year):04d}-{int(value.month):02d}-{int(value.day):02d}T"
            f"{int(value.hour):02d}:{int(value.minute):02d}:{int(value.second):02d}"
        )
    result = pd.DatetimeIndex(pd.to_datetime(timestamps, utc=True, errors="coerce"))
    if result.isna().any() or result.has_duplicates or not result.is_monotonic_increasing:
        raise PiscoArnovicSilverError("PISCO-ARNOVIC time axis is invalid or not strictly increasing.")
    if len(result) > 1 and not np.all(np.diff(result.asi8) == pd.Timedelta(days=1).value):
        raise PiscoArnovicSilverError("PISCO-ARNOVIC time axis is not daily and continuous.")
    if (
        result[0] != pd.Timestamp(expected_start, tz="UTC")
        or result[-1] != pd.Timestamp(expected_end, tz="UTC")
    ):
        raise PiscoArnovicSilverError(
            f"Unexpected PISCO-ARNOVIC period {result[0]}..{result[-1]}; "
            f"expected {expected_start}..{expected_end}."
        )
    return result


def build_silver(
    *,
    raw_dir: Path,
    manifest_path: Path,
    output_dir: Path,
    chunk_days: int = 64,
    expected_time_count: int = EXPECTED_TIME_COUNT,
    expected_comid_count: int = EXPECTED_COMID_COUNT,
    expected_start: str = "1981-01-01",
    expected_end: str = "2025-12-31",
) -> dict[str, Any]:
    if chunk_days < 1 or chunk_days > 366:
        raise ValueError("chunk_days must be between 1 and 366.")
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
        from netCDF4 import Dataset
    except ImportError as exc:
        raise PiscoArnovicSilverError(
            'Install the hydromet extra: python -m pip install -e ".[hydromet]"'
        ) from exc

    manifest, netcdf_path = _load_manifest(manifest_path, raw_dir)
    manifest_sha = sha256_file(manifest_path)
    with Dataset(netcdf_path, mode="r") as dataset:
        for name in ("time", "comid", "flow"):
            if name not in dataset.variables:
                raise PiscoArnovicSilverError(f"NetCDF is missing required variable {name!r}.")
        time_variable = dataset.variables["time"]
        comid_variable = dataset.variables["comid"]
        flow_variable = dataset.variables["flow"]
        times = _decode_daily_times(
            time_variable, expected_start=expected_start, expected_end=expected_end
        )
        comids_raw = np.asarray(comid_variable[:])
        comids = np.asarray([
            str(value.item() if hasattr(value, "item") else value) for value in comids_raw
        ])
        if len(times) != expected_time_count or len(comids) != expected_comid_count:
            raise PiscoArnovicSilverError(
                f"Unexpected dimensions: time={len(times)} (expected {expected_time_count}), "
                f"COMID={len(comids)} (expected {expected_comid_count})."
            )
        if len(set(comids.tolist())) != len(comids):
            raise PiscoArnovicSilverError("COMID coordinate contains duplicates.")
        if tuple(flow_variable.dimensions) != ("time", "comid"):
            raise PiscoArnovicSilverError(
                f"Expected flow dimensions ('time','comid'), found {tuple(flow_variable.dimensions)}."
            )
        if tuple(flow_variable.shape) != (len(times), len(comids)):
            raise PiscoArnovicSilverError("Flow matrix shape disagrees with time and COMID coordinates.")
        unit = str(getattr(flow_variable, "units", "") or "").strip()
        if unit != "m3/s":
            raise PiscoArnovicSilverError(
                f"Expected source-native flow unit 'm3/s'; received {unit!r}. No conversion is inferred."
            )

        source_component = (manifest.get("components") or {}).get(NETCDF_NAME, {})
        manifest_validation = (
            (manifest.get("validation") or {}).get(NETCDF_NAME, {}).get("variables") or {}
        ).get("flow", {})
        declared_negative_count = int(manifest_validation.get("negative_value_count", -1))
        declared_finite_count = int(manifest_validation.get("finite_value_count", -1))

        recipe = {
            "dataset_id": DATASET_ID,
            "product_version": "1.1",
            "netcdf_sha256": source_component.get("sha256"),
            "source_manifest_sha256": manifest_sha,
            "time_count": len(times),
            "comid_count": len(comids),
            "time_start": times[0].isoformat(),
            "time_end": times[-1].isoformat(),
            "flow_variable": "flow",
            "flow_unit": unit,
            "chunk_days": chunk_days,
            "row_contract_version": "1.0.0",
            "negative_value_policy": "PRESERVE_AND_FLAG_NO_CLIPPING",
            "missing_value_policy": "PRESERVE_AS_NULL_NO_IMPUTATION",
        }
        signature = hashlib.sha256(
            json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        base = output_dir.expanduser().resolve()
        base.mkdir(parents=True, exist_ok=True)
        final_dir = base / f"recipe={signature[:12]}"
        final_manifest = final_dir / "pisco_arnovic_silver_manifest.json"
        if final_dir.exists():
            if not final_manifest.is_file():
                raise FileExistsError(
                    f"Existing output directory lacks a manifest; inspect it before writing: {final_dir}"
                )
            cached = json.loads(final_manifest.read_text(encoding="utf-8"))
            if cached.get("recipe_signature") == signature:
                for item in cached.get("output_files", []):
                    output_file = final_dir / item["relative_path"]
                    if (
                        not output_file.is_file()
                        or output_file.stat().st_size != int(item["bytes"])
                        or sha256_file(output_file) != item["sha256"]
                    ):
                        raise PiscoArnovicSilverError(
                            f"Cached Parquet file no longer matches the manifest: {output_file}"
                        )
                return {
                    "status": "REUSED",
                    "output_dir": str(final_dir),
                    "manifest": str(final_manifest),
                    "rows": cached.get("rows"),
                    "recipe_signature": signature,
                    "training_authorized": False,
                }
            raise FileExistsError(f"Existing Silver output has a different recipe: {final_dir}")

        staging = Path(tempfile.mkdtemp(prefix=".pisco_arnovic_silver_", dir=base))
        writers: dict[int, Any] = {}
        temporary_files: dict[int, Path] = {}
        yearly_stats: dict[int, dict[str, Any]] = {}
        total_rows = 0
        finite_count = 0
        negative_count = 0
        missing_count = 0
        observed_min = float("inf")
        observed_max = float("-inf")
        schema = pa.schema([
            pa.field("observed_at", pa.timestamp("ns", tz="UTC"), nullable=False),
            pa.field("comid", pa.string(), nullable=False),
            pa.field("simulated_discharge_m3_s", pa.float32(), nullable=True),
            pa.field("quality_code", pa.uint8(), nullable=False),
            pa.field("unit", pa.string(), nullable=False),
            pa.field("modelled_not_observed", pa.bool_(), nullable=False),
        ])
        try:
            for start in range(0, len(times), chunk_days):
                stop = min(start + chunk_days, len(times))
                raw_values = np.ma.asarray(flow_variable[start:stop, :])
                values = np.asarray(np.ma.filled(raw_values, np.nan), dtype=np.float32)
                if values.shape != (stop - start, len(comids)):
                    raise PiscoArnovicSilverError(
                        f"Unexpected source chunk shape at [{start}:{stop}]: {values.shape}"
                    )
                finite = np.isfinite(values)
                negative = finite & (values < 0)
                missing = ~finite
                finite_values = values[finite]
                if finite_values.size:
                    observed_min = min(observed_min, float(finite_values.min()))
                    observed_max = max(observed_max, float(finite_values.max()))
                finite_count += int(finite.sum())
                negative_count += int(negative.sum())
                missing_count += int(missing.sum())

                chunk_times = times[start:stop].to_numpy(dtype="datetime64[ns]")
                years = pd.DatetimeIndex(times[start:stop]).year.to_numpy()
                for year in np.unique(years):
                    local_positions = np.flatnonzero(years == year)
                    year_values = values[local_positions, :]
                    year_times = chunk_times[local_positions]
                    q = np.zeros(year_values.shape, dtype=np.uint8)
                    q[np.isfinite(year_values) & (year_values < 0)] = 1
                    q[~np.isfinite(year_values)] = 2
                    year_number = int(year)
                    flat_values = year_values.reshape(-1)
                    table = pa.Table.from_arrays([
                        pa.array(np.repeat(year_times, len(comids)), type=pa.timestamp("ns", tz="UTC")),
                        pa.array(np.tile(comids, len(year_times)), type=pa.string()),
                        pa.array(flat_values, type=pa.float32(), from_pandas=True),
                        pa.array(q.reshape(-1), type=pa.uint8()),
                        pa.array(np.repeat(np.asarray([unit], dtype=object), flat_values.size), type=pa.string()),
                        pa.array(np.ones(flat_values.size, dtype=bool), type=pa.bool_()),
                    ], schema=schema)
                    year_dir = staging / f"year={year_number}"
                    year_dir.mkdir(parents=True, exist_ok=True)
                    output_file = year_dir / "part-00000.parquet"
                    if year_number not in writers:
                        temporary_files[year_number] = output_file
                        writers[year_number] = pq.ParquetWriter(
                            output_file,
                            schema=schema,
                            compression="zstd",
                            use_dictionary=["comid", "unit"],
                            write_statistics=True,
                        )
                        yearly_stats[year_number] = {"rows": 0, "negative": 0, "missing": 0}
                    writers[year_number].write_table(table, row_group_size=250_000)
                    stats = yearly_stats[year_number]
                    stats["rows"] += int(table.num_rows)
                    stats["negative"] += int((q == 1).sum())
                    stats["missing"] += int((q == 2).sum())
                    total_rows += int(table.num_rows)
                if start == 0 or stop == len(times) or stop % 512 == 0:
                    print(
                        f"[ARNOVIC] processed {stop:,}/{len(times):,} days; "
                        f"rows={total_rows:,}; negatives={negative_count:,}",
                        flush=True,
                    )

            for writer in writers.values():
                writer.close()
            writers.clear()

            if total_rows != len(times) * len(comids):
                raise PiscoArnovicSilverError(
                    f"Output row count mismatch: {total_rows} != {len(times) * len(comids)}."
                )
            if declared_finite_count >= 0 and finite_count != declared_finite_count:
                raise PiscoArnovicSilverError(
                    f"Finite-value count mismatch: {finite_count} != manifest {declared_finite_count}."
                )
            if declared_negative_count >= 0 and negative_count != declared_negative_count:
                raise PiscoArnovicSilverError(
                    f"Negative-value count mismatch: {negative_count} != manifest {declared_negative_count}."
                )

            output_files = []
            for year, temporary_file in sorted(temporary_files.items()):
                relative = temporary_file.relative_to(staging).as_posix()
                output_files.append({
                    "relative_path": relative,
                    "bytes": temporary_file.stat().st_size,
                    "sha256": sha256_file(temporary_file),
                    "year": year,
                    **yearly_stats[year],
                })
            summary = {
                "schema_version": "1.0.0",
                "status": "BUILT_BRONZE_SILVER_MODELLED_FLOW",
                "generated_at_utc": datetime.now(UTC).isoformat(),
                "dataset_id": DATASET_ID,
                "source_id": "pisco_arnovic_v1_1",
                "provider": manifest.get("provider"),
                "resource_url": manifest.get("source_record_url"),
                "product_version": "1.1",
                "hydrology_product_class": "HYDROLOGICAL_MODEL_SIMULATION",
                "modelled_not_observed": True,
                "observed_gauge_data_included": False,
                "raw_path": str(netcdf_path),
                "raw_bytes": netcdf_path.stat().st_size,
                "raw_sha256": source_component.get("sha256"),
                "source_manifest_path": str(manifest_path),
                "source_manifest_sha256": manifest_sha,
                "time_start": times[0].isoformat(),
                "time_end": times[-1].isoformat(),
                "time_count": len(times),
                "comid_count": len(comids),
                "rows": total_rows,
                "finite_value_count": finite_count,
                "missing_or_nonfinite_value_count": missing_count,
                "negative_value_count": negative_count,
                "minimum_simulated_flow_m3_s": observed_min if finite_count else None,
                "maximum_simulated_flow_m3_s": observed_max if finite_count else None,
                "negative_value_policy": "PRESERVED_AND_FLAGGED_NO_CLIPPING",
                "quality_codes": QUALITY_CODES,
                "row_schema": str(schema),
                "compression": "zstd",
                "recipe": recipe,
                "recipe_signature": signature,
                "output_files": output_files,
                "comid_to_basin_crosswalk": "NOT_VALIDATED",
                "comid_to_plant_crosswalk": "NOT_VALIDATED",
                "historical_available_at": "NOT_ESTABLISHED",
                "gold_authorized": False,
                "training_authorized": False,
                "limitations": [
                    "Flow is simulated by ARNO/VIC and RAPID, not direct gauge observation.",
                    "Negative values are preserved because the source model's negative outputs require scientific review.",
                    "COMID-to-basin/plant links are not inferred by distance or name.",
                    "The 1981-2025 data period is not evidence of operational availability at historical forecast origins.",
                ],
            }
            (staging / "pisco_arnovic_silver_manifest.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(staging, final_dir)
        except Exception:
            for writer in writers.values():
                try:
                    writer.close()
                except Exception:
                    pass
            shutil.rmtree(staging, ignore_errors=True)
            raise

    final_manifest = final_dir / "pisco_arnovic_silver_manifest.json"
    return {
        "status": "BUILT",
        "output_dir": str(final_dir),
        "manifest": str(final_manifest),
        "rows": total_rows,
        "years": len(output_files),
        "negative_value_count": negative_count,
        "missing_or_nonfinite_value_count": missing_count,
        "training_authorized": False,
        "gold_authorized": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/pisco_arnovic_v1_1"))
    parser.add_argument("--manifest", type=Path, default=Path("data/manifests/pisco_arnovic/pisco_arnovic_daily.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/external/pisco_arnovic_silver"))
    parser.add_argument("--chunk-days", type=int, default=64)
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    raw_dir = args.raw_dir if args.raw_dir.is_absolute() else root / args.raw_dir
    manifest = args.manifest if args.manifest.is_absolute() else root / args.manifest
    output = args.output_dir if args.output_dir.is_absolute() else root / args.output_dir
    try:
        result = build_silver(
            raw_dir=raw_dir,
            manifest_path=manifest,
            output_dir=output,
            chunk_days=args.chunk_days,
        )
    except Exception as exc:
        print(json.dumps({
            "status": "BLOCKED_OR_FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "raw_modified": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
