"""Acquire the public PISCO-ARNOVIC v1.1 simulated daily streamflow package.

The download is retained as immutable Bronze. It is modelled discharge, not
station observation. No catchment-to-COES mapping, causal availability, Gold,
or training permission is inferred by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import requests
import numpy as np

RESOURCE_ID = "f723d6c762ca45b6936dd9489bc44842"
RESOURCE_URL = f"https://www.hydroshare.org/resource/{RESOURCE_ID}/"
THREDDS_BASE = (
    "https://thredds.hydroshare.org/thredds/fileServer/"
    f"hydroshare/resources/{RESOURCE_ID}/data/contents/"
)
THREDDS_CATALOG = (
    "https://thredds.hydroshare.org/thredds/catalog/"
    f"hydroshare/resources/{RESOURCE_ID}/data/contents/catalog.html"
)
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
EXPECTED_FILES = {
    "PISCO_ARNOVIC_v1.1_header_info.txt": {
        "url": f"{THREDDS_BASE}PISCO_ARNOVIC_v1.1_header_info.txt",
        "bytes": 657,
        "kind": "header_text",
    },
    "PISCO_ARNOVIC_v1.1.nc": {
        "url": f"{THREDDS_BASE}PISCO_ARNOVIC_v1.1.nc",
        "bytes": 783_443_920,
        "kind": "netcdf_daily_flow",
    },
    "riv_pisco_arnovic_v1.1.gpkg": {
        "url": f"{THREDDS_BASE}riv_pisco_arnovic_v1.1.gpkg",
        "bytes": 15_917_056,
        "kind": "river_network",
    },
    "cat_pisco_arnovic_v1.1.gpkg": {
        "url": f"{THREDDS_BASE}cat_pisco_arnovic_v1.1.gpkg",
        "bytes": 105_340_928,
        "kind": "catchments",
    },
}
EXPECTED_START = "1981-01-01"
EXPECTED_END = "2025-12-31"
EXPECTED_TIME_COUNT = 16_436
EXPECTED_COMID_COUNT = 11_913


class AcquisitionError(RuntimeError):
    """HydroShare download or data validation failed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_netcdf(path: Path) -> dict[str, Any]:
    try:
        from netCDF4 import Dataset, num2date
    except ImportError as exc:
        raise AcquisitionError("Install netCDF4>=1.7.2 to validate PISCO-ARNOVIC.") from exc

    with Dataset(path, "r") as dataset:
        for name in ("time", "comid", "flow"):
            if name not in dataset.variables:
                raise AcquisitionError(f"PISCO-ARNOVIC NetCDF is missing variable {name!r}.")
        time_var = dataset.variables["time"]
        comid_var = dataset.variables["comid"]
        flow_var = dataset.variables["flow"]
        if len(time_var) != EXPECTED_TIME_COUNT:
            raise AcquisitionError(
                f"Unexpected PISCO-ARNOVIC daily time count: {len(time_var)}."
            )
        if len(comid_var) != EXPECTED_COMID_COUNT:
            raise AcquisitionError(
                f"Unexpected PISCO-ARNOVIC COMID count: {len(comid_var)}."
            )
        comids = [int(value) for value in comid_var[:]]
        if len(comids) != len(set(comids)):
            raise AcquisitionError("PISCO-ARNOVIC COMID coordinate contains duplicate reach IDs.")
        units = str(getattr(flow_var, "units", "")).strip().casefold().replace(" ", "")
        if units not in {"m3/s", "m^3/s", "m³/s"}:
            raise AcquisitionError(f"Unexpected simulated flow units: {getattr(flow_var, 'units', None)!r}.")
        time_units = str(getattr(time_var, "units", ""))
        calendar = str(getattr(time_var, "calendar", "standard"))
        all_dates = num2date(
            time_var[:],
            units=time_units,
            calendar=calendar,
            only_use_cftime_datetimes=True,
        )
        dates = [date(value.year, value.month, value.day) for value in all_dates]
        if any((right - left).days != 1 for left, right in zip(dates, dates[1:])):
            raise AcquisitionError("PISCO-ARNOVIC time coordinate is not continuous daily.")
        start = dates[0].isoformat()
        end = dates[-1].isoformat()
        if start != EXPECTED_START or end != EXPECTED_END:
            raise AcquisitionError(
                f"Unexpected time coverage: {start} to {end}; "
                f"expected {EXPECTED_START} to {EXPECTED_END}."
            )
        if "time" not in flow_var.dimensions or "comid" not in flow_var.dimensions:
            raise AcquisitionError(
                f"Flow dimensions do not contain time and comid: {flow_var.dimensions!r}."
            )
        expected_shape = {
            "time": EXPECTED_TIME_COUNT,
            "comid": EXPECTED_COMID_COUNT,
        }
        if any(
            int(flow_var.shape[flow_var.dimensions.index(name)]) != size
            for name, size in expected_shape.items()
        ):
            raise AcquisitionError(
                f"Unexpected flow matrix shape/dimension order: "
                f"{flow_var.dimensions!r} / {flow_var.shape!r}."
            )
        finite_count = 0
        missing_count = 0
        negative_value_count = 0
        minimum_flow = float("inf")
        maximum_flow = float("-inf")
        time_axis = flow_var.dimensions.index("time")
        for start_index in range(0, EXPECTED_TIME_COUNT, 31):
            stop_index = min(start_index + 31, EXPECTED_TIME_COUNT)
            selectors = [slice(None)] * flow_var.ndim
            selectors[time_axis] = slice(start_index, stop_index)
            chunk = np.ma.asarray(flow_var[tuple(selectors)])
            values = np.asarray(np.ma.filled(chunk, np.nan), dtype="float64")
            valid = np.isfinite(values)
            finite_chunk = values[valid]
            finite_count += int(finite_chunk.size)
            missing_count += int(values.size - finite_chunk.size)
            negative_value_count += int(np.count_nonzero(finite_chunk < 0))
            if finite_chunk.size:
                minimum_flow = min(minimum_flow, float(finite_chunk.min()))
                maximum_flow = max(maximum_flow, float(finite_chunk.max()))
        if finite_count <= 0 or not np.isfinite(minimum_flow) or not np.isfinite(maximum_flow):
            raise AcquisitionError("PISCO-ARNOVIC flow matrix contains no finite observations.")
        return {
            "format": "NetCDF",
            "variables": {
                "time": {
                    "count": len(time_var),
                    "units": time_units,
                    "calendar": calendar,
                    "start": start,
                    "end": end,
                },
                "comid": {
                    "count": len(comid_var),
                    "unique_count": len(set(comids)),
                },
                "flow": {
                    "dimensions": list(flow_var.dimensions),
                    "shape": list(flow_var.shape),
                    "units": str(getattr(flow_var, "units", "")),
                    "long_name": str(getattr(flow_var, "long_name", "")),
                    "finite_value_count": finite_count,
                    "missing_or_nonfinite_value_count": missing_count,
                    "negative_value_count": negative_value_count,
                    "negative_value_fraction_of_finite": (
                        negative_value_count / finite_count if finite_count else None
                    ),
                    "negative_flow_review_required": negative_value_count > 0,
                    "quality_status": (
                        "NEGATIVE_VALUES_REVIEW_REQUIRED"
                        if negative_value_count > 0
                        else "NO_NEGATIVE_VALUES_DETECTED"
                    ),
                    "minimum_simulated_flow_m3_s": minimum_flow,
                    "maximum_simulated_flow_m3_s": maximum_flow,
                },
            },
            "modelled_not_observed": True,
        }


def validate_header_info(path: Path) -> dict[str, Any]:
    content = path.read_text(encoding="utf-8", errors="strict")
    expected_fragments = (
        "comid = 11913",
        "time = 16436",
        "time:units = \"seconds since 1970-01-01",
        "flow:units = \"m3/s\"",
        "The PISCO_ARNOVIC product (update 2025)",
    )
    missing = [item for item in expected_fragments if item not in content]
    if missing:
        raise AcquisitionError(
            "PISCO-ARNOVIC source header metadata does not corroborate the NetCDF dimensions/release: "
            + repr(missing)
        )
    return {
        "format": "NetCDF_HEADER_TEXT",
        "declared_time_count": 16436,
        "declared_comid_count": 11913,
        "declared_flow_units": "m3/s",
        "release_title": "The PISCO_ARNOVIC product (update 2025)",
        "source": "HydroShare THREDDS header_info.txt",
    }


def validate_gpkg(path: Path, expected_kind: str) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size < 1024:
        raise AcquisitionError(f"GeoPackage is missing or unexpectedly small: {path}")
    try:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise AcquisitionError(f"GeoPackage SQLite integrity check failed: {integrity!r}")
            contents = connection.execute(
                "SELECT table_name, data_type, srs_id FROM gpkg_contents"
            ).fetchall()
            geometry = connection.execute(
                "SELECT table_name, column_name, geometry_type_name, srs_id "
                "FROM gpkg_geometry_columns"
            ).fetchall()
            if not contents or not geometry:
                raise AcquisitionError(f"GeoPackage has no registered geospatial layers: {path.name}")
            geom_by_table = {str(row[0]): row for row in geometry}
            layer_reports = []
            for table_name, data_type, srs_id in contents:
                if data_type != "features":
                    continue
                columns = {
                    str(row[1]).casefold()
                    for row in connection.execute(
                        f'PRAGMA table_info("{table_name.replace(chr(34), chr(34)*2)}")'
                    ).fetchall()
                }
                if "comid" not in columns:
                    raise AcquisitionError(
                        f"GeoPackage layer {table_name!r} has no COMID key."
                    )
                count = int(connection.execute(
                    f'SELECT COUNT(*) FROM "{table_name.replace(chr(34), chr(34)*2)}"'
                ).fetchone()[0])
                if count <= 0:
                    raise AcquisitionError(f"GeoPackage layer {table_name!r} is empty.")
                geom_row = geom_by_table.get(str(table_name))
                layer_srs = int(geom_row[3] if geom_row else srs_id)
                if layer_srs != 4326:
                    raise AcquisitionError(
                        f"GeoPackage layer {table_name!r} is EPSG:{layer_srs}; expected EPSG:4326."
                    )
                layer_reports.append({
                    "table": table_name,
                    "data_type": data_type,
                    "feature_count": count,
                    "srs_id": layer_srs,
                    "geometry_type": geom_row[2] if geom_row else None,
                    "comid_column_present": True,
                })
            if not layer_reports:
                raise AcquisitionError(f"No feature layers found in {path.name}.")
            if expected_kind == "river_network" and not any(
                "line" in str(item["geometry_type"]).casefold() for item in layer_reports
            ):
                raise AcquisitionError("PISCO-ARNOVIC river package has no line geometry layer.")
            if expected_kind == "catchments" and not any(
                any(token in str(item["geometry_type"]).casefold() for token in ("polygon", "multipolygon"))
                for item in layer_reports
            ):
                raise AcquisitionError("PISCO-ARNOVIC catchments package has no polygon layer.")
            return {
                "format": "GeoPackage",
                "integrity_check": "ok",
                "layers": layer_reports,
            }
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise AcquisitionError(f"Invalid GeoPackage {path.name}: {exc}") from exc


def download_file(
    session: requests.Session,
    file_name: str,
    destination: Path,
    *,
    expected_size: int,
    timeout: int,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    if destination.exists():
        actual_size = destination.stat().st_size
        actual_sha256 = sha256_file(destination)
        if actual_size != expected_size or not expected_sha256 or actual_sha256 != expected_sha256:
            raise AcquisitionError(
                f"Existing Bronze file {destination.name} does not match its prior manifest "
                "(byte count/SHA-256). Preserving existing file for manual reconciliation."
            )
        return {
            "status": "REUSED_VALIDATED_CACHE",
            "path": str(destination),
            "bytes": actual_size,
            "sha256": actual_sha256,
        }

    url = EXPECTED_FILES[file_name]["url"]
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, suffix=".part", delete=False
    ) as temporary:
        partial = Path(temporary.name)
    try:
        with session.get(url, stream=True, timeout=(30, timeout)) as response:
            response.raise_for_status()
            content_type = str(response.headers.get("Content-Type", "")).casefold()
            if "text/html" in content_type:
                raise AcquisitionError(
                    f"HydroShare returned HTML instead of {file_name}; "
                    "check resource access/license acceptance."
                )
            with partial.open("wb") as output:
                for chunk in response.iter_content(chunk_size=4 * 1024 * 1024):
                    if chunk:
                        output.write(chunk)
        actual_size = partial.stat().st_size
        if actual_size != expected_size:
            raise AcquisitionError(
                f"{file_name} size mismatch: expected {expected_size}, got {actual_size}."
            )
        os.replace(partial, destination)
    finally:
        if partial.exists():
            partial.unlink()

    return {
        "status": "DOWNLOADED",
        "path": str(destination),
        "bytes": destination.stat().st_size,
        "sha256": sha256_file(destination),
    }


def acquire(
    raw_dir: Path,
    manifest_dir: Path,
    *,
    components: list[str],
    timeout: int = 300,
) -> dict[str, Any]:
    unknown = sorted(set(components) - set(EXPECTED_FILES))
    if unknown:
        raise ValueError(f"Unknown PISCO-ARNOVIC component(s): {unknown}")
    if not components:
        raise ValueError("At least one PISCO-ARNOVIC component must be selected.")

    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "pisco_arnovic_daily.json"
    previous_manifest: dict[str, Any] | None = None
    if manifest_path.is_file():
        try:
            previous_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise AcquisitionError("Existing PISCO-ARNOVIC manifest is unreadable; preserve and review it.") from exc
        if previous_manifest.get("dataset_id") != (
            "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow"
        ):
            raise AcquisitionError("Existing PISCO-ARNOVIC manifest has an unexpected dataset_id.")
        for old_name, old_record in (previous_manifest.get("components") or {}).items():
            old_path = Path(str(old_record.get("path") or ""))
            if not old_path.is_absolute():
                old_path = raw_dir / old_path.name
            if (
                not old_path.is_file()
                or old_path.stat().st_size != int(old_record.get("bytes", -1))
                or sha256_file(old_path) != str(old_record.get("sha256") or "")
            ):
                raise AcquisitionError(
                    f"Existing PISCO-ARNOVIC component {old_name} no longer matches its manifest."
                )
    elif any((raw_dir / name).exists() for name in EXPECTED_FILES):
        raise AcquisitionError(
            "PISCO-ARNOVIC RAW file exists without its provenance manifest; "
            "do not reuse it based only on file size."
        )
    previous_components = (previous_manifest or {}).get("components") or {}
    if previous_manifest is not None and all(name in previous_components for name in components):
        # All requested immutable files passed the checksum checks above. Return
        # the existing manifest unchanged so retrieved_at_utc and cache fingerprints
        # remain stable across repeated pipeline executions.
        reused = dict(previous_manifest)
        reused["execution_status"] = "REUSED_VALID_CACHE"
        return reused

    session = requests.Session()
    session.headers.update({
        "User-Agent": "SINELEC-P02-PISCO-ARNOVIC/1.0",
        "Accept": "application/octet-stream, */*",
    })

    output_records: dict[str, Any] = dict((previous_manifest or {}).get("components") or {})
    validations: dict[str, Any] = dict((previous_manifest or {}).get("validation") or {})
    try:
        for file_name in components:
            record = EXPECTED_FILES[file_name]
            destination = raw_dir / file_name
            output_records[file_name] = download_file(
                session, file_name, destination,
                expected_size=int(record["bytes"]),
                timeout=timeout,
                expected_sha256=(
                    ((previous_manifest or {}).get("components") or {})
                    .get(file_name, {}).get("sha256")
                    if previous_manifest else None
                ),
            )
            if record["kind"] == "netcdf_daily_flow":
                validations[file_name] = validate_netcdf(destination)
            elif record["kind"] == "header_text":
                validations[file_name] = validate_header_info(destination)
            else:
                validations[file_name] = validate_gpkg(destination, record["kind"])
    finally:
        session.close()

    flow_quality = (
        ((validations.get("PISCO_ARNOVIC_v1.1.nc") or {}).get("variables") or {}).get("flow", {})
    )
    data_quality = {
        "status": (
            "NEGATIVE_VALUES_REVIEW_REQUIRED"
            if int(flow_quality.get("negative_value_count", 0)) > 0
            else "NO_NEGATIVE_VALUES_DETECTED"
        ),
        "negative_value_count": int(flow_quality.get("negative_value_count", 0)),
        "negative_value_fraction_of_finite": flow_quality.get("negative_value_fraction_of_finite"),
        "minimum_simulated_flow_m3_s": flow_quality.get("minimum_simulated_flow_m3_s"),
        "maximum_simulated_flow_m3_s": flow_quality.get("maximum_simulated_flow_m3_s"),
        "finite_value_count": int(flow_quality.get("finite_value_count", 0)),
        "missing_or_nonfinite_value_count": int(flow_quality.get("missing_or_nonfinite_value_count", 0)),
        "decision": (
            "Preserve all source values unchanged. Negative simulated discharge requires "
            "source/model documentation review before any Silver, spatial aggregation or panel use."
            if int(flow_quality.get("negative_value_count", 0)) > 0
            else "No negative values detected in the source matrix."
        ),
    }
    manifest = {
        "dataset_id": "senamhi_pisco_arnovic_v1_1_daily_simulated_streamflow",
        "source_id": "pisco_arnovic_v1_1",
        "provider": "SENAMHI / HydroShare",
        "source_resource_id": RESOURCE_ID,
        "source_record_url": RESOURCE_URL,
        "thredds_catalog_url": THREDDS_CATALOG,
        "resource_last_updated": "2026-04-10",
        "license": {
            "name": "Creative Commons Attribution 4.0 International",
            "url": LICENSE_URL,
            "status": "VERIFIED_PUBLIC_RESOURCE_LICENSE",
            "attribution": (
                "Llauca, H. (2026). The PISCO-ARNOVIC Daily Streamflow Product for Peru (v1.1). "
                "CUAHSI HydroShare, f723d6c762ca45b6936dd9489bc44842. CC BY 4.0."
            ),
        },
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "requested_components": sorted(output_records),
        "components": output_records,
        "validation": validations,
        "data_quality": data_quality,
        "hydrology_product_class": "HYDROLOGICAL_MODEL_SIMULATION",
        "variable": "simulated_daily_discharge",
        "unit": "m3/s",
        "temporal_resolution": "daily",
        "temporal_coverage_declared": "1981-01-01/2025-12-31",
        "temporal_metadata_reconciliation": {
            "legacy_readme_coverage": "1981-01-01/2020-12-31",
            "current_netcdf_header_title": "The PISCO_ARNOVIC product (update 2025)",
            "current_netcdf_time_dimension": EXPECTED_TIME_COUNT,
            "validated_netcdf_time_coverage": "1981-01-01/2025-12-31",
            "calibration_evidence_period": "1981-2020",
            "decision": "The NetCDF time axis and header metadata support 1981-2025 data coverage; the calibration period remains 1981-2020. The legacy README coverage text is stale.",
        },
        "spatial_support": {
            "river_reaches": EXPECTED_COMID_COUNT,
            "spatial_reference": "EPSG:4326",
            "key": "COMID",
        },
        "calibration_evidence": {
            "gauging_stations": 43,
            "calibration_period": "1981-2020",
        },
        "observed_gauge_data_included": False,
        "available_at": None,
        "available_at_status": "V1_1_RELEASE_VINTAGE_NOT_ESTABLISHED",
        "basin_crosswalk_status": "COMID_TO_COES_PLANT_OR_CENTRAL_NOT_VALIDATED",
        "panel_eligible": False,
        "data_quality_status": data_quality["status"],
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "Flow is simulated by ARNO/VIC and RAPID; it is not direct gauge observation.",
            "Model calibration used observed streamflow from 43 gauges, but their raw observations are not included in this resource.",
            "COMID is a reach identifier. COES central/plant-to-COMID mapping must use catchment/routing/engineering evidence; name or nearest-distance matching alone is insufficient.",
            "The current NetCDF header identifies the 2025 update; historical operational availability is not established.",
            "Negative simulated discharge values are counted and flagged. Preserve raw values; do not clip, zero-fill or reinterpret them without model/source documentation review.",
        ],
    }
    manifest_path = manifest_dir / "pisco_arnovic_daily.json"
    status_path = manifest_dir / "acquisition_status.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    status_path.write_text(json.dumps({
        "status": "ACQUIRED_BRONZE",
        "dataset_id": manifest["dataset_id"],
        "components": output_records,
        "panel_eligible": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/pisco_arnovic_v1_1"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/pisco_arnovic"))
    parser.add_argument(
        "--components", nargs="+", choices=tuple(EXPECTED_FILES),
        default=list(EXPECTED_FILES),
    )
    parser.add_argument(
        "--timeout", type=int, default=900,
        help="Per-file network read timeout in seconds.",
    )
    args = parser.parse_args(argv)
    try:
        manifest = acquire(
            args.raw_dir, args.manifest_dir,
            components=args.components, timeout=args.timeout,
        )
    except (AcquisitionError, OSError, requests.RequestException, ValueError) as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        (args.manifest_dir / "acquisition_status.json").write_text(
            json.dumps({
                "status": "HOLD_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_modified": False,
                "panel_eligible": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps({"status": "HOLD_OR_FAILED", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps({
        "status": "ACQUIRED_BRONZE",
        "dataset_id": manifest["dataset_id"],
        "components": {
            key: {
                "bytes": value["bytes"],
                "sha256": value["sha256"],
                "status": value["status"],
            } for key, value in manifest["components"].items()
        },
        "validation": manifest["validation"],
        "panel_eligible": False,
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
