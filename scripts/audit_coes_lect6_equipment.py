#!/usr/bin/env python3
"""Audit COES LECT6 equipment identities against the official equipment API.

Run from the repository root:
    python scripts/audit_coes_lect6_equipment.py

This intentionally does NOT call GET /Equipamiento without query parameters:
COES documents narrower lookups by equicodi / idEquipo. Existing Equipo.json
and Familia.json downloads are reused when valid.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://appserver.coes.org.pe/waEquipamiento/api"
RAW_DIR = Path("data/raw/coes/equipment_api")
DETAIL_DIR = RAW_DIR / "details"
OUT_DIR = Path("data/interim/coes_equipment_identity")
DISPATCH_DIR = Path("data/raw/coes/dispatch_year")
POINT_CATALOGUE = Path("data/raw/coes/coes_measurement_points_catalogue.json")
TIMEOUT = 45
MAX_WORKERS = 4

FILE_PATTERN = re.compile(
    r"^coes_dispatch_lect6_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.json$"
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def request_json(url: str) -> Any:
    request = Request(
        url,
        headers={
            "Accept": "application/json, text/json;q=0.9, */*;q=0.1",
            "User-Agent": "Mozilla/5.0 (compatible; COESResearchAudit/1.0)",
            "Referer": "https://appserver.coes.org.pe/waEquipamiento/Help",
        },
    )
    with urlopen(request, timeout=TIMEOUT) as response:
        body = response.read()
        status = response.status
        content_type = response.headers.get("Content-Type", "")

    text = body.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise ValueError(f"Respuesta vacía (HTTP {status}; {content_type})")

    if text.startswith("<"):
        try:
            root = ET.fromstring(text)
            message = next(
                (node.text for node in root.iter() if node.tag.lower().endswith("message")),
                None,
            )
        except ET.ParseError:
            message = text[:300]
        raise ValueError(f"COES devolvió XML/error, no JSON: {message or text[:300]}")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Respuesta no-JSON (HTTP {status}; {content_type}): {text[:300]}") from exc

    if isinstance(data, dict):
        message = str(data.get("Message", data.get("message", "")))
        if "error" in message.lower() or "an error has occurred" in message.lower():
            raise ValueError(f"COES API error: {message}")
    return data


def records(payload: Any) -> list[dict[str, Any]]:
    """Unwrap a collection or common ASP.NET JSON wrappers."""
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict) and "$ref" not in row]
    if isinstance(payload, dict):
        for key in ("d", "data", "Data", "value", "Value", "result", "Result", "items", "Items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict) and "$ref" not in row]
        for value in payload.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return [row for row in value if isinstance(row, dict) and "$ref" not in row]
        return [payload] if not any(k in payload for k in ("Message", "message", "ExceptionMessage")) else []
    return []


def get_casefold(row: dict[str, Any], *names: str) -> Any:
    lookup = {str(key).casefold(): key for key in row}
    for name in names:
        key = lookup.get(name.casefold())
        if key is not None:
            return row[key]
    return None


def read_or_download_catalogue(name: str, endpoint: str, required_fields: tuple[str, ...]) -> tuple[Path, list[dict[str, Any]]]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"{name}.json"
    payload: Any = None

    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            rows = records(payload)
            if rows and all(any(str(k).casefold() == f.casefold() for k in rows[0]) for f in required_fields):
                print(f"[CACHE] {path} ({len(rows)} registros)")
                return path, rows
            print(f"[CACHE INVALID] {path}; se intentará descargar de nuevo")
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[CACHE INVALID] {path}: {exc}")

    url = f"{BASE_URL}/{endpoint}"
    payload = request_json(url)
    rows = records(payload)
    if not rows:
        raise RuntimeError(f"{url} respondió JSON, pero no contiene registros")
    missing = [field for field in required_fields if not any(str(k).casefold() == field.casefold() for k in rows[0])]
    if missing:
        raise RuntimeError(f"{url}: faltan campos esperados {missing}; campos recibidos={list(rows[0])}")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DOWNLOADED] {url} -> {path} ({len(rows)} registros)")
    return path, rows


def flatten_payload(payload: Any) -> dict[str, Any]:
    """Flatten nested dicts for CSV audit while retaining full JSON separately."""
    flattened: dict[str, Any] = {}

    def walk(value: Any, prefix: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "$id":
                    continue
                name = f"{prefix}.{key}" if prefix else str(key)
                if isinstance(child, (dict, list)):
                    walk(child, name)
                else:
                    flattened[name] = child
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{prefix}[{index}]")
        elif prefix:
            flattened[prefix] = value

    walk(payload)
    return flattened


def fetch_detail(code: str) -> tuple[str, Any, str, str]:
    """Try the documented equipment-by-code lookup, then documented id detail."""
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    cache = DETAIL_DIR / f"{code}.json"
    if cache.exists():
        try:
            payload = json.loads(cache.read_text(encoding="utf-8-sig"))
            if records(payload):
                return code, payload, "CACHE", ""
        except (OSError, json.JSONDecodeError):
            pass

    errors: list[str] = []
    for parameter in ("equicodi", "idEquipo"):
        url = f"{BASE_URL}/Equipamiento?{urlencode({parameter: code})}"
        try:
            payload = request_json(url)
            if records(payload):
                cache.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                return code, payload, parameter, ""
            errors.append(f"{parameter}: respuesta sin registros")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:220]
            errors.append(f"{parameter}: HTTP {exc.code} {body}")
        except (URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{parameter}: {type(exc).__name__}: {exc}")
    return code, None, "FAILED", " | ".join(errors)


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print("1/5 — Cargando catálogos oficiales COES Equipo y Familia")
    equipment_path, equipment_rows = read_or_download_catalogue(
        "Equipo", "Equipo", ("EQUICODI", "EQUINOMB", "FAMCODI")
    )
    family_path, family_rows = read_or_download_catalogue(
        "Familia", "Familia", ("FAMCODI", "FAMNOMB")
    )

    equipment_by_id = {
        str(get_casefold(row, "EQUICODI")): row
        for row in equipment_rows
        if get_casefold(row, "EQUICODI") is not None
    }
    family_by_id = {
        str(get_casefold(row, "FAMCODI")): row
        for row in family_rows
        if get_casefold(row, "FAMCODI") is not None
    }

    print("2/5 — Leyendo catálogo de puntos y archivos semanales LECT6")
    if not POINT_CATALOGUE.exists():
        raise FileNotFoundError(f"Falta {POINT_CATALOGUE}")
    point_rows = records(json.loads(POINT_CATALOGUE.read_text(encoding="utf-8-sig")))
    point_by_id = {
        str(get_casefold(row, "Ptomedicodi")): row
        for row in point_rows
        if get_casefold(row, "Ptomedicodi") is not None
    }

    inventory: dict[str, dict[str, Any]] = {}
    dispatch_files = [path for path in sorted(DISPATCH_DIR.glob("coes_dispatch_lect6_*.json")) if FILE_PATTERN.match(path.name)]
    if not dispatch_files:
        raise FileNotFoundError(f"No hay archivos semanales LECT6 en {DISPATCH_DIR}")

    for path in dispatch_files:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = records(payload)
        for row in rows:
            if str(get_casefold(row, "Tipoinfoabrev") or "").strip().upper() != "MW":
                continue
            code_value = get_casefold(row, "CodigoEquipo")
            if code_value is None:
                continue
            code = str(code_value).strip()
            if not code or code.lower() == "none":
                continue
            date = str(get_casefold(row, "Medifecha") or "")[:10]
            point = str(get_casefold(row, "Ptomedicodi") or "").strip()
            item = inventory.setdefault(code, {
                "CodigoEquipo": code,
                "NombreEquipo_LECT6": get_casefold(row, "NombreEquipo"),
                "CodigoEmpresa_LECT6": get_casefold(row, "CodigoEmpresa"),
                "NombreEmpresa_LECT6": get_casefold(row, "NombreEmpresa"),
                "Ptomedicodi_values": set(),
                "mw_rows": 0,
                "first_date": date,
                "last_date": date,
                "source_files": set(),
            })
            item["mw_rows"] += 1
            item["source_files"].add(path.name)
            if point:
                item["Ptomedicodi_values"].add(point)
            if date:
                item["first_date"] = date if not item["first_date"] else min(item["first_date"], date)
                item["last_date"] = date if not item["last_date"] else max(item["last_date"], date)

    print(f"Semanas LECT6 leídas: {len(dispatch_files)}")
    print(f"Equipos distintos con mediciones MW: {len(inventory)}")
    print(f"Puntos en catálogo COES: {len(point_rows)}")

    print("3/5 — Cruzando CodigoEquipo con EQUICODI y familia")
    output_rows: list[dict[str, Any]] = []
    detail_codes: list[str] = []
    family_counts: Counter[str] = Counter()

    for code, item in sorted(inventory.items(), key=lambda pair: (0, int(pair[0])) if pair[0].isdigit() else (1, pair[0])):
        official = equipment_by_id.get(code, {})
        family_code = get_casefold(official, "FAMCODI") if official else None
        family = family_by_id.get(str(family_code), {}) if family_code is not None else {}
        matched_points: list[str] = []
        point_equipment_consistent: bool | None = None
        for point_id in sorted(item["Ptomedicodi_values"]):
            point = point_by_id.get(point_id)
            if point:
                matched_points.append(point_id)
                catalogue_equipment = get_casefold(point, "Equicodi")
                if catalogue_equipment is not None:
                    is_consistent = str(catalogue_equipment).strip() == code
                    point_equipment_consistent = (
                        is_consistent if point_equipment_consistent is None
                        else point_equipment_consistent and is_consistent
                    )

        family_name = get_casefold(family, "FAMNOMB") if family else None
        family_counts[str(family_name or "SIN_FAMILIA")] += 1
        output_rows.append({
            "CodigoEquipo": code,
            "NombreEquipo_LECT6": item["NombreEquipo_LECT6"],
            "COES_EQUINOMB": get_casefold(official, "EQUINOMB") if official else None,
            "COES_EQUIABREV": get_casefold(official, "EQUIABREV") if official else None,
            "CodigoEmpresa_LECT6": item["CodigoEmpresa_LECT6"],
            "NombreEmpresa_LECT6": item["NombreEmpresa_LECT6"],
            "COES_EMPRCODI": get_casefold(official, "EMPRCODI") if official else None,
            "COES_AREACODI": get_casefold(official, "AREACODI") if official else None,
            "COES_FAMCODI": family_code,
            "COES_FAMABREV": get_casefold(family, "FAMABREV") if family else None,
            "COES_FAMNOMB": family_name,
            "COES_EQUIESTADO": get_casefold(official, "EQUIESTADO") if official else None,
            "Ptomedicodi_values": ";".join(sorted(item["Ptomedicodi_values"])),
            "catalogue_matched_points": ";".join(matched_points),
            "point_equipment_consistent": point_equipment_consistent,
            "mw_rows": item["mw_rows"],
            "first_date": item["first_date"],
            "last_date": item["last_date"],
            "dispatch_file_count": len(item["source_files"]),
            "equipment_master_match": bool(official),
            "detail_status": "PENDING",
        })
        if official:
            detail_codes.append(code)

    print(f"Coincidencia CodigoEquipo -> EQUICODI: {sum(r['equipment_master_match'] for r in output_rows)}/{len(output_rows)}")
    print("Familias en los equipos observados:")
    for family_name, count in family_counts.most_common():
        print(f"  {count:4d} | {family_name}")

    print("4/5 — Probando el endpoint de detalle con un equipo y consultando los restantes")
    if detail_codes:
        # First probe one observed equipment. If both documented ID lookups fail,
        # stop here rather than hammering the endpoint with repeated HTTP 500s.
        probe_code = detail_codes[0]
        probe = fetch_detail(probe_code)
        print(f"Sonda detalle {probe_code}: {probe[2]}")
        if probe[2] == "FAILED":
            print("No se continuarán las consultas de detalle; el endpoint rechazó ambas variantes.")
            detail_results = {probe_code: probe}
        else:
            detail_results = {probe_code: probe}
            remaining = [code for code in detail_codes if code != probe_code]
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                futures = {pool.submit(fetch_detail, code): code for code in remaining}
                for future in as_completed(futures):
                    result = future.result()
                    detail_results[result[0]] = result
    else:
        detail_results = {}

    detail_audit_path = OUT_DIR / "equipment_detail_api_audit.csv"
    with detail_audit_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["CodigoEquipo", "status", "error"])
        writer.writeheader()
        for code in sorted(detail_codes):
            result = detail_results.get(code)
            writer.writerow({
                "CodigoEquipo": code,
                "status": result[2] if result else "NOT_REQUESTED",
                "error": result[3] if result else "",
            })

    # Add all detail fields to the flat output, while storing original payload
    # as a JSON file under equipment_api/details/<CodigoEquipo>.json.
    detail_columns: set[str] = set()
    detail_flat_by_code: dict[str, dict[str, Any]] = {}
    for code, result in detail_results.items():
        _, payload, status, error = result
        if payload is not None:
            rows = records(payload)
            flat: dict[str, Any] = {}
            for index, row in enumerate(rows):
                for key, value in flatten_payload(row).items():
                    flat[f"detail_{key}"] = value
            detail_flat_by_code[code] = flat
            detail_columns.update(flat)

    for row in output_rows:
        code = row["CodigoEquipo"]
        result = detail_results.get(code)
        row["detail_status"] = result[2] if result else "NOT_REQUESTED"
        row["detail_error"] = result[3] if result else ""
        row.update(detail_flat_by_code.get(code, {}))

    print("5/5 — Escribiendo CSV de identidad y manifiesto")
    csv_path = OUT_DIR / "lect6_equipment_identity.csv"
    base_columns = [
        "CodigoEquipo", "NombreEquipo_LECT6", "COES_EQUINOMB", "COES_EQUIABREV",
        "CodigoEmpresa_LECT6", "NombreEmpresa_LECT6", "COES_EMPRCODI", "COES_AREACODI",
        "COES_FAMCODI", "COES_FAMABREV", "COES_FAMNOMB", "COES_EQUIESTADO",
        "Ptomedicodi_values", "catalogue_matched_points", "point_equipment_consistent",
        "mw_rows", "first_date", "last_date", "dispatch_file_count",
        "equipment_master_match", "detail_status", "detail_error",
    ]
    columns = base_columns + sorted(detail_columns)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(output_rows)

    detail_success = sum(
        1 for result in detail_results.values() if result[2] in ("equicodi", "idEquipo", "CACHE")
    )
    detail_failed = sum(1 for result in detail_results.values() if result[2] == "FAILED")
    manifest = {
        "status": "AUDIT_CREATED",
        "lect6_dispatch_files": len(dispatch_files),
        "lect6_distinct_mw_equipment": len(inventory),
        "coes_equipment_master_records": len(equipment_rows),
        "coes_family_records": len(family_rows),
        "master_equipment_matches": sum(bool(row["equipment_master_match"]) for row in output_rows),
        "detail_queries_attempted": len(detail_results),
        "detail_queries_succeeded": detail_success,
        "detail_queries_failed": detail_failed,
        "detail_endpoint_policy": "query by equicodi, fallback idEquipo; no unfiltered Equipamiento call",
        "outputs": {
            str(csv_path): sha256(csv_path),
            str(detail_audit_path): sha256(detail_audit_path),
            str(equipment_path): sha256(equipment_path),
            str(family_path): sha256(family_path),
        },
    }
    manifest_path = OUT_DIR / "build_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n===== RESUMEN =====")
    print(f"Equipos MW distintos: {len(inventory)}")
    print(f"Equipos hallados en catálogo Equipo: {manifest['master_equipment_matches']}")
    print(f"Consultas de detalle exitosas: {detail_success}")
    print(f"Consultas de detalle fallidas: {detail_failed}")
    print(f"CSV: {csv_path}")
    print(f"Auditoría endpoint detalle: {detail_audit_path}")
    print(f"Manifiesto: {manifest_path}")
    print(f"SHA256 CSV: {sha256(csv_path)}")
    print("Nota: la familia y el detalle de equipo no se interpretan automáticamente como identidad de central hidroeléctrica.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)