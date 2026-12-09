"""Stage already acquired MINEM/OSINERGMIN originals and build reusable static Silver.

This script never contacts external services. It searches existing restoration
folders/archives, verifies the five immutable originals against the committed
Actions artifact manifest, stages them under data/raw/external, writes the
ingestion summary expected by the existing Silver builder, and reuses Silver
when its input/output checksums still match.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.static_multisource_silver import (  # noqa: E402
    build_static_multisource_silver,
)

ARTIFACT_MANIFEST_DEFAULT = Path(
    "data/manifests/external/phase3_20261208_official_multisource_artifact.json"
)
RAW_DIR_DEFAULT = Path("data/raw/external")
SUMMARY_DEFAULT = Path("data/manifests/external/multisource_ingestion_summary.json")
SILVER_DIR_DEFAULT = Path("data/interim/external/silver")
DEFAULT_SEARCH_ROOTS = (
    "data/raw/external",
    "restore_phase3",
    "restore_minem_capacity",
    "integration-inspection",
    "integration-inspection.zip",
)

PRUNE_DIRS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "node_modules", ".idea",
}


class RestoreError(RuntimeError):
    """Existing acquired data could not be staged without ambiguity."""


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _walk_files(roots: Iterable[Path]) -> Iterable[Path]:
    seen: set[Path] = set()
    for root in roots:
        if root.is_file():
            resolved = root.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield root
            continue
        if not root.is_dir():
            continue
        for current, directories, filenames in os.walk(root):
            directories[:] = [name for name in directories if name not in PRUNE_DIRS]
            for filename in filenames:
                path = Path(current) / filename
                resolved = path.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    yield path


def _matching_disk_file(
    roots: list[Path], filename: str, expected_bytes: int, expected_sha256: str
) -> Path | None:
    files = list(_walk_files(roots))
    exact = [path for path in files if path.name.casefold() == filename.casefold()]
    remaining = [path for path in files if path not in exact]
    for path in exact + remaining:
        try:
            if path.stat().st_size != expected_bytes:
                continue
            if sha256_file(path) == expected_sha256:
                return path
        except OSError:
            continue
    return None


def _matching_zip_member(
    roots: list[Path], filename: str, expected_bytes: int, expected_sha256: str
) -> tuple[Path, str, bytes] | None:
    archives = [
        path for path in _walk_files(roots)
        if path.suffix.casefold() == ".zip"
    ]
    for archive in archives:
        try:
            with zipfile.ZipFile(archive) as zipped:
                members = [
                    item for item in zipped.infolist()
                    if not item.is_dir() and item.file_size == expected_bytes
                ]
                members.sort(
                    key=lambda item: (
                        Path(item.filename).name.casefold() != filename.casefold(),
                        item.filename.casefold(),
                    )
                )
                for member in members:
                    if Path(member.filename).name.casefold() != filename.casefold():
                        continue
                    with zipped.open(member) as stream:
                        payload = stream.read()
                    if len(payload) == expected_bytes and sha256_bytes(payload) == expected_sha256:
                        return archive, member.filename, payload
        except (OSError, zipfile.BadZipFile, RuntimeError):
            continue
    return None


def load_artifact_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(
            f"Committed provenance manifest is missing: {path}. "
            "Update the branch before running this script."
        )
    manifest = json.loads(path.read_text(encoding="utf-8"))
    files = manifest.get("source_files")
    if not isinstance(files, list) or len(files) != 5:
        raise RestoreError("Expected exactly five acquired MINEM/OSINERGMIN source records.")
    required = {"source_id", "filename", "bytes", "sha256", "path_in_artifact"}
    for record in files:
        missing = required - set(record)
        if missing:
            raise RestoreError(f"Artifact manifest record missing fields: {sorted(missing)}")
    return manifest


def stage_acquired_sources(
    artifact_manifest: dict[str, Any],
    *,
    search_roots: list[Path],
    raw_dir: Path,
) -> list[dict[str, Any]]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    staged_records: list[dict[str, Any]] = []
    failures: list[str] = []

    for record in artifact_manifest["source_files"]:
        filename = str(record["filename"])
        size = int(record["bytes"])
        digest = str(record["sha256"]).lower()
        destination = raw_dir / filename

        if destination.is_file():
            if destination.stat().st_size != size or sha256_file(destination) != digest:
                raise RestoreError(
                    f"Canonical RAW exists but does not match acquired checksum: {destination}. "
                    "It was not overwritten."
                )
            source_description = "CANONICAL_RAW_REUSED"
        else:
            source = _matching_disk_file(search_roots, filename, size, digest)
            payload: bytes | None = None
            if source is not None:
                payload = source.read_bytes()
                source_description = str(source)
            else:
                zipped = _matching_zip_member(search_roots, filename, size, digest)
                if zipped is not None:
                    archive, member_name, payload = zipped
                    source_description = f"{archive}!{member_name}"
            if payload is None:
                failures.append(
                    f"{filename} ({size} bytes, sha256={digest}) not found in existing local restores"
                )
                continue
            if len(payload) != size or sha256_bytes(payload) != digest:
                raise RestoreError(f"Checksum mismatch while staging {filename}.")
            destination.write_bytes(payload)
            source_description = f"STAGED_FROM:{source_description}"

        staged_records.append({
            "source_id": record["source_id"],
            "filename": filename,
            "bytes": size,
            "sha256": digest,
            "source_url": record.get("source_url"),
            "retrieved_at_utc": record.get("retrieved_at_utc"),
            "artifact_path": record["path_in_artifact"],
            "rights_status": record.get("rights_status"),
            "local_source": source_description,
            "status": "ACQUIRED_REUSED_NO_NETWORK",
        })

    if failures:
        raise RestoreError(
            "Some acquired files are not present locally; no network download was attempted:\n- "
            + "\n- ".join(failures)
        )
    return staged_records


def write_ingestion_summary(
    artifact_manifest: dict[str, Any],
    records: list[dict[str, Any]],
    destination: Path,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "overall_status": "PASS",
        "acquisition_mode": "RESTORED_FROM_EXISTING_VERIFIED_ARTIFACT",
        "artifact_name": artifact_manifest.get("storage", {}).get("artifact_name"),
        "artifact_id": artifact_manifest.get("storage", {}).get("artifact_id"),
        "artifact_sha256": artifact_manifest.get("storage", {}).get("archive_sha256"),
        "training_authorized": False,
        "forecasting_authorized": False,
        "results": [{"source": "MINEM_OSINERGMIN", "status": "PASS", "records": records}],
    }
    destination.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _silver_cache_valid(
    silver_dir: Path, records: list[dict[str, Any]]
) -> bool:
    manifest_path = silver_dir / "silver_manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_inputs = {
            item["source_id"]: item["sha256"] for item in records
        }
        if manifest.get("input_sha256_by_source_id") != expected_inputs:
            return False
        outputs = manifest.get("output_files", [])
        if not outputs:
            return False
        for record in outputs:
            path = silver_dir / str(record["file"])
            if (
                not path.is_file()
                or path.stat().st_size != int(record["bytes"])
                or sha256_file(path) != record["sha256"]
            ):
                return False
        return True
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return False


def run(
    *,
    artifact_manifest_path: Path,
    search_roots: list[Path],
    raw_dir: Path,
    summary_path: Path,
    silver_dir: Path,
    rebuild: bool = False,
) -> dict[str, Any]:
    artifact_manifest = load_artifact_manifest(artifact_manifest_path)
    records = stage_acquired_sources(
        artifact_manifest, search_roots=search_roots, raw_dir=raw_dir
    )
    write_ingestion_summary(artifact_manifest, records, summary_path)

    if not rebuild and _silver_cache_valid(silver_dir, records):
        return {
            "status": "REUSED_VALID_SILVER",
            "raw_files_verified": len(records),
            "raw_dir": raw_dir.as_posix(),
            "summary": summary_path.as_posix(),
            "silver_dir": silver_dir.as_posix(),
            "silver_outputs_reused": True,
            "network_requests": 0,
            "training_authorized": False,
        }

    if silver_dir.exists() and any(silver_dir.iterdir()) and not rebuild:
        existing_manifest = silver_dir / "silver_manifest.json"
        if not existing_manifest.is_file():
            raise RestoreError(
                f"Silver output directory is non-empty without a valid manifest: {silver_dir}. "
                "No files were overwritten. Inspect it before using --rebuild."
            )

    report = build_static_multisource_silver(
        raw_dir=raw_dir,
        acquisition_summary=summary_path,
        output_dir=silver_dir,
    )
    return {
        **report,
        "status": "SILVER_BUILT",
        "raw_dir": raw_dir.as_posix(),
        "summary": summary_path.as_posix(),
        "silver_dir": silver_dir.as_posix(),
        "network_requests": 0,
        "training_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-manifest", default=str(ARTIFACT_MANIFEST_DEFAULT))
    parser.add_argument("--raw-dir", default=str(RAW_DIR_DEFAULT))
    parser.add_argument("--summary", default=str(SUMMARY_DEFAULT))
    parser.add_argument("--silver-dir", default=str(SILVER_DIR_DEFAULT))
    parser.add_argument(
        "--search-dir", action="append", default=None,
        help="Existing local restore folder/archive to search; repeat to add roots.",
    )
    parser.add_argument(
        "--rebuild", action="store_true",
        help="Rebuild static Silver even when the checksum cache is valid.",
    )
    args = parser.parse_args()

    artifact_path = Path(args.artifact_manifest)
    raw_dir = Path(args.raw_dir)
    summary_path = Path(args.summary)
    silver_dir = Path(args.silver_dir)
    roots = [Path(item) for item in (
        args.search_dir if args.search_dir is not None else DEFAULT_SEARCH_ROOTS
    )]
    roots = [root if root.is_absolute() else ROOT / root for root in roots]
    if not artifact_path.is_absolute():
        artifact_path = ROOT / artifact_path
    if not raw_dir.is_absolute():
        raw_dir = ROOT / raw_dir
    if not summary_path.is_absolute():
        summary_path = ROOT / summary_path
    if not silver_dir.is_absolute():
        silver_dir = ROOT / silver_dir

    try:
        report = run(
            artifact_manifest_path=artifact_path,
            search_roots=roots,
            raw_dir=raw_dir,
            summary_path=summary_path,
            silver_dir=silver_dir,
            rebuild=args.rebuild,
        )
    except (OSError, KeyError, ValueError, RestoreError) as exc:
        report = {
            "status": "BLOCKED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "network_requests": 0,
            "training_authorized": False,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
