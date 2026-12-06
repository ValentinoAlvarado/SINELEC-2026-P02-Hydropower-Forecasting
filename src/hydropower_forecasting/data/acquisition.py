"""Safe acquisition of explicitly configured source files."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AcquisitionError(RuntimeError):
    """A configured source cannot be acquired safely."""


def sha256_file(path: Path) -> str:
    """Compute SHA-256 with bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def acquire_source(
    source: dict[str, Any],
    raw_dir: str | Path,
    manifest_dir: str | Path,
    retries: int = 3,
    timeout: int = 45,
) -> dict[str, Any]:
    """Download one explicitly configured HTTPS source and record provenance.

    Required metadata: source_id, download_url, filename, allowed_hosts,
    institution, license and units. Optional auth uses a named environment
    variable as a Bearer token; credentials are never persisted.
    """
    required = (
        "source_id",
        "download_url",
        "filename",
        "allowed_hosts",
        "institution",
        "license",
        "units",
    )
    missing = [key for key in required if not source.get(key)]
    if missing:
        raise AcquisitionError("Missing source metadata: " + ", ".join(missing))
    license_value = str(source["license"]).strip().lower()
    if license_value in {"unknown", "not found", "not_found", "unspecified", "none", "hold"}:
        raise AcquisitionError(
            "A verified licence/terms statement is required; unresolved rights remain HOLD."
        )
    if not isinstance(source["units"], dict) or not source["units"]:
        raise AcquisitionError("units must be a non-empty variable-to-unit mapping.")
    url = str(source["download_url"])
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in set(source["allowed_hosts"]):
        raise AcquisitionError("URL must use HTTPS and an explicitly approved host.")
    name = Path(str(source["filename"]))
    if name.name != str(name) or name.name in {"", ".", ".."}:
        raise AcquisitionError("filename must be a basename.")
    raw, manifests = Path(raw_dir), Path(manifest_dir)
    raw.mkdir(parents=True, exist_ok=True)
    manifests.mkdir(parents=True, exist_ok=True)
    destination = raw / name.name
    expected = source.get("expected_sha256")
    if expected and (
        len(str(expected)) != 64
        or any(char not in "0123456789abcdefABCDEF" for char in str(expected))
    ):
        raise AcquisitionError("expected_sha256 must be a 64-character hexadecimal digest.")
    if destination.is_file():
        actual = sha256_file(destination)
        provenance_file = manifests / (str(source["source_id"]) + ".json")
        if expected:
            if actual.lower() != str(expected).lower():
                raise AcquisitionError("Existing original has a different hash; preserved.")
        elif provenance_file.is_file():
            try:
                prior = json.loads(provenance_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise AcquisitionError(
                    "Existing provenance manifest is unreadable; original preserved."
                ) from exc
            if prior.get("sha256") != actual or prior.get("source_url") != url:
                raise AcquisitionError(
                    "Existing file does not match its provenance manifest; preserved."
                )
        else:
            raise AcquisitionError(
                "Existing file has no expected hash or provenance manifest; "
                "cannot mark it valid, original preserved."
            )
        return {"status": "SKIPPED_VALID", "path": str(destination), "sha256": actual}
    request = urllib.request.Request(url, headers={"User-Agent": "SINELEC-P02/0.1"})
    auth_env = source.get("auth_env")
    if auth_env:
        token = os.environ.get(str(auth_env))
        if not token:
            raise AcquisitionError(f"Set environment variable {auth_env} for authentication.")
        request.add_header("Authorization", "Bearer " + token)
    temporary = destination.with_name(destination.name + ".part")
    last_error: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise AcquisitionError(f"Unexpected HTTP status {response.status}.")
                content_type = response.headers.get("Content-Type")
                expected_type = source.get("expected_content_type")
                if expected_type and not (content_type or "").lower().startswith(
                    str(expected_type).lower()
                ):
                    raise AcquisitionError(
                        "HTTP Content-Type does not match expected_content_type."
                    )
                etag = response.headers.get("ETag")
                last_modified = response.headers.get("Last-Modified")
                with temporary.open("wb") as stream:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        stream.write(chunk)
            if temporary.stat().st_size == 0:
                raise AcquisitionError("Downloaded file is empty.")
            actual = sha256_file(temporary)
            if expected and actual.lower() != str(expected).lower():
                raise AcquisitionError("Downloaded SHA-256 does not match expected_sha256.")
            temporary.replace(destination)
            metadata = {
                "source_id": source["source_id"],
                "institution": source["institution"],
                "source_url": url,
                "retrieved_at_utc": datetime.now(UTC).isoformat(),
                "source_version": source.get("source_version"),
                "license": source["license"],
                "source_timezone": source.get("source_timezone"),
                "units": source["units"],
                "filename": destination.name,
                "bytes": destination.stat().st_size,
                "sha256": actual,
                "http_status": 200,
                "content_type": content_type,
                "etag": etag,
                "last_modified": last_modified,
                "auth_env_used": bool(auth_env),
            }
            (manifests / (str(source["source_id"]) + ".json")).write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            return {"status": "DOWNLOADED", "path": str(destination), **metadata}
        except (OSError, urllib.error.URLError, TimeoutError, AcquisitionError) as exc:
            last_error = exc
            temporary.unlink(missing_ok=True)
            if isinstance(exc, AcquisitionError) and "SHA-256" in str(exc):
                break
            if attempt + 1 < max(1, retries):
                time.sleep(min(2**attempt, 8))
    raise AcquisitionError(
        f"Acquisition failed for {source['source_id']}: {last_error}"
    ) from last_error
