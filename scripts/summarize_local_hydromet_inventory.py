"""Create a compact, privacy-safe summary from a local hydromet asset inventory.

This script reads only the JSON inventory report. It never opens the original
CSV/XLSX/NetCDF/ZIP/GeoJSON assets and never exports observation values.
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TARGET_EXTENSIONS = {
    ".zip", ".nc", ".nc4", ".netcdf", ".geojson", ".gpkg", ".shp",
    ".xlsx", ".xls", ".parquet", ".feather",
}
KEYWORDS = (
    "pisco", "era5", "senamhi", "snirh", "ana", "hydro", "hydro",
    "caudal", "flow", "discharge", "river", "basin", "cuenca",
    "precip", "rain", "lluvia", "station", "estacion", "level",
    "nivel", "meteo", "clima", "temperature", "temperatura",
    "runoff", "escorrentia", "reservoir", "embalse",
)
TARGET_CLASSES = {"ana", "senamhi", "piscop", "era5_land", "basin_aoi"}


def _relative_or_full(value: str) -> str:
    try:
        return Path(value).resolve().relative_to(ROOT.resolve()).as_posix()
    except (ValueError, OSError):
        return str(value)


def _public_asset_fields(asset: dict[str, Any]) -> dict[str, Any]:
    fields = ("path", "filename", "extension", "bytes", "source_class", "status")
    result = {key: asset[key] for key in fields if key in asset}
    for key in ("json_type", "columns", "column_count", "delimiter", "sheets",
                "dimensions", "coordinates", "data_variables", "top_level_keys",
                "raw_file_exists", "raw_relative_path", "source_id",
                "candidate_member_count", "candidate_member_counts_by_source",
                "members", "members_truncated", "inspection_status", "inspection_error"):
        if key in asset:
            result[key] = asset[key]
    if "path" in result:
        result["path"] = _relative_or_full(str(result["path"]))
    return result


def _classify_archive_member(name: str) -> str:
    text = name.casefold().replace("\\", "/")
    if "piscop" in text or re.search(r"(^|[/_.-])pisco([/_.-]|$)", text):
        return "piscop"
    if "era5" in text:
        return "era5_land"
    if "senamhi" in text:
        return "senamhi"
    if "snirh" in text or re.search(r"(^|[/_.-])ana([/_.-]|$)", text):
        return "ana"
    if "minem" in text:
        return "minem"
    if "osinergmin" in text:
        return "osinergmin"
    if "coes" in text or "sicoes" in text:
        return "coes"
    if "cuenca" in text or "basin" in text:
        return "basin_aoi"
    return "unclassified"


def _inspect_archive_directory(asset: dict[str, Any], max_members: int = 120) -> dict[str, Any]:
    path = Path(str(asset.get("path") or ""))
    result = {
        "path": _relative_or_full(str(path)),
        "filename": asset.get("filename") or path.name,
        "extension": ".zip",
        "bytes": asset.get("bytes"),
        "source_class": asset.get("source_class", "unclassified"),
        "inspection_status": "MEMBER_DIRECTORY_ONLY",
        "payloads_extracted": False,
        "member_contents_read": False,
    }
    if not path.is_file():
        result["inspection_status"] = "LOCAL_ARCHIVE_NOT_FOUND"
        return result
    try:
        with zipfile.ZipFile(path, mode="r") as archive:
            candidates = [
                item for item in archive.infolist()
                if not item.is_dir()
            ]
            counts = Counter(_classify_archive_member(item.filename) for item in candidates)
            result.update({
                "candidate_member_count": len(candidates),
                "candidate_member_counts_by_source": dict(sorted(counts.items())),
                "members": [
                    {
                        "name": item.filename,
                        "bytes": item.file_size,
                        "source_class": _classify_archive_member(item.filename),
                    }
                    for item in candidates[:max_members]
                ],
                "members_truncated": len(candidates) > max_members,
                "inspection_status": "MEMBER_NAMES_ONLY_NOT_EXTRACTED",
            })
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        result["inspection_status"] = "ARCHIVE_DIRECTORY_READ_ERROR"
        result["inspection_error"] = f"{type(exc).__name__}: {exc}"
    return result


def summarize_inventory(
    inventory_path: str | Path,
    *,
    max_items: int = 120,
    max_directories: int = 40,
) -> dict[str, Any]:
    source = Path(inventory_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Inventory JSON not found: {source}")
    if max_items < 1 or max_directories < 1:
        raise ValueError("max_items and max_directories must both be positive.")

    report = json.loads(source.read_text(encoding="utf-8"))
    assets = report.get("assets")
    if not isinstance(assets, list):
        raise ValueError("Inventory JSON does not contain an assets array.")
    if not all(isinstance(item, dict) for item in assets):
        raise ValueError("Inventory assets must be JSON objects.")

    extension_counts = Counter(str(item.get("extension") or "").lower() for item in assets)
    class_counts = Counter(str(item.get("source_class") or "unclassified") for item in assets)
    unclassified = [item for item in assets if item.get("source_class") == "unclassified"]
    directory_counts = Counter(
        str(Path(str(item.get("path") or item.get("filename") or "")).parent)
        for item in unclassified
    )

    selected: list[dict[str, Any]] = []
    archive_assets: list[dict[str, Any]] = []
    json_assets: list[dict[str, Any]] = []
    selected_paths: set[str] = set()

    for item in assets:
        extension = str(item.get("extension") or "").lower()
        name = f"{item.get('path', '')} {item.get('filename', '')}".casefold()
        source_class = str(item.get("source_class") or "unclassified")
        is_archive = extension == ".zip"
        if is_archive:
            archive_assets.append(_inspect_archive_directory(item))
        if extension in {".json", ".geojson"}:
            json_assets.append(_public_asset_fields(item))
        has_keyword = any(token in name for token in KEYWORDS)
        is_selected = (
            source_class in TARGET_CLASSES
            or extension in TARGET_EXTENSIONS
            or has_keyword
        )
        if is_selected:
            path = str(item.get("path") or item.get("filename") or "")
            if path not in selected_paths:
                selected_paths.add(path)
                selected.append(_public_asset_fields(item))

    priority = {
        "piscop": 0, "era5_land": 1, "senamhi": 2, "ana": 3,
        "basin_aoi": 4, "minem": 5, "osinergmin": 6, "coes": 7,
    }
    selected.sort(key=lambda item: (
        priority.get(str(item.get("source_class") or ""), 8),
        str(item.get("path") or ""),
    ))

    archive_member_counts = Counter()
    for item in archive_assets:
        archive_member_counts.update(item.get("candidate_member_counts_by_source", {}))

    return {
        "schema_version": "1.0.0",
        "inventory_file": str(source),
        "inventory_schema_version": report.get("schema_version"),
        "generated_at_utc": report.get("generated_at_utc"),
        "roots_scanned": report.get("roots_scanned", []),
        "asset_count": len(assets),
        "asset_limit": report.get("asset_limit"),
        "asset_limit_reached": report.get("asset_limit_reached"),
        "class_counts": dict(sorted(class_counts.items())),
        "extension_counts": dict(sorted(extension_counts.items())),
        "unclassified_asset_count": len(unclassified),
        "unclassified_top_directories": [
            {"directory": name, "asset_count": count}
            for name, count in directory_counts.most_common(max_directories)
        ],
        "target_asset_count": len(selected),
        "target_assets": selected[:max_items],
        "target_assets_truncated": len(selected) > max_items,
        "archive_count": len(archive_assets),
        "archive_member_counts_by_source": dict(sorted(archive_member_counts.items())),
        "archives": archive_assets[:max_items],
        "archives_truncated": len(archive_assets) > max_items,
        "json_metadata_count": len(json_assets),
        "json_metadata": json_assets[:max_items],
        "json_metadata_truncated": len(json_assets) > max_items,
        "manifest_count": report.get("manifest_count"),
        "manifests_with_missing_raw": report.get("manifests_with_missing_raw", []),
        "canonical_locations": report.get("canonical_locations", {}),
        "inventory_issues": report.get("issues", []),
        "privacy": {
            "raw_assets_opened": False,
            "raw_table_assets_opened": False,
            "observation_rows_read": False,
            "observation_values_exported": False,
            "zip_central_directories_inspected": True,
            "zip_member_contents_read": False,
            "zip_payloads_extracted": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path,
        default=ROOT / "outputs" / "local_hydromet_inventory.json",
        help="Existing local inventory JSON; original data files are not opened.",
    )
    parser.add_argument("--max-items", type=int, default=120)
    parser.add_argument("--max-directories", type=int, default=40)
    parser.add_argument("--output", type=Path, help="Optional JSON summary output.")
    args = parser.parse_args(argv)

    summary = summarize_inventory(
        args.input,
        max_items=args.max_items,
        max_directories=args.max_directories,
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(json.dumps({
            "status": "SUMMARY_WRITTEN",
            "output": str(args.output.resolve()),
            "asset_count": summary["asset_count"],
            "target_asset_count": summary["target_asset_count"],
            "unclassified_asset_count": summary["unclassified_asset_count"],
            "archive_count": summary["archive_count"],
            "raw_assets_opened": False,
        }, ensure_ascii=False, indent=2))
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
