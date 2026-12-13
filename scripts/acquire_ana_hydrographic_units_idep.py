"""Acquire ANA Pfafstetter polygons from the public IDEP/GeoIDEP ArcGIS FeatureServer.

This is the fallback for the ANA geosnirh ZIP endpoint, which may time out.
The layers are published by ANA in the national IDEP geoportal. This adapter
preserves native GeoJSON pages and source metadata, validates polygon
geometries and Pfafstetter attributes, and leaves all COES crosswalks in HOLD.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
SERVICE_ROOT = (
    "https://www.idep.gob.pe/geoportal/rest/services/"
    "INSTITUCIONALES/ANA_WMS/FeatureServer"
)
CATALOGUE_URL = (
    "https://catalogo.geoidep.gob.pe/metadatos/srv/api/records/"
    "7479fd98-28a4-4a33-8ee8-01b55dfc1108"
)
LAYERS = {
    7: {
        "name": "Unidades Hidrográficas — jerarquía Pfafstetter",
        "url": f"{SERVICE_ROOT}/7",
    },
    8: {
        "name": "Unidades Hidrográficas — cuencas",
        "url": f"{SERVICE_ROOT}/8",
    },
}
PAGE_SIZE = 25
REQUIRED_FIELDS = {
    "CODIGO", "NOMBRE",
    "NIVEL1", "NIVEL2", "NIVEL3", "NIVEL4",
    "NIVEL5", "NIVEL6", "NIVEL7",
}
CSV_FIELDS = [
    "source_dataset_id", "source_layer_id", "source_layer_name",
    "source_object_id", "source_feature_id",
    "source_hydrographic_unit_code", "source_hydrographic_unit_name",
    "level_1", "level_2", "level_3", "level_4", "level_5", "level_6", "level_7",
    "area_km2", "order", "aoi_id", "crosswalk_status",
]


class AcquisitionError(RuntimeError):
    """ANA/IDEP feature-service acquisition or validation failed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_manifest_path(value: Any, root: Path = ROOT) -> Path:
    """Resolve a recorded path after an Actions artifact moves between runners."""
    raw_value = str(value or "").strip()
    if not raw_value:
        return Path("__missing_manifest_path__")
    direct = Path(raw_value).expanduser()
    if direct.is_file():
        return direct
    normalized = raw_value.replace(chr(92), "/")
    parts = [part for part in normalized.split("/") if part not in {"", "."}]
    indexes = [index for index, part in enumerate(parts) if part.casefold() == "data"]
    if indexes:
        relocated = root / Path(*parts[indexes[-1]:])
        if relocated.is_file():
            return relocated
    if not direct.is_absolute():
        relocated = root / direct
        if relocated.is_file():
            return relocated
    return direct


def _archive_current_ana_release(
    *,
    manifest_path: Path,
    geojson_path: Path,
    csv_path: Path,
    output_dir: Path,
    manifest_dir: Path,
) -> str:
    """Move current normalized release/manifest into history without deleting RAW runs."""
    archive_id = "refresh_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    output_history = output_dir / "history" / archive_id
    manifest_history = manifest_dir / "history"
    existing_outputs = [path for path in (geojson_path, csv_path) if path.is_file()]
    if existing_outputs:
        output_history.mkdir(parents=True, exist_ok=False)
        for old_path in existing_outputs:
            os.replace(old_path, output_history / old_path.name)
    if manifest_path.is_file():
        manifest_history.mkdir(parents=True, exist_ok=True)
        os.replace(
            manifest_path,
            manifest_history / f"ana_hydrographic_units_manifest_{archive_id}.json",
        )
    return archive_id


def _safe_json(response: requests.Response, label: str) -> dict[str, Any]:
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise AcquisitionError(f"{label} did not return valid JSON.") from exc
    if not isinstance(payload, dict):
        raise AcquisitionError(f"{label} did not return a JSON object.")
    if "error" in payload:
        raise AcquisitionError(f"{label} service error: {payload['error']!r}")
    return payload


def _field_map(properties: dict[str, Any]) -> dict[str, str]:
    mapping = {str(name).casefold(): str(name) for name in properties}
    absent = sorted(field for field in REQUIRED_FIELDS if field.casefold() not in mapping)
    if absent:
        raise AcquisitionError(
            "ANA/IDEP feature properties are missing Pfafstetter fields: " + ", ".join(absent)
        )
    return mapping


def _validate_ring(ring: Any, *, feature_id: str, ring_number: int) -> None:
    if not isinstance(ring, list) or len(ring) < 4:
        raise AcquisitionError(
            f"ANA feature {feature_id} polygon ring {ring_number} has fewer than four vertices."
        )
    converted = []
    for vertex in ring:
        if not isinstance(vertex, (list, tuple)) or len(vertex) < 2:
            raise AcquisitionError(
                f"ANA feature {feature_id} polygon ring {ring_number} has invalid coordinate."
            )
        try:
            lon, lat = float(vertex[0]), float(vertex[1])
        except (TypeError, ValueError) as exc:
            raise AcquisitionError(
                f"ANA feature {feature_id} has non-numeric polygon coordinates."
            ) from exc
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise AcquisitionError(
                f"ANA feature {feature_id} coordinate is outside EPSG:4326: {lon}, {lat}."
            )
        converted.append((lon, lat))
    if converted[0] != converted[-1]:
        raise AcquisitionError(
            f"ANA feature {feature_id} polygon ring {ring_number} is not closed."
        )


def normalize_feature(
    feature: dict[str, Any],
    *,
    layer_id: int,
    layer_name: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if feature.get("type") != "Feature":
        raise AcquisitionError(f"ANA layer {layer_id} contains a non-Feature record.")
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise AcquisitionError(f"ANA layer {layer_id} contains a feature without properties.")
    field_map = _field_map(properties)
    object_id = (
        properties.get(field_map.get("objectid_1", ""))
        or properties.get(field_map.get("objectid", ""))
        or feature.get("id")
    )
    if object_id in (None, ""):
        raise AcquisitionError(f"ANA layer {layer_id} feature has no stable OBJECTID.")
    code = str(properties.get(field_map["codigo"]) or "").strip()
    name = str(properties.get(field_map["nombre"]) or "").strip()
    if not code or not name:
        raise AcquisitionError(
            f"ANA layer {layer_id} feature {object_id} lacks CODIGO or NOMBRE."
        )
    geometry = feature.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") not in {
        "Polygon", "MultiPolygon"
    }:
        raise AcquisitionError(
            f"ANA layer {layer_id} feature {object_id} is not Polygon/MultiPolygon."
        )
    coordinates = geometry.get("coordinates")
    if geometry["type"] == "Polygon":
        polygons = [coordinates]
    else:
        polygons = coordinates
    if not isinstance(polygons, list) or not polygons:
        raise AcquisitionError(f"ANA feature {object_id} has empty polygon coordinates.")
    ring_counter = 0
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise AcquisitionError(f"ANA feature {object_id} has an empty polygon part.")
        for ring in polygon:
            _validate_ring(ring, feature_id=str(object_id), ring_number=ring_counter)
            ring_counter += 1

    levels = {
        f"level_{level}": str(properties.get(field_map[f"nivel{level}"]) or "")
        for level in range(1, 8)
    }
    source_id = f"idep_ana_{layer_id}_{object_id}"
    aoi_id = f"ana_pfafstetter_l{layer_id}_{code}_{object_id}"
    normalized_properties = {
        **properties,
        "source_dataset_id": "ana_pfafstetter_hydrographic_units_2008",
        "source_layer_id": layer_id,
        "source_layer_name": layer_name,
        "source_object_id": str(object_id),
        "source_feature_id": source_id,
        "source_hydrographic_unit_code": code,
        "source_hydrographic_unit_name": name,
        **levels,
        "aoi_id": aoi_id,
        "crosswalk_status": "CANDIDATE_NOT_LINKED_TO_COES",
        "canonical_basin_id": "",
        "basin_id": code,
        "entity_id": "",
        "crosswalk_id": "",
        "crosswalk_version": "",
        "crosswalk_evidence_ref": "",
        "entity_mapping_method": "",
        "geometry_status": "ANA_IDEP_PFAFSTETTER_POLYGON_CANDIDATE",
    }
    normalized = {
        "type": "Feature",
        "id": source_id,
        "properties": normalized_properties,
        "geometry": geometry,
    }
    row = {
        "source_dataset_id": "ana_pfafstetter_hydrographic_units_2008",
        "source_layer_id": layer_id,
        "source_layer_name": layer_name,
        "source_object_id": str(object_id),
        "source_feature_id": source_id,
        "source_hydrographic_unit_code": code,
        "source_hydrographic_unit_name": name,
        **levels,
        "area_km2": properties.get(field_map.get("area_km2", "")),
        "order": properties.get(field_map.get("orden", "")),
        "aoi_id": aoi_id,
        "crosswalk_status": "CANDIDATE_NOT_LINKED_TO_COES",
    }
    return normalized, row


def _get_json(
    session: requests.Session,
    url: str,
    params: dict[str, Any],
    timeout: int,
    label: str,
) -> tuple[dict[str, Any], bytes, str]:
    try:
        response = session.get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise AcquisitionError(f"{label} request failed: {exc}") from exc
    payload = _safe_json(response, label)
    return payload, response.content, str(response.url)


def _validate_layer_metadata(payload: dict[str, Any], layer_id: int) -> dict[str, Any]:
    if payload.get("geometryType") != "esriGeometryPolygon":
        raise AcquisitionError(
            f"ANA IDEP layer {layer_id} geometryType is not esriGeometryPolygon."
        )
    fields = {
        str(item.get("name", "")).casefold()
        for item in payload.get("fields", [])
        if isinstance(item, dict)
    }
    missing = sorted(field for field in REQUIRED_FIELDS if field.casefold() not in fields)
    if missing:
        raise AcquisitionError(f"ANA IDEP layer {layer_id} schema missing fields: {missing}")
    sr = payload.get("extent", {}).get("spatialReference", {})
    wkid = sr.get("latestWkid", sr.get("wkid"))
    if wkid not in {3857, 102100, 4326}:
        raise AcquisitionError(
            f"ANA IDEP layer {layer_id} advertises unsupported source SRID {wkid!r}."
        )
    if int(payload.get("maxRecordCount", 0)) < 1:
        raise AcquisitionError(f"ANA IDEP layer {layer_id} has no usable maxRecordCount.")
    return {
        "name": payload.get("name"),
        "geometry_type": payload.get("geometryType"),
        "source_spatial_reference": sr,
        "max_record_count": int(payload["maxRecordCount"]),
        "fields": sorted(fields),
        "display_field": payload.get("displayField"),
    }


def _download_layer(
    session: requests.Session,
    *,
    layer_id: int,
    layer: dict[str, str],
    raw_dir: Path,
    page_size: int,
    timeout: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    base_url = layer["url"]
    metadata, metadata_bytes, metadata_url = _get_json(
        session, base_url, {"f": "pjson"}, timeout, f"ANA layer {layer_id} metadata"
    )
    metadata_report = _validate_layer_metadata(metadata, layer_id)
    metadata_path = raw_dir / f"layer_{layer_id}_metadata.json"
    metadata_path.write_bytes(metadata_bytes)
    raw_records = [{
        "name": metadata_path.name,
        "path": str(metadata_path.resolve()),
        "bytes": metadata_path.stat().st_size,
        "sha256": sha256_file(metadata_path),
        "request_url": metadata_url,
        "role": "ARCGIS_LAYER_METADATA",
    }]
    count_payload, count_bytes, count_url = _get_json(
        session,
        f"{base_url}/query",
        {
            "where": "1=1",
            "returnCountOnly": "true",
            "f": "pjson",
        },
        timeout,
        f"ANA layer {layer_id} feature count",
    )
    expected_count = int(count_payload.get("count", -1))
    if expected_count <= 0:
        raise AcquisitionError(
            f"ANA layer {layer_id} returned an invalid feature count: {expected_count}."
        )

    features: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    page_records: list[dict[str, Any]] = []
    offset = 0
    while offset < expected_count:
        params = {
            "where": "1=1",
            "outFields": (
                "OBJECTID_1,OBJECTID,CODIGO,NOMBRE,NIVEL1,NIVEL2,NIVEL3,NIVEL4,"
                "NIVEL5,NIVEL6,NIVEL7,NOMB_UH_N1,NOMB_UH_N2,NOMB_UH_N3,"
                "NOMB_UH_N4,NOMB_UH_N5,NOMB_UH_N6,NOMB_UH_N7,ORDEN,AREA_KM2"
            ),
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
            "orderByFields": "OBJECTID_1 ASC",
            "resultOffset": offset,
            "resultRecordCount": min(page_size, expected_count - offset),
        }
        payload, raw_bytes, request_url = _get_json(
            session,
            f"{base_url}/query",
            params,
            timeout,
            f"ANA layer {layer_id} GeoJSON page at offset {offset}",
        )
        if payload.get("type") != "FeatureCollection":
            raise AcquisitionError(
                f"ANA layer {layer_id} offset {offset} did not return FeatureCollection."
            )
        page_features = payload.get("features")
        if not isinstance(page_features, list) or not page_features:
            raise AcquisitionError(
                f"ANA layer {layer_id} returned an empty page at offset {offset} "
                f"before the expected {expected_count} features were acquired."
            )
        page_path = raw_dir / f"layer_{layer_id}_page_{offset // page_size + 1:04d}.geojson"
        page_path.write_bytes(raw_bytes)
        page_records.append({
            "name": page_path.name,
            "path": str(page_path.resolve()),
            "bytes": page_path.stat().st_size,
            "sha256": sha256_file(page_path),
            "request_url": request_url,
            "offset": offset,
            "requested_count": params["resultRecordCount"],
            "returned_count": len(page_features),
            "role": "SOURCE_NATIVE_GEOJSON_PAGE",
        })
        for feature in page_features:
            normalized, row = normalize_feature(
                feature,
                layer_id=layer_id,
                layer_name=layer["name"],
            )
            source_id = normalized["properties"]["source_feature_id"]
            if source_id in seen_ids:
                raise AcquisitionError(
                    f"ANA layer {layer_id} repeats source feature ID {source_id!r}."
                )
            seen_ids.add(source_id)
            features.append(normalized)
            rows.append(row)
        offset += len(page_features)
        if len(page_features) > int(params["resultRecordCount"]):
            raise AcquisitionError(
                f"ANA layer {layer_id} returned more records than requested."
            )
    if len(features) != expected_count:
        raise AcquisitionError(
            f"ANA layer {layer_id} incomplete: acquired {len(features)} of {expected_count} features."
        )
    return features, rows, raw_records + page_records, {
        **metadata_report,
        "expected_feature_count": expected_count,
        "acquired_feature_count": len(features),
        "page_count": len(page_records),
        "count_query_url": count_url,
        "count_query_sha256": hashlib.sha256(count_bytes).hexdigest(),
    }


def acquire(
    *,
    raw_dir: Path,
    output_dir: Path,
    manifest_dir: Path,
    page_size: int = PAGE_SIZE,
    timeout: int = 90,
    session: requests.Session | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    if page_size < 1 or page_size > 1000:
        raise ValueError("page_size must be between 1 and 1000.")
    raw_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "ana_hydrographic_units_manifest.json"
    geojson_path = output_dir / "ana_hydrographic_units_idep_candidate_aois.geojson"
    csv_path = output_dir / "ana_hydrographic_units_idep_candidate_catalog.csv"

    if manifest_path.is_file() and not refresh:
        try:
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
            raw_records = cached.get("raw_files") or []
            output_records = cached.get("outputs") or {}
            valid_raw = bool(raw_records) and all(
                (path := resolve_manifest_path(record.get("path"))).is_file()
                and path.stat().st_size == int(record["bytes"])
                and sha256_file(path) == record["sha256"]
                for record in raw_records
            )
            valid_outputs = bool(output_records) and all(
                (path := resolve_manifest_path(record.get("path"))).is_file()
                and path.stat().st_size == int(record["bytes"])
                and sha256_file(path) == record["sha256"]
                for record in output_records.values()
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            valid_raw, valid_outputs = False, False
            cached = {}
        if valid_raw and valid_outputs:
            cached["execution_status"] = "REUSED_VALID_CACHE"
            return cached
        raise AcquisitionError(
            "Existing ANA IDEP data do not match the prior manifest; preserve and inspect. "
            "Use --refresh to archive the old manifest/outputs and acquire a new release."
        )
    if (manifest_path.exists() or geojson_path.exists() or csv_path.exists()) and refresh:
        _archive_current_ana_release(
            manifest_path=manifest_path,
            geojson_path=geojson_path,
            csv_path=csv_path,
            output_dir=output_dir,
            manifest_dir=manifest_dir,
        )
    elif geojson_path.exists() or csv_path.exists():
        raise AcquisitionError(
            "ANA IDEP normalized outputs exist without a valid manifest; preserve and inspect."
        )
    # Incomplete source pages from a prior failed attempt are kept in their
    # own timestamped run directory. They are not accepted as Bronze and do
    # not block a clean retry, which receives a new run_id and new directory.

    owns_session = session is None
    active_session = session or requests.Session()
    active_session.headers.update({
        "User-Agent": "SINELEC-P02/ANA-IDEP-Pfafstetter-acquisition",
        "Accept": "application/geo+json, application/json",
    })
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_raw_dir = raw_dir / run_id
    run_raw_dir.mkdir(parents=True, exist_ok=False)
    all_features: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    raw_records: list[dict[str, Any]] = []
    layer_reports: dict[str, Any] = {}
    try:
        for layer_id, layer in LAYERS.items():
            features, rows, records, report = _download_layer(
                active_session,
                layer_id=layer_id,
                layer=layer,
                raw_dir=run_raw_dir,
                page_size=page_size,
                timeout=timeout,
            )
            all_features.extend(features)
            all_rows.extend(rows)
            raw_records.extend(records)
            layer_reports[str(layer_id)] = report
        feature_collection = {
            "type": "FeatureCollection",
            "name": "ANA_IDEP_PFAFSTETTER_HYDROGRAPHIC_UNITS_CANDIDATE_AOIS",
            "source_crs": "EPSG:4326 (requested from ArcGIS REST FeatureServer)",
            "features": all_features,
        }
        geojson_tmp = geojson_path.with_suffix(".geojson.tmp")
        geojson_tmp.write_text(
            json.dumps(feature_collection, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        geojson_tmp.replace(geojson_path)
        csv_tmp = csv_path.with_suffix(".csv.tmp")
        with csv_tmp.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="raise")
            writer.writeheader()
            writer.writerows(all_rows)
        csv_tmp.replace(csv_path)
    finally:
        if owns_session:
            active_session.close()

    manifest = {
        "dataset_id": "ana_pfafstetter_hydrographic_units_2008",
        "source_id": "ana_snirh",
        "provider": "Autoridad Nacional del Agua (ANA), republished through IDEP/GeoIDEP",
        "source_service": SERVICE_ROOT,
        "catalogue_metadata_url": CATALOGUE_URL,
        "catalogue_metadata_claims": {
            "publisher": "Autoridad Nacional del Agua",
            "method": "Pfafstetter",
            "approved_by": "R.M. N°033-2008-AG",
            "cartographic_scale": "1:100000",
            "publication_date": "2025-10-14",
            "use_limitation": "Sin restricciones de uso",
        },
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "authentication": "PUBLIC_ARCGIS_FEATURESERVER",
        "service_layer_reports": layer_reports,
        "feature_count": len(all_features),
        "unique_hydrographic_unit_codes": len({
            row["source_hydrographic_unit_code"] for row in all_rows
        }),
        "layer_feature_counts": {
            layer_id: report["acquired_feature_count"]
            for layer_id, report in layer_reports.items()
        },
        "raw_files": raw_records,
        "outputs": {
            "geojson": {
                "path": str(geojson_path.resolve()),
                "bytes": geojson_path.stat().st_size,
                "sha256": sha256_file(geojson_path),
                "row_count": len(all_features),
            },
            "catalog_csv": {
                "path": str(csv_path.resolve()),
                "bytes": csv_path.stat().st_size,
                "sha256": sha256_file(csv_path),
                "row_count": len(all_rows),
            },
        },
        "source_reference_crs": "EPSG:102100 / EPSG:3857 as advertised; source GeoJSON requested in EPSG:4326",
        "scientific_use_status": "CANDIDATE_AOI_GEOMETRY_ONLY",
        "crosswalk_status": "NOT_LINKED_TO_COES_CENTRALS_OR_UNITS",
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "These are ANA Pfafstetter basin polygons. They do not identify which hydropower plant drains to which unit.",
            "Two service layers are preserved independently in each feature's source_layer_id; overlapping or nested polygons are not dissolved or combined.",
            "Canonical basin IDs, COES unit identities and crosswalk status remain unpromoted.",
            "Metadata catalogue use limitation is recorded as 'Sin restricciones de uso'; the service itself does not expose a standardized license identifier.",
        ],
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {**manifest, "execution_status": "BUILT"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/ana/hydrographic_units_idep"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/ana/hydrographic_units"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/ana"))
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument(
        "--refresh", action="store_true",
        help="Acquire the current ANA IDEP release and archive prior normalized outputs/manifest.",
    )
    args = parser.parse_args(argv)
    try:
        result = acquire(
            raw_dir=args.raw_dir,
            output_dir=args.output_dir,
            manifest_dir=args.manifest_dir,
            page_size=args.page_size,
            timeout=args.timeout,
            refresh=args.refresh,
        )
    except (AcquisitionError, OSError, requests.RequestException, ValueError) as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        (args.manifest_dir / "ana_hydrographic_units_acquisition_status.json").write_text(
            json.dumps({
                "status": "HOLD_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_modified": False,
                "gold_authorized": False,
                "training_authorized": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps({"status": "HOLD_OR_FAILED", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps({
        "status": result["execution_status"],
        "feature_count": result["feature_count"],
        "unique_hydrographic_unit_codes": result["unique_hydrographic_unit_codes"],
        "layer_feature_counts": result["layer_feature_counts"],
        "manifest": str(args.manifest_dir / "ana_hydrographic_units_manifest.json"),
        "crosswalk_status": result["crosswalk_status"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
