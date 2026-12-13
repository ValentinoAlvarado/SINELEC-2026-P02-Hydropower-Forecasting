"""Discover and acquire public SENAMHI station inventory layers through OGC WFS.

WFS is unauthenticated according to the SENAMHI Interoperability Manual (2026-10).
This script acquires only station/geospatial inventory features. It never treats
station catalogues as historical observations or forecasts.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import requests

ROOT = Path(__file__).resolve().parents[1]


def resolve_manifest_path(value: Any, root: Path = ROOT) -> Path:
    """Resolve absolute paths recorded by an older runner after artifact restore."""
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


def _archive_manifest(manifest_path: Path) -> Path:
    history_dir = manifest_path.parent / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    archived = history_dir / f"senamhi_station_catalogue_wfs_{stamp}.json"
    os.replace(manifest_path, archived)
    return archived


LOG = logging.getLogger("p02.senamhi.station_catalogue")
BASE_URLS = (
    "https://idesep.senamhi.gob.pe/geoserver/ows",
    "https://idesep.senamhi.gob.pe/geoserver/wfs",
)
KEYWORDS = (
    "estacion", "estación", "station", "semap_esta",
)
MAX_LAYERS_DEFAULT = 20
PAGE_SIZE_DEFAULT = 1000
MAX_FEATURES_DEFAULT = 10000


class AcquisitionError(RuntimeError):
    """SENAMHI WFS discovery/acquisition failed validation."""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_text(node: ET.Element, name: str) -> str:
    for child in node.iter():
        if _local_name(child.tag) == name and child.text:
            return child.text.strip()
    return ""


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "SINELEC-P02-SENAMHI-WFS-station-inventory/1.0",
        "Accept": "application/xml, application/json, */*",
    })
    return session


def get_capabilities(
    session: requests.Session,
    base_url: str,
    timeout: int,
) -> tuple[ET.Element, bytes, str]:
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetCapabilities",
    }
    try:
        response = session.get(base_url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise AcquisitionError(f"WFS GetCapabilities failed at {base_url}: {exc}") from exc
    payload = response.content
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise AcquisitionError(f"WFS GetCapabilities returned non-XML at {response.url}.") from exc
    if _local_name(root.tag) != "WFS_Capabilities":
        exception_text = " ".join(item.text or "" for item in root.iter())
        raise AcquisitionError(
            f"Unexpected WFS capabilities root {_local_name(root.tag)!r}: {exception_text[:500]}"
        )
    return root, payload, str(response.url)


def discover_feature_types(root: ET.Element) -> list[dict[str, str]]:
    candidates = []
    for node in root.iter():
        if _local_name(node.tag) != "FeatureType":
            continue
        name = _xml_text(node, "Name")
        title = _xml_text(node, "Title")
        abstract = _xml_text(node, "Abstract")
        searchable = " ".join((name, title, abstract)).casefold()
        if name and any(keyword.casefold() in searchable for keyword in KEYWORDS):
            candidates.append({
                "type_name": name,
                "title": title,
                "abstract": abstract,
                "default_crs": _xml_text(node, "DefaultCRS") or _xml_text(node, "DefaultSRS"),
            })
    return candidates


def _get_feature(
    session: requests.Session,
    base_url: str,
    type_name: str,
    *,
    start_index: int,
    count: int,
    timeout: int,
) -> tuple[dict[str, Any], bytes, str]:
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": type_name,
        "outputFormat": "application/json",
        "srsName": "EPSG:4326",
        "startIndex": start_index,
        "count": count,
    }
    try:
        response = session.get(base_url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise AcquisitionError(f"WFS GetFeature failed for {type_name}: {exc}") from exc
    raw = response.content
    try:
        payload = response.json()
    except ValueError as exc:
        raise AcquisitionError(f"WFS layer {type_name} returned non-JSON features.") from exc
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise AcquisitionError(
            f"WFS layer {type_name} did not return a GeoJSON FeatureCollection."
        )
    return payload, raw, str(response.url)


def _validate_feature_collection(
    type_name: str,
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], int]:
    features = payload.get("features")
    if not isinstance(features, list):
        raise AcquisitionError(f"WFS layer {type_name} has no feature array.")
    seen_ids: set[str] = set()
    rows = []
    invalid_geometry = 0
    for index, feature in enumerate(features):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise AcquisitionError(f"WFS layer {type_name} contains a malformed feature at {index}.")
        feature_id = str(feature.get("id") or "").strip()
        if not feature_id:
            properties = feature.get("properties") or {}
            candidate_id = (
                properties.get("OBJECTID") or properties.get("objectid")
                or properties.get("ID") or properties.get("id")
            )
            feature_id = str(candidate_id or "").strip()
        if not feature_id:
            raise AcquisitionError(
                f"WFS layer {type_name} contains a feature without a stable source feature ID."
            )
        if feature_id in seen_ids:
            raise AcquisitionError(f"WFS layer {type_name} repeats feature ID {feature_id!r}.")
        seen_ids.add(feature_id)
        properties = feature.get("properties") or {}
        geometry = feature.get("geometry")
        if not isinstance(properties, dict):
            raise AcquisitionError(f"WFS feature {feature_id} has non-object properties.")
        if geometry is None:
            invalid_geometry += 1
            continue
        geometry_type = str(geometry.get("type") or "")
        coordinates = geometry.get("coordinates")
        if geometry_type != "Point" or not isinstance(coordinates, (list, tuple)) or len(coordinates) < 2:
            invalid_geometry += 1
            continue
        longitude, latitude = coordinates[:2]
        try:
            longitude, latitude = float(longitude), float(latitude)
        except (TypeError, ValueError) as exc:
            raise AcquisitionError(f"WFS feature {feature_id} has invalid WGS84 coordinates.") from exc
        if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
            raise AcquisitionError(
                f"WFS feature {feature_id} is outside EPSG:4326 bounds: {longitude}, {latitude}."
            )
        name = next((
            str(value).strip() for key, value in properties.items()
            if re.search(
                r"(?:^|_)(?:name|nombre)(?:_|$)|station_name|nombre_estacion|nombre_estación",
                str(key),
                flags=re.IGNORECASE,
            )
            and value not in (None, "")
        ), "")
        station_code = next((
            str(value).strip() for key, value in properties.items()
            if re.search(r"(codigo|código|code|id_est|cod_est|station_id)", str(key), flags=re.IGNORECASE)
            and not re.search(r"(name|nombre)", str(key), flags=re.IGNORECASE)
            and value not in (None, "")
        ), "")
        rows.append({
            "dataset_id": "senamhi_public_station_geospatial_inventory",
            "source_id": "senamhi_public_wfs",
            "source_layer": type_name,
            "source_feature_id": feature_id,
            "station_code_candidate": station_code,
            "station_name_candidate": name,
            "longitude_wgs84": longitude,
            "latitude_wgs84": latitude,
            "geometry_type": geometry_type,
            "crosswalk_status": "CANDIDATE_NOT_LINKED_TO_P02_BASINS",
            "source_properties_json": json.dumps(
                properties, ensure_ascii=False, sort_keys=True, default=str
            ),
        })
    return rows, invalid_geometry


def acquire(
    raw_dir: Path,
    interim_dir: Path,
    manifest_dir: Path,
    *,
    max_layers: int = MAX_LAYERS_DEFAULT,
    page_size: int = PAGE_SIZE_DEFAULT,
    max_features: int = MAX_FEATURES_DEFAULT,
    timeout: int = 90,
    session: requests.Session | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    if max_layers < 1 or page_size < 1 or max_features < page_size:
        raise ValueError("Require max_layers>=1, page_size>=1 and max_features>=page_size.")
    raw_dir.mkdir(parents=True, exist_ok=True)
    interim_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "senamhi_station_catalogue_wfs.json"
    if manifest_path.exists():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            old_raw = old.get("raw_files") or []
            valid = bool(old_raw) and bool(old.get("layers"))
            for record in old_raw:
                raw_path = resolve_manifest_path(record.get("path") or record.get("relative_path"))
                if not raw_path.is_file() or raw_path.stat().st_size != int(record.get("bytes", -1)) or sha256_file(raw_path) != record.get("sha256"):
                    valid = False
                    break
            csv_record = old.get("normalized_csv") or {}
            if csv_record:
                csv_path = resolve_manifest_path(csv_record.get("path") or csv_record.get("relative_path"))
                if not csv_path.is_file() or csv_path.stat().st_size != int(csv_record.get("bytes", -1)) or sha256_file(csv_path) != csv_record.get("sha256"):
                    valid = False
            else:
                valid = False
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            valid = False
            old = {}
        if valid and not refresh:
            old["execution_status"] = "REUSED_VALID_CACHE"
            return old
        if not refresh:
            raise AcquisitionError(
                "Existing SENAMHI WFS raw/normalized files do not match their manifest; "
                "preserve and inspect or use --refresh to create a new timestamped run."
            )
        # Raw GeoJSON pages and normalized CSV are run-specific. Only the
        # fixed-name pointer manifest moves; no previous source bytes are deleted.
        _archive_manifest(manifest_path)

    active_session = session or build_session()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_raw_dir = raw_dir / run_id
    run_raw_dir.mkdir(parents=True, exist_ok=False)
    raw_records: list[dict[str, Any]] = []
    layer_records: list[dict[str, Any]] = []
    normalized_rows: list[dict[str, Any]] = []
    selected_base = None
    capabilities_record = None
    errors = []
    try:
        for base_url in BASE_URLS:
            try:
                root, raw, final_url = get_capabilities(active_session, base_url, timeout)
                selected_base = base_url
                capabilities_path = run_raw_dir / "wfs_capabilities.xml"
                capabilities_path.write_bytes(raw)
                capabilities_record = {
                    "path": str(capabilities_path.resolve()),
                    "bytes": capabilities_path.stat().st_size,
                    "sha256": sha256_file(capabilities_path),
                    "request_url": final_url,
                }
                raw_records.append(capabilities_record)
                candidates = discover_feature_types(root)
                break
            except AcquisitionError as exc:
                errors.append({"base_url": base_url, "error": str(exc)})
        else:
            raise AcquisitionError(
                "No public SENAMHI GeoServer WFS endpoint returned valid capabilities: "
                + json.dumps(errors, ensure_ascii=False)
            )

        candidates = candidates[:max_layers]
        if not candidates:
            raise AcquisitionError(
                "WFS capabilities were valid but no station/hydrometeorological feature type "
                "matched the documented station catalogue keyword filter."
            )
        for candidate in candidates:
            type_name = candidate["type_name"]
            page_records = []
            layer_rows = []
            seen_layer_feature_ids: set[str] = set()
            invalid_geometry_count = 0
            limit_reached = False
            for start_index in range(0, max_features, page_size):
                payload, raw, request_url = _get_feature(
                    active_session,
                    selected_base,
                    type_name,
                    start_index=start_index,
                    count=page_size,
                    timeout=timeout,
                )
                features = payload.get("features") or []
                page_path = run_raw_dir / (
                    f"layer_{len(layer_records)+1:03d}_page_{start_index//page_size+1:04d}.geojson"
                )
                page_path.write_bytes(raw)
                page_record = {
                    "path": str(page_path.resolve()),
                    "bytes": page_path.stat().st_size,
                    "sha256": sha256_file(page_path),
                    "request_url": request_url,
                    "start_index": start_index,
                    "requested_count": page_size,
                    "returned_count": len(features),
                }
                page_records.append(page_record)
                raw_records.append(page_record)
                page_rows, invalid_count = _validate_feature_collection(type_name, payload)
                for row in page_rows:
                    feature_id = str(row["source_feature_id"])
                    if feature_id in seen_layer_feature_ids:
                        raise AcquisitionError(
                            f"WFS pagination repeated source feature ID {feature_id!r} in {type_name}."
                        )
                    seen_layer_feature_ids.add(feature_id)
                layer_rows.extend(page_rows)
                invalid_geometry_count += invalid_count
                if len(layer_rows) >= max_features:
                    limit_reached = len(features) == page_size
                    break
                if len(features) < page_size:
                    break
            normalized_rows.extend(layer_rows)
            layer_records.append({
                **candidate,
                "status": "ACQUIRED_CANDIDATE_STATION_GEOMETRY" if layer_rows else "EMPTY_OR_NON_POINT_LAYER",
                "feature_count_downloaded": len(layer_rows),
                "invalid_or_non_point_geometry_count": invalid_geometry_count,
                "max_feature_limit_reached": limit_reached,
                "page_count": len(page_records),
                "pages": page_records,
                "crosswalk_status": "NOT_LINKED_TO_P02_BASINS_OR_CENTRALS",
            })

        if not normalized_rows:
            raise AcquisitionError(
                "WFS returned no valid Point features from candidate station layers."
            )
        csv_path = None
        if normalized_rows:
            csv_path = interim_dir / f"senamhi_station_candidates_{run_id}.csv"
            with csv_path.open("x", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(
                    stream, fieldnames=list(normalized_rows[0]), extrasaction="raise"
                )
                writer.writeheader()
                writer.writerows(normalized_rows)

        manifest = {
            "dataset_id": "senamhi_public_station_geospatial_inventory",
            "source_id": "senamhi_public_wfs",
            "provider": "SENAMHI / IDESEP GeoServer",
            "service_base_url": selected_base,
            "manual_url": "https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/guia/",
            "retrieved_at_utc": datetime.now(UTC).isoformat(),
            "run_id": run_id,
            "authentication": "PUBLIC_WFS_NO_ACCOUNT_OR_API_KEY_REQUIRED",
            "rights_status": "SERVICE_METADATA_TERMS_REVIEW_REQUIRED",
            "capabilities": capabilities_record,
            "candidate_layer_count": len(candidates),
            "layers": layer_records,
            "feature_count_downloaded": len(normalized_rows),
            "max_features_per_layer": max_features,
            "page_size": page_size,
            "invalid_or_non_point_geometry_count": sum(
                item["invalid_or_non_point_geometry_count"] for item in layer_records
            ),
            "normalized_csv": ({
                "path": str(csv_path.resolve()),
                "bytes": csv_path.stat().st_size,
                "sha256": sha256_file(csv_path),
                "row_count": len(normalized_rows),
            } if csv_path else None),
            "raw_files": raw_records,
            "historical_station_observations_acquired": False,
            "panel_eligible": False,
            "crosswalk_status": "NOT_LINKED_TO_P02_BASINS_OR_CENTRALS",
            "limitations": [
                "WFS station geometry/metadata are not historical station observations.",
                "Only layers whose advertised names/titles contain station or hydrometeorological keywords are queried.",
                "SENAMHI REST observations require an approved account/API key and caller public IP allowlist.",
                "Service-level reuse terms must be reviewed before external publication or model use.",
                "No station-to-basin/central relationship is inferred from coordinates or names.",
            ],
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return {**manifest, "execution_status": "BUILT"}
    finally:
        if session is None:
            active_session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/senamhi/station_catalogue_wfs"))
    parser.add_argument("--interim-dir", type=Path, default=Path("data/interim/senamhi"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/senamhi"))
    parser.add_argument("--max-layers", type=int, default=MAX_LAYERS_DEFAULT)
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE_DEFAULT)
    parser.add_argument("--max-features", type=int, default=MAX_FEATURES_DEFAULT)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument(
        "--refresh", action="store_true",
        help="Acquire a new timestamped WFS inventory run and archive the previous pointer manifest.",
    )
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING"), default="INFO")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        result = acquire(
            args.raw_dir,
            args.interim_dir,
            args.manifest_dir,
            max_layers=args.max_layers,
            page_size=args.page_size,
            max_features=args.max_features,
            timeout=args.timeout,
            refresh=args.refresh,
        )
    except (AcquisitionError, OSError, requests.RequestException, ValueError, ET.ParseError) as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        status_path = args.manifest_dir / "station_catalogue_acquisition_status.json"
        status_path.write_text(
            json.dumps({
                "status": "HOLD_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "historical_station_observations_acquired": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        LOG.error("SENAMHI WFS acquisition failed: %s", exc)
        return 2
    print(json.dumps({
        "status": "ACQUIRED_CANDIDATE_STATION_GEOMETRY",
        "feature_count_downloaded": result["feature_count_downloaded"],
        "candidate_layer_count": result["candidate_layer_count"],
        "manifest": str(args.manifest_dir / "senamhi_station_catalogue_wfs.json"),
        "historical_station_observations_acquired": False,
        "panel_eligible": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
