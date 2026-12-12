"""Build PISCOp v3 basin-level candidate Silver as year-partitioned Parquet.

The PISCOp file's daily axis has no CF time units. This builder uses only the
manifest's validated start/end/count after checking every value against the
NetCDF dimension. The product licence is a platform-policy inference, not an
explicit file-level licence; the result is internal candidate Silver only.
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
DATASET_ID = "senamhi_piscop_v3_daily_precipitation"
RAW_DEFAULT = Path("data/raw/pisco/PISCOp_d_v3.0_1981-2025.nc")
MANIFEST_DEFAULT = Path("data/manifests/pisco/piscop_v3_daily.json")
AOI_DEFAULT = Path(
    "data/interim/ana/hydrographic_units/ana_pfafstetter_layer8_basin_aois.geojson"
)
QUALITY_CODES = {
    "0": "SCREENED_CANDIDATE_NOT_CAUSAL",
    "1": "HOLD_LOW_SPATIAL_COVERAGE",
    "2": "HOLD_MANIFEST_DAILY_TIME_AXIS_FALLBACK",
    "3": "HOLD_INFERRED_FILE_LICENCE",
    "4": "HOLD_MANIFEST_TIME_AXIS_AND_INFERRED_FILE_LICENCE",
}


class PiscopSilverError(ValueError):
    """The PISCOp NetCDF or basin AOI fails the candidate Silver contract."""


def _validate_resolved_daily_axis(
    times: pd.DatetimeIndex,
    source_axis_status: str,
    coverage: dict[str, Any],
    *,
    expected_time_count: int,
) -> tuple[str, dict[str, Any]]:
    """Verify decoded/fallback dates against the independent SENAMHI catalogue manifest.

    A decoded CF coordinate is accepted only when every timestamp exactly matches
    the catalogue-declared daily start/end/count. A dimension-only fallback remains
    explicitly marked HOLD. No date is inferred from an integer coordinate here.
    """
    if source_axis_status not in {
        "CF_COORDINATE",
        "MANIFEST_DAILY_AXIS_FALLBACK_HOLD",
    }:
        raise PiscopSilverError(
            f"Unsupported PISCOp time-axis resolution status: {source_axis_status!r}."
        )

    start_text = coverage.get("received_start")
    end_text = coverage.get("received_end")
    declared_count = coverage.get("time_count")
    if not start_text or not end_text or declared_count is None:
        raise PiscopSilverError(
            "PISCOp acquisition manifest lacks received_start/received_end/time_count."
        )
    try:
        start = pd.Timestamp(start_text)
        end = pd.Timestamp(end_text)
        declared_count = int(declared_count)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PiscopSilverError(
            "PISCOp manifest daily-axis metadata is not parseable."
        ) from exc

    start = start.tz_localize("UTC") if start.tzinfo is None else start.tz_convert("UTC")
    end = end.tz_localize("UTC") if end.tzinfo is None else end.tz_convert("UTC")
    if (
        start != start.normalize()
        or end != end.normalize()
        or end < start
        or declared_count != expected_time_count
    ):
        raise PiscopSilverError(
            "PISCOp manifest daily-axis bounds/count do not satisfy the source contract: "
            f"start={start.isoformat()}, end={end.isoformat()}, "
            f"manifest_count={declared_count}, expected_count={expected_time_count}."
        )

    expected = pd.date_range(start, periods=declared_count, freq="D")
    if expected[-1] != end:
        raise PiscopSilverError(
            "PISCOp manifest received_end is inconsistent with received_start/time_count: "
            f"expected_end={expected[-1].isoformat()}, received_end={end.isoformat()}."
        )

    actual = pd.DatetimeIndex(times)
    if actual.tz is None:
        actual = actual.tz_localize("UTC")
    else:
        actual = actual.tz_convert("UTC")
    if len(actual) != declared_count or not actual.equals(expected):
        actual_start = actual[0].isoformat() if len(actual) else None
        actual_end = actual[-1].isoformat() if len(actual) else None
        mismatch_index = next(
            (
                index for index, (actual_value, expected_value)
                in enumerate(zip(actual, expected))
                if actual_value != expected_value
            ),
            None,
        )
        raise PiscopSilverError(
            "Decoded PISCOp time coordinate does not match the exact manifest daily range: "
            f"actual_start={actual_start}, actual_end={actual_end}, actual_count={len(actual)}, "
            f"expected_start={expected[0].isoformat()}, expected_end={expected[-1].isoformat()}, "
            f"expected_count={declared_count}, first_mismatch_index={mismatch_index}."
        )

    resolved_status = (
        "CF_COORDINATE_VERIFIED_AGAINST_MANIFEST_RANGE"
        if source_axis_status == "CF_COORDINATE"
        else "MANIFEST_DAILY_AXIS_FALLBACK_HOLD"
    )
    return resolved_status, {
        "source_coordinate_status": source_axis_status,
        "resolved_time_axis_status": resolved_status,
        "manifest_time_axis_basis": coverage.get("time_axis_basis"),
        "expected_start": expected[0].isoformat(),
        "expected_end": expected[-1].isoformat(),
        "expected_count": declared_count,
        "actual_start": actual[0].isoformat(),
        "actual_end": actual[-1].isoformat(),
        "actual_count": len(actual),
        "exact_match": True,
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_silver(
    *,
    manifest_path: Path,
    aoi_path: Path,
    repo_root: Path,
    output_dir: Path,
    chunk_days: int = 64,
    minimum_spatial_coverage: float = 0.95,
    time_coordinate: str = "Z1",
    latitude_coordinate: str = "latitude",
    longitude_coordinate: str = "longitude",
    expected_aoi_count: int = 231,
    expected_time_count: int = 16_436,
) -> dict[str, Any]:
    if not 0 < minimum_spatial_coverage <= 1:
        raise ValueError("minimum_spatial_coverage must be in (0, 1].")
    if chunk_days < 1 or chunk_days > 366:
        raise ValueError("chunk_days must be between 1 and 366.")
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
        import xarray as xr
    except ImportError as exc:
        raise PiscopSilverError(
            'Install the hydromet extra: python -m pip install -e ".[hydromet]"'
        ) from exc

    sys.path.insert(0, str(ROOT / "src"))
    from hydropower_forecasting.data.gridded_hydromet_silver import (
        _load_aois,
        _load_verified_inputs,
        _resolve_time_axis,
        _spatial_weights,
    )

    repo_root = repo_root.expanduser().resolve()
    manifest_path = manifest_path.expanduser().resolve()
    aoi_path = aoi_path.expanduser().resolve()
    if not aoi_path.is_file():
        raise FileNotFoundError(aoi_path)
    inputs = _load_verified_inputs(
        [manifest_path],
        "piscop_v3",
        repo_root,
        require_verified_license=False,
    )
    if len(inputs) != 1:
        raise PiscopSilverError(f"Expected exactly one PISCOp source input; found {len(inputs)}.")
    source = inputs[0]
    raw_path = Path(source["raw_path"])
    manifest = source["manifest"]
    license_status = str(source.get("license_status") or "NOT_DECLARED")
    license_eligible = bool(source.get("license_eligible"))
    coverage = manifest.get("coverage") or {}
    if coverage.get("time_axis_basis") != "FIGSHARE_SENAMHI_PRODUCT_CATALOGUE_LAYER_COUNT_FALLBACK":
        raise PiscopSilverError(
            "The current PISCOp acquisition does not declare the expected catalogue-layer daily-axis fallback."
        )
    aois = _load_aois(aoi_path)
    if len(aois) != expected_aoi_count:
        raise PiscopSilverError(
            f"Expected {expected_aoi_count} unique official layer-8 basin AOIs; found {len(aois)}."
        )
    if len({aoi["basin_id"] for aoi in aois}) != len(aois):
        raise PiscopSilverError("Basin AOI contains duplicate Pfafstetter basin identifiers.")

    raw_sha = source["raw_sha256"]
    manifest_sha = source["manifest_sha256"]
    aoi_sha = sha256_file(aoi_path)
    recipe = {
        "dataset_id": DATASET_ID,
        "product_version": manifest.get("figshare_version"),
        "raw_sha256": raw_sha,
        "manifest_sha256": manifest_sha,
        "aoi_sha256": aoi_sha,
        "variable": "precipitation",
        "unit": "mm",
        "time_coordinate": time_coordinate,
        "time_axis_basis": coverage.get("time_axis_basis"),
        "received_start": coverage.get("received_start"),
        "received_end": coverage.get("received_end"),
        "time_count": coverage.get("time_count"),
        "latitude_coordinate": latitude_coordinate,
        "longitude_coordinate": longitude_coordinate,
        "spatial_method": "WGS84_GEODESIC_FRACTIONAL_CELL_AREA_WEIGHTED_MEAN",
        "minimum_spatial_coverage": minimum_spatial_coverage,
        "chunk_days": chunk_days,
        "license_status": license_status,
        "license_eligible": license_eligible,
        "contract_version": "1.1.0",
    }
    signature = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    base = output_dir.expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    final_dir = base / f"recipe={signature[:12]}"
    final_manifest = final_dir / "piscop_basin_silver_manifest.json"
    if final_dir.exists():
        if not final_manifest.is_file():
            raise FileExistsError(f"Existing PISCOp output lacks its provenance manifest: {final_dir}")
        cached = json.loads(final_manifest.read_text(encoding="utf-8"))
        if cached.get("recipe_signature") == signature:
            for item in cached.get("output_files", []):
                p = final_dir / item["relative_path"]
                if (
                    not p.is_file()
                    or p.stat().st_size != int(item["bytes"])
                    or sha256_file(p) != item["sha256"]
                ):
                    raise PiscopSilverError(f"Cached Parquet checksum mismatch: {p}")
            return {
                "status": "REUSED",
                "output_dir": str(final_dir),
                "manifest": str(final_manifest),
                "rows": cached.get("rows"),
                "recipe_signature": signature,
                "training_authorized": False,
            }
        raise FileExistsError(f"Existing PISCOp output uses a different recipe: {final_dir}")

    staging = Path(tempfile.mkdtemp(prefix=".piscop_basin_silver_", dir=base))
    writers: dict[int, Any] = {}
    year_files: dict[int, Path] = {}
    year_rows: dict[int, int] = {}
    quality_counts: dict[str, int] = {}
    total_rows = 0
    try:
        with xr.open_dataset(raw_path, decode_cf=True, mask_and_scale=True) as dataset:
            if "precipitation" not in dataset.data_vars:
                raise PiscopSilverError(
                    f"Expected data variable 'precipitation'; found {sorted(dataset.data_vars)}."
                )
            time_name = time_coordinate
            for name in (time_name, latitude_coordinate, longitude_coordinate):
                if name not in dataset.variables and name not in dataset.dims:
                    raise PiscopSilverError(f"NetCDF coordinate/dimension {name!r} is absent.")
            data = dataset["precipitation"]
            if tuple(data.dims) != (time_name, latitude_coordinate, longitude_coordinate):
                raise PiscopSilverError(
                    f"Expected precipitation dimensions ({time_name}, {latitude_coordinate}, "
                    f"{longitude_coordinate}); found {tuple(data.dims)}."
                )
            units = str(data.attrs.get("units") or "").strip()
            if units != "mm":
                raise PiscopSilverError(f"Expected source-declared precipitation units 'mm'; found {units!r}.")
            times, source_axis_status = _resolve_time_axis(
                dataset,
                source,
                time_name,
                allow_manifest_daily_fallback=True,
            )
            time_axis_status, time_axis_validation = _validate_resolved_daily_axis(
                times,
                source_axis_status,
                coverage,
                expected_time_count=expected_time_count,
            )
            if len(times) != expected_time_count:
                raise PiscopSilverError(
                    f"Expected {expected_time_count} daily records; found {len(times)}."
                )
            latitude = np.asarray(
                dataset[latitude_coordinate].values, dtype=np.float64
            )
            longitude = np.asarray(
                dataset[longitude_coordinate].values, dtype=np.float64
            )
            weights_by_aoi = []
            for aoi in aois:
                y, x, weights, basin_area, grid_coverage = _spatial_weights(
                    latitude,
                    longitude,
                    aoi["geometry"],
                    allow_no_intersection=True,
                )
                weights_by_aoi.append({
                    "aoi": aoi,
                    "y": y,
                    "x": x,
                    "weights": weights,
                    "basin_area": basin_area,
                    "grid_coverage": grid_coverage,
                })

            schema = pa.schema([
                pa.field("observed_at", pa.timestamp("ns", tz="UTC"), nullable=False),
                pa.field("entity_id", pa.string(), nullable=False),
                pa.field("aoi_id", pa.string(), nullable=False),
                pa.field("basin_id", pa.string(), nullable=False),
                pa.field("precipitation_mm", pa.float32(), nullable=True),
                pa.field("unit", pa.string(), nullable=False),
                pa.field("spatial_coverage_fraction", pa.float32(), nullable=False),
                pa.field("grid_coverage_fraction", pa.float32(), nullable=False),
                pa.field("n_grid_cells_intersecting_aoi", pa.uint16(), nullable=False),
                pa.field("n_valid_grid_cells", pa.uint16(), nullable=False),
                pa.field("n_negative_grid_cells", pa.uint16(), nullable=False),
                pa.field("quality_flag", pa.string(), nullable=False),
                pa.field("time_axis_status", pa.string(), nullable=False),
                pa.field("source_license_status", pa.string(), nullable=False),
                pa.field("source_license_eligible", pa.bool_(), nullable=False),
                pa.field("available_at", pa.timestamp("ns", tz="UTC")),
                pa.field("source_sha256", pa.string(), nullable=False),
                pa.field("retrospective_product", pa.bool_(), nullable=False),
                pa.field("training_authorized", pa.bool_(), nullable=False),
            ])

            for start in range(0, len(times), chunk_days):
                stop = min(start + chunk_days, len(times))
                block = np.asarray(
                    np.ma.filled(data.isel({time_name: slice(start, stop)}).values, np.nan),
                    dtype=np.float32,
                )
                if block.shape != (
                    stop - start,
                    len(latitude),
                    len(longitude),
                ):
                    raise PiscopSilverError(f"Unexpected PISCOp raster chunk shape: {block.shape}.")
                chunk_times = times[start:stop].to_numpy(dtype="datetime64[ns]")
                years = pd.DatetimeIndex(times[start:stop]).year.to_numpy()
                records_by_year: dict[int, list[dict[str, Any]]] = {}

                for entry in weights_by_aoi:
                    cells = block[:, entry["y"], entry["x"]]
                    finite = np.isfinite(cells)
                    negative = finite & (cells < 0)
                    valid = finite & ~negative
                    valid_area = valid.astype(np.float64) @ entry["weights"]
                    weighted_sum = np.where(valid, cells, 0.0) @ entry["weights"]
                    values = np.divide(
                        weighted_sum,
                        valid_area,
                        out=np.full(stop - start, np.nan, dtype=np.float64),
                        where=valid_area > 0,
                    )
                    spatial_coverage = np.clip(
                        valid_area / float(entry["basin_area"]), 0.0, 1.0
                    )
                    valid_cell_count = valid.sum(axis=1).astype(np.uint16)
                    negative_cell_count = negative.sum(axis=1).astype(np.uint16)
                    grid_coverage = float(entry["grid_coverage"])
                    aoi = entry["aoi"]
                    for year in np.unique(years):
                        positions = np.flatnonzero(years == year)
                        year_records = records_by_year.setdefault(int(year), [])
                        for pos in positions:
                            coverage_value = float(spatial_coverage[pos])
                            if len(entry["weights"]) == 0:
                                quality = "HOLD_NO_GRID_INTERSECTION"
                            elif int(negative_cell_count[pos]) > 0:
                                quality = "HOLD_NEGATIVE_SOURCE_PRECIPITATION"
                            elif coverage_value < minimum_spatial_coverage:
                                quality = "HOLD_LOW_SPATIAL_COVERAGE"
                            elif (
                                not license_eligible
                                and time_axis_status == "MANIFEST_DAILY_AXIS_FALLBACK_HOLD"
                            ):
                                quality = "HOLD_TIME_AXIS_FALLBACK_AND_INFERRED_LICENSE"
                            elif not license_eligible:
                                quality = "HOLD_INFERRED_LICENSE"
                            elif time_axis_status == "MANIFEST_DAILY_AXIS_FALLBACK_HOLD":
                                quality = "HOLD_TIME_AXIS_FALLBACK"
                            else:
                                quality = "PASS_SCREENING_NOT_CAUSAL"
                            quality_counts[quality] = quality_counts.get(quality, 0) + 1
                            year_records.append({
                                "observed_at": chunk_times[pos],
                                "entity_id": aoi["entity_id"],
                                "aoi_id": aoi["aoi_id"],
                                "basin_id": aoi["basin_id"],
                                "precipitation_mm": float(values[pos]) if (
                                    np.isfinite(values[pos])
                                    and coverage_value >= minimum_spatial_coverage
                                    and int(negative_cell_count[pos]) == 0
                                    and len(entry["weights"]) > 0
                                ) else None,
                                "unit": units,
                                "spatial_coverage_fraction": coverage_value,
                                "grid_coverage_fraction": grid_coverage,
                                "n_grid_cells_intersecting_aoi": len(entry["weights"]),
                                "n_valid_grid_cells": int(valid_cell_count[pos]),
                                "n_negative_grid_cells": int(negative_cell_count[pos]),
                                "quality_flag": quality,
                                "time_axis_status": time_axis_status,
                                "source_license_status": license_status,
                                "source_license_eligible": license_eligible,
                                "available_at": None,
                                "source_sha256": raw_sha,
                                "retrospective_product": True,
                                "training_authorized": False,
                            })

                for year_number, records in sorted(records_by_year.items()):
                    frame = pd.DataFrame.from_records(records)
                    table = pa.Table.from_pandas(frame, schema=schema, preserve_index=False)
                    year_dir = staging / f"year={year_number}"
                    year_dir.mkdir(parents=True, exist_ok=True)
                    target = year_dir / "part-00000.parquet"
                    if year_number not in writers:
                        year_files[year_number] = target
                        year_rows[year_number] = 0
                        writers[year_number] = pq.ParquetWriter(
                            target,
                            schema=schema,
                            compression="zstd",
                            use_dictionary=[
                                "entity_id", "aoi_id", "basin_id", "unit", "quality_flag"
                            ],
                            write_statistics=True,
                        )
                    writers[year_number].write_table(table, row_group_size=100_000)
                    year_rows[year_number] += table.num_rows
                    total_rows += table.num_rows

                if start == 0 or stop == len(times) or stop % 512 == 0:
                    print(
                        f"[PISCOp] processed {stop:,}/{len(times):,} days; "
                        f"basin-day rows={total_rows:,};",
                        flush=True,
                    )

        for writer in writers.values():
            writer.close()
        writers.clear()

        expected_rows = len(times) * len(aois)
        if total_rows != expected_rows:
            raise PiscopSilverError(f"Output row count mismatch: {total_rows} != {expected_rows}.")
        output_files = []
        for year, target in sorted(year_files.items()):
            output_files.append({
                "relative_path": target.relative_to(staging).as_posix(),
                "year": year,
                "rows": year_rows[year],
                "bytes": target.stat().st_size,
                "sha256": sha256_file(target),
            })
        summary = {
            "schema_version": "1.0.0",
            "status": "BUILT_CANDIDATE_SILVER_RETROSPECTIVE_PISCOP",
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "dataset_id": DATASET_ID,
            "provider": manifest.get("provider"),
            "product": manifest.get("product"),
            "product_version": manifest.get("figshare_version"),
            "source_record_url": manifest.get("source_record_url"),
            "raw_path": str(raw_path),
            "raw_bytes": raw_path.stat().st_size,
            "raw_sha256": raw_sha,
            "source_manifest_path": str(manifest_path),
            "source_manifest_sha256": manifest_sha,
            "aoi_path": str(aoi_path),
            "aoi_sha256": aoi_sha,
            "aoi_count": len(aois),
            "time_start": times[0].isoformat(),
            "time_end": times[-1].isoformat(),
            "time_count": len(times),
            "expected_aoi_count": expected_aoi_count,
            "expected_time_count": expected_time_count,
            "time_axis_status": time_axis_status,
            "time_axis_validation": time_axis_validation,
            "variable": "precipitation",
            "unit": units,
            "spatial_method": "WGS84_GEODESIC_FRACTIONAL_CELL_AREA_WEIGHTED_MEAN",
            "minimum_spatial_coverage": minimum_spatial_coverage,
            "rows": total_rows,
            "quality_counts": quality_counts,
            "basins_with_grid_intersection": sum(
                len(item["weights"]) > 0 for item in weights_by_aoi
            ),
            "basins_without_grid_intersection": sum(
                len(item["weights"]) == 0 for item in weights_by_aoi
            ),
            "basin_days_with_negative_precipitation_cells": quality_counts.get(
                "HOLD_NEGATIVE_SOURCE_PRECIPITATION", 0
            ),
            "license_status": license_status,
            "license_eligible": license_eligible,
            "available_at": "NOT_ESTABLISHED",
            "plant_crosswalk_status": "NOT_VALIDATED",
            "output_files": output_files,
            "recipe": recipe,
            "recipe_signature": signature,
            "gold_authorized": False,
            "training_authorized": False,
            "limitations": [
                "PISCOp is a gridded retrospective precipitation analysis, not station observations or an archived NWP forecast.",
                (
                    "The decoded CF Z1 coordinate was verified point-by-point against the source manifest's "
                    "catalogue-declared daily start/end/count."
                    if time_axis_status == "CF_COORDINATE_VERIFIED_AGAINST_MANIFEST_RANGE"
                    else "Time was reconstructed from the source manifest's verified daily start/end/count because the Z1 dimension has no CF time units."
                ),
                "The dataset-level file licence is inferred from Figshare platform default policy, not explicit metadata in the file record.",
                "Finite negative source-grid precipitation values are excluded from basin aggregates and explicitly held; source NetCDF bytes remain unchanged.",
                "Basins outside the gridded spatial domain are retained as null rows with HOLD_NO_GRID_INTERSECTION.",
                "The Silver is an internal candidate pending licence clarification, historical release availability and plant-to-basin crosswalk.",
            ],
        }
        (staging / "piscop_basin_silver_manifest.json").write_text(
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

    final_manifest = final_dir / "piscop_basin_silver_manifest.json"
    return {
        "status": "BUILT",
        "output_dir": str(final_dir),
        "manifest": str(final_manifest),
        "rows": total_rows,
        "years": len(output_files),
        "quality_counts": quality_counts,
        "training_authorized": False,
        "gold_authorized": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--manifest", type=Path, default=MANIFEST_DEFAULT)
    parser.add_argument("--aoi", type=Path, default=AOI_DEFAULT)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/interim/external/gridded_silver/piscop_v3_parquet"),
    )
    parser.add_argument("--chunk-days", type=int, default=64)
    parser.add_argument("--minimum-spatial-coverage", type=float, default=0.95)
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    manifest = args.manifest if args.manifest.is_absolute() else root / args.manifest
    aoi = args.aoi if args.aoi.is_absolute() else root / args.aoi
    output = args.output_dir if args.output_dir.is_absolute() else root / args.output_dir
    try:
        result = build_silver(
            manifest_path=manifest,
            aoi_path=aoi,
            repo_root=root,
            output_dir=output,
            chunk_days=args.chunk_days,
            minimum_spatial_coverage=args.minimum_spatial_coverage,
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
