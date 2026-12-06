"""Download public OSINERGMIN GIS and MINEM open-data resources with provenance.

Raw files are immutable inputs. This script does not map COES point IDs to plants,
infer units, or authorize forecasting. SENAMHI and ANA portals are catalogued in
the runbook because their series access/export workflow must be selected per station.
"""
from __future__ import annotations

import argparse
import hashlib
import html.parser
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OSINERGMIN_URL = (
    "https://gisem.osinergmin.gob.pe/serverch/rest/services/"
    "Electricidad/Electricidad/MapServer/3/query"
)
MINEM_BASE = "https://www.datosabiertos.gob.pe"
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
    except (SourceIngestionError, OSError, TimeoutError, urllib.error.URLError) as exc:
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
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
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


class _AnchorParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href") or ""

    def handle_data(self, data: str) -> None:
        if self._href and data.strip():
            self.links.append((self._href, data.strip()))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a":
            self._href = ""


def _resource_format(url: str, label: str = "") -> str | None:
    path = urllib.parse.urlparse(url).path.lower()
    match = re.search(r"\.(csv|xlsx|xls)(?:$|/)", path)
    if match:
        return match.group(1)
    text = f"{url} {label}".lower()
    for extension in ("xlsx", "csv", "xls"):
        if re.search(rf"\.{extension}(?:\b|$)", text):
            return extension
    return None


def _minem_html_resources(dataset_slug: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Discover file-upload resources from the current DKAN dataset HTML page."""
    dataset_url = f"{MINEM_BASE}/dataset/{urllib.parse.quote(dataset_slug, safe='')}"
    page, _, _ = _read_url(dataset_url)
    parser = _AnchorParser()
    parser.feed(page.decode("utf-8", "replace"))
    discovered: dict[str, dict[str, Any]] = {}
    for href, label in parser.links:
        absolute = urllib.parse.urljoin(dataset_url, href)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme != "https" or parsed.hostname != "www.datosabiertos.gob.pe":
            continue
        extension = _resource_format(absolute, label)
        if extension:
            discovered[absolute] = {
                "url": absolute,
                "format": extension,
                "name": Path(urllib.parse.unquote(parsed.path)).name or label,
                "id": None,
            }
        elif "/resource/" in parsed.path:
            try:
                resource_page, _, _ = _read_url(absolute)
            except SourceIngestionError:
                continue
            resource_parser = _AnchorParser()
            resource_parser.feed(resource_page.decode("utf-8", "replace"))
            for resource_href, resource_label in resource_parser.links:
                resource_url = urllib.parse.urljoin(absolute, resource_href)
                resource_format = _resource_format(resource_url, resource_label)
                resource_parsed = urllib.parse.urlparse(resource_url)
                if (resource_format and resource_parsed.scheme == "https"
                        and resource_parsed.hostname == "www.datosabiertos.gob.pe"):
                    discovered[resource_url] = {
                        "url": resource_url,
                        "format": resource_format,
                        "name": Path(urllib.parse.unquote(resource_parsed.path)).name or resource_label,
                        "id": None,
                    }
    return {"title": dataset_slug, "id": dataset_slug, "license_title": "Open Data Commons Attribution License",
            "dataset_url": dataset_url}, list(discovered.values())


def _minem_package_resources(dataset_slug: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Use DKAN/CKAN-compatible Action API when available, then DKAN HTML resources."""
    api_url = MINEM_BASE + "/api/3/action/package_show?" + urllib.parse.urlencode({"id": dataset_slug})
    try:
        body, _, _ = _read_url(api_url, timeout=20)
        payload = json.loads(body.decode("utf-8-sig"))
        if payload.get("success") and isinstance(payload.get("result"), dict):
            package = payload["result"]
            resources = [
                item for item in (package.get("resources") or [])
                if str(item.get("format", "")).lower().lstrip(".") in {"csv", "xlsx", "xls"}
                and item.get("url")
            ]
            if resources:
                return package, resources
    except (SourceIngestionError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    return _minem_html_resources(dataset_slug)


def ingest_minem(raw_dir: Path, manifest_dir: Path) -> list[dict[str, Any]]:
    """Resolve and download CSV/XLSX resources from two MINEM open datasets."""
    records: list[dict[str, Any]] = []
    for source_id, dataset_slug in MINEM_PACKAGES.items():
        package, candidates = _minem_package_resources(dataset_slug)
        if not candidates:
            raise SourceIngestionError(
                f"MINEM dataset {dataset_slug}: no CSV/XLSX download links found in DKAN resources."
            )
        for index, resource in enumerate(candidates, start=1):
            resource_url = str(resource["url"])
            parsed = urllib.parse.urlparse(resource_url)
            if parsed.scheme != "https" or parsed.hostname != "www.datosabiertos.gob.pe":
                raise SourceIngestionError(f"MINEM resource host is not approved: {resource_url}")
            body, headers, status = _read_url(resource_url)
            extension = str(resource.get("format", "bin")).lower().lstrip(".")
            resource_name = Path(str(resource.get("name") or resource.get("id") or f"resource_{index}")).stem
            filename = f"{source_id}_{index}_{_safe_name(str(resource_name))}.{extension}"
            records.append(_write_source(
                raw_dir, manifest_dir, f"{source_id}_{index}", filename, body,
                {
                    "institution": "MINEM",
                    "dataset_title": package.get("title"),
                    "dataset_id": package.get("id"),
                    "dataset_metadata_url": package.get("dataset_url") or (
                        f"{MINEM_BASE}/dataset/{urllib.parse.quote(dataset_slug, safe='')}"
                    ),
                    "resource_id": resource.get("id"),
                    "resource_name": resource.get("name"),
                    "source_url": resource_url,
                    "http_status": status,
                    "content_type": headers.get("Content-Type"),
                    "format": extension,
                    "license": package.get("license_title") or package.get("license_id")
                        or "Open Data Commons Attribution License (dataset page)",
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



def main(argv: list[str] | None = None) -> int:
    """CLI entry point; records PASS/HOLD for every requested source."""
    parser = argparse.ArgumentParser(
        description="Acquire official contextual datasets for SINELEC P02."
    )
    parser.add_argument(
        "--source",
        choices=("all", "osinergmin", "minem"),
        default="all",
        help="Official source group to acquire (default: all).",
    )
    args = parser.parse_args(argv)

    raw_dir = ROOT / "data" / "raw" / "external"
    manifest_dir = ROOT / "data" / "manifests" / "external"
    summary_path = manifest_dir / "multisource_ingestion_summary.json"

    jobs = {
        "osinergmin": lambda: [ingest_osinergmin(raw_dir, manifest_dir)],
        "minem": lambda: ingest_minem(raw_dir, manifest_dir),
    }
    selected = list(jobs) if args.source == "all" else [args.source]
    results: list[dict[str, Any]] = []

    for source_id in selected:
        try:
            records = jobs[source_id]()
            results.append({
                "source": source_id,
                "status": "PASS",
                "record_count": len(records),
                "records": records,
            })
            print(f"PASS {source_id}: {len(records)} resource(s) acquired.")
        except (SourceIngestionError, OSError, ValueError, TypeError, KeyError, urllib.error.URLError) as exc:
            results.append({
                "source": source_id,
                "status": "HOLD",
                "record_count": 0,
                "error": f"{type(exc).__name__}: {exc}",
            })
            print(f"HOLD {source_id}: {type(exc).__name__}: {exc}")

    summary = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "requested_source": args.source,
        "training_authorized": False,
        "forecasting_authorized": False,
        "results": results,
        "overall_status": (
            "PASS" if all(item["status"] == "PASS" for item in results) else "HOLD"
        ),
    }
    manifest_dir.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"SUMMARY: {summary_path}")
    print(f"OVERALL: {summary['overall_status']}")
    return 0 if summary["overall_status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
