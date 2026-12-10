"""Acquire ANA SNIRH ArcGIS FeatureServer station inventories reproducibly.

This retrieves station metadata/features only. It does not download discharge time
series and never assigns a station to a COES plant based on name or proximity.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SERVICE = (
    "https://geosnirh.ana.gob.pe/server/rest/services/"
    "OA_Mantaro/SW_Estaciones_Aforo/FeatureServer"
)
USER_AGENT = "SINELEC-P02-ANA-SNIRH-ingestor/0.1"


class AnaIngestionError(RuntimeError):
    """ANA service response cannot be safely acquired or interpreted."""


def _get_json(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = requests.get(
        url, params=params, timeout=90,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except requests.exceptions.JSONDecodeError as exc:
        raise AnaIngestionError(f"Non-JSON response from {response.url}") from exc
    if not isinstance(payload, dict) or "error" in payload:
        raise AnaIngestionError(f"ArcGIS service error at {response.url}: {payload}")
    return payload


def _safe_slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")
    if not value:
        raise AnaIngestionError("Service name cannot be converted to a safe filename.")
    return value[:100]


def _query_layer(service_url: str, layer: dict[str, Any]) -> dict[str, Any]:
    layer_id = layer.get("id")
    if layer_id is None:
        raise AnaIngestionError(f"Layer has no id: {layer}")
    query_url = f"{service_url.rstrip('/')}/{layer_id}/query"
    common = {
        "where": "1=1", "returnGeometry": "true",
        "outFields": "*", "outSR": "4326", "f": "json",
    }
    ids_payload = _get_json(query_url, {**common, "returnIdsOnly": "true"})
    object_ids = ids_payload.get("objectIds")
    if object_ids is None:
        raise AnaIngestionError(
            f"Layer {layer_id} did not return objectIds; refusing partial acquisition."
        )
    object_ids = sorted(set(object_ids))
    features: list[dict[str, Any]] = []
    # ArcGIS objectIds queries avoid silently truncating at maxRecordCount.
    for start in range(0, len(object_ids), 200):
        batch = object_ids[start:start + 200]
        payload = _get_json(query_url, {
            **common, "objectIds": ",".join(map(str, batch)),
        })
        if payload.get("exceededTransferLimit"):
            raise AnaIngestionError(
                f"Layer {layer_id} exceeded transfer limit despite objectIds batching."
            )
        features.extend(payload.get("features") or [])
    returned_ids = {
        feature.get("attributes", {}).get(
            ids_payload.get("objectIdFieldName") or "OBJECTID"
        )
        for feature in features
    }
    if len(features) != len(object_ids) or len(returned_ids) != len(object_ids):
        raise AnaIngestionError(
            f"Layer {layer_id}: expected {len(object_ids)} features, "
            f"received {len(features)}; refusing incomplete layer."
        )
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": feature.get("attributes", {}).get(
                    ids_payload.get("objectIdFieldName") or "OBJECTID"
                ),
                "properties": feature.get("attributes") or {},
                "geometry": feature.get("geometry"),
            }
            for feature in features
        ],
    }


def acquire_ana_stations(
    service_url: str, raw_dir: Path, manifest_dir: Path,
) -> list[dict[str, Any]]:
    """Download station layers from a public ANA ArcGIS FeatureServer."""
    service_url = service_url.rstrip("/")
    parsed = urllib.parse.urlparse(service_url)
    if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith("ana.gob.pe"):
        raise AnaIngestionError("Only HTTPS ANA-owned service URLs are accepted.")
    metadata = _get_json(service_url, {"f": "json"})
    layers = metadata.get("layers") or []
    if not layers:
        raise AnaIngestionError("FeatureServer metadata contains no layers.")
    selected = [
        layer for layer in layers
        if "estacion" in str(layer.get("name", "")).lower()
        and any(token in str(layer.get("name", "")).lower()
                for token in ("hidrom", "aforo", "hidrol"))
    ]
    if not selected:
        raise AnaIngestionError(
            "No hydrometric/aforo station layer found. Inspect service metadata; "
            "do not guess a layer ID."
        )

    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for layer in selected:
        layer_id = layer["id"]
        layer_name = str(layer.get("name") or f"layer_{layer_id}")
        payload = _query_layer(service_url, layer)
        body = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        filename = f"ana_{_safe_slug(layer_name)}_{layer_id}.geojson"
        destination = raw_dir / filename
        manifest_path = manifest_dir / f"ana_{_safe_slug(layer_name)}_{layer_id}.json"
        if destination.exists() or manifest_path.exists():
            raise AnaIngestionError(
                f"Refusing to overwrite existing ANA raw artifact: {filename}"
            )
        destination.write_bytes(body)
        record = {
            "source_id": f"ana_snirh_layer_{layer_id}",
            "institution": "Autoridad Nacional del Agua (ANA)",
            "service_url": service_url,
            "layer_id": layer_id,
            "layer_name": layer_name,
            "retrieved_at_utc": datetime.now(UTC).isoformat(),
            "feature_count": len(payload["features"]),
            "filename": filename,
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "spatial_reference_output": "EPSG:4326",
            "source_metadata": {
                "maxRecordCount": metadata.get("maxRecordCount"),
                "geometryType": layer.get("geometryType"),
                "fields": layer.get("fields", []),
                "description": layer.get("description"),
            },
            "data_scope": "station_inventory_metadata_only",
            "time_series_acquired": False,
            "plant_crosswalk_status": "HOLD",
            "training_authorized": False,
            "license_status": "REVIEW_REQUIRED",
        }
        manifest_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        records.append(record)
    summary = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source_url": service_url,
        "layer_count": len(records),
        "feature_count": sum(item["feature_count"] for item in records),
        "results": records,
        "time_series_acquired": False,
        "plant_crosswalk_status": "HOLD",
        "training_authorized": False,
    }
    summary_path = manifest_dir / "ana_snirh_acquisition_summary.json"
    if summary_path.exists():
        raise AnaIngestionError(f"Refusing to overwrite {summary_path}")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return records


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Acquire ANA SNIRH hydrometric station inventory metadata."
    )
    parser.add_argument("--service-url", default=DEFAULT_SERVICE)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data/raw/ana/stations")
    parser.add_argument("--manifest-dir", type=Path, default=ROOT / "data/manifests/ana")
    args = parser.parse_args()
    records = acquire_ana_stations(args.service_url, args.raw_dir, args.manifest_dir)
    print(f"PASS: {len(records)} ANA station layer(s), "
          f"{sum(r['feature_count'] for r in records)} feature(s).")
    print("HOLD: station time series and plant crosswalk are not acquired/approved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
