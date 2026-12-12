"""Acquire the public SNIRH Mantaro hydrometric-station layer as a candidate inventory.

This is a station catalogue, not a hydrological time series and not a station-to-
hydropower-plant association. The source layer does not expose a clear reuse licence;
the manifest preserves that limitation explicitly.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

SERVICE_ROOT = (
    "https://geosnirh.ana.gob.pe/server/rest/services/"
    "OA_Mantaro/SW_Estaciones_Aforo/FeatureServer/"
)
METADATA_URL = urljoin(SERVICE_ROOT, "0?f=pjson")
QUERY_URL = urljoin(SERVICE_ROOT, "0/query")
PORTAL_URL = "https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx"


class AcquisitionError(RuntimeError):
    """SNIRH layer query or integrity validation failed."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def acquire(raw_dir: Path, manifest_dir: Path) -> dict[str, Any]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "SINELEC-P02/phase3-ANA-SNIRH"
    metadata_response = session.get(METADATA_URL, timeout=60)
    metadata_response.raise_for_status()
    metadata = metadata_response.json()
    if metadata.get("error"):
        raise AcquisitionError(f"SNIRH FeatureServer metadata error: {metadata['error']}")
    if metadata.get("geometryType") != "esriGeometryPoint":
        raise AcquisitionError(f"Expected a point station layer; received {metadata.get('geometryType')!r}")
    layer_name = str(metadata.get("name") or "")
    description = str(metadata.get("description") or "")
    copyright_text = str(metadata.get("copyrightText") or "")
    if not layer_name or "aforo" not in layer_name.casefold():
        raise AcquisitionError(f"Unexpected SNIRH layer identity: {layer_name!r}")

    params = {
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "true",
        "outSR": "4326",
        "f": "geojson",
    }
    data_response = session.get(QUERY_URL, params=params, timeout=120)
    data_response.raise_for_status()
    raw_bytes = data_response.content
    try:
        geojson = data_response.json()
    except ValueError as exc:
        raise AcquisitionError("SNIRH query did not return JSON/GeoJSON.") from exc
    if geojson.get("error"):
        raise AcquisitionError(f"SNIRH station query error: {geojson['error']}")
    features = geojson.get("features")
    if not isinstance(features, list) or not features:
        raise AcquisitionError("SNIRH station query returned no features.")
    if len(features) > 500:
        raise AcquisitionError(f"Unexpected number of station features: {len(features)}; refusing broad download.")

    properties = [feature.get("properties") or {} for feature in features]
    fields = [field.get("name") for field in metadata.get("fields", []) if field.get("name")]
    object_id_fields = [
        field for field in metadata.get("fields", [])
        if str(field.get("type", "")).casefold() == "esrifieldtypeoid"
    ]
    object_id_name = object_id_fields[0]["name"] if object_id_fields else None
    object_ids = [
        row.get(object_id_name) for row in properties
    ] if object_id_name else []
    duplicate_object_ids = (
        len(object_ids) - len({value for value in object_ids if value is not None})
        if object_id_name else None
    )
    null_geometry_count = sum(feature.get("geometry") is None for feature in features)
    station_names = [
        row.get("NOM_EHA") or row.get("NOMBRE") or row.get("NOMBRE_EST")
        for row in properties
    ]
    missing_station_name_count = sum(not value for value in station_names)
    destination = raw_dir / "snirh_ana_mantaro_hydrometric_station_candidates.geojson"
    if destination.exists():
        raise AcquisitionError(f"Refusing to overwrite existing Bronze original: {destination}")
    destination.write_bytes(raw_bytes)
    sha = sha256_bytes(raw_bytes)
    manifest = {
        "source_id": "ana_snirh_mantaro_hydrometric_station_candidates",
        "provider": "Autoridad Nacional del Agua (ANA) / Sistema Nacional de Información de Recursos Hídricos",
        "source_portal_url": PORTAL_URL,
        "source_service_url": SERVICE_ROOT,
        "source_layer_metadata_url": METADATA_URL,
        "source_query_url": data_response.url,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "geographic_scope": "Mantaro hydrographic basin service layer",
        "layer_name": layer_name,
        "layer_description": description,
        "copyright_text": copyright_text,
        "source_fields": fields,
        "geometry_type": geojson.get("geometry_type") or metadata.get("geometryType"),
        "crs": "EPSG:4326 (requested output spatial reference)",
        "feature_count": len(features),
        "station_name_candidates": [str(value) for value in station_names if value],
        "period": None,
        "period_status": "NOT_PROVIDED_BY_STATION_CATALOGUE",
        "series_obtained": False,
        "variables_obtained": [],
        "units_obtained": [],
        "frequency_obtained": None,
        "station_to_plant_links": "CANDIDATES_ONLY_NO_PLANT_ASSOCIATION_VALIDATED",
        "license": {
            "status": "NOT_EXPLICITLY_SPECIFIED_IN_FEATURE_LAYER_METADATA",
            "name": None,
            "url": None,
            "cost_evidence": "ANA FAQ states published SNIRH information has no download fee",
            "reuse_status": "HOLD_PENDING_EXPLICIT_REUSE_TERMS",
        },
        "raw": {
            "filename": destination.name,
            "relative_path": destination.as_posix(),
            "bytes": len(raw_bytes),
            "sha256": sha,
        },
        "quality": {
            "feature_count": len(features),
            "null_geometry_count": null_geometry_count,
            "missing_station_name_count": missing_station_name_count,
            "object_id_field": object_id_name,
            "duplicate_object_id_count": duplicate_object_ids,
            "historical_series_coverage_scanned": False,
        },
        "causal_availability": {
            "event_time": None,
            "available_at": None,
            "causal_backtest_status": "HOLD_NO_HISTORICAL_OBSERVATION_SERIES",
        },
    }
    manifest_path = manifest_dir / "snirh_ana_mantaro_station_candidates.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/ana"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/ana"))
    args = parser.parse_args()
    try:
        result = acquire(args.raw_dir, args.manifest_dir)
    except Exception as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        (args.manifest_dir / "acquisition_status.json").write_text(
            json.dumps({
                "status": "BLOCKED_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_written": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"ANA SNIRH acquisition failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "ACQUIRED_STATION_CATALOGUE_ONLY",
        "feature_count": result["feature_count"],
        "bytes": result["raw"]["bytes"],
        "sha256": result["raw"]["sha256"],
        "period": result["period"],
        "series_obtained": False,
        "license_status": result["license"]["status"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
