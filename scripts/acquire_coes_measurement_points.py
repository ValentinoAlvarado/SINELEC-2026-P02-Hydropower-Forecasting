#!/usr/bin/env python3
"""Acquire the official COES measurement-point catalogue, preserving the RAW response."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://appserver.coes.org.pe/waMediciones/api/Mediciones"
API_DOC_URL = "https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-Mediciones"
DEFAULT_RAW_DIR = ROOT / "data" / "raw" / "coes" / "measurement_points"


def _parse_collection(content: bytes) -> list[dict]:
    try:
        payload = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"COES point catalogue is not valid JSON: {exc}") from exc
    if not isinstance(payload, list):
        raise ValueError(f"Expected a JSON array, received {type(payload).__name__}.")
    rows = [row for row in payload if isinstance(row, dict) and "$ref" not in row]
    if not rows:
        raise ValueError("COES point catalogue returned no usable records.")
    folded_rows = [
        {str(key).casefold(): value for key, value in row.items()}
        for row in rows
    ]
    required = {"ptomedicodi", "ptomedielenomb", "ptomedidesc", "equicodi"}
    for index, row in enumerate(folded_rows):
        missing = sorted(required - set(row))
        if missing:
            raise ValueError(f"COES point row {index} missing fields: {missing}")
        try:
            int(str(row["ptomedicodi"]).strip())
            int(str(row["equicodi"]).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"COES point row {index} has invalid point/equipment IDs.") from exc
    return rows


def acquire(
    output_dir: Path,
    *,
    timeout: int = 90,
    refresh: bool = False,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "coes_measurement_points.json"
    manifest_path = output_dir / "coes_measurement_points.manifest.json"

    if raw_path.exists() and not refresh:
        raw = raw_path.read_bytes()
        rows = _parse_collection(raw)
        digest = hashlib.sha256(raw).hexdigest().upper()
        if manifest_path.is_file():
            existing = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if existing.get("raw_sha256") != digest:
                raise ValueError(
                    "Existing point catalogue RAW does not match its manifest; "
                    "preserve it and inspect provenance before refreshing."
                )
            return {
                **existing,
                "status": "EXISTING_UNMODIFIED",
                "record_count": len(rows),
                "raw_file": str(raw_path),
                "manifest_path": str(manifest_path),
            }
        raise FileExistsError(
            f"Existing RAW has no manifest: {raw_path}. "
            "Do not overwrite it automatically; use --refresh only after archiving it."
        )

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; SINELEC-P02-point-catalogue-audit/1.0)",
        "Accept": "application/json",
    })
    try:
        response = session.get(API_URL, timeout=timeout)
    finally:
        session.close()
    if not 200 <= response.status_code < 300:
        preview = response.content[:1000].decode("utf-8", errors="replace")
        raise RuntimeError(
            f"COES point catalogue HTTP {response.status_code}; "
            f"Content-Type={response.headers.get('Content-Type', '')!r}; "
            f"body={preview!r}"
        )

    rows = _parse_collection(response.content)
    digest = hashlib.sha256(response.content).hexdigest().upper()
    if raw_path.exists():
        old_raw = raw_path.read_bytes()
        old_digest = hashlib.sha256(old_raw).hexdigest().upper()
        if old_digest != digest:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            archive_path = output_dir / f"coes_measurement_points_{stamp}_{old_digest[:12]}.json"
            archive_manifest = output_dir / f"coes_measurement_points_{stamp}_{old_digest[:12]}.manifest.json"
            old_manifest = (
                manifest_path.read_bytes() if manifest_path.is_file() else None
            )
            archive_path.write_bytes(old_raw)
            if old_manifest is not None:
                archive_manifest.write_bytes(old_manifest)

    point_ids = [
        int(str(row["Ptomedicodi"]).strip())
        for row in rows
    ]
    equipment_ids = [
        int(str(row["Equicodi"]).strip())
        for row in rows
    ]
    duplicate_point_ids = sorted({
        point for point in point_ids if point_ids.count(point) > 1
    })
    manifest = {
        "source": "COES waMediciones WebApi / measurement-point catalogue",
        "endpoint": API_URL,
        "documentation_url": API_DOC_URL,
        "method": "GET",
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "http_status": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
        "raw_bytes": len(response.content),
        "raw_sha256": digest,
        "record_count": len(rows),
        "unique_ptomedicodi": len(set(point_ids)),
        "unique_equicodi": len(set(equipment_ids)),
        "duplicate_ptomedicodi": duplicate_point_ids,
        "field_names": sorted({key for row in rows for key in row}),
        "limitations": [
            "Ptomedicodi is a point identifier and Equicodi is the associated equipment code.",
            "Lastdate is preserved as source metadata; it is not interpreted as measurement availability or validity.",
            "Catalogue linkage does not establish metering boundary, interval statistic, engineering unit, or temporal series identity.",
        ],
        "training_authorized": False,
        "status": "RAW_ACQUIRED_REQUIRES_POINT_CROSSWALK_REVIEW",
        "raw_file": raw_path.name,
    }
    raw_path.write_bytes(response.content)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "status": "DOWNLOADED",
        "raw_file": str(raw_path),
        "manifest_path": str(manifest_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Fetch a new snapshot; if the RAW differs, archive the previous bytes and manifest.",
    )
    args = parser.parse_args()
    result = acquire(args.raw_dir, timeout=args.timeout, refresh=args.refresh)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result.get("duplicate_ptomedicodi") else 2


if __name__ == "__main__":
    raise SystemExit(main())
