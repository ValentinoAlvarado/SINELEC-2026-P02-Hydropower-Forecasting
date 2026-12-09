"""Acquire bounded ERA5-Land monthly NetCDF files with immutable Bronze manifests."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

DATASET = "reanalysis-era5-land"
VARIABLES = [
    "2m_temperature",
    "total_precipitation",
    "total_evaporation",
    "potential_evaporation",
    "runoff",
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
]


class AcquisitionError(RuntimeError):
    """CDS request, access, or source integrity failure."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def month_windows(start: date, end: date):
    if end < start:
        raise AcquisitionError("date-to must not precede date-from.")
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        next_month = date(
            cursor.year + int(cursor.month == 12),
            1 if cursor.month == 12 else cursor.month + 1,
            1,
        )
        yield max(start, cursor), min(end, next_month - timedelta(days=1))
        cursor = next_month


def inspect_netcdf(path: Path, expected_hours: int) -> dict[str, Any]:
    try:
        from netCDF4 import Dataset, num2date
    except ImportError as exc:
        raise AcquisitionError("Install netCDF4>=1.7.2.") from exc
    with Dataset(path, mode="r") as dataset:
        coordinates = [
            (name, variable)
            for name, variable in dataset.variables.items()
            if variable.ndim == 1 and " since " in str(getattr(variable, "units", "")).lower()
        ]
        if len(coordinates) != 1:
            raise AcquisitionError(f"Expected one CF hourly time coordinate; found {[n for n, _ in coordinates]}.")
        time_name, time_variable = coordinates[0]
        units = str(time_variable.units)
        calendar = str(getattr(time_variable, "calendar", "standard"))
        values = num2date(
            time_variable[:], units, calendar=calendar,
            only_use_cftime_datetimes=True,
        )
        stamps = [value.strftime("%Y-%m-%dT%H:%M:%S") for value in values]
        if len(stamps) != expected_hours:
            raise AcquisitionError(f"Expected {expected_hours} hourly rows; received {len(stamps)}.")
        parsed = [datetime.strptime(value, "%Y-%m-%dT%H:%M:%S") for value in stamps]
        if any(right - left != timedelta(hours=1) for left, right in zip(parsed, parsed[1:])):
            raise AcquisitionError("ERA5-Land time coordinate has duplicate or irregular hourly steps.")
        variables = [
            {
                "name": name,
                "units": str(getattr(variable, "units", "")),
                "long_name": str(getattr(variable, "long_name", "")),
                "dimensions": list(variable.dimensions),
                "shape": list(variable.shape),
            }
            for name, variable in dataset.variables.items()
            if name != time_name and time_name in variable.dimensions
        ]
        return {
            "time_coordinate": time_name,
            "time_units": units,
            "calendar": calendar,
            "time_count": len(stamps),
            "received_start": stamps[0],
            "received_end": stamps[-1],
            "variables": variables,
            "dimensions": {name: len(value) for name, value in dataset.dimensions.items()},
            "spatial_missingness_scanned": False,
        }


def acquire(
    start: date,
    end: date,
    area: tuple[float, float, float, float],
    raw_dir: Path,
    manifest_dir: Path,
) -> list[dict[str, Any]]:
    north, west, south, east = area
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise AcquisitionError("Invalid area: require south<north and west<east within lon/lat bounds.")
    windows = list(month_windows(start, end))
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    area_tag = f"N{north}_W{west}_S{south}_E{east}".replace("-", "m").replace(".", "p")

    results: list[dict[str, Any]] = []
    client = None
    for first, last in windows:
        days = [
            (first + timedelta(days=offset)).strftime("%d")
            for offset in range((last - first).days + 1)
        ]
        year, month = first.strftime("%Y"), first.strftime("%m")
        request = {
            "variable": VARIABLES,
            "year": [year],
            "month": [month],
            "day": days,
            "time": [f"{hour:02d}:00" for hour in range(24)],
            "area": [north, west, south, east],
            "data_format": "netcdf",
            "download_format": "unarchived",
        }
        source_id = f"era5_land_{year}{month}_{area_tag}"
        acquisition_code_sha256 = sha256_file(Path(__file__).resolve())
        acquisition_contract_version = "1.1.0"
        filename = f"{source_id}.nc"
        destination = raw_dir / filename
        manifest_path = manifest_dir / f"{source_id}.json"

        # A previous month is reusable only when both its request fingerprint and
        # the immutable RAW checksum still match. This check precedes credentials
        # and CDS client construction so a full Run All does not require a new
        # remote request for already-complete months.
        if destination.exists() or manifest_path.exists():
            if not destination.is_file() or not manifest_path.is_file():
                raise AcquisitionError(
                    f"Incomplete ERA5-Land cache pair for {source_id}; inspect RAW/manifest manually."
                )
            try:
                cached = json.loads(manifest_path.read_text(encoding="utf-8"))
                raw_record = cached.get("raw") or {}
                cache_valid = (
                    cached.get("dataset_id") == "era5_land_reanalysis"
                    and cached.get("source_id") == source_id
                    and cached.get("product") == DATASET
                    and cached.get("request") == request
                    and cached.get("requested_period") == {
                        "start": first.isoformat(), "end": last.isoformat()
                    }
                    and raw_record.get("filename") == filename
                    and raw_record.get("bytes") == destination.stat().st_size
                    and raw_record.get("sha256") == sha256_file(destination)
                    and cached.get("coverage", {}).get("time_count") == len(days) * 24
                )
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                cache_valid = False
                cached = {}
            if not cache_valid:
                raise AcquisitionError(
                    f"Existing ERA5-Land file/manifest does not match the requested product: {source_id}. "
                    "The immutable RAW file was not overwritten."
                )
            cached["execution_status"] = "REUSED_VALID_CACHE"
            results.append(cached)
            continue

        if os.environ.get("CDS_TERMS_ACCEPTED") != "YES":
            raise AcquisitionError("Accept the ERA5-Land dataset terms manually in CDS before running.")
        api_key = os.environ.get("CDSAPI_KEY", "").strip()
        if not api_key:
            raise AcquisitionError("Missing CDSAPI_KEY secret.")
        if client is None:
            try:
                import cdsapi
            except ImportError as exc:
                raise AcquisitionError("Install cdsapi>=0.7.7.") from exc
            client = cdsapi.Client(
                url=os.environ.get("CDSAPI_URL") or "https://cds.climate.ecmwf.int/api",
                key=api_key,
            )

        with tempfile.NamedTemporaryFile(dir=raw_dir, suffix=".nc.part", delete=False) as temp:
            partial = Path(temp.name)
        try:
            client.retrieve(DATASET, request, str(partial))
            expected_hours = len(days) * 24
            coverage = inspect_netcdf(partial, expected_hours)
            os.replace(partial, destination)
        finally:
            if partial.exists():
                partial.unlink()
        manifest = {
            "dataset_id": "era5_land_reanalysis",
            "source_id": source_id,
            "acquisition_code_sha256": acquisition_code_sha256,
            "acquisition_contract_version": acquisition_contract_version,
            "provider": "Copernicus Climate Data Store / ECMWF",
            "product": DATASET,
            "source_url": "https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land",
            "terms_url": "https://cds.climate.copernicus.eu/licences/terms-of-use-cds",
            "license": "Creative Commons Attribution 4.0 International (dataset terms apply)",
            "retrieved_at_utc": datetime.now(UTC).isoformat(),
            "requested_period": {"start": first.isoformat(), "end": last.isoformat()},
            "area_north_west_south_east": list(area),
            "variables_requested": VARIABLES,
            "request": request,
            "coverage": coverage,
            "raw": {
                "filename": filename,
                "relative_path": destination.as_posix(),
                "bytes": destination.stat().st_size,
                "sha256": sha256_file(destination),
            },
            "temporal_availability": {
                "event_time": "NetCDF valid time",
                "available_at": None,
                "availability_status": "HISTORICAL_REANALYSIS_VINTAGE_NOT_VERIFIED",
                "causal_backtest_status": "HOLD",
            },
            "quality": {
                "hourly_time_axis_status": "PASS",
                "spatial_missingness": "NOT_SCANNED",
                "unit_conversion": "NONE",
                "silver_status": "HOLD_AOI_AND_SPATIAL_AGGREGATION_REVIEW",
            },
            "execution_status": "BUILT",
        }
        temporary_manifest = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
        temporary_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_manifest, manifest_path)
        results.append(manifest)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    for field in ("north", "west", "south", "east"):
        parser.add_argument(f"--{field}", required=True, type=float)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/era5_land"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/era5_land"))
    args = parser.parse_args()
    try:
        results = acquire(
            args.date_from, args.date_to,
            (args.north, args.west, args.south, args.east),
            args.raw_dir, args.manifest_dir,
        )
    except Exception as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        (args.manifest_dir / "acquisition_error.json").write_text(
            json.dumps({
                "status": "BLOCKED_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_written": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"ERA5-Land failed closed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps([
        {
            "source_id": item["source_id"],
            "execution_status": item.get("execution_status", "BUILT"),
            "bytes": item["raw"]["bytes"],
            "sha256": item["raw"]["sha256"],
        }
        for item in results
    ], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
