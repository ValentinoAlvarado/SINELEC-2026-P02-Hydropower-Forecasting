"""Diagnose local ANA/PISCOp assets and pilot basin shapefiles without exposing observations.

Reads only status/profile/manifests, CSV/XLSX headers, NetCDF metadata, and
shapefile geometry metadata. It does not read observation rows, extract ZIPs
to disk, print feature attributes, or modify any source file.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PRUNE_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", "node_modules", "site-packages",
}
TABULAR_SUFFIXES = {".csv", ".txt", ".xlsx", ".xls"}
NETCDF_SUFFIXES = {".nc", ".nc4", ".netcdf"}
TIME_TOKENS = {
    "date", "fecha", "fecha_obs", "fecha_observacion", "datetime",
    "timestamp", "time", "valid_time", "fecha_hora", "periodo",
}
MEASUREMENT_TOKENS = {
    "caudal", "flow", "discharge", "q_m3s", "q_m3_s", "nivel",
    "level", "stage", "altura", "precipitacion", "precipitation",
    "rain", "rainfall", "lluvia", "tmean", "tmin", "tmax",
    "temperature", "temperatura", "runoff", "escorrentia",
    "evaporation", "evaporacion", "humedad", "humidity",
}
STATION_TOKENS = {
    "station_id", "station_code", "codigo_estacion", "cod_est",
    "estacion", "station", "codigo",
}
DEFAULT_AOI_NAMES = ("bajo_piura_aoi.zip", "catacaos_pilot_aoi.zip")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _latest_match(pattern: str, directory: Path) -> Path | None:
    matches = list(directory.glob(pattern)) if directory.is_dir() else []
    return max(matches, key=lambda item: item.stat().st_mtime) if matches else None


def _compact_pisco_status(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"status_file_exists": False, "path": str(path)}
    try:
        payload = _load_json(path)
    except Exception as exc:
        return {
            "status_file_exists": True,
            "path": str(path),
            "status_parse_error": f"{type(exc).__name__}: {exc}",
        }
    error = payload.get("error")
    return {
        "status_file_exists": True,
        "path": str(path),
        "status": payload.get("status"),
        "error_type": payload.get("error_type"),
        "error": str(error)[:1500] if error else None,
        "raw_written": payload.get("raw_written"),
        "sha256_present": bool(payload.get("sha256")),
    }


def _compact_ana_profile(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"profile_exists": False, "path": str(path)}
    payload = _load_json(path)
    scalar_keys = (
        "created_at_utc",
        "input_rows",
        "unique_nonempty_station_codes",
        "records_missing_coordinates",
        "records_missing_station_code",
        "records_missing_station_name",
        "records_with_declared_end_before_2018",
        "records_with_declared_years_intersecting_2018_2026",
        "records_with_unknown_or_sentinel_period",
        "duplicate_nonempty_station_code_groups",
        "duplicate_source_objectid_groups",
        "duplicate_code_groups_with_multiple_identity_signatures",
    )
    map_keys = (
        "classification_counts",
        "declared_period_status_counts_2018_2026_candidate",
        "declared_period_status_by_reviewed_class",
        "source_status_counts",
        "source_type_counts",
        "source_subtype_counts",
        "status_by_reviewed_class",
        "subtype_by_reviewed_class",
    )
    result: dict[str, Any] = {
        "profile_exists": True,
        "path": str(path),
        "input_csv": payload.get("input_csv"),
        "metrics": {key: payload[key] for key in scalar_keys if key in payload},
        "counts": {key: payload[key] for key in map_keys if key in payload},
        "interpretation": payload.get("interpretation"),
    }
    return result


def _compact_ana_manifest(path: Path) -> dict[str, Any]:
    payload = _load_json(path)
    candidate_csv = payload.get("candidate_csv") or {}
    rows: list[dict[str, Any]] = []
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        rows.append({
            "source_id": item.get("source_id"),
            "status": item.get("status"),
            "feature_count": item.get("feature_count"),
            "object_id_count": item.get("object_id_count"),
            "historical_series_obtained": item.get("historical_series_obtained"),
            "rights_status": item.get("rights_status"),
            "error_type": item.get("error_type"),
            "error": str(item.get("error") or "")[:800] or None,
        })
    return {
        "path": str(path),
        "run_id": payload.get("run_id"),
        "retrieved_at_utc": payload.get("retrieved_at_utc"),
        "requested_sources": payload.get("requested_sources"),
        "source_count": payload.get("source_count"),
        "source_success_count": payload.get("source_success_count"),
        "candidate_feature_count_total_before_deduplication": payload.get(
            "candidate_feature_count_total_before_deduplication"
        ),
        "candidate_csv": {
            key: candidate_csv.get(key)
            for key in ("relative_path", "bytes", "row_count", "sha256")
            if key in candidate_csv
        } if candidate_csv else None,
        "results": rows,
        "limitations": payload.get("limitations"),
        "scientific_use_status": payload.get("scientific_use_status"),
        "training_authorized": payload.get("training_authorized"),
    }


def _read_csv_header(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
        line = stream.readline(32_768)
    if not line.strip():
        return []
    try:
        delimiter = csv.Sniffer().sniff(line, delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    return [str(value).strip() for value in next(csv.reader([line], delimiter=delimiter), [])]


def _normalize_header(column: str) -> str:
    value = column.strip().casefold()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


def _inspect_tabular_header(path: Path) -> dict[str, Any]:
    suffix = path.suffix.casefold()
    if suffix in {".csv", ".txt"}:
        columns = _read_csv_header(path)
        sheet_metadata: list[dict[str, Any]] = []
        inspection = "HEADER_ONLY"
    elif suffix == ".xlsx":
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        sheet_metadata = []
        try:
            for sheet in workbook.worksheets:
                values = next(
                    sheet.iter_rows(min_row=1, max_row=1, values_only=True),
                    (),
                )
                sheet_columns = [
                    str(value).strip() if value is not None else ""
                    for value in values
                ]
                sheet_metadata.append({
                    "sheet": sheet.title,
                    "columns": sheet_columns,
                    "max_row": sheet.max_row,
                    "max_column": sheet.max_column,
                })
        finally:
            workbook.close()
        columns = sheet_metadata[0]["columns"] if sheet_metadata else []
        inspection = "SHEET_HEADERS_ONLY"
    else:
        return {
            "path": str(path),
            "extension": suffix,
            "inspection": "LEGACY_XLS_NOT_OPENED",
        }

    normalized = {_normalize_header(column) for column in columns if column}
    time_columns = sorted({
        column for column in normalized
        if column in TIME_TOKENS
        or any(column.startswith(f"{token}_") for token in TIME_TOKENS)
    })
    measurement_columns = sorted({
        column for column in normalized
        if column in MEASUREMENT_TOKENS
        or any(token in column for token in MEASUREMENT_TOKENS)
    })
    station_columns = sorted(normalized.intersection(STATION_TOKENS))
    candidate = bool(time_columns and measurement_columns)
    return {
        "path": str(path),
        "bytes": path.stat().st_size,
        "extension": suffix,
        "columns": columns,
        "time_columns": time_columns,
        "measurement_columns": measurement_columns,
        "station_identifier_columns": station_columns,
        "timeseries_header_candidate": candidate,
        "inspection": inspection,
    }


def _walk_files(roots: list[Path], suffixes: set[str]):
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        if root.is_file():
            candidates = [root]
        else:
            candidates = None
        if candidates is not None:
            for item in candidates:
                resolved = item.resolve()
                if resolved not in seen and item.suffix.casefold() in suffixes:
                    seen.add(resolved)
                    yield item
            continue
        for current, directories, filenames in os.walk(root):
            directories[:] = sorted(
                name for name in directories
                if name.casefold() not in PRUNE_DIRS
            )
            for filename in sorted(filenames):
                item = Path(current) / filename
                if item.suffix.casefold() not in suffixes:
                    continue
                resolved = item.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    yield item


def _inspect_netcdf_metadata(path: Path) -> dict[str, Any]:
    from netCDF4 import Dataset

    with Dataset(path, mode="r") as dataset:
        coordinates: dict[str, Any] = {}
        for name, variable in dataset.variables.items():
            if variable.ndim == 1 and (
                name.casefold() in {"time", "valid_time", "latitude", "longitude", "lat", "lon"}
                or str(getattr(variable, "axis", "")).upper() in {"T", "X", "Y"}
            ):
                coordinates[name] = {
                    "dimensions": list(variable.dimensions),
                    "length": int(variable.shape[0]),
                    "units": str(getattr(variable, "units", "")),
                    "standard_name": str(getattr(variable, "standard_name", "")),
                }
        data_variables = {
            name: {
                "dimensions": list(variable.dimensions),
                "shape": [int(value) for value in variable.shape],
                "units": str(getattr(variable, "units", "")),
                "standard_name": str(getattr(variable, "standard_name", "")),
                "long_name": str(getattr(variable, "long_name", "")),
            }
            for name, variable in dataset.variables.items()
            if name not in coordinates
        }
        return {
            "dimensions": {name: len(value) for name, value in dataset.dimensions.items()},
            "coordinates": coordinates,
            "data_variables": data_variables,
            "inspection": "NETCDF_METADATA_ONLY_NO_ARRAY_VALUES_READ",
        }


def _source_file_candidates(
    roots: list[Path],
    max_files: int,
) -> dict[str, Any]:
    tabular_results: list[dict[str, Any]] = []
    netcdf_files: list[dict[str, Any]] = []
    scanned_count = 0
    for path in _walk_files(roots, TABULAR_SUFFIXES | NETCDF_SUFFIXES):
        scanned_count += 1
        if path.suffix.casefold() in NETCDF_SUFFIXES:
            try:
                metadata = _inspect_netcdf_metadata(path)
            except Exception as exc:
                metadata = {"inspection_error": f"{type(exc).__name__}: {exc}"}
            netcdf_files.append({
                "path": str(path),
                "bytes": path.stat().st_size,
                "extension": path.suffix.casefold(),
                **metadata,
            })
            continue
        try:
            details = _inspect_tabular_header(path)
        except Exception as exc:
            details = {
                "path": str(path),
                "inspection_error": f"{type(exc).__name__}: {exc}",
            }
        haystack = f"{path} {' '.join(details.get('columns', []))}".casefold()
        has_source_keyword = any(
            token in haystack for token in (
                "ana", "senamhi", "pisco", "era5", "hidromet",
                "hydro", "caudal", "aforo", "limnim", "pluvio",
                "precip", "lluvia", "nivel", "discharge",
            )
        )
        if has_source_keyword or details.get("timeseries_header_candidate"):
            tabular_results.append(details)
    tabular_results.sort(
        key=lambda item: (
            not bool(item.get("timeseries_header_candidate")),
            str(item.get("path", "")),
        )
    )
    return {
        "roots_scanned": [str(path) for path in roots],
        "files_scanned": scanned_count,
        "netcdf_files_found": len(netcdf_files),
        "netcdf_files": netcdf_files[:max_files],
        "netcdf_list_truncated": len(netcdf_files) > max_files,
        "tabular_candidates_found": len(tabular_results),
        "tabular_candidates": tabular_results[:max_files],
        "tabular_list_truncated": len(tabular_results) > max_files,
    }


def _inspect_aoi_zip(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "scientific_status": "PILOT_AOI_REQUIRES_SOURCE_AND_BASIN_VALIDATION",
        "extracted_to_disk": False,
        "feature_attributes_exported": False,
    }
    if not path.is_file():
        return result

    try:
        import shapefile
    except ImportError:
        result["inspection_error"] = (
            "Install pyshp>=2.3.1 with the hydromet extra before shapefile inspection."
        )
        return result

    try:
        with zipfile.ZipFile(path) as archive:
            names = [item.filename for item in archive.infolist() if not item.is_dir()]
            shapefiles = [name for name in names if name.casefold().endswith(".shp")]
            if len(shapefiles) != 1:
                raise ValueError(
                    f"Expected exactly one .shp file in AOI archive; found {shapefiles}."
                )
            shp_name = shapefiles[0]
            stem = shp_name[:-4]
            by_lower = {name.casefold(): name for name in names}
            components = {
                suffix: by_lower.get(f"{stem}{suffix}".casefold())
                for suffix in (".shp", ".shx", ".dbf", ".prj", ".cpg")
            }
            missing = [suffix for suffix in (".shp", ".shx", ".dbf") if not components[suffix]]
            if missing:
                raise ValueError(f"Shapefile is missing required components: {missing}")

            reader = shapefile.Reader(
                shp=io.BytesIO(archive.read(components[".shp"])),
                shx=io.BytesIO(archive.read(components[".shx"])),
                dbf=io.BytesIO(archive.read(components[".dbf"])),
            )
            try:
                fields = [
                    {
                        "name": str(field[0]),
                        "type": str(field[1]),
                        "size": int(field[2]),
                        "decimal": int(field[3]),
                    }
                    for field in reader.fields[1:]
                ]
                result.update({
                    "archive_bytes": path.stat().st_size,
                    "archive_sha256": _sha256(path),
                    "shapefile_member": shp_name,
                    "feature_count": len(reader),
                    "geometry_type": shapefile.SHAPETYPE_LOOKUP.get(
                        reader.shapeType, f"UNKNOWN_SHAPE_TYPE_{reader.shapeType}"
                    ),
                    "bounding_box_xy": [
                        float(value) for value in reader.bbox
                    ] if reader.bbox else None,
                    "fields": fields,
                    "components": {
                        key: value for key, value in components.items() if value
                    },
                })
            finally:
                reader.close()

            if components[".prj"]:
                projection = archive.read(components[".prj"]).decode(
                    "utf-8", errors="replace"
                ).strip()
                result["projection_wkt"] = projection[:4000]
                try:
                    from pyproj import CRS
                    crs = CRS.from_wkt(projection)
                    result["crs_authority"] = crs.to_authority()
                    result["crs_name"] = crs.name
                except Exception as exc:
                    result["crs_parse_error"] = f"{type(exc).__name__}: {exc}"
            else:
                result["projection_wkt"] = None
                result["crs_authority"] = None
                result["crs_name"] = None
    except Exception as exc:
        result["inspection_error"] = f"{type(exc).__name__}: {exc}"
    return result


def diagnose_local_hydromet_assets(
    repo_root: str | Path = ROOT,
    extra_roots: list[str | Path] | None = None,
    max_files: int = 120,
) -> dict[str, Any]:
    base = Path(repo_root).resolve()
    pisco_status = base / "restore_phase3" / "restore_pisco_status" / "manifests" / "pisco" / "acquisition_status.json"
    ana_profile = _latest_match(
        "ana_station_catalog_profile_*.json",
        base / "data" / "interim" / "ana" / "catalog_audits",
    )
    ana_manifests = sorted(
        (base / "data" / "manifests" / "ana").glob("ana_station_catalog_*.json")
    ) if (base / "data" / "manifests" / "ana").is_dir() else []

    aoi_paths = [
        Path.home() / "Downloads" / "bajo_piura_aoi.zip",
        Path.home() / "Downloads" / "catacaos_pilot_aoi.zip",
        Path.home() / "Downloads" / "GeoRisk_Explorer" / "data" / "processed" / "aoi" / "gee_upload" / "bajo_piura_aoi.zip",
        Path.home() / "Downloads" / "GeoRisk_Explorer" / "data" / "processed" / "aoi" / "gee_upload" / "catacaos_pilot_aoi.zip",
    ]
    data_roots = [
        base / "data" / "raw" / "ana",
        base / "data" / "interim" / "ana",
        base / "data" / "raw" / "pisco",
        base / "data" / "raw" / "external",
        base / "data" / "interim" / "external",
        base / "restore_phase3",
    ]
    data_roots.extend(Path(item).expanduser() for item in extra_roots or [])
    data_roots = [path for path in data_roots if path.exists()]

    aoi_results = [
        _inspect_aoi_zip(path)
        for path in aoi_paths
    ]
    hash_groups: dict[str, list[str]] = defaultdict(list)
    for item in aoi_results:
        if item.get("archive_sha256"):
            hash_groups[str(item["archive_sha256"])].append(str(item["path"]))

    return {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "project_root": str(base),
        "piscop_acquisition": _compact_pisco_status(pisco_status),
        "ana_station_catalog_profile": (
            _compact_ana_profile(ana_profile) if ana_profile
            else {"profile_exists": False, "searched_directory": str(base / "data/interim/ana/catalog_audits")}
        ),
        "ana_catalog_manifests": [
            _compact_ana_manifest(path) for path in ana_manifests
        ],
        "aoi_archives": aoi_results,
        "duplicate_aoi_archives_by_sha256": [
            paths for paths in hash_groups.values() if len(paths) > 1
        ],
        "local_source_candidates": _source_file_candidates(data_roots, max_files),
        "interpretation": {
            "ana_catalog_is_not_timeseries": True,
            "aoi_archives_are_not_automatically_authorized_basin_boundaries": True,
            "piscop_requires_successful_br_onze_manifest_and_netcdf": True,
            "era5_land_requires_acquired_netcdf_and_manifest": True,
        },
        "privacy": {
            "observation_rows_read": False,
            "observation_values_exported": False,
            "feature_attribute_values_read": False,
            "zip_payloads_extracted_to_disk": False,
            "raw_files_modified": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--extra-root", action="append", default=[],
        help="Additional local directory containing hydro data; repeat as needed.",
    )
    parser.add_argument("--max-files", type=int, default=120)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    if args.max_files < 1:
        parser.error("--max-files must be positive.")
    report = diagnose_local_hydromet_assets(
        repo_root=args.root,
        extra_roots=args.extra_root,
        max_files=args.max_files,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(json.dumps({
            "status": "LOCAL_HYDROMET_DIAGNOSTIC_WRITTEN",
            "output": str(args.output.resolve()),
            "ana_manifests": len(report["ana_catalog_manifests"]),
            "aoi_archives_found": sum(bool(item["exists"]) for item in report["aoi_archives"]),
            "netcdf_files_found": report["local_source_candidates"]["netcdf_files_found"],
            "observation_values_exported": False,
        }, ensure_ascii=False, indent=2))
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
