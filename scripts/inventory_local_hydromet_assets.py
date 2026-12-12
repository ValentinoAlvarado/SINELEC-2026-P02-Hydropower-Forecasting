"""Inventory local hydrometeorological files without exporting observation values.

The script reads file names, sizes, CSV/XLSX headers, NetCDF metadata, GeoJSON
geometry metadata, and ZIP member names. It never prints table rows or copies
source data. All inspection happens on the machine where the command is run.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SUPPORTED_SUFFIXES = {
    ".csv", ".txt", ".xlsx", ".xls", ".nc", ".nc4", ".netcdf",
    ".geojson", ".json", ".zip", ".parquet", ".feather",
}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".ruff_cache", ".mypy_cache", ".ipynb_checkpoints",
    "site-packages", ".tox", ".nox",
}
DEFAULT_MAX_FILES = 5_000
IGNORED_FILENAMES = {"local_hydromet_inventory.json"}
MAX_ARCHIVE_MEMBERS = 80


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_class(path_text: str, source_id: str = "") -> str:
    text = f"{path_text} {source_id}".casefold().replace("\\", "/")
    if "piscop" in text or re.search(r"(^|[/_.-])pisco([/_.-]|$)", text):
        return "piscop"
    if "era5" in text:
        return "era5_land"
    if "senamhi" in text:
        return "senamhi"
    if "snirh" in text or re.search(r"(^|[/_.-])ana([/_.-]|$)", text):
        return "ana"
    if "minem" in text or "ministerio de energia y minas" in text:
        return "minem"
    if "osinergmin" in text or "osinerg" in text:
        return "osinergmin"
    if "coes" in text or "sicoes" in text or "comite de operacion economica" in text:
        return "coes"
    if "geojson" in text or "basin_aoi" in text or "cuenca" in text:
        return "basin_aoi"
    return "unclassified"


def _csv_header(path: Path) -> dict[str, Any]:
    # Read the header line only; do not read observation rows to infer a delimiter.
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
        first_line = stream.readline(32_768)
    if not first_line.strip():
        return {"columns": [], "header_status": "EMPTY"}
    try:
        dialect = csv.Sniffer().sniff(first_line, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    header = next(csv.reader([first_line], delimiter=delimiter), [])
    columns = [str(item).strip() for item in header]
    return {
        "columns": columns,
        "column_count": len(columns),
        "delimiter": {"\\t": "TAB"}.get(delimiter, delimiter),
        "header_status": "READ_HEADER_ONLY",
    }


def _xlsx_metadata(path: Path) -> dict[str, Any]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = []
        for worksheet in workbook.worksheets:
            first = next(worksheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
            sheets.append({
                "name": worksheet.title,
                "columns": [str(item).strip() if item is not None else "" for item in first],
                "max_row": worksheet.max_row,
                "max_column": worksheet.max_column,
            })
        return {"sheets": sheets, "inspection_status": "HEADERS_ONLY"}
    finally:
        workbook.close()


def _netcdf_metadata(path: Path) -> dict[str, Any]:
    from netCDF4 import Dataset

    with Dataset(path, mode="r") as dataset:
        dimensions = {name: len(value) for name, value in dataset.dimensions.items()}
        coordinates = {}
        for name, variable in dataset.variables.items():
            if variable.ndim == 1 and (
                name.casefold() in {"time", "valid_time", "latitude", "longitude", "lat", "lon"}
                or getattr(variable, "axis", "").upper() in {"T", "X", "Y"}
            ):
                coordinates[name] = {
                    "dimension": variable.dimensions[0],
                    "length": int(variable.shape[0]),
                    "units": str(getattr(variable, "units", "")),
                    "standard_name": str(getattr(variable, "standard_name", "")),
                }
        variables = {
            name: {
                "dimensions": list(variable.dimensions),
                "shape": list(variable.shape),
                "units": str(getattr(variable, "units", "")),
                "standard_name": str(getattr(variable, "standard_name", "")),
                "long_name": str(getattr(variable, "long_name", "")),
            }
            for name, variable in dataset.variables.items()
            if name not in coordinates
        }
        return {
            "dimensions": dimensions,
            "coordinates": coordinates,
            "data_variables": variables,
            "inspection_status": "METADATA_ONLY",
        }


def _json_metadata(path: Path, repo_root: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(document, dict) and "source_id" in document and "raw" in document:
        raw = document.get("raw") or {}
        raw_reference = raw.get("relative_path")
        raw_path = Path(str(raw_reference)) if raw_reference else None
        if raw_path is not None and not raw_path.is_absolute():
            raw_path = repo_root / raw_path
        exists = bool(raw_path and raw_path.is_file())
        return {
            "json_type": "SOURCE_MANIFEST",
            "source_id": document.get("source_id"),
            "institution": document.get("institution") or document.get("provider"),
            "product": document.get("product"),
            "acquisition_status": document.get("acquisition_status"),
            "availability_status": (document.get("temporal_availability") or {}).get("availability_status")
                or (document.get("availability") or {}).get("status"),
            "raw_relative_path": str(raw_reference or ""),
            "raw_file_exists": exists,
            "raw_bytes_declared": raw.get("bytes"),
            "raw_sha256_declared": raw.get("sha256"),
        }
    if isinstance(document, dict) and document.get("type") in {"Feature", "FeatureCollection"}:
        features = document.get("features") if document.get("type") == "FeatureCollection" else [document]
        features = features or []
        return {
            "json_type": "GEOJSON",
            "feature_count": len(features),
            "geometry_types": sorted({
                str((feature.get("geometry") or {}).get("type") or "MISSING")
                for feature in features
            }),
            "property_keys": sorted({
                key for feature in features for key in (feature.get("properties") or {}).keys()
            }),
        }
    return {
        "json_type": "OTHER_JSON",
        "top_level_keys": sorted(document.keys())[:80] if isinstance(document, dict) else [],
    }


def _zip_metadata(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        candidates = [
            item for item in archive.infolist()
            if not item.is_dir() and Path(item.filename).suffix.casefold() in SUPPORTED_SUFFIXES
        ]
        members = [{
            "name": item.filename,
            "bytes": item.file_size,
            "source_class": source_class(item.filename),
        } for item in candidates[:MAX_ARCHIVE_MEMBERS]]
        member_counts = Counter(source_class(item.filename) for item in candidates)
        return {
            "candidate_member_count": len(candidates),
            "candidate_member_counts_by_source": dict(sorted(member_counts.items())),
            "members": members,
            "members_truncated": len(candidates) > MAX_ARCHIVE_MEMBERS,
            "inspection_status": "MEMBER_NAMES_ONLY_NOT_EXTRACTED",
        }


def inspect_asset(path: Path, repo_root: Path, include_hash: bool = False) -> dict[str, Any]:
    suffix = path.suffix.casefold()
    result: dict[str, Any] = {
        "path": str(path.resolve()),
        "filename": path.name,
        "extension": suffix,
        "bytes": path.stat().st_size,
        "source_class": source_class(str(path)),
    }
    if include_hash:
        result["sha256"] = sha256_file(path)

    try:
        if suffix in {".csv", ".txt"}:
            result.update(_csv_header(path))
        elif suffix == ".xlsx":
            result.update(_xlsx_metadata(path))
        elif suffix == ".xls":
            result["inspection_status"] = "LEGACY_XLS_REQUIRES_CONVERSION_OR_XLRD"
        elif suffix in {".nc", ".nc4", ".netcdf"}:
            result.update(_netcdf_metadata(path))
        elif suffix in {".json", ".geojson"}:
            result.update(_json_metadata(path, repo_root))
        elif suffix == ".zip":
            result.update(_zip_metadata(path))
        elif suffix in {".parquet", ".feather"}:
            try:
                import pyarrow.parquet as parquet
                metadata = parquet.read_schema(path) if suffix == ".parquet" else None
                result["columns"] = metadata.names if metadata is not None else []
                result["inspection_status"] = "SCHEMA_ONLY" if metadata is not None else "FEATHER_SCHEMA_NOT_INSPECTED"
            except ImportError:
                result["inspection_status"] = "INSTALL_PYARROW_TO_READ_SCHEMA"
        result["status"] = "INSPECTED"
    except Exception as exc:
        result["status"] = "INSPECTION_ERROR"
        result["inspection_error"] = f"{type(exc).__name__}: {exc}"
    return result


def _iter_supported_files(root: Path):
    if root.is_file():
        yield root
        return
    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name for name in directories
            if name.casefold() not in EXCLUDED_DIRS
        )
        for filename in sorted(filenames):
            path = Path(current) / filename
            if path.suffix.casefold() in SUPPORTED_SUFFIXES:
                yield path

def default_inventory_roots(repo_root: str | Path = ROOT) -> list[Path]:
    base = Path(repo_root).resolve()
    candidates = [
        base / "data",
        base / "restore_phase3",
        base / "restore_minem_capacity",
        base / "integration-inspection",
    ]
    candidates.extend(sorted(base.glob("*.zip")))
    existing = [path for path in candidates if path.exists()]
    return list(dict.fromkeys(path.resolve() for path in existing))


def inventory_roots(
    roots: list[str | Path],
    repo_root: str | Path = ROOT,
    include_hash: bool = False,
    max_files: int = DEFAULT_MAX_FILES,
) -> dict[str, Any]:
    if max_files < 1:
        raise ValueError("max_files must be a positive integer.")
    base = Path(repo_root).resolve()
    resolved_roots = [Path(item).expanduser().resolve() for item in roots]
    assets: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []
    seen: set[Path] = set()
    limit_reached = False

    for root in resolved_roots:
        if limit_reached:
            break
        if not root.exists():
            issues.append({"path": str(root), "issue": "ROOT_NOT_FOUND"})
            continue
        if root.is_dir() and root.name.casefold() in EXCLUDED_DIRS:
            continue
        for path in _iter_supported_files(root):
            try:
                resolved = path.resolve()
                if resolved in seen or resolved.name.casefold() in IGNORED_FILENAMES:
                    continue
                seen.add(resolved)
                assets.append(inspect_asset(resolved, base, include_hash))
            except (OSError, PermissionError) as exc:
                issues.append({"path": str(path), "issue": f"{type(exc).__name__}: {exc}"})
            if len(assets) >= max_files:
                limit_reached = True
                issues.append({
                    "path": str(root),
                    "issue": f"ASSET_LIMIT_REACHED_{max_files}; increase --max-files or narrow --root",
                })
                break

    counts = Counter(item["source_class"] for item in assets)
    member_counts: Counter[str] = Counter()
    for item in assets:
        member_counts.update(item.get("candidate_member_counts_by_source", {}))
    manifest_assets = [
        item for item in assets
        if item.get("json_type") == "SOURCE_MANIFEST"
    ]
    return {
        "schema_version": "1.1.0",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "roots_scanned": [str(item) for item in resolved_roots],
        "asset_count": len(assets),
        "asset_limit": max_files,
        "asset_limit_reached": limit_reached,
        "source_class_counts": dict(sorted(counts.items())),
        "archive_member_counts_by_source": dict(sorted(member_counts.items())),
        "manifest_count": len(manifest_assets),
        "manifests_with_missing_raw": [
            {
                "path": item["path"],
                "source_id": item.get("source_id"),
                "raw_relative_path": item.get("raw_relative_path"),
            }
            for item in manifest_assets if not item.get("raw_file_exists")
        ],
        "canonical_locations": {
            "piscop_manifest": {
                "path": str(base / "data/manifests/pisco/piscop_v3_daily.json"),
                "exists": (base / "data/manifests/pisco/piscop_v3_daily.json").is_file(),
            },
            "era5_land_manifest_directory": {
                "path": str(base / "data/manifests/era5_land"),
                "exists": (base / "data/manifests/era5_land").is_dir(),
            },
            "ana_manifest_directory": {
                "path": str(base / "data/manifests/external/ana_snirh"),
                "exists": (base / "data/manifests/external/ana_snirh").is_dir(),
            },
            "senamhi_manifest_directory": {
                "path": str(base / "data/manifests/external/senamhi_hydrometeorology"),
                "exists": (base / "data/manifests/external/senamhi_hydrometeorology").is_dir(),
            },
        },
        "assets": assets,
        "issues": issues,
        "privacy": {
            "observation_rows_exported": False,
            "raw_file_contents_exported": False,
            "archives_extracted": False,
            "hashes_computed": include_hash,
            "csv_observation_rows_read": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", action="append", dest="roots",
        help="Directory or file to inventory. Repeat to add external paths; defaults to data/, restoration folders and top-level ZIPs.",
    )
    parser.add_argument(
        "--max-files", type=int, default=DEFAULT_MAX_FILES,
        help=f"Maximum total number of assets inspected (default: {DEFAULT_MAX_FILES}).",
    )
    parser.add_argument("--hash", action="store_true", help="Compute SHA-256 for each discovered file; may take time for large NetCDFs.")
    parser.add_argument("--output", type=Path, help="Optional JSON output path. No file is written by default.")
    args = parser.parse_args(argv)

    roots = [Path(item) for item in args.roots] if args.roots else default_inventory_roots(ROOT)
    if not roots:
        parser.error("No default source folders or ZIP files were found; pass one or more --root paths.")
    report = inventory_roots(roots, repo_root=ROOT, include_hash=args.hash, max_files=args.max_files)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(json.dumps({
            "status": "INVENTORY_WRITTEN",
            "output": str(args.output.resolve()),
            "asset_count": report["asset_count"],
            "source_class_counts": report["source_class_counts"],
            "manifest_count": report["manifest_count"],
            "raw_contents_exported": False,
        }, ensure_ascii=False, indent=2))
    else:
        print(rendered)
    return 0 if not report["issues"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
