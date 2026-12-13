"""Acquire official SENAMHI PISCOp v3.0 daily precipitation with fail-closed provenance gates."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

ARTICLE_ID = 32411886
ARTICLE_API = f"https://api.figshare.com/v2/articles/{ARTICLE_ID}"
DOI_PREFIX = f"10.6084/m9.figshare.{ARTICLE_ID}"
RECORD_URL = "https://doi.org/10.6084/m9.figshare.32411886.v2"
FILE_NAME = "PISCOp_d.nc"
EXPECTED_START, EXPECTED_END = "1981-01-01", "2025-12-31"
EXPECTED_TIME_COUNT = 16_436
# The PISCOp Figshare item API currently returns no licence fields. Figshare's
# published copyright policy makes CC0 the default for datasets unless the depositor
# chooses another licence. The manifest records this as a policy fallback, not as an
# explicit per-record licence declaration.
ALLOWED_LICENSES = {
    "https://creativecommons.org/licenses/by/4.0/",
    "http://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://www.gnu.org/licenses/gpl-3.0.html/",
}


class AcquisitionError(RuntimeError):
    """A source, licence, metadata, or integrity gate failed."""


def digest(path: Path, algorithm: str) -> str:
    hasher = hashlib.new(algorithm, usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def resolve_license(
    article: dict[str, Any],
    version_metadata: dict[str, Any],
    session: requests.Session,
) -> dict[str, str]:
    name = ""
    url = ""
    license_id: Any = None
    for metadata in (article, version_metadata):
        raw = metadata.get("license")
        if isinstance(raw, dict):
            name = name or str(raw.get("name") or "")
            url = url or str(raw.get("url") or "")
            license_id = license_id or raw.get("value")
        elif isinstance(raw, int) or (isinstance(raw, str) and raw.isdigit()):
            license_id = license_id or raw
            name = name or str(raw)
        elif isinstance(raw, str):
            name = name or raw
        url = url or str(metadata.get("license_url") or "")
        license_id = license_id or metadata.get("license_id")

    if not url and license_id is not None:
        response = session.get("https://api.figshare.com/v2/licenses", timeout=30)
        response.raise_for_status()
        match = next(
            (item for item in response.json() if str(item.get("value")) == str(license_id)),
            None,
        )
        if match:
            name = str(match.get("name") or name)
            url = str(match.get("url") or "")

    normalized_url = url.rstrip("/") + "/" if url else ""
    if normalized_url in ALLOWED_LICENSES:
        return {
            "name": name,
            "url": url,
            "status": "VERIFIED_FROM_FIGSHARE_RECORD",
            "basis": "FIGSHARE_ARTICLE_OR_VERSION_LICENSE_METADATA",
            "explicit_record_license": True,
            "policy_reference": "",
        }

    if not normalized_url and license_id is None and not name:
        # Figshare's published policy states that CC0 is the platform default
        # unless the depositor chooses another licence. The item API for this
        # PISCOp record currently returns no licence fields, so record this
        # platform-policy fallback explicitly rather than pretending the
        # record contains a file-level licence.
        return {
            "name": "CC0 1.0 Universal (Figshare platform default-policy fallback)",
            "url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "status": "INFERRED_FROM_FIGSHARE_DEFAULT_POLICY",
            "basis": "FIGSHARE_PLATFORM_DEFAULT_LICENSE_POLICY",
            "explicit_record_license": False,
            "policy_reference": "https://info.figshare.com/user-guide/figshare-policies/",
        }

    raise AcquisitionError(
        "Figshare article/version exposes a non-allowlisted or conflicting file licence: "
        f"name={name!r}, url={url!r}, license_id={license_id!r}. "
        "No data bytes were downloaded; inspect source rights with SENAMHI/Figshare."
    )


def resolve_file(article: dict[str, Any]) -> dict[str, Any]:
    title, doi = str(article.get("title") or ""), str(article.get("doi") or "")
    if "PISCO" not in title.upper() or DOI_PREFIX not in doi:
        raise AcquisitionError(f"Unexpected Figshare identity: {title!r}; {doi!r}")
    matches = [
        item for item in article.get("files", [])
        if str(item.get("name", "")).casefold() == FILE_NAME.casefold()
    ]
    if len(matches) != 1:
        raise AcquisitionError(f"Expected exactly one {FILE_NAME}; found {len(matches)}.")
    record = matches[0]
    url = str(record.get("download_url") or "")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise AcquisitionError("Figshare did not expose a valid HTTPS file URL.")
    expected_md5 = str(record.get("computed_md5") or record.get("supplied_md5") or "").lower()
    expected_size = int(record.get("size") or 0)
    if len(expected_md5) != 32 or expected_size <= 0:
        raise AcquisitionError("Figshare file metadata has no verifiable MD5/byte size.")
    return {
        "file_id": record.get("id"),
        "url": url,
        "expected_md5": expected_md5,
        "expected_size": expected_size,
    }


def inspect_netcdf(path: Path) -> dict[str, Any]:
    try:
        from netCDF4 import Dataset, num2date
    except ImportError as exc:
        raise AcquisitionError("Install netCDF4>=1.7.2 before PISCO acquisition.") from exc
    with Dataset(path, mode="r") as dataset:
        # Some PISCOp NetCDF builds store the temporal stack as an unnamed z
        # dimension and omit CF "units since ..." time metadata. The SENAMHI
        # product catalogue declares 16,436 daily layers for 1981-2025, and
        # the rpisco reader applies exactly this declared period/layer-count
        # fallback when terra reports no time attribute.
        coordinates = [
            (name, variable)
            for name, variable in dataset.variables.items()
            if variable.ndim == 1 and " since " in str(getattr(variable, "units", "")).lower()
        ]
        variables = [
            {
                "name": name,
                "units": str(getattr(variable, "units", "")),
                "long_name": str(getattr(variable, "long_name", "")),
                "dimensions": list(variable.dimensions),
                "shape": list(variable.shape),
            }
            for name, variable in dataset.variables.items()
            if variable.ndim >= 3
        ]
        if not variables:
            raise AcquisitionError("NetCDF contains no 3-D gridded precipitation variable.")

        if len(coordinates) == 1:
            time_name, time_variable = coordinates[0]
            units = str(time_variable.units)
            calendar = str(getattr(time_variable, "calendar", "standard"))
            dates = [
                value.strftime("%Y-%m-%d")
                for value in num2date(
                    time_variable[:], units, calendar=calendar,
                    only_use_cftime_datetimes=True,
                )
            ]
            time_basis = "CF_TIME_COORDINATE"
            time_count = len(dates)
            if time_count != EXPECTED_TIME_COUNT:
                raise AcquisitionError(
                    f"Unexpected PISCOp time count: {time_count}; expected {EXPECTED_TIME_COUNT}."
                )
            for item in variables:
                if time_name not in item["dimensions"]:
                    raise AcquisitionError(
                        f"Gridded variable {item['name']!r} does not use CF time dimension {time_name!r}."
                    )
        elif len(coordinates) == 0:
            candidates = [
                (name, len(dimension))
                for name, dimension in dataset.dimensions.items()
                if len(dimension) == EXPECTED_TIME_COUNT
            ]
            if len(candidates) != 1:
                raise AcquisitionError(
                    "NetCDF has no CF time coordinate and the declared daily layer axis is "
                    f"ambiguous: candidates={candidates!r}."
                )
            time_name, time_count = candidates[0]
            if not any(time_name in item["dimensions"] for item in variables):
                raise AcquisitionError(
                    f"Declared daily layer dimension {time_name!r} is not present in a gridded variable."
                )
            units = ""
            calendar = ""
            start_date = datetime.strptime(EXPECTED_START, "%Y-%m-%d").date()
            dates = [
                (start_date + timedelta(days=index)).isoformat()
                for index in range(EXPECTED_TIME_COUNT)
            ]
            time_basis = "FIGSHARE_SENAMHI_PRODUCT_CATALOGUE_LAYER_COUNT_FALLBACK"
        else:
            raise AcquisitionError(
                f"Expected at most one CF time coordinate; found {[name for name, _ in coordinates]}."
            )

        if not dates or dates[0] != EXPECTED_START or dates[-1] != EXPECTED_END:
            raise AcquisitionError(f"Unexpected PISCO coverage: {dates[:1]}..{dates[-1:]}.")
        parsed = [datetime.strptime(value, "%Y-%m-%d").date() for value in dates]
        duplicate_count = len(parsed) - len(set(parsed))
        non_daily_steps = sum(
            (right - left).days != 1 for left, right in zip(parsed, parsed[1:])
        )
        if duplicate_count or non_daily_steps:
            raise AcquisitionError(
                f"Time coordinate is not continuous daily: duplicates={duplicate_count}, "
                f"non_daily_steps={non_daily_steps}."
            )
        return {
            "time_coordinate": time_name,
            "time_units": units,
            "calendar": calendar,
            "time_axis_basis": time_basis,
            "time_count": time_count,
            "received_start": dates[0],
            "received_end": dates[-1],
            "duplicate_time_count": duplicate_count,
            "non_daily_step_count": non_daily_steps,
            "dimensions": {name: len(value) for name, value in dataset.dimensions.items()},
            "variables": variables,
            "spatial_missingness_scanned": False,
        }

def _archive_valid_prior_release(
    destination: Path,
    manifest_path: Path,
    *,
    raw_dir: Path,
    manifest_dir: Path,
) -> dict[str, Any]:
    """Move a checksum-valid prior Figshare edition into immutable history."""
    if not destination.is_file() or not manifest_path.is_file():
        raise AcquisitionError(
            "PISCO RAW/manifest pair is incomplete; refusing to refresh an orphaned artifact."
        )
    try:
        old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        old_raw = old_manifest.get("raw") or {}
        valid = (
            old_manifest.get("dataset_id") == "senamhi_piscop_v3_daily_precipitation"
            and old_raw.get("bytes") == destination.stat().st_size
            and old_raw.get("md5") == digest(destination, "md5")
            and old_raw.get("sha256") == digest(destination, "sha256")
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise AcquisitionError("Cannot validate the prior PISCO release for safe archiving.") from exc
    if not valid:
        raise AcquisitionError(
            "Prior PISCO RAW does not match its own manifest; the file was preserved and not refreshed."
        )

    old_version = str(old_manifest.get("figshare_version") or "unknown")
    old_file_id = str(old_manifest.get("figshare_file_id") or "unknown")
    run_stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    archive_id = f"figshare-v{old_version}-file-{old_file_id}-{run_stamp}"
    raw_archive_dir = raw_dir / "history" / archive_id
    manifest_archive_dir = manifest_dir / "history"
    raw_archive_dir.mkdir(parents=True, exist_ok=False)
    manifest_archive_dir.mkdir(parents=True, exist_ok=True)
    archived_raw = raw_archive_dir / destination.name
    archived_manifest = manifest_archive_dir / f"piscop_v3_daily_{archive_id}.json"
    status_path = manifest_dir / "acquisition_status.json"
    archived_status = None
    if status_path.is_file():
        try:
            old_status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise AcquisitionError(
                "Prior PISCO acquisition status is unreadable; refusing to archive the release."
            ) from exc
        status_sha = str(old_status.get("sha256") or "")
        if status_sha and status_sha != str(old_raw.get("sha256") or ""):
            raise AcquisitionError(
                "Prior PISCO status file SHA-256 differs from its RAW manifest; "
                "preserving every existing file and refusing refresh."
            )
        archived_status = manifest_archive_dir / f"acquisition_status_{archive_id}.json"

    # os.replace is atomic on the same filesystem; all previous provenance is retained.
    os.replace(destination, archived_raw)
    os.replace(manifest_path, archived_manifest)
    if archived_status is not None:
        os.replace(status_path, archived_status)
    return {
        "archive_id": archive_id,
        "previous_figshare_version": old_version,
        "previous_figshare_file_id": old_file_id,
        "raw_archive_path": archived_raw.as_posix(),
        "manifest_archive_path": archived_manifest.as_posix(),
        "status_archive_path": archived_status.as_posix() if archived_status else None,
        "raw_sha256": digest(archived_raw, "sha256"),
        "archived_at_utc": datetime.now(UTC).isoformat(),
    }


def acquire(
    raw_dir: Path, manifest_dir: Path, *, refresh: bool = False
) -> dict[str, Any]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "SINELEC-P02-phase3-acquisition"
    response = session.get(ARTICLE_API, timeout=60)
    response.raise_for_status()
    article = response.json()
    version = article.get("version")
    version_metadata: dict[str, Any] = {}
    if version is not None:
        version_response = session.get(f"{ARTICLE_API}/versions/{version}", timeout=60)
        version_response.raise_for_status()
        version_metadata = version_response.json()
    license_info = resolve_license(article, version_metadata, session)
    file_info = resolve_file(article)
    acquisition_code_sha256 = digest(Path(__file__).resolve(), "sha256")
    acquisition_contract_version = "1.1.0"

    destination = raw_dir / "PISCOp_d_v3.0_1981-2025.nc"
    manifest_path = manifest_dir / "piscop_v3_daily.json"
    status_path = manifest_dir / "acquisition_status.json"
    archived_previous_release = None
    if destination.exists() or manifest_path.exists():
        if not destination.is_file() or not manifest_path.is_file():
            raise AcquisitionError(
                "PISCO RAW/manifest cache is incomplete; preserving existing files and refusing refresh."
            )
        try:
            cached = json.loads(manifest_path.read_text(encoding="utf-8"))
            cached_raw = cached.get("raw") or {}
            cache_valid = (
                cached.get("dataset_id") == "senamhi_piscop_v3_daily_precipitation"
                and cached.get("figshare_file_id") == file_info["file_id"]
                and cached.get("figshare_doi") == article.get("doi")
                and cached.get("figshare_version") == article.get("version")
                and cached.get("license") == license_info
                and cached_raw.get("bytes") == destination.stat().st_size
                and cached_raw.get("md5") == file_info["expected_md5"]
                and cached_raw.get("sha256") == digest(destination, "sha256")
                and cached.get("coverage", {}).get("received_start") == EXPECTED_START
                and cached.get("coverage", {}).get("received_end") == EXPECTED_END
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            cache_valid, cached = False, {}
        if cache_valid:
            cached["execution_status"] = "REUSED_VALID_CACHE"
            return cached
        if not refresh:
            raise AcquisitionError(
                "PISCO RAW/manifest is valid only for a different or older Figshare edition. "
                "The immutable file was preserved. Re-run with --refresh to archive the prior "
                "checksum-verified edition and acquire the current one."
            )
        archived_previous_release = _archive_valid_prior_release(
            destination, manifest_path, raw_dir=raw_dir, manifest_dir=manifest_dir
        )
    if not destination.exists():
        with tempfile.NamedTemporaryFile(dir=raw_dir, suffix=".part", delete=False) as temp:
            partial = Path(temp.name)
        try:
            with session.get(file_info["url"], stream=True, timeout=180) as download:
                download.raise_for_status()
                with partial.open("wb") as output:
                    for chunk in download.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            output.write(chunk)
            if partial.stat().st_size != file_info["expected_size"]:
                raise AcquisitionError("Downloaded PISCO size differs from Figshare metadata.")
            if digest(partial, "md5") != file_info["expected_md5"]:
                raise AcquisitionError("Downloaded PISCO MD5 differs from Figshare metadata.")
            inspect_netcdf(partial)
            os.replace(partial, destination)
        finally:
            if partial.exists():
                partial.unlink()

    coverage = inspect_netcdf(destination)
    sha256 = digest(destination, "sha256")
    manifest = {
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "source_id": "senamhi_piscop_v3_daily_precipitation",
        "acquisition_code_sha256": acquisition_code_sha256,
        "acquisition_contract_version": acquisition_contract_version,
        "provider": "SENAMHI / Figshare",
        "product": "PISCOp v3.0 daily precipitation",
        "source_record_url": RECORD_URL,
        "official_portal": "https://observatorio.senamhi.gob.pe/investigadores/descarga-pisco",
        "download_url": file_info["url"],
        "figshare_file_id": file_info["file_id"],
        "figshare_doi": article.get("doi"),
        "figshare_version": article.get("version"),
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "archived_previous_release": archived_previous_release,
        "requested_period": {"start": EXPECTED_START, "end": EXPECTED_END},
        "coverage": coverage,
        "spatial_support": "national/transboundary gridded coverage; not station observations",
        "station_count_in_download": 0,
        "license": license_info,
        "raw": {
            "filename": destination.name,
            "relative_path": destination.as_posix(),
            "bytes": destination.stat().st_size,
            "md5": digest(destination, "md5"),
            "sha256": sha256,
        },
        "temporal_availability": {
            "event_time": "NetCDF time coordinate",
            "available_at": None,
            "availability_status": "HISTORICAL_PRODUCT_VINTAGE_NOT_VERIFIED",
            "causal_backtest_status": "HOLD",
        },
        "quality": {
            "time_axis_status": "PASS",
            "spatial_missingness": "NOT_SCANNED",
            "unit_conversion": "NONE",
            "silver_status": "HOLD_AOI_AND_HYDROGRAPHIC_CROSSWALK_REQUIRED",
        },
    }
    manifest["execution_status"] = "BUILT"
    temporary_manifest = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    temporary_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary_manifest, manifest_path)
    temporary_status = status_path.with_suffix(status_path.suffix + ".tmp")
    temporary_status.write_text(
        json.dumps({
            "status": "ACQUIRED_BRONZE", "sha256": sha256, "silver_status": "HOLD"
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_status, status_path)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/pisco"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/pisco"))
    parser.add_argument(
        "--refresh", action="store_true",
        help="When Figshare has a new edition, archive the checksum-valid prior release before acquiring it.",
    )
    args = parser.parse_args()
    try:
        result = acquire(args.raw_dir, args.manifest_dir, refresh=args.refresh)
    except Exception as exc:
        args.manifest_dir.mkdir(parents=True, exist_ok=True)
        (args.manifest_dir / "acquisition_status.json").write_text(
            json.dumps({
                "status": "BLOCKED_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_written": False,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"PISCO failed closed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "ACQUIRED_BRONZE",
        "execution_status": result.get("execution_status", "BUILT"),
        "bytes": result["raw"]["bytes"],
        "sha256": result["raw"]["sha256"],
        "coverage": result["coverage"],
        "license": result["license"],
        "silver_status": "HOLD",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
