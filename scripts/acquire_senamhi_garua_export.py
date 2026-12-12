"""Acquire an official SENAMHI historical station CSV through local Garúa.

Garúa opens a local browser because SENAMHI may present Cloudflare Turnstile.
This script does not solve/bypass the challenge. The user completes any
interactive verification in their own browser; the script then fingerprints
and registers the downloaded CSV without changing its original bytes.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GARUA_VERSION = "0.32.0"
SENAMHI_PORTAL = "https://observatorio.senamhi.gob.pe/investigadores/"
SOURCE_ID = "senamhi_hydrometeorology"


class GaruaAcquisitionError(RuntimeError):
    """Garúa did not produce a uniquely identifiable source CSV."""


def _read_metadata(path: Path) -> dict[str, Any]:
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise GaruaAcquisitionError(f"Cannot read request metadata JSON: {path}") from exc
    if not isinstance(metadata, dict):
        raise GaruaAcquisitionError("Request metadata must be a JSON object.")
    required = (
        "station_id", "station_name", "variable", "declared_unit",
        "declared_frequency", "source_timezone", "requested_start",
        "requested_end", "date_column", "period_evidence",
        "license_status", "source_url",
    )
    missing = [name for name in required if metadata.get(name) in (None, "")]
    if missing:
        raise GaruaAcquisitionError(
            "Request metadata is incomplete; missing: " + ", ".join(missing)
        )
    if not str(metadata["station_id"]).strip():
        raise GaruaAcquisitionError("station_id must be the exact Garúa/SENAMHI station code.")
    if not str(metadata["license_status"]).strip():
        raise GaruaAcquisitionError("license_status must be explicit; use HOLD when rights are unresolved.")
    return metadata


def _iso_date(value: Any, field: str) -> str:
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise GaruaAcquisitionError(f"{field} is not a valid date: {value!r}")
    return stamp.date().isoformat()


def _detect_received_period(
    csv_path: Path,
    metadata: dict[str, Any],
    *,
    dayfirst: bool,
) -> tuple[str, str, int, list[str]]:
    try:
        frame = pd.read_csv(
            csv_path, sep=None, engine="python", dtype=str,
            keep_default_na=False, encoding="utf-8-sig",
        )
    except Exception as exc:
        raise GaruaAcquisitionError(f"Cannot read Garúa CSV for schema inspection: {exc}") from exc
    date_column = str(metadata["date_column"])
    if date_column not in frame.columns:
        raise GaruaAcquisitionError(
            f"Configured date_column {date_column!r} is absent. CSV columns: {list(frame.columns)}"
        )
    parsed = pd.to_datetime(frame[date_column], dayfirst=dayfirst, errors="coerce")
    invalid = int(parsed.isna().sum())
    if invalid:
        sample = frame.loc[parsed.isna(), date_column].head(5).tolist()
        raise GaruaAcquisitionError(
            f"{invalid} CSV rows have invalid event dates in {date_column!r}: {sample}"
        )
    if frame.empty:
        raise GaruaAcquisitionError("Garúa CSV contains no observation rows.")
    received_start = parsed.min().date().isoformat()
    received_end = parsed.max().date().isoformat()
    return received_start, received_end, len(frame), list(frame.columns)


def acquire(
    *,
    station_id: str,
    metadata_path: Path,
    output_root: Path,
    garua_executable: str = "garua",
    timeout_seconds: int = 2400,
    dayfirst: bool = True,
    runner=subprocess.run,
    executable_lookup=shutil.which,
) -> dict[str, Any]:
    metadata = _read_metadata(metadata_path)
    station_id = str(station_id).strip()
    if station_id != str(metadata["station_id"]).strip():
        raise GaruaAcquisitionError(
            "CLI station_id does not match the reviewed request metadata station_id."
        )
    executable = executable_lookup(garua_executable)
    if executable is None:
        raise GaruaAcquisitionError(
            f"Garúa CLI not found: {garua_executable!r}. Install it locally with "
            f"'python -m pip install garua=={GARUA_VERSION}', then run 'garua --health'."
        )
    requested_start = _iso_date(metadata["requested_start"], "requested_start")
    requested_end = _iso_date(metadata["requested_end"], "requested_end")
    if requested_end < requested_start:
        raise GaruaAcquisitionError("requested_end precedes requested_start.")

    output_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="p02_garua_") as temporary:
        staging = Path(temporary)
        env = os.environ.copy()
        env["GARUA_OUTPUT_DIR"] = str(staging)
        command = [
            executable,
            "--station", station_id,
            "--mode", "period",
            "--start", requested_start[:4],
            "--end", requested_end[:4],
        ]
        process = runner(
            command,
            cwd=ROOT,
            env=env,
            check=False,
            timeout=timeout_seconds,
        )
        return_code = getattr(process, "returncode", 0)
        if return_code != 0:
            raise GaruaAcquisitionError(
                f"Garúa exited with return code {return_code}. Check the browser/Turnstile "
                "result and the station's actual availability period."
            )
        files = sorted(staging.glob("*.csv"))
        if len(files) != 1:
            raise GaruaAcquisitionError(
                f"Expected exactly one CSV from Garúa for station {station_id}; "
                f"found {[path.name for path in files]}."
            )
        source_csv = files[0]
        received_start, received_end, row_count, columns = _detect_received_period(
            source_csv, metadata, dayfirst=dayfirst
        )
        if received_end < requested_start or received_start > requested_end:
            raise GaruaAcquisitionError(
                f"Downloaded CSV period {received_start}/{received_end} does not overlap "
                f"the requested period {requested_start}/{requested_end}."
            )
        from hydropower_forecasting.sources.senamhi import SENAMHIExportAdapter

        now = datetime.now(UTC).isoformat()
        imported_metadata = {
            **metadata,
            "requested_start": requested_start,
            "requested_end": requested_end,
            "received_start": received_start,
            "received_end": received_end,
            "requested_at_utc": now,
            "retrieved_at_utc": now,
            "source_url": str(metadata.get("source_url") or SENAMHI_PORTAL),
            "access_method": "GARUA_0.32.0_LOCAL_BROWSER_INTERACTIVE_DOWNLOAD",
            "period_evidence": (
                f"Garúa output file {source_csv.name}; event-time column "
                f"{metadata['date_column']}; {row_count} CSV rows; columns={columns}"
            ),
            "publication_policy_evidence": metadata.get("publication_policy_evidence"),
            "available_at_field": metadata.get("available_at_field"),
            "terms_reference": metadata.get("terms_reference") or (
                "https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/guia/"
            ),
        }
        destination_root = output_root.expanduser().resolve()
        result = SENAMHIExportAdapter().import_export(
            source_csv, destination_root, imported_metadata
        )
        return {
            "status": "ACQUIRED_RAW",
            "source": SOURCE_ID,
            "station_id": station_id,
            "station_name": metadata["station_name"],
            "variable": metadata["variable"],
            "unit": metadata["declared_unit"],
            "frequency": metadata["declared_frequency"],
            "requested_period": {"start": requested_start, "end": requested_end},
            "received_period": {"start": received_start, "end": received_end},
            "row_count": row_count,
            "source_columns": columns,
            "raw": result["raw"],
            "manifest_path": result["manifest_path"],
            "availability_status": result["availability"]["status"],
            "license_status": metadata["license_status"],
            "scientific_use_status": "HOLD_PENDING_SOURCE_RIGHTS_QUALITY_AND_BASIN_CROSSWALK",
            "training_authorized": False,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--station", required=True, help="Exact SENAMHI/Garúa station code.")
    parser.add_argument("--metadata", required=True, type=Path, help="Reviewed JSON for one station-variable-period.")
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--garua-executable", default="garua")
    parser.add_argument("--timeout", type=int, default=2400)
    parser.add_argument("--month-first", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = acquire(
            station_id=args.station,
            metadata_path=args.metadata,
            output_root=args.output_root,
            garua_executable=args.garua_executable,
            timeout_seconds=args.timeout,
            dayfirst=not args.month_first,
        )
    except (GaruaAcquisitionError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({
            "status": "HOLD_OR_FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "raw_modified": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
