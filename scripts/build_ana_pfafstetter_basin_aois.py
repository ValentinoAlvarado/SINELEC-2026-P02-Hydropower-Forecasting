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


def _polygonal_components(geometry: Any) -> tuple[list[Any], int]:
    """Return polygon components and count geometry components that are not areal."""
    if geometry is None or geometry.is_empty:
        return [], 0
    if geometry.geom_type == "Polygon":
        return [geometry], 0
    if geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        polygons: list[Any] = []
        discarded = 0
        for part in geometry.geoms:
            nested, nested_discarded = _polygonal_components(part)
            polygons.extend(nested)
            discarded += nested_discarded
        return polygons, discarded
    return [], 1


def _repair_polygonal_geometry(
    geometry_document: dict[str, Any] | None,
    *,
    feature_id: str,
) -> tuple[Any, dict[str, Any]]:
    if not isinstance(geometry_document, dict):
        raise BasinAOIError(f"ANA layer-8 polygon {feature_id} has no geometry object.")
    try:
        from shapely import make_valid
        from shapely.geometry import MultiPolygon, shape
        from shapely.ops import unary_union
    except ImportError as exc:
        raise BasinAOIError(
            'Install the hydromet extra: python -m pip install -e ".[hydromet]"'
        ) from exc
    try:
        source_geometry = shape(geometry_document)
    except Exception as exc:
        raise BasinAOIError(
            f"ANA layer-8 polygon {feature_id} cannot be decoded: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    source_type = source_geometry.geom_type
    source_valid = bool(source_geometry.is_valid)
    if source_geometry.is_empty:
        raise BasinAOIError(
            f"ANA layer-8 feature {feature_id} has an empty source geometry "
            f"(source type={source_type}); reacquire this feature from ANA IDEP."
        )

    candidate = source_geometry if source_valid else make_valid(source_geometry)
    parts, discarded = _polygonal_components(candidate)
    if not parts:
        raise BasinAOIError(
            f"ANA layer-8 feature {feature_id} has no polygonal component after "
            f"make_valid (source type={source_type}, repaired type={candidate.geom_type}); "
            "reacquire this feature from ANA IDEP."
        )

    # Unary union removes overlaps between polygonal pieces returned by make_valid.
    polygonal = unary_union(parts)
    final_parts, additional_discarded = _polygonal_components(polygonal)
    discarded += additional_discarded
    if not final_parts:
        raise BasinAOIError(
            f"ANA layer-8 feature {feature_id} lost all polygonal area during normalization."
        )
    if len(final_parts) == 1:
        polygonal = final_parts[0]
    else:
        polygonal = MultiPolygon(final_parts)

    if polygonal.is_empty or polygonal.area <= 0 or not polygonal.is_valid:
        raise BasinAOIError(
            f"ANA layer-8 feature {feature_id} remains unusable after make_valid/unary_union "
            f"(type={polygonal.geom_type}, valid={polygonal.is_valid}, area={polygonal.area})."
        )

    return polygonal, {
        "source_geometry_type": source_type,
        "source_geometry_valid": source_valid,
        "normalized_geometry_type": polygonal.geom_type,
        "repair_applied": not source_valid or source_type not in {"Polygon", "MultiPolygon"},
        "discarded_non_polygon_components": discarded,
    }


def build_basin_aois(
    input_geojson: Path,
    output_geojson: Path,
    manifest_path: Path,
    *,
    expected_features: int = 231,
) -> dict[str, Any]:
    try:
        from shapely.geometry import mapping, shape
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
    geometry_audits: list[dict[str, Any]] = []
    for index, feature in enumerate(layer_features):
        properties = feature.get("properties") or {}
        code = str(properties.get("source_hydrographic_unit_code") or "").strip()
        source_feature_id = str(properties.get("source_feature_id") or "").strip()
        if not code or not source_feature_id:
            raise BasinAOIError(f"Layer-8 feature {index} lacks a source code or feature identifier.")
        if code in codes:
            raise BasinAOIError(f"Duplicate Pfafstetter code in layer 8: {code}")
        codes.add(code)
        geometry, geometry_audit = _repair_polygonal_geometry(
            feature.get("geometry"),
            feature_id=source_feature_id or code,
        )
        geometry_audit["source_feature_id"] = source_feature_id
        geometry_audits.append(geometry_audit)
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
            "geometry_source_type": geometry_audit["source_geometry_type"],
            "geometry_normalized_type": geometry_audit["normalized_geometry_type"],
            "geometry_repair_status": (
                "REPAIRED_WITH_MAKE_VALID"
                if geometry_audit["repair_applied"]
                else "SOURCE_GEOMETRY_VALID"
            ),
        }
        features.append({
            "type": "Feature",
            "properties": properties_out,
            "geometry": mapping(geometry),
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
        "geometry_repair_summary": {
            "features_total": len(geometry_audits),
            "features_repaired": sum(bool(item["repair_applied"]) for item in geometry_audits),
            "source_invalid_features": sum(not bool(item["source_geometry_valid"]) for item in geometry_audits),
            "discarded_non_polygon_components": sum(
                int(item["discarded_non_polygon_components"]) for item in geometry_audits
            ),
            "repaired_features": [
                item for item in geometry_audits if item["repair_applied"]
            ],
        },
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
