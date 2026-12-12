"""Create spatial station-to-basin candidates without auto-validating crosswalks.

A point contained by one official ANA layer-8 polygon is only a candidate relation.
Boundary/multiple matches and missing or invalid coordinates remain explicit.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


class StationBasinCandidateError(ValueError):
    """Station inventory cannot be reconciled to the official basin AOI schema."""


def _latest(pattern: str, root: Path) -> Path:
    files = sorted(root.glob(pattern), key=lambda path: path.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError(f"No file matched {pattern!r} in {root}.")
    return files[0]


def _read_station_rows(path: Path, source: str) -> tuple[list[dict[str, str]], dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        header = set(reader.fieldnames or [])
    if not rows:
        raise StationBasinCandidateError(f"{source} station inventory is empty.")
    if source == "ANA":
        required = {
            "source_id", "station_code_candidate", "station_name_candidate",
            "station_class_candidate", "source_station_type", "source_station_subtype",
            "station_status_source", "river_candidate", "latitude_wgs84", "longitude_wgs84",
        }
    else:
        required = {
            "dataset_id", "source_id", "source_layer", "source_feature_id",
            "station_code_candidate", "station_name_candidate",
            "longitude_wgs84", "latitude_wgs84", "geometry_type",
        }
    missing = sorted(required - header)
    if missing:
        raise StationBasinCandidateError(f"{source} inventory misses columns: {missing}")
    return rows, {"path": str(path), "rows": len(rows), "columns": sorted(header)}


def build_spatial_candidates(
    basin_geojson: Path,
    ana_csv: Path,
    senamhi_csv: Path,
    output_dir: Path,
) -> dict[str, Any]:
    try:
        from shapely.geometry import Point, shape
        from shapely.strtree import STRtree
    except ImportError as exc:
        raise StationBasinCandidateError(
            'Install the hydromet extra: python -m pip install -e ".[hydromet]"'
        ) from exc

    payload = json.loads(basin_geojson.read_text(encoding="utf-8"))
    features = payload.get("features") or []
    if not features:
        raise StationBasinCandidateError("Layer-8 basin AOI GeoJSON contains no features.")
    basin_geometries = []
    basin_metadata = []
    seen = set()
    for feature in features:
        properties = feature.get("properties") or {}
        if properties.get("crosswalk_status") != "VALIDATED":
            raise StationBasinCandidateError("Basin AOIs must pass the official code-to-polygon identity check.")
        code = str(properties.get("basin_id") or "").strip()
        if not code or code in seen:
            raise StationBasinCandidateError(f"Missing or duplicated basin code: {code!r}")
        seen.add(code)
        geometry = shape(feature["geometry"])
        if geometry.is_empty or not geometry.is_valid:
            raise StationBasinCandidateError(f"Invalid basin polygon for Pfafstetter code {code}.")
        basin_geometries.append(geometry)
        basin_metadata.append({
            "basin_id": code,
            "basin_name": properties.get("source_hydrographic_unit_name", ""),
            "aoi_id": properties.get("aoi_id", ""),
        })

    tree = STRtree(basin_geometries)
    frames = []
    summaries = {}
    for source, path in (("ANA", ana_csv), ("SENAMHI", senamhi_csv)):
        rows, input_summary = _read_station_rows(path, source)
        output_rows = []
        for row in rows:
            if source == "ANA":
                lat_text, lon_text = row.get("latitude_wgs84", ""), row.get("longitude_wgs84", "")
            else:
                lat_text, lon_text = row.get("latitude_wgs84", ""), row.get("longitude_wgs84", "")
            try:
                latitude, longitude = float(lat_text), float(lon_text)
            except (TypeError, ValueError):
                latitude, longitude = float("nan"), float("nan")
            base = {
                "source_system": source,
                "source_id": row.get("source_id", ""),
                "station_id": row.get("station_code_candidate", ""),
                "station_name": row.get("station_name_candidate", ""),
                "latitude_wgs84": latitude,
                "longitude_wgs84": longitude,
                "station_class_candidate": row.get("station_class_candidate", ""),
                "source_station_type": row.get("source_station_type", ""),
                "source_station_subtype": row.get("source_station_subtype", ""),
                "station_status_source": row.get("station_status_source", ""),
                "river_candidate": row.get("river_candidate", ""),
                "source_layer": row.get("source_layer", row.get("source_layer_name", "")),
                "source_feature_id": row.get("source_feature_id", row.get("source_objectid", "")),
                "source_properties_json": row.get("source_properties_json", ""),
            }
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                output_rows.append({
                    **base, "candidate_basin_id": "", "candidate_basin_name": "",
                    "candidate_aoi_id": "", "candidate_match_count": 0,
                    "spatial_match_status": "HOLD_MISSING_OR_INVALID_COORDINATE",
                    "mapping_method": "POINT_IN_OFFICIAL_PFAFSTETTER_POLYGON",
                    "crosswalk_status": "CANDIDATE_NOT_VALIDATED",
                })
                continue

            point = Point(longitude, latitude)
            indices = [int(index) for index in tree.query(point)]
            covered = [index for index in indices if basin_geometries[index].covers(point)]
            interior = [index for index in covered if basin_geometries[index].contains(point)]
            if len(interior) == 1 and len(covered) == 1:
                index = interior[0]
                match_status = "UNIQUE_INTERIOR_CONTAINMENT_CANDIDATE"
            elif len(covered) > 1:
                index = None
                match_status = "HOLD_MULTIPLE_OR_BOUNDARY_MATCHES"
            elif len(interior) == 1:
                index = interior[0]
                match_status = "HOLD_BOUNDARY_INTERSECTION"
            else:
                index = None
                match_status = "NO_LAYER8_POLYGON_CONTAINS_POINT"

            metadata = basin_metadata[index] if index is not None else {}
            output_rows.append({
                **base,
                "candidate_basin_id": metadata.get("basin_id", ""),
                "candidate_basin_name": metadata.get("basin_name", ""),
                "candidate_aoi_id": metadata.get("aoi_id", ""),
                "candidate_match_count": len(covered),
                "spatial_match_status": match_status,
                "mapping_method": "POINT_IN_OFFICIAL_PFAFSTETTER_POLYGON",
                "crosswalk_status": "CANDIDATE_NOT_VALIDATED",
            })

        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{source.lower()}_station_basin_spatial_candidates.csv"
        fieldnames = list(output_rows[0])
        with output_path.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(output_rows)
        counts: dict[str, int] = {}
        for item in output_rows:
            status = item["spatial_match_status"]
            counts[status] = counts.get(status, 0) + 1
        summaries[source] = {
            **input_summary,
            "output": str(output_path),
            "output_rows": len(output_rows),
            "spatial_match_status_counts": counts,
            "validated_crosswalk_rows_created": 0,
        }

    report = {
        "schema_version": "1.0.0",
        "status": "BUILT_SPATIAL_CANDIDATES_ONLY",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "basin_aoi_source": str(basin_geojson),
        "basin_aoi_count": len(basin_geometries),
        "sources": summaries,
        "automatic_crosswalk_promotion": False,
        "plant_to_basin_links_created": 0,
        "station_to_basin_links_validated": 0,
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "Point-in-polygon is candidate discovery, not a hydrological station-to-basin validation.",
            "Station inventories may include closed, inactive, duplicated, or non-relevant stations.",
            "Station measurements and event/availability times are not present in these catalogues.",
            "No station-to-plant or basin-to-plant link is inferred.",
        ],
    }
    report_path = output_dir / "station_basin_candidate_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--basins",
        type=Path,
        default=ROOT / "data/interim/ana/hydrographic_units/ana_pfafstetter_layer8_basin_aois.geojson",
    )
    parser.add_argument("--ana", type=Path, default=None)
    parser.add_argument("--senamhi", type=Path, default=None)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/interim/institutional_crosswalk_candidates",
    )
    args = parser.parse_args(argv)
    try:
        ana = args.ana or _latest("ana_station_candidates_*.csv", ROOT / "data/interim/ana")
        senamhi = args.senamhi or _latest("senamhi_station_candidates_*.csv", ROOT / "data/interim/senamhi")
        report = build_spatial_candidates(args.basins, ana, senamhi, args.output_dir)
    except Exception as exc:
        print(json.dumps({
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "training_authorized": False,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
