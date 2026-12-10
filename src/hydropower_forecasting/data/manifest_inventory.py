"""Reusable discovery and integrity checks for immutable Bronze manifests."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Any

IGNORED_MANIFEST_NAMES = {"acquisition_status.json", "acquisition_error.json", "multisource_ingestion_summary.json"}

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _load_manifest(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None

def _resolve_asset_path(value: str, repo_root: Path, manifest_path: Path) -> Path:
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    rooted = (repo_root / candidate).resolve()
    if rooted.exists():
        return rooted
    return (manifest_path.parent / candidate).resolve()

def _records(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize single-file raw and multi-component manifest records."""
    raw = manifest.get("raw")
    if isinstance(raw, dict):
        return [raw]
    components = manifest.get("components")
    if isinstance(components, dict):
        return [{"component_name": name, **record} for name, record in components.items() if isinstance(record, dict)]
    return []

def discover_bronze_assets(repo_root: str | Path) -> list[dict[str, Any]]:
    """Discover manifest-backed Bronze assets without assuming provider folders."""
    root = Path(repo_root).resolve()
    manifest_root = root / "data" / "manifests"
    assets: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    if not manifest_root.is_dir():
        return assets
    for manifest_path in sorted(manifest_root.rglob("*.json")):
        if manifest_path.name in IGNORED_MANIFEST_NAMES:
            continue
        manifest = _load_manifest(manifest_path)
        if not manifest or not str(manifest.get("source_id") or "").strip():
            continue
        source_id = str(manifest["source_id"]).strip()
        for record in _records(manifest):
            raw_value = record.get("relative_path") or record.get("path") or record.get("filename")
            if not raw_value:
                continue
            raw_path = _resolve_asset_path(str(raw_value), root, manifest_path)
            expected_sha = str(record.get("sha256") or "").strip().lower()
            expected_bytes = record.get("bytes")
            identity = (str(raw_path), expected_sha)
            if identity in seen:
                continue
            seen.add(identity)
            exists = raw_path.is_file()
            actual_sha = _sha256(raw_path) if exists else None
            sha_ok = bool(expected_sha) and actual_sha == expected_sha
            size_ok = expected_bytes is None or (exists and raw_path.stat().st_size == int(expected_bytes))
            license_record = manifest.get("license") or {}
            assets.append({
                "asset_type": "BRONZE", "source_id": source_id,
                "dataset_id": manifest.get("dataset_id"),
                "component": record.get("component_name"),
                "manifest": manifest_path.relative_to(root).as_posix(),
                "raw_path": raw_path.relative_to(root).as_posix() if raw_path.is_relative_to(root) else str(raw_path),
                "raw_present": exists, "sha256": expected_sha or None,
                "sha256_pass": bool(sha_ok), "size_pass": bool(size_ok),
                "status": "ACQUIRED" if exists and sha_ok and size_ok else "HOLD",
                "license_status": license_record.get("status") if isinstance(license_record, dict) else None,
                "manifest_status": manifest.get("status") or manifest.get("execution_status"),
            })
    return assets
