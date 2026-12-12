"""Restore the latest successful P02 source artifacts from GitHub Actions.

The script downloads only the existing build artifacts. It never triggers a new
source acquisition. Files are checksum-compared before replacement; conflicting
local RAW files stop the run unless --overwrite is explicitly provided.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPOSITORY = "ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting"
DEFAULT_BRANCH = "feature/coes-meter-export-ingestion-gate"
API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
VERIFIED_REFRESHABLE_DERIVED_PATHS = {
    "data/interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_aois.geojson",
    "data/interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_catalog.csv",
    "data/manifests/ana/ana_hydrographic_units_manifest.json",
}


class ArtifactRestoreError(RuntimeError):
    """A GitHub artifact could not be safely located, downloaded, or restored."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    executable = shutil.which("gh")
    if executable:
        result = subprocess.run(
            [executable, "auth", "token"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise ArtifactRestoreError(
        "No GitHub token found. Run 'gh auth login' and retry, or set "
        "$env:GITHUB_TOKEN = gh auth token. A token with Actions: read is required."
    )


class GitHubActionsClient:
    def __init__(self, repository: str, token: str, timeout: int = 120):
        self.repository = repository
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "SINELEC-P02-local-artifact-restorer/1.0",
        })

    def get_json(self, endpoint: str) -> dict[str, Any]:
        url = endpoint if endpoint.startswith("https://") else f"{API_ROOT}{endpoint}"
        response = self.session.get(url, timeout=self.timeout)
        if response.status_code == 404:
            raise ArtifactRestoreError(
                f"GitHub API resource not found: {url}. Check repository, workflow filename and permissions."
            )
        if response.status_code in (401, 403):
            raise ArtifactRestoreError(
                f"GitHub API denied access ({response.status_code}) for {url}. "
                "Verify that the token has Actions: read and repository access."
            )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ArtifactRestoreError(f"Unexpected GitHub API response from {url}.")
        return payload

    def list_runs(self, workflow_file: str, branch: str) -> list[dict[str, Any]]:
        endpoint = (
            f"/repos/{self.repository}/actions/workflows/{workflow_file}/runs"
            f"?branch={branch}&status=completed&per_page=100"
        )
        payload = self.get_json(endpoint)
        return [
            run for run in payload.get("workflow_runs", [])
            if run.get("conclusion") == "success"
        ]

    def list_artifacts(self, run_id: int) -> list[dict[str, Any]]:
        endpoint = f"/repos/{self.repository}/actions/runs/{run_id}/artifacts?per_page=100"
        return self.get_json(endpoint).get("artifacts", [])

    def latest_artifact(
        self,
        workflow_file: str,
        branch: str,
        artifact_prefix: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        for run in self.list_runs(workflow_file, branch):
            run_id = int(run["id"])
            candidates = [
                artifact for artifact in self.list_artifacts(run_id)
                if str(artifact.get("name", "")).startswith(artifact_prefix)
                and not artifact.get("expired", False)
            ]
            if candidates:
                candidates.sort(key=lambda item: item.get("created_at", ""), reverse=True)
                return run, candidates[0]
        raise ArtifactRestoreError(
            f"No unexpired successful artifact beginning {artifact_prefix!r} "
            f"was found in workflow {workflow_file!r} on {branch!r}."
        )

    def download_artifact(self, artifact_id: int, destination: Path) -> dict[str, Any]:
        url = f"{API_ROOT}/repos/{self.repository}/actions/artifacts/{artifact_id}/zip"
        destination.parent.mkdir(parents=True, exist_ok=True)
        response = self.session.get(url, stream=True, allow_redirects=True, timeout=self.timeout)
        if response.status_code == 410:
            raise ArtifactRestoreError(f"Artifact {artifact_id} has expired.")
        response.raise_for_status()
        total = 0
        with destination.open("wb") as stream:
            for chunk in response.iter_content(chunk_size=8 * 1024 * 1024):
                if chunk:
                    stream.write(chunk)
                    total += len(chunk)
        if total == 0:
            raise ArtifactRestoreError(f"Artifact {artifact_id} downloaded as an empty file.")
        return {"downloaded_bytes": total, "url_host": urlparse(response.url).netloc}


def _allowed_member(name: str, prefixes: tuple[str, ...]) -> str | None:
    normalized = name.replace("\\", "/").lstrip("/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part in ("..", "") for part in path.parts):
        raise ArtifactRestoreError(f"Unsafe ZIP member path rejected: {name!r}")
    if len(path.parts) < 2:
        return None
    if not any(normalized.startswith(prefix) for prefix in prefixes):
        return None
    top = path.parts[0]
    if top not in {"raw", "interim", "manifests"}:
        return None
    # Actions artifacts retain the repository's data/ subtree without its leading data/.
    return str(Path("data", *path.parts))


def _file_sha256(path: Path) -> str:
    return sha256_file(path)


def restore_archive(
    archive_path: Path,
    root: Path,
    *,
    prefixes: tuple[str, ...],
    overwrite: bool = False,
) -> dict[str, Any]:
    """Restore safely, preserving local derived-file conflicts and preflighting RAW conflicts."""
    restored: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    backed_up_replacements: list[dict[str, Any]] = []
    total_uncompressed = 0
    root = root.resolve()

    with zipfile.ZipFile(archive_path, "r") as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise ArtifactRestoreError(f"ZIP integrity test failed at {bad_member!r}.")

        members: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        fatal_raw_conflicts: list[dict[str, str]] = []
        for info in archive.infolist():
            if info.is_dir():
                continue
            relative = _allowed_member(info.filename, prefixes)
            if relative is None:
                continue
            if relative in seen_paths:
                raise ArtifactRestoreError(
                    f"Duplicate ZIP member maps to the same destination: {relative!r}."
                )
            seen_paths.add(relative)
            unix_mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(unix_mode):
                raise ArtifactRestoreError(f"Symbolic link in artifact rejected: {info.filename!r}")
            target = (root / relative).resolve()
            if not target.is_relative_to(root):
                raise ArtifactRestoreError(f"ZIP member escaped repository root: {info.filename!r}")
            total_uncompressed += int(info.file_size)

            incoming_digest = hashlib.sha256()
            with archive.open(info, "r") as source:
                for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    incoming_digest.update(chunk)
            incoming_hash = incoming_digest.hexdigest()

            disposition = "RESTORE"
            existing_hash = None
            backup_relative = None
            normalized_relative = relative.replace("\\", "/")
            if target.is_file():
                existing_hash = _file_sha256(target)
                if existing_hash == incoming_hash:
                    disposition = "IDENTICAL"
                    skipped.append({
                        "path": relative,
                        "bytes": int(info.file_size),
                        "sha256": incoming_hash,
                        "reason": "IDENTICAL_FILE_ALREADY_PRESENT",
                    })
                elif not overwrite and normalized_relative.startswith("data/raw/"):
                    fatal_raw_conflicts.append({
                        "path": relative,
                        "existing_sha256": existing_hash,
                        "artifact_sha256": incoming_hash,
                    })
                elif (
                    not overwrite
                    and normalized_relative in VERIFIED_REFRESHABLE_DERIVED_PATHS
                ):
                    disposition = "REFRESH_WITH_BACKUP"
                    backup_name = (
                        normalized_relative.replace("/", "__")
                        + f".sha256-{existing_hash[:12]}.backup"
                    )
                    backup_relative = (
                        Path("outputs/p02_local_data_pipeline/artifact_conflict_backups")
                        / backup_name
                    )
                elif not overwrite:
                    disposition = "LOCAL_CONFLICT"
                    conflicts.append({
                        "path": relative,
                        "bytes": int(info.file_size),
                        "existing_sha256": existing_hash,
                        "artifact_sha256": incoming_hash,
                        "resolution": "LOCAL_FILE_PRESERVED_ARTIFACT_MEMBER_SKIPPED",
                    })

            members.append({
                "info": info,
                "relative": relative,
                "target": target,
                "sha256": incoming_hash,
                "existing_sha256": existing_hash,
                "backup_relative": str(backup_relative) if backup_relative else None,
                "disposition": disposition,
            })

        # A conflicting source-native RAW file invalidates this archive restore.
        # Detect it before writing any other member so a failed restore is atomic.
        if fatal_raw_conflicts:
            details = json.dumps(fatal_raw_conflicts, ensure_ascii=False)
            raise ArtifactRestoreError(
                "Artifact conflicts with local immutable RAW originals: "
                + details
                + ". No files from this archive were restored."
            )

        for item in members:
            if item["disposition"] in {"IDENTICAL", "LOCAL_CONFLICT"}:
                continue
            info = item["info"]
            relative = item["relative"]
            target = item["target"]
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".restore", dir=target.parent
            )
            temporary = Path(tmp_name)
            digest = hashlib.sha256()
            copied = 0
            try:
                with os.fdopen(fd, "wb") as destination, archive.open(info, "r") as source:
                    while True:
                        chunk = source.read(8 * 1024 * 1024)
                        if not chunk:
                            break
                        destination.write(chunk)
                        digest.update(chunk)
                        copied += len(chunk)
                if copied != int(info.file_size):
                    raise ArtifactRestoreError(
                        f"Uncompressed size mismatch for {info.filename}: "
                        f"{copied} != {info.file_size}"
                    )
                incoming_hash = digest.hexdigest()
                if incoming_hash != item["sha256"]:
                    raise ArtifactRestoreError(
                        f"ZIP member changed between preflight and restore: {relative}"
                    )
                backup_path = None
                if target.exists() and not overwrite:
                    # Never replace a file that changed after preflight.
                    current_hash = _file_sha256(target)
                    expected_existing_hash = item.get("existing_sha256")
                    if current_hash != (expected_existing_hash or incoming_hash):
                        conflicts.append({
                            "path": relative,
                            "bytes": copied,
                            "existing_sha256": current_hash,
                            "artifact_sha256": incoming_hash,
                            "resolution": "CONCURRENT_LOCAL_FILE_PRESERVED_ARTIFACT_MEMBER_SKIPPED",
                        })
                        continue
                    if item["disposition"] == "REFRESH_WITH_BACKUP":
                        backup_path = root / str(item["backup_relative"])
                        backup_path.parent.mkdir(parents=True, exist_ok=True)
                        if backup_path.exists():
                            if _file_sha256(backup_path) != expected_existing_hash:
                                raise ArtifactRestoreError(
                                    f"Backup path already exists with different content: {backup_path}"
                                )
                        else:
                            shutil.copy2(target, backup_path)
                            if _file_sha256(backup_path) != expected_existing_hash:
                                raise ArtifactRestoreError(
                                    f"Preservation backup failed SHA-256 verification: {backup_path}"
                                )
                        backed_up_replacements.append({
                            "path": relative,
                            "backup_path": str(backup_path.relative_to(root)),
                            "backup_sha256": expected_existing_hash,
                            "artifact_sha256": incoming_hash,
                            "resolution": "LOCAL_DERIVED_FILE_BACKED_UP_AND_REFRESHED_FROM_VERIFIED_ARTIFACT",
                        })
                os.replace(temporary, target)
                restored.append({
                    "path": relative,
                    "bytes": copied,
                    "sha256": incoming_hash,
                    "status": "RESTORED",
                    "backup_path": (
                        str(backup_path.relative_to(root)) if backup_path else None
                    ),
                })
            finally:
                temporary.unlink(missing_ok=True)

    return {
        "restored_file_count": len(restored),
        "identical_file_count": len(skipped),
        "conflict_file_count": len(conflicts),
        "backed_up_replacement_count": len(backed_up_replacements),
        "uncompressed_bytes": total_uncompressed,
        "restored": restored,
        "skipped_identical": skipped,
        "conflicts": conflicts,
        "backed_up_replacements": backed_up_replacements,
    }

def restore_latest_p02_artifacts(
    *,
    repository: str = DEFAULT_REPOSITORY,
    branch: str = DEFAULT_BRANCH,
    output_root: Path = ROOT,
    keep_archives: bool = False,
    overwrite: bool = False,
    timeout: int = 120,
) -> dict[str, Any]:
    output_root = output_root.expanduser().resolve()
    token = _github_token()
    client = GitHubActionsClient(repository, token, timeout=timeout)
    specifications = [
        {
            "key": "central",
            "workflow": "p02-central-acquisition-plan.yml",
            "prefix": "p02-central-acquisition-plan-",
            "member_prefixes": ("raw/", "interim/", "manifests/"),
        },
        {
            "key": "piscop_v3",
            "workflow": "p02-public-hydromet-parallel.yml",
            "prefix": "p02-piscop-v3-",
            "member_prefixes": ("raw/pisco/", "manifests/pisco/"),
        },
        {
            "key": "pisco_arnovic_v1_1",
            "workflow": "p02-public-hydromet-parallel.yml",
            "prefix": "p02-pisco-arnovic-v1-1-",
            "member_prefixes": ("raw/pisco_arnovic_v1_1/", "manifests/pisco_arnovic/"),
        },
    ]
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "repository": repository,
        "branch": branch,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "artifact_sources": {},
        "training_authorized": False,
        "gold_authorized": False,
    }
    archive_dir = output_root / "outputs" / "p02_local_data_pipeline" / "artifact_cache"
    archive_dir.mkdir(parents=True, exist_ok=True)
    # Keep large temporary ZIPs on the repository volume whose free space was
    # checked by the orchestrator, not on an unrelated system TEMP drive.
    with tempfile.TemporaryDirectory(
        prefix="p02_artifact_restore_", dir=archive_dir
    ) as temporary_dir:
        temp_root = Path(temporary_dir)
        for item in specifications:
            try:
                run, artifact = client.latest_artifact(
                    item["workflow"], branch, item["prefix"]
                )
                artifact_id = int(artifact["id"])
                archive_path = (
                    archive_dir / f"{artifact['name']}-{artifact_id}.zip"
                    if keep_archives else temp_root / f"{artifact_id}.zip"
                )
                download = client.download_artifact(artifact_id, archive_path)
                restored = restore_archive(
                    archive_path,
                    output_root,
                    prefixes=item["member_prefixes"],
                    overwrite=overwrite,
                )
                report["artifact_sources"][item["key"]] = {
                    "status": (
                        "RESTORED_WITH_LOCAL_CONFLICTS"
                        if restored["conflict_file_count"]
                        else "RESTORED_WITH_BACKUPS"
                        if restored.get("backed_up_replacement_count", 0)
                        else "RESTORED"
                    ),
                    "workflow": item["workflow"],
                    "run_id": int(run["id"]),
                    "run_head_sha": run.get("head_sha"),
                    "run_created_at": run.get("created_at"),
                    "artifact_id": artifact_id,
                    "artifact_name": artifact["name"],
                    "artifact_size_bytes": int(artifact.get("size_in_bytes", 0)),
                    "artifact_expires_at": artifact.get("expires_at"),
                    "download": download,
                    **restored,
                }
                if not keep_archives:
                    archive_path.unlink(missing_ok=True)
            except Exception as exc:
                report["artifact_sources"][item["key"]] = {
                    "status": "FAILED",
                    "workflow": item["workflow"],
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
                report.setdefault("errors", []).append({
                    "artifact_source": item["key"],
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })

    source_results = list(report["artifact_sources"].values())
    failed_count = sum(value.get("status") == "FAILED" for value in source_results)
    conflict_count = sum(int(value.get("conflict_file_count", 0)) for value in source_results)
    backed_up_replacement_count = sum(
        int(value.get("backed_up_replacement_count", 0)) for value in source_results
    )
    restored_count = sum(
        int(value.get("restored_file_count", 0))
        + int(value.get("identical_file_count", 0))
        for value in source_results
    )
    report["summary"] = {
        "artifact_source_count": len(source_results),
        "failed_artifact_sources": failed_count,
        "local_conflicting_files_preserved": conflict_count,
        "derived_files_backed_up_and_refreshed": backed_up_replacement_count,
        "restored_or_identical_files": restored_count,
    }
    report["status"] = (
        "PARTIAL_FAILURES"
        if failed_count
        else "RESTORED_WITH_LOCAL_CONFLICTS"
        if conflict_count
        else "RESTORED_WITH_BACKUPS"
        if backed_up_replacement_count
        else "RESTORED"
        if restored_count
        else "NO_DATA_RESTORED"
    )

    report_path = output_root / "outputs" / "p02_local_data_pipeline" / "artifact_restore_manifest.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"status": report["status"], "report": str(report_path), "artifact_sources": report["artifact_sources"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY)
    parser.add_argument("--branch", default=DEFAULT_BRANCH)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--keep-archives", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = restore_latest_p02_artifacts(
            repository=args.repository,
            branch=args.branch,
            output_root=args.root,
            timeout=args.timeout,
            keep_archives=args.keep_archives,
            overwrite=args.overwrite,
        )
    except Exception as exc:
        print(json.dumps({
            "status": "RESTORE_FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "training_authorized": False,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in {
        "RESTORED", "RESTORED_WITH_LOCAL_CONFLICTS", "RESTORED_WITH_BACKUPS"
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
