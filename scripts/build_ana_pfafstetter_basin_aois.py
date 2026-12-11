"""Prepare official ANA Pfafstetter level-8 polygon AOIs for basin-level processing.

The generated relation validates only the official polygon-to-basin-code identity.
It does NOT assign a basin to a generating plant, station, reservoir, or COES point.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


class BasinAOIError(ValueError):
    """The acquired ANA layer cannot be promoted to a basin-code AOI."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_basin_aois(
    input_geojson: Path,
    output_geojson: Path,
    manifest_path: Path,
    *,
    expected_features: int = 231,
) -> dict[str, Any]:
    try:
        from shapely.geometry import shape
    except ImportError as exc:
        raise BasinAOIError(
            'Install the hydromet extra: python -m pip install -e ".[hydromet]"'
        ) from exc

    if not input_geojson.is_file():
        raise FileNotFoundError(input_geojson)
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    source_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if source_manifest.get("dataset_id") != "ana_pfafstetter_hydrographic_units_2008":
        raise BasinAOIError("Unexpected ANA Pfafstetter source manifest dataset_id.")

    document = json.loads(input_geojson.read_text(encoding="utf-8"))
    if document.get("type") != "FeatureCollection":
        raise BasinAOIError("ANA AOI source must be a GeoJSON FeatureCollection.")
    layer_features = [
        feature for feature in document.get("features", [])
        if int((feature.get("properties") or {}).get("source_layer_id", -1)) == 8
    ]
    if len(layer_features) != expected_features:
        raise BasinAOIError(
            f"Expected {expected_features} features from ANA IDEP layer 8; found {len(layer_features)}."
        )

    codes: set[str] = set()
    features = []
    for index, feature in enumerate(layer_features):
        properties = feature.get("properties") or {}
        code = str(properties.get("source_hydrographic_unit_code") or "").strip()
        source_feature_id = str(properties.get("source_feature_id") or "").strip()
        if not code or not source_feature_id:
            raise BasinAOIError(f"Layer-8 feature {index} lacks a source code or feature identifier.")
        if code in codes:
            raise BasinAOIError(f"Duplicate Pfafstetter code in layer 8: {code}")
        codes.add(code)
        geometry = shape(feature.get("geometry") or {})
        if geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"} or not geometry.is_valid:
            raise BasinAOIError(
                f"ANA layer-8 polygon {code} is empty, invalid, or not Polygon/MultiPolygon."
            )
        min_x, min_y, max_x, max_y = geometry.bounds
        if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
            raise BasinAOIError(f"ANA layer-8 polygon {code} is not in WGS84 coordinate bounds.")

        basin_id = code
        aoi_id = f"ana_pfafstetter_l8_{code}"
        # This is an official code-to-own-polygon identity, not a plant crosswalk.
        crosswalk_id = f"ANA_IDEP_PFAFSTETTER_L8:{code}"
        properties_out = {
            "aoi_id": aoi_id,
            "entity_id": f"basin:{basin_id}",
            "basin_id": basin_id,
            "crosswalk_status": "VALIDATED",
            "crosswalk_id": crosswalk_id,
            "crosswalk_version": "ANA_IDEP_PFAFSTETTER_L8_v1",
            "crosswalk_evidence_ref": (
                f"{manifest_path.as_posix()}#layer=8&source_feature_id={source_feature_id}&code={code}"
            ),
            "entity_mapping_method": "official_basin_polygon_v1",
            "source_dataset_id": source_manifest["dataset_id"],
            "source_layer_id": 8,
            "source_feature_id": source_feature_id,
            "source_object_id": str(properties.get("source_object_id") or ""),
            "source_hydrographic_unit_code": code,
            "source_hydrographic_unit_name": str(
                properties.get("source_hydrographic_unit_name") or ""
            ),
            "plant_crosswalk_status": "NOT_VALIDATED",
            "station_crosswalk_status": "NOT_VALIDATED",
        }
        features.append({
            "type": "Feature",
            "properties": properties_out,
            "geometry": feature["geometry"],
        })

    if len(codes) != expected_features:
        raise BasinAOIError("Layer-8 Pfafstetter codes are not unique.")

    output_geojson.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "type": "FeatureCollection",
        "name": "ana_pfafstetter_layer8_basin_aoi_candidates",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    output_geojson.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {
        "schema_version": "1.0.0",
        "status": "BUILT_BASIN_REFERENCE_AOIS",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source_geojson": str(input_geojson),
        "source_geojson_sha256": sha256_file(input_geojson),
        "source_manifest": str(manifest_path),
        "source_manifest_sha256": sha256_file(manifest_path),
        "output_geojson": str(output_geojson),
        "output_geojson_sha256": sha256_file(output_geojson),
        "feature_count": len(features),
        "unique_pfafstetter_codes": len(codes),
        "source_layer_id": 8,
        "source_layer_name": "ANA IDEP Unidades Hidrográficas — cuencas",
        "crs": "EPSG:4326",
        "mapping_semantics": "OFFICIAL_PFAFSTETTER_CODE_TO_OWN_OFFICIAL_POLYGON_ONLY",
        "plant_to_basin_links_validated": 0,
        "station_to_basin_links_validated": 0,
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "Layer 8 polygons define official basin-level spatial units only.",
            "This does not show which basin contributes water to any COES generating plant.",
            "No station-to-basin or plant-to-basin relation is created by this script.",
        ],
    }
    report_path = output_geojson.with_suffix(".manifest.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "data/interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_aois.geojson",
    )
    parser.add_argument(
        "--source-manifest",
        type=Path,
        default=ROOT / "data/manifests/ana/ana_hydrographic_units_manifest.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data/interim/ana/hydrographic_units/ana_pfafstetter_layer8_basin_aois.geojson",
    )
    parser.add_argument("--expected-features", type=int, default=231)
    args = parser.parse_args(argv)
    try:
        report = build_basin_aois(
            args.input, args.output, args.source_manifest, expected_features=args.expected_features
        )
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
