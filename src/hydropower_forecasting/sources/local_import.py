"""Immutable local-import contract for authenticated or manually exported sources."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


class LocalImportError(ValueError):
    """A local export cannot be registered without complete provenance."""


_REQUIRED_METADATA = (
    "station_id",
    "variable",
    "declared_unit",
    "declared_frequency",
    "requested_start",
    "requested_end",
    "received_start",
    "received_end",
    "requested_at_utc",
    "retrieved_at_utc",
    "source_url",
    "access_method",
    "license_status",
    "source_timezone",
    "period_evidence",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._")
    if not token:
        raise LocalImportError("A source identifier produced an empty filename token.")
    return token[:100]


def _date(value: Any, field: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError) as exc:
        raise LocalImportError(f"{field} must begin with an ISO date (YYYY-MM-DD).") from exc


def _timestamp(value: Any, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise LocalImportError(f"{field} must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise LocalImportError(f"{field} must include an explicit timezone offset.")
    return parsed.astimezone(UTC)


def import_local_export(
    *,
    source_id: str,
    institution: str,
    portal_url: str,
    source_file: str | Path,
    repo_root: str | Path,
    metadata: dict[str, Any],
    dataset_id: str | None = None,
) -> dict[str, Any]:
    """Copy an authorized local export byte-for-byte and write a provenance manifest.

    This function performs no login, scraping, endpoint discovery, or unit inference.
    """
    missing = [
        key for key in _REQUIRED_METADATA
        if metadata.get(key) is None or str(metadata.get(key)).strip() == ""
    ]
    if missing:
        raise LocalImportError(f"Missing required metadata: {', '.join(missing)}")

    requested_start = _date(metadata["requested_start"], "requested_start")
    requested_end = _date(metadata["requested_end"], "requested_end")
    received_start = _date(metadata["received_start"], "received_start")
    received_end = _date(metadata["received_end"], "received_end")
    if requested_end < requested_start or received_end < received_start:
        raise LocalImportError("The requested/received period has an inverted boundary.")

    source = Path(source_file)
    if not source.is_file():
        raise LocalImportError(f"Source export does not exist: {source}")
    if source.stat().st_size <= 0:
        raise LocalImportError("Source export is empty.")

    root = Path(repo_root).resolve()
    requested_at = _timestamp(metadata["requested_at_utc"], "requested_at_utc")
    retrieved_at = _timestamp(metadata["retrieved_at_utc"], "retrieved_at_utc")
    if requested_at > retrieved_at:
        raise LocalImportError("requested_at_utc cannot be later than retrieved_at_utc.")

    original_sha = sha256_file(source)
    station = _safe_token(str(metadata["station_id"]))
    variable = _safe_token(str(metadata["variable"]))
    source_folder = root / "data" / "raw" / "external" / source_id
    manifest_folder = root / "data" / "manifests" / "external" / source_id
    source_folder.mkdir(parents=True, exist_ok=True)
    manifest_folder.mkdir(parents=True, exist_ok=True)

    suffix = source.suffix.lower()
    if suffix not in {".csv", ".txt", ".xlsx", ".xls", ".json", ".geojson", ".zip", ".nc"}:
        raise LocalImportError(f"Unsupported original-file extension: {suffix or '<none>'}")

    stamp = retrieved_at.strftime("%Y%m%dT%H%M%SZ")
    raw_name = f"{stamp}_{original_sha[:12]}_{station}_{variable}{suffix}"
    destination = source_folder / raw_name
    manifest_path = manifest_folder / f"{stamp}_{original_sha[:12]}_{station}_{variable}.json"
    if destination.exists() or manifest_path.exists():
        raise LocalImportError("Immutable destination already exists; refusing to overwrite it.")

    shutil.copyfile(source, destination)
    copied_sha = sha256_file(destination)
    if copied_sha != original_sha:
        destination.unlink(missing_ok=True)
        raise LocalImportError("Copied raw bytes failed SHA-256 verification.")

    relative_raw = destination.resolve().relative_to(root).as_posix()
    manifest_relative = manifest_path.resolve().relative_to(root).as_posix()
    manifest = {
        "manifest_version": "1.0.0",
        "manifest_path": manifest_relative,
        "source_id": source_id,
        "dataset_id": dataset_id,
        "institution": institution,
        "acquisition_status": "ACQUIRED",
        "requested_at_utc": requested_at.isoformat(),
        "retrieved_at_utc": retrieved_at.isoformat(),
        "source_url": str(metadata["source_url"]),
        "portal_reference": portal_url,
        "access_method": str(metadata["access_method"]),
        "request": {
            "station_id": str(metadata["station_id"]),
            "basin_id": metadata.get("basin_id"),
            "resource_id": metadata.get("resource_id"),
            "variable": str(metadata["variable"]),
            "requested_period": {
                "start": requested_start.isoformat(),
                "end": requested_end.isoformat(),
            },
            "retrieval_parameters": metadata.get("retrieval_parameters", {}),
            "procedure_reference": metadata.get("procedure_reference"),
        },
        "received": {
            "period": {
                "start": received_start.isoformat(),
                "end": received_end.isoformat(),
            },
            "period_evidence": str(metadata["period_evidence"]),
            "coverage_status": "DECLARED_NOT_YET_VERIFIED",
        },
        "measurement": {
            "declared_variable": str(metadata["variable"]),
            "declared_unit": str(metadata["declared_unit"]),
            "declared_frequency": str(metadata["declared_frequency"]),
            "source_timezone": str(metadata["source_timezone"]),
            "spatial_resolution": metadata.get("spatial_resolution"),
            "crs": metadata.get("crs"),
            "latitude": metadata.get("latitude"),
            "longitude": metadata.get("longitude"),
        },
        "rights": {
            "license_status": str(metadata["license_status"]),
            "license_name": metadata.get("license_name"),
            "license_url": metadata.get("license_url"),
            "terms_reference": metadata.get("terms_reference"),
        },
        "availability": {
            "available_at_field": metadata.get("available_at_field"),
            "publication_policy_evidence": metadata.get("publication_policy_evidence"),
            "status": (
                "EXPLICIT_COLUMN_DECLARED" if metadata.get("available_at_field")
                else "NOT_ESTABLISHED"
            ),
        },
        "raw": {
            "original_filename": source.name,
            "relative_path": relative_raw,
            "bytes": destination.stat().st_size,
            "sha256": copied_sha,
            "immutable": True,
        },
        "scientific_use_status": "HOLD",
        "training_authorized": False,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
