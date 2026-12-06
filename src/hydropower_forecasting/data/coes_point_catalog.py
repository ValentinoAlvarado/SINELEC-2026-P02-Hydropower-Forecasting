"""Acquire and audit the COES measurement-point catalogue.

The catalogue links Ptomedicodi to Equicodi and point labels. It does NOT,
by itself, establish the generating plant, company, measurement unit or
physical meaning of the measured quantity.
"""
from __future__ import annotations

import csv
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_URL = "https://appserver.coes.org.pe/waMediciones/api/Mediciones"
WRAPPERS = ("data", "records", "items", "result", "results", "mediciones")


class PointCatalogError(ValueError):
    """Invalid COES measurement-point catalogue or meter payload."""


def _field(row: dict[str, Any], name: str) -> Any:
    key = next((k for k in row if str(k).casefold() == name.casefold()), None)
    return row.get(key) if key is not None else None


def _records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        if _field(payload, "Ptomedicodi") is not None:
            return [payload]
        for key in WRAPPERS:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    raise PointCatalogError("Expected a JSON list or a recognized records envelope")


def parse_point_catalog(payload: Any) -> dict[str, dict[str, Any]]:
    """Return catalogue rows keyed by exact Ptomedicodi; reject ambiguous keys."""
    rows = _records(payload)
    catalog: dict[str, dict[str, Any]] = {}
    for row in rows:
        point = _field(row, "Ptomedicodi")
        if point is None or str(point).strip() == "":
            continue
        point_id = str(point).strip()
        if point_id in catalog:
            raise PointCatalogError(f"Duplicate Ptomedicodi in catalogue: {point_id}")
        catalog[point_id] = {
            "Ptomedicodi": point_id,
            "Ptomedielenomb": str(_field(row, "Ptomedielenomb") or "").strip(),
            "Ptomedidesc": str(_field(row, "Ptomedidesc") or "").strip(),
            "Equicodi": _field(row, "Equicodi"),
            "Lastdate": _field(row, "Lastdate"),
        }
    if not catalog:
        raise PointCatalogError("No usable Ptomedicodi values found in catalogue")
    return catalog


def load_meter_points(paths: list[Path]) -> dict[str, dict[str, Any]]:
    """Summarize exact point IDs in meter JSON files without inferring units."""
    found: dict[str, dict[str, Any]] = {}
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        for row in _records(payload):
            point = _field(row, "Ptomedicodi")
            if point is None or str(point).strip() == "":
                continue
            point_id = str(point).strip()
            item = found.setdefault(
                point_id,
                {"records": 0, "dates": set(), "measurement_types": set(), "source_files": set()},
            )
            item["records"] += 1
            date = _field(row, "Medifecha")
            if date and not str(date).startswith("0001-01-01"):
                item["dates"].add(str(date).strip()[:10])
            kind = _field(row, "Tipoinfocodidesc")
            if kind and str(kind).strip():
                item["measurement_types"].add(str(kind).strip())
            item["source_files"].add(path.name)
    return found


def build_point_crosswalk(
    catalog: dict[str, dict[str, Any]],
    meter_points: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Exact-key join only; a catalogue match resolves point-to-equipment, not plant."""
    output = []
    for point_id in sorted(
        meter_points,
        key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value),
    ):
        point = catalog.get(point_id)
        meter = meter_points[point_id]
        matched = point is not None
        output.append({
            "Ptomedicodi": point_id,
            "catalog_match": matched,
            "Ptomedielenomb": point["Ptomedielenomb"] if matched else "",
            "Ptomedidesc": point["Ptomedidesc"] if matched else "",
            "Equicodi": point["Equicodi"] if matched else "",
            "Lastdate": point["Lastdate"] if matched else "",
            "meter_records": meter["records"],
            "valid_date_count": len(meter["dates"]),
            "first_valid_date": min(meter["dates"]) if meter["dates"] else "",
            "last_valid_date": max(meter["dates"]) if meter["dates"] else "",
            "measurement_types": " | ".join(sorted(meter["measurement_types"])),
            "source_files": " | ".join(sorted(meter["source_files"])),
            "resolution_status": (
                "POINT_TO_EQUIPMENT_ONLY__PLANT_AND_UNITS_UNVERIFIED"
                if matched else "NO_EXACT_POINT_CATALOG_MATCH"
            ),
        })
    return output


def run_catalog_probe(
    meter_files: list[Path],
    raw_dir: Path,
    output_dir: Path,
    url: str = DEFAULT_URL,
) -> dict[str, Any]:
    """Fetch and preserve the catalogue, then write an exact-key meter crosswalk."""
    if not meter_files:
        raise PointCatalogError("At least one meter file is required")
    for path in meter_files:
        if not path.is_file():
            raise FileNotFoundError(path)

    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        raw_bytes = response.read()
        http_status = getattr(response, "status", None)
        content_type = response.headers.get("Content-Type", "")

    try:
        payload = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PointCatalogError(f"COES catalogue response is not valid JSON: {exc}") from exc

    catalog = parse_point_catalog(payload)
    meter_points = load_meter_points(meter_files)
    crosswalk = build_point_crosswalk(catalog, meter_points)

    raw_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / "coes_measurement_points.json"
    raw_path.write_bytes(raw_bytes)

    csv_path = output_dir / "coes_point_catalog_crosswalk.csv"
    if crosswalk:
        with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(crosswalk[0]))
            writer.writeheader()
            writer.writerows(crosswalk)
    else:
        csv_path.write_text("", encoding="utf-8")

    matched = sum(bool(row["catalog_match"]) for row in crosswalk)
    summary = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_url": url,
        "http_status": http_status,
        "content_type": content_type,
        "catalog_records": len(_records(payload)),
        "catalog_unique_point_ids": len(catalog),
        "meter_files": [str(path) for path in meter_files],
        "meter_unique_point_ids": len(meter_points),
        "exact_catalog_matches": matched,
        "unmatched_meter_point_ids": len(meter_points) - matched,
        "crosswalk_rows": len(crosswalk),
        "plant_identity_verified": False,
        "units_verified": False,
        "training_authorized": False,
        "interpretation": (
            "Exact Ptomedicodi matches resolve only the point-to-equipment catalogue "
            "relationship. They do not establish generating plant identity, company, "
            "measurement boundary, engineering units, temporal semantics or research-use terms."
        ),
    }
    manifest = {
        **summary,
        "catalog_raw_path": str(raw_path),
        "catalog_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "catalog_bytes": len(raw_bytes),
        "meter_file_sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in meter_files
        },
        "outputs": [str(csv_path)],
    }
    (output_dir / "coes_point_catalog_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "coes_point_catalog_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary
