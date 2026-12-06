"""Download public OSINERGMIN GIS and MINEM open-data resources with provenance.

Raw files are immutable inputs. This script does not map COES point IDs to plants,
infer units, or authorize forecasting. SENAMHI and ANA portals are catalogued in
the runbook because their series access/export workflow must be selected per station.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OSINERGMIN_URL = (
    "https://gisem.osinergmin.gob.pe/serverch/rest/services/"
    "Electricidad/Electricidad/MapServer/3/query"
)
CKAN_API = "https://www.datosabiertos.gob.pe/api/3/action/package_show"
MINEM_PACKAGES = {
    "minem_capacity": "minem-capacidad-instalada-de-generación-eléctrica",
    "minem_company_directory": "minem-directorio-de-empresas-del-sector-en-energías-y-minas",
}


class SourceIngestionError(RuntimeError):
    """An official source could not be acquired or validated."""


def _read_url(url: str, timeout: int = 90) -> tuple[bytes, dict[str, str], int]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "SINELEC-P02-official-data-ingestor/0.1",
            "Accept": "application/geo+json, application/json, text/csv, */*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            if response.status != 200:
                raise SourceIngestionError(f"HTTP {response.status}: {url}")
            return body, dict(response.headers.items()), response.status
    except Exception as exc:
        if isinstance(exc, SourceIngestionError):
            raise
        raise SourceIngestionError(f"Download failed for {url}: {exc}") from exc


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    if not cleaned:
        raise SourceIngestionError("Source returned an empty/unsafe filename.")
    return cleaned[:180]


def _write_source(
    raw_dir: Path, manifest_dir: Path, source_id: str, filename: str,
    body: bytes, metadata: dict[str, Any],
) -> dict[str, Any]:
    if not body:
        raise SourceIngestionError(f"{source_id}: empty response.")
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    destination = raw_dir / _safe_name(filename)
    if destination.exists():
        raise SourceIngestionError(
            f"Refusing to overwrite existing raw file: {destination}. "
            "Move it aside or use a new versioned filename."
        )
    destination.write_bytes(body)
    record = {
        "source_id": source_id,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "filename": destination.name,
        "bytes": len(body),
        "sha256": _sha256(body),
        "local_path": str(destination),
        **metadata,
    }
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / f"{source_id}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return record


def ingest_osinergmin(raw_dir: Path, manifest_dir: Path) -> dict[str, Any]:
    """Download the official ArcGIS hydro plant layer (source describes 2014)."""
    query = urllib.parse.urlencode({
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "true",
        "outSR": "4326",
        "f": "geojson",
    })
    url = f"{OSINERGMIN_URL}?{query}"
    body, headers, status = _read_url(url)
    try:
        payload = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceIngestionError("OSINERGMIN response is not valid GeoJSON.") from exc
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise SourceIngestionError(
            "OSINERGMIN response is not a GeoJSON FeatureCollection; refusing to save as valid."
        )
    features = payload["features"]
    if not features:
        raise SourceIngestionError("OSINERGMIN hydro layer returned zero features.")
    required = {"NOMBRE", "EMPRESA", "TIPO_SISTEMA", "POT_INST", "POT_EFEC"}
    observed = set()
    sein_count = 0
    for feature in features:
        properties = feature.get("properties") or {}
        observed.update(properties)
        if properties.get("TIPO_SISTEMA") == "I":
            sein_count += 1
    if not required.issubset(observed):
        raise SourceIngestionError(
            f"OSINERGMIN schema mismatch; missing fields: {sorted(required - observed)}"
        )
    return _write_source(
        raw_dir, manifest_dir, "osinergmin_hydro_plants_2014",
        "osinergmin_hydro_plants_2014.geojson", body,
        {
            "institution": "OSINERGMIN (layer credits MEM, COES and sector companies)",
            "source_url": url,
            "http_status": status,
            "content_type": headers.get("Content-Type"),
            "source_layer": "Electricidad/Electricidad/MapServer/3",
            "source_vintage": "2014 (explicitly stated in layer description)",
            "geometry_crs": "EPSG:4326",
            "feature_count": len(features),
            "sein_system_feature_count": sein_count,
            "observed_fields": sorted(observed),
            "known_fields": {
                "NOMBRE": "plant name",
                "EMPRESA": "company name",
                "TIPO_SISTEMA": "I=interconnected, A=isolated",
                "POT_INST": "installed capacity, MW (layer alias)",
                "POT_EFEC": "effective capacity (layer alias; unit not specified in alias)",
                "CAUDAL_M3": "flow, M3 (layer alias; time basis not specified)",
                "SALTO": "head, m (string field)",
                "LATITUD": "latitude",
                "LONGITUD": "longitude",
            },
            "license": "not explicitly specified by service metadata",
            "rights_status": "HOLD_FOR_REUSE_REVIEW",
            "research_use": "inventory and corroboration only; not a current definitive plant register",
            "training_authorized": False,
        },
    )


def _ckan_package(package_id: str) -> dict[str, Any]:
    url = CKAN_API + "?" + urllib.parse.urlencode({"id": package_id})
    body, _, _ = _read_url(url)
    try:
        payload = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceIngestionError(f"CKAN package metadata is not JSON: {package_id}") from exc
    if not payload.get("success") or not isinstance(payload.get("result"), dict):
        raise SourceIngestionError(f"CKAN package_show failed: {package_id}")
    return payload["result"]


def ingest_minem(raw_dir: Path, manifest_dir: Path) -> list[dict[str, Any]]:
    """Resolve and download all CSV/XLSX resources from two MINEM open datasets."""
    records: list[dict[str, Any]] = []
    for source_id, package_id in MINEM_PACKAGES.items():
        package = _ckan_package(package_id)
        resources = package.get("resources") or []
        candidates = [
            item for item in resources
            if str(item.get("format", "")).lower() in {"csv", "xlsx", "xls"}
            and item.get("url")
        ]
        if not candidates:
            raise SourceIngestionError(
                f"MINEM package {package_id} has no downloadable CSV/XLSX resource."
            )
        for index, resource in enumerate(candidates, start=1):
            resource_url = str(resource["url"])
            parsed = urllib.parse.urlparse(resource_url)
            if parsed.scheme != "https":
                raise SourceIngestionError(f"MINEM resource is not HTTPS: {resource_url}")
            body, headers, status = _read_url(resource_url)
            extension = str(resource.get("format", "bin")).lower()
            resource_name = Path(str(resource.get("name") or resource.get("id") or f"resource_{index}")).stem
            filename = f"{source_id}_{index}_{_safe_name(str(resource_name))}.{extension}"
            records.append(_write_source(
                raw_dir, manifest_dir, f"{source_id}_{index}", filename, body,
                {
                    "institution": "MINEM",
                    "dataset_title": package.get("title"),
                    "dataset_id": package.get("id"),
                    "dataset_metadata_url": CKAN_API + "?" + urllib.parse.urlencode({"id": package_id}),
                    "resource_id": resource.get("id"),
                    "resource_name": resource.get("name"),
                    "source_url": resource_url,
                    "http_status": status,
                    "content_type": headers.get("Content-Type"),
                    "format": extension,
                    "license": package.get("license_title") or package.get("license_id"),
                    "rights_status": "OPEN_DATA_LICENSE_RECORDED",
                    "dataset_notes": package.get("notes"),
                    "training_authorized": False,
                    "note": (
                        "Capacity and company directory are contextual metadata; "
                        "they are not time-series generation targets."
                    ),
                },
            ))
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("all", "osinergmin", "minem"), default="all")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data/raw/external")
    parser.add_argument("--manifest-dir", type=Path, default=ROOT / "data/manifests/external")
    args = parser.parse_args()
    results: list[dict[str, Any]] = []
    failures: list[str] = []
    tasks = []
    if args.source in {"all", "osinergmin"}:
        tasks.append(("OSINERGMIN", lambda: ingest_osinergmin(args.raw_dir, args.manifest_dir)))
    if args.source in {"all", "minem"}:
        tasks.append(("MINEM", lambda: ingest_minem(args.raw_dir, args.manifest_dir)))
    for label, task in tasks:
        try:
            result = task()
            results.extend(result if isinstance(result, list) else [result])
            print(f"PASS {label}: {len(result) if isinstance(result, list) else 1} file(s)")
        except SourceIngestionError as exc:
            failures.append(f"{label}: {exc}")
            print(f"HOLD {label}: {exc}")
    summary = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "downloaded_files": len(results),
        "failures": failures,
        "training_authorized": False,
        "records": results,
    }
    args.manifest_dir.mkdir(parents=True, exist_ok=True)
    (args.manifest_dir / "multisource_ingestion_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
