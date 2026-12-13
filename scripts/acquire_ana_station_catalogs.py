"""Acquire ANA/IDEP candidate station catalogues via public ArcGIS REST layers.

This is inventory acquisition only: it does not download historical observations,
certify national completeness, or validate station-to-plant hydrological links.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

LOG = logging.getLogger("p02.ana_station_catalog")

NATIONAL_LAYER_URL = (
    "https://www.idep.gob.pe/geoportal/rest/services/"
    "INSTITUCIONALES/ANA_WMS/FeatureServer/4"
)
MANTARO_LAYER_URL = (
    "https://geosnirh.ana.gob.pe/server/rest/services/"
    "OA_Mantaro/SW_Estaciones_Aforo/FeatureServer/0"
)


class AcquisitionError(RuntimeError):
    """A source layer could not be downloaded and validated safely."""


@dataclass(frozen=True)
class LayerSource:
    source_id: str
    layer_url: str
    institution: str
    description: str
    scope: str
    rights_status: str


SOURCES = {
    "national": LayerSource(
        source_id="ana_idep_hydrometeorological_candidates",
        layer_url=NATIONAL_LAYER_URL,
        institution="ANA / IDEP Geoportal",
        description=(
            "ANA_WMS feature layer Hidrometeorológica; TIP_EST includes HIDROMETRICA "
            "and CLIMATICA classes according to the published renderer."
        ),
        scope=(
            "National-scale candidate layer based on service extent; completeness against "
            "the current ANA station register is not independently certified."
        ),
        rights_status="HOLD_REUSE_TERMS_NOT_EXPLICITLY_VERIFIED",
    ),
    "mantaro": LayerSource(
        source_id="ana_snirh_mantaro_hydrometric_candidates",
        layer_url=MANTARO_LAYER_URL,
        institution="ANA / SNIRH (Observatorio de la Cuenca Mantaro)",
        description="SNIRH layer Estaciones de Aforo; service description reports 37 Mantaro stations.",
        scope="Mantaro hydrographic basin only; detailed basin-specific candidate layer.",
        rights_status="HOLD_REUSE_TERMS_NOT_EXPLICITLY_VERIFIED",
    ),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "SINELEC-P02-ANA-station-catalog/1.0",
        "Accept": "application/json, application/geo+json;q=0.9, */*;q=0.8",
    })
    retry = Retry(
        total=4,
        connect=4,
        read=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_json(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int = 120,
) -> tuple[dict[str, Any], bytes, str]:
    try:
        response = session.get(url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise AcquisitionError(f"GET failed for {url}: {exc}") from exc
    raw = response.content
    try:
        payload = response.json()
    except ValueError as exc:
        raise AcquisitionError(f"Non-JSON response from {response.url or url}.") from exc
    if not isinstance(payload, dict):
        raise AcquisitionError(f"Expected a JSON object from {response.url or url}.")
    if payload.get("error"):
        raise AcquisitionError(
            f"ArcGIS error from {response.url or url}: "
            f"{json.dumps(payload['error'], ensure_ascii=False)}"
        )
    return payload, raw, str(response.url or url)


def object_id_field(metadata: dict[str, Any]) -> str:
    explicit = metadata.get("objectIdField") or metadata.get("objectIdFieldName")
    if explicit:
        return str(explicit)
    for field in metadata.get("fields", []):
        if str(field.get("type", "")).casefold() == "esrifieldtypeoid":
            return str(field.get("name"))
    raise AcquisitionError("Layer metadata does not expose an ObjectID field.")


def validate_layer_metadata(metadata: dict[str, Any], source: LayerSource) -> tuple[str, int]:
    if metadata.get("geometryType") != "esriGeometryPoint":
        raise AcquisitionError(
            f"{source.source_id}: expected point geometry, "
            f"received {metadata.get('geometryType')!r}."
        )
    fields = metadata.get("fields")
    if not isinstance(fields, list) or not fields:
        raise AcquisitionError(f"{source.source_id}: layer metadata has no fields.")
    oid_field = object_id_field(metadata)
    max_records = int(metadata.get("maxRecordCount") or 1000)
    return oid_field, max(1, max_records)


def classify_station(source_id: str, properties: dict[str, Any]) -> str:
    """Classify candidates using both ANA station type and declared subtype.

    TIP_EST=CLIMATICA alone is not enough to classify a station as a rain gauge.
    TIP_SUBEST=PLUVIOMETRICA or PLUVIOGRAFICA is explicit candidate evidence.
    """
    if source_id == "ana_snirh_mantaro_hydrometric_candidates":
        return "HYDROMETRIC_CANDIDATE"
    station_type = str(properties.get("TIP_EST") or "").strip().upper()
    subtype = str(properties.get("TIP_SUBEST") or "").strip().upper()

    if station_type == "HIDROMETRICA":
        return "HYDROMETRIC_CANDIDATE"
    if subtype in {"LIMNIMETRICA", "LIMNIGRAFICA"}:
        return "HYDROMETRIC_CANDIDATE"
    if subtype in {"PLUVIOMETRICA", "PLUVIOGRAFICA"}:
        return "PLUVIOMETRIC_CANDIDATE"
    if station_type == "CLIMATICA":
        return "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC"
    return "UNCLASSIFIED_STATION_CANDIDATE"


def query_layer(
    session: requests.Session,
    source: LayerSource,
    raw_run_dir: Path,
    *,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Download all layer ObjectIDs in batches, preserving each raw page response."""
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch_size must be between 1 and 1000.")

    metadata, metadata_raw, metadata_url = get_json(
        session, source.layer_url, {"f": "pjson"}
    )
    oid_field, service_max = validate_layer_metadata(metadata, source)
    query_url = source.layer_url.rstrip("/") + "/query"
    ids_payload, ids_raw, ids_url = get_json(
        session,
        query_url,
        {
            "where": "1=1",
            "returnIdsOnly": "true",
            "returnGeometry": "false",
            "f": "json",
        },
    )
    object_ids = ids_payload.get("objectIds")
    if not isinstance(object_ids, list):
        raise AcquisitionError(f"{source.source_id}: ArcGIS did not return an objectIds list.")
    if not object_ids:
        raise AcquisitionError(f"{source.source_id}: station layer returned zero ObjectIDs.")
    if len(object_ids) != len(set(object_ids)):
        raise AcquisitionError(f"{source.source_id}: duplicate ObjectIDs in ID response.")

    page_size = min(batch_size, service_max)
    page_dir = raw_run_dir / source.source_id
    page_dir.mkdir(parents=True, exist_ok=False)
    metadata_path = page_dir / "layer_metadata.json"
    ids_path = page_dir / "object_ids_response.json"
    metadata_path.write_bytes(metadata_raw)
    ids_path.write_bytes(ids_raw)

    features: list[dict[str, Any]] = []
    page_records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    null_geometry_count = 0

    for page_number, start in enumerate(range(0, len(object_ids), page_size), start=1):
        batch_ids = object_ids[start:start + page_size]
        page, raw_page, page_url = get_json(
            session,
            query_url,
            {
                "objectIds": ",".join(str(value) for value in batch_ids),
                "outFields": "*",
                "returnGeometry": "true",
                "outSR": "4326",
                "f": "geojson",
            },
        )
        page_features = page.get("features")
        if page.get("type") != "FeatureCollection" or not isinstance(page_features, list):
            raise AcquisitionError(
                f"{source.source_id}: page {page_number} was not a GeoJSON FeatureCollection."
            )
        if len(page_features) != len(batch_ids):
            raise AcquisitionError(
                f"{source.source_id}: page {page_number} returned {len(page_features)} features; "
                f"requested {len(batch_ids)} ObjectIDs."
            )

        page_path = page_dir / f"page_{page_number:04d}.geojson"
        page_path.write_bytes(raw_page)
        page_records.append({
            "filename": page_path.name,
            "relative_path": page_path.as_posix(),
            "bytes": len(raw_page),
            "sha256": sha256_bytes(raw_page),
            "requested_object_ids": len(batch_ids),
            "returned_features": len(page_features),
            "request_url": page_url,
        })

        page_seen_ids: set[str] = set()
        requested_ids = {str(value) for value in batch_ids}
        for feature in page_features:
            if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
                raise AcquisitionError(f"{source.source_id}: malformed feature in page {page_number}.")
            properties = feature["properties"]
            feature_id = properties.get(oid_field)
            if feature_id is None:
                feature_id = feature.get("id")
            if feature_id is None:
                raise AcquisitionError(
                    f"{source.source_id}: page {page_number} contains a feature without its ObjectID."
                )
            normalized_id = str(feature_id)
            if normalized_id in seen_ids or normalized_id in page_seen_ids:
                raise AcquisitionError(f"{source.source_id}: repeated ObjectID {feature_id!r}.")
            page_seen_ids.add(normalized_id)

            geometry = feature.get("geometry")
            if geometry is None:
                null_geometry_count += 1
            elif geometry.get("type") != "Point":
                raise AcquisitionError(
                    f"{source.source_id}: non-point geometry {geometry.get('type')!r}."
                )
            if geometry is not None:
                coordinates = geometry.get("coordinates") or []
                if len(coordinates) < 2:
                    raise AcquisitionError(
                        f"{source.source_id}: malformed point coordinates for ObjectID {feature_id!r}."
                    )
                longitude, latitude = coordinates[:2]
                if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
                    raise AcquisitionError(
                        f"{source.source_id}: coordinates are not plausible EPSG:4326 for "
                        f"ObjectID {feature_id!r}: {coordinates[:2]!r}."
                    )
            features.append(feature)

        if page_seen_ids != requested_ids:
            raise AcquisitionError(
                f"{source.source_id}: page {page_number} ObjectIDs differ from request; "
                f"missing={sorted(requested_ids - page_seen_ids)[:10]}, "
                f"unexpected={sorted(page_seen_ids - requested_ids)[:10]}."
            )
        seen_ids.update(page_seen_ids)

    if len(features) != len(object_ids):
        raise AcquisitionError(
            f"{source.source_id}: final feature count {len(features)} differs from IDs {len(object_ids)}."
        )
    return {
        "source": source,
        "metadata": metadata,
        "metadata_sha256": sha256_bytes(metadata_raw),
        "metadata_url": metadata_url,
        "query_ids_sha256": sha256_bytes(ids_raw),
        "query_ids_url": ids_url,
        "object_id_field": oid_field,
        "object_id_count": len(object_ids),
        "feature_count": len(features),
        "null_geometry_count": null_geometry_count,
        "metadata_file": {
            "relative_path": metadata_path.as_posix(),
            "bytes": metadata_path.stat().st_size,
            "sha256": sha256_file(metadata_path),
        },
        "object_ids_file": {
            "relative_path": ids_path.as_posix(),
            "bytes": ids_path.stat().st_size,
            "sha256": sha256_file(ids_path),
        },
        "page_records": page_records,
        "features": features,
        "max_record_count": service_max,
    }


def normalized_catalog_rows(layer_result: dict[str, Any]) -> list[dict[str, Any]]:
    source: LayerSource = layer_result["source"]
    metadata = layer_result["metadata"]
    rows = []
    for feature in layer_result["features"]:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []
        longitude = coordinates[0] if len(coordinates) >= 2 else None
        latitude = coordinates[1] if len(coordinates) >= 2 else None
        source_oid = props.get(layer_result["object_id_field"], feature.get("id"))
        name = (
            props.get("Nombre") or props.get("NOM_EHA") or props.get("NOMBRE")
            or props.get("ITEM") or ""
        )
        station_code = props.get("CODIGO") or props.get("COD_EHA") or props.get("ITEM") or ""
        river = props.get("RIO") or props.get("RIO_LAGUNA") or ""
        basin = props.get("CUENCA") or props.get("CODUH") or ""
        rows.append({
            "source_id": source.source_id,
            "source_layer_name": metadata.get("name"),
            "source_layer_url": source.layer_url,
            "source_objectid": source_oid,
            "station_code_candidate": station_code,
            "station_name_candidate": name,
            "station_class_candidate": classify_station(source.source_id, props),
            "source_station_type": props.get("TIP_EST") or props.get("TIP_EHA") or "",
            "source_station_subtype": props.get("TIP_SUBEST") or "",
            "station_status_source": props.get("ESTADO") or "",
            "river_candidate": river,
            "basin_candidate": basin,
            "latitude_wgs84": latitude,
            "longitude_wgs84": longitude,
            "source_properties_json": json.dumps(props, ensure_ascii=False, sort_keys=True),
        })
    return rows


def write_candidate_csv(rows: list[dict[str, Any]], path: Path) -> None:
    if not rows:
        raise AcquisitionError("No candidate station rows are available for CSV output.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def _manifest_record_is_valid(record: dict[str, Any]) -> bool:
    """Validate an acquired file against its byte count and SHA-256."""
    raw_path = record.get("relative_path") or record.get("path")
    if not raw_path:
        return False
    path = Path(str(raw_path)).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    try:
        return (
            path.is_file()
            and path.stat().st_size == int(record.get("bytes", -1))
            and sha256_file(path) == str(record.get("sha256") or "")
        )
    except (OSError, TypeError, ValueError):
        return False


def _find_reusable_acquisition(
    *,
    source_names: list[str],
    raw_root: Path,
    interim_root: Path,
    manifest_root: Path,
) -> dict[str, Any] | None:
    """Return the newest checksum-valid catalogue run; never trust file size alone."""
    candidates = sorted(
        manifest_root.glob("ana_station_catalog_*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for manifest_path in candidates:
        try:
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise AcquisitionError(
                f"Existing ANA station manifest is unreadable: {manifest_path}; "
                "preserve it and use --refresh only after reviewing the run."
            ) from exc
        if cached.get("requested_sources") != source_names:
            continue
        results = cached.get("results") or []
        if len(results) != len(source_names):
            raise AcquisitionError(
                f"ANA station manifest is incomplete: {manifest_path}; "
                "preserve it and use --refresh to create a separate run."
            )
        for item in results:
            if item.get("status") != "ACQUIRED_CANDIDATE_INVENTORY":
                raise AcquisitionError(
                    f"Latest ANA station run is partial ({item.get('source_id')}): "
                    f"{manifest_path}. Use --refresh to create a new run without "
                    "overwriting the previous files."
                )
            file_records = [
                item.get("metadata_file") or {},
                item.get("object_ids_file") or {},
                *(item.get("raw_pages") or []),
            ]
            if not file_records or not all(_manifest_record_is_valid(record) for record in file_records):
                raise AcquisitionError(
                    f"ANA station RAW files do not match {manifest_path}; "
                    "the original files were not overwritten. Use --refresh for a new run."
                )
        csv_record = cached.get("candidate_csv") or {}
        if not _manifest_record_is_valid(csv_record):
            raise AcquisitionError(
                f"ANA station candidate CSV does not match {manifest_path}; "
                "the original files were not overwritten. Use --refresh for a new run."
            )
        csv_path = Path(csv_record["relative_path"]).expanduser()
        if not csv_path.is_absolute():
            csv_path = (Path.cwd() / csv_path).resolve()
        cached["execution_status"] = "REUSED_VALID_CACHE"
        return {
            "manifest": cached,
            "manifest_path": manifest_path,
            "candidate_csv_path": csv_path,
            "execution_status": "REUSED_VALID_CACHE",
        }
    raw_catalogue_root = raw_root / "station_catalogs"
    if raw_catalogue_root.is_dir() and any(raw_catalogue_root.iterdir()):
        raise AcquisitionError(
            "ANA station RAW run directories exist without a reusable matching manifest. "
            "Nothing was downloaded or overwritten; inspect provenance or use --refresh "
            "to create a separate timestamped acquisition."
        )
    return None


def run_acquisition(
    *,
    source_names: list[str],
    raw_root: Path,
    interim_root: Path,
    manifest_root: Path,
    session: requests.Session | None = None,
    batch_size: int = 500,
    refresh: bool = False,
) -> dict[str, Any]:
    unknown = sorted(set(source_names) - set(SOURCES))
    if unknown:
        raise ValueError(f"Unknown ANA source selection(s): {unknown}")
    if not source_names:
        raise ValueError("At least one source must be selected.")
    if len(source_names) != len(set(source_names)):
        raise ValueError("Source selections must be unique.")

    manifest_root.mkdir(parents=True, exist_ok=True)
    interim_root.mkdir(parents=True, exist_ok=True)
    if not refresh:
        cached = _find_reusable_acquisition(
            source_names=source_names,
            raw_root=raw_root,
            interim_root=interim_root,
            manifest_root=manifest_root,
        )
        if cached is not None:
            LOG.info("Reusing checksum-valid ANA station catalogue run: %s", cached["manifest_path"])
            return cached

    active_session = session or build_session()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    raw_run_dir = raw_root / "station_catalogs" / run_id
    raw_run_dir.mkdir(parents=True, exist_ok=False)
    manifest_root.mkdir(parents=True, exist_ok=True)
    interim_root.mkdir(parents=True, exist_ok=True)

    source_results: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    for source_name in source_names:
        source = SOURCES[source_name]
        try:
            result = query_layer(active_session, source, raw_run_dir, batch_size=batch_size)
            all_rows.extend(normalized_catalog_rows(result))
            source_results.append({
                "source_id": source.source_id,
                "status": "ACQUIRED_CANDIDATE_INVENTORY",
                "institution": source.institution,
                "description": source.description,
                "scope": source.scope,
                "layer_url": source.layer_url,
                "metadata_url": result["metadata_url"],
                "metadata_sha256": result["metadata_sha256"],
                "metadata_file": result["metadata_file"],
                "query_ids_url": result["query_ids_url"],
                "object_ids_file": result["object_ids_file"],
                "query_ids_sha256": result["query_ids_sha256"],
                "layer_name": result["metadata"].get("name"),
                "geometry_type": result["metadata"].get("geometryType"),
                "spatial_reference_metadata": result["metadata"].get("extent", {}).get("spatialReference"),
                "extent_metadata": result["metadata"].get("extent"),
                "object_id_field": result["object_id_field"],
                "object_id_count": result["object_id_count"],
                "feature_count": result["feature_count"],
                "null_geometry_count": result["null_geometry_count"],
                "max_record_count": result["max_record_count"],
                "page_count": len(result["page_records"]),
                "raw_pages": result["page_records"],
                "rights_status": source.rights_status,
                "completeness_status": "NOT_INDEPENDENTLY_CERTIFIED",
                "historical_series_obtained": False,
                "training_authorized": False,
            })
            LOG.info("Acquired %s: %s point candidates", source.source_id, result["feature_count"])
        except (AcquisitionError, OSError, ValueError, TypeError, KeyError) as exc:
            source_results.append({
                "source_id": source.source_id,
                "status": "HOLD_OR_FAILED",
                "institution": source.institution,
                "layer_url": source.layer_url,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_directory": (raw_run_dir / source.source_id).as_posix(),
                "historical_series_obtained": False,
                "training_authorized": False,
            })
            LOG.error("HOLD %s: %s", source.source_id, exc)

    successful = [
        item for item in source_results
        if item["status"] == "ACQUIRED_CANDIDATE_INVENTORY"
    ]
    csv_path = None
    if all_rows:
        csv_path = interim_root / f"ana_station_candidates_{run_id}.csv"
        write_candidate_csv(all_rows, csv_path)

    manifest = {
        "manifest_version": "1.0.0",
        "source_group": "ANA_SNIRH_STATION_CATALOGUES",
        "run_id": run_id,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "requested_sources": source_names,
        "results": source_results,
        "source_count": len(source_results),
        "source_success_count": len(successful),
        "candidate_feature_count_total_before_deduplication": sum(
            item.get("feature_count", 0) for item in successful
        ),
        "candidate_csv": (
            {
                "relative_path": csv_path.as_posix(),
                "bytes": csv_path.stat().st_size,
                "sha256": sha256_file(csv_path),
                "row_count": len(all_rows),
            } if csv_path else None
        ),
        "limitations": [
            "The IDEP ANA_WMS Hidrometeorologica layer is a national-scale candidate catalogue, not a certified complete current ANA station census.",
            "TIP_EST=CLIMATICA is not proof that a station is pluviometric; inspect TIP_SUBEST and station metadata.",
            "The Mantaro layer is basin-specific and overlaps conceptually with the national layer; duplicates are retained and not silently merged.",
            "These GIS layers are station inventories, not historical hydrometric or meteorological observation time series.",
            "Reuse terms are not explicit in the reviewed service metadata; rights status remains HOLD.",
            "Station-to-plant links require basin membership, river-network connectivity, or engineering evidence; nearest distance alone is insufficient.",
        ],
        "scientific_use_status": "HOLD",
        "training_authorized": False,
    }
    manifest_path = manifest_root / f"ana_station_catalog_{run_id}.json"
    with manifest_path.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return {
        "manifest": manifest,
        "manifest_path": manifest_path,
        "candidate_csv_path": csv_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", choices=("all", "national", "mantaro"), default="all",
        help="Candidate layer(s) to acquire; default: national and Mantaro.",
    )
    parser.add_argument(
        "--batch-size", type=int, default=500,
        help="Number of ArcGIS ObjectIDs per request (1..1000).",
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help="Acquire a new timestamped catalogue run; preserve all previous RAW/manifests.",
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/ana"))
    parser.add_argument("--interim-dir", type=Path, default=Path("data/interim/ana"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/ana"))
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING"), default="INFO")
    args = parser.parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    source_names = ["national", "mantaro"] if args.source == "all" else [args.source]
    try:
        result = run_acquisition(
            source_names=source_names,
            raw_root=args.raw_dir,
            interim_root=args.interim_dir,
            manifest_root=args.manifest_dir,
            batch_size=args.batch_size,
            refresh=args.refresh,
        )
    except Exception as exc:
        LOG.error("ANA station acquisition failed: %s: %s", type(exc).__name__, exc)
        return 2
    manifest = result["manifest"]
    print(json.dumps({
        "run_id": manifest["run_id"],
        "execution_status": result.get("execution_status", manifest.get("execution_status", "BUILT")),
        "source_success_count": manifest["source_success_count"],
        "candidate_feature_count_total_before_deduplication": manifest[
            "candidate_feature_count_total_before_deduplication"
        ],
        "manifest": str(result["manifest_path"]),
        "candidate_csv": str(result["candidate_csv_path"]) if result["candidate_csv_path"] else None,
        "scientific_use_status": "HOLD",
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0 if manifest["source_success_count"] == len(source_names) else 2


if __name__ == "__main__":
    raise SystemExit(main())
